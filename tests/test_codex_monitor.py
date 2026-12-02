"""Synthetic tests prove enforcement mechanics, not successful model inference."""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from clothbenchagent.codex_monitor import BoundedReader, LiveBudget, ReadBudgetExceeded, server_command, initial_briefing
from clothbenchagent.model_context import compact_context, encoded
from tests.test_scene_package_pipeline import tmp_path


def counter(i, o, cached=0):
    return {'inputTokens': i, 'outputTokens': o, 'totalTokens': i+o,
        'cachedInputTokens': cached, 'reasoningOutputTokens': o//2}


def test_bulk_geometry_removed_without_mutating_owner_or_erasing_checks():
    owner = {'skill_mode': 'off', 'checks': [{'id': 'all_geometry', 'tolerance': 1e-6,
        'references': [{'vertices': [[i, 0, 0] for i in range(10000)],
            'faces': [[0, 1, 2]]*10000}]}]}
    before = copy.deepcopy(owner)
    result = compact_context(owner)
    assert owner == before
    assert result['checks'][0]['tolerance'] == 1e-6
    assert result['checks'][0]['references'][0]['vertices']['shape'] == [10000, 3]
    assert len(json.dumps(result)) < 3000
    assert len(result['model_delivery']['removed_arrays']) == 2


def test_shared_transport_does_not_force_repair_keys_on_authoring_contract():
    from clothbenchagent.codex_monitor import proposal_serialization_instructions
    instructions = proposal_serialization_instructions()
    assert 'must begin with' not in instructions
    assert 'response_json_schema' in instructions
    assert 'Do not add type, response, proposal or investigation wrappers' in instructions
    assert 'key order is irrelevant' in instructions


def test_skill_text_is_single_copy_and_off_stays_off():
    assert compact_context({'skill_mode': 'off', 'skill': None})['skill'] is None
    result = compact_context({'skill_mode': 'on', 'skill': {'resources': {'SKILL.md': 'a'*99999}, 'bundle_digest': 'x'}})
    assert 'resources' not in result['skill'] and result['skill']['bundle_digest'] == 'x'


def test_text_reread_defers_full_answers_without_erasing_them():
    context={'task_type':'repository_independent_text_authoring','skill_mode':'off',
        'request':{'original_text':'A cloth with explicit size and resolution.'},
        'issues':[{'code':'independent_reading_disagrees'}],
        'prior_extraction':{'requirements':[{'requirement_id':str(i),'value':'a'*400} for i in range(85)]},
        'independent_interpretation':{'requirements':[{'requirement_id':str(i),'value':'b'*400} for i in range(89)]}}
    before=copy.deepcopy(context);reader=BoundedReader(context,{'documentation_paths':[]})
    payload=initial_briefing(reader);brief=json.loads(payload)
    assert len(payload.encode()) < 3000 and context==before
    assert brief['context']['request']==context['request'] and brief['context']['issues']==context['issues']
    assert brief['deferred_context_pointers']==['/prior_extraction','/independent_interpretation']
    assert reader.context['prior_extraction']==context['prior_extraction']
    assert reader.context['independent_interpretation']==context['independent_interpretation']


def test_oversized_context_fails_closed():
    with pytest.raises(ValueError, match='no raw fallback'):
        compact_context({'huge_text': 'x'*140000})


def test_owner_dependency_projection_preserves_sources_command_inputs_and_checks():
    deps={str(i):dict(category='source',path='/owner/source_'+str(i),sha256='a'*64) for i in range(1600)}
    deps.update(python=dict(category='executable',path='/runtime/python'),binary=dict(category='library',path='/runtime/binary'),
                mesh=dict(category='asset',path='/assets/generated.obj'))
    owner=dict(task_type='initial_scene_construction',source_view={'files':{'2':dict(view_path='/inputs/2')}},
        source_inventory={k:dict(v,bytes=10) for k,v in deps.items() if v['category']=='source'},
        construction_policy=dict(dependencies=deps,plan=dict(stages=dict(loaded=dict(argv=['{input:python}','--binary={input:binary}'])))),
        construction_view=dict(checks=[{'parameters':{'tolerance':1e-9},'mandatory':True}]))
    before=copy.deepcopy(owner);view=compact_context(owner)
    assert owner==before and len(encoded(view))<10000
    assert set(view['source_inventory'])=={'2'}
    assert set(view['construction_policy']['dependencies'])=={'2','python','binary','mesh'}
    assert view['construction_view']==owner['construction_view']
    assert len(view['model_delivery']['inventory_projection'])==2


def test_large_native_contract_is_delivered_within_finite_bootstrap_cap():
    context=dict(task_type='initial_scene_construction',mapping_contract={'fields':['roles']},
        native_binding_contract={'source_contract':'a'*52000},construction_view={'checks':[]},skill_mode='off')
    reader=BoundedReader(context,{'documentation_paths':[]});payload=initial_briefing(reader)
    assert 48*1024<len(payload.encode())<=96*1024
    assert json.loads(payload)['context']['native_binding_contract']==context['native_binding_contract']


def test_compiler_bootstrap_keeps_complete_facts_and_contract_above_reader_cap():
    context = dict(task_type='repository_independent_text_authoring', skill_mode='off',
        response_schema_version='intent-compilation-v2', request={'original_text':'independent test text'},
        canonical_intent={'facts':[dict(fact_id=str(i), subject='cloth', field='test_field',
            value=i, unit='m', mandatory=True, override_allowed=False, phases=['loaded'],
            source_units=['text_0']) for i in range(80)]},
        predicate_cards={'synthetic_card':{'grammar':'g'*46000}},
        reference_grammar={'fact':'original fact references'}, instructions=['No arbitrary numeric defaults'])
    before = copy.deepcopy(context)
    reader = BoundedReader(context, {'documentation_paths':[]})
    payload = initial_briefing(reader); brief = json.loads(payload)
    assert brief['delivery_profile'] == 'text-compilation-contract-first-v2'
    assert 48*1024 < len(payload.encode()) <= 96*1024
    encoded_facts = brief['context']['canonical_intent']['facts']
    restored = [None]*encoded_facts['count']
    for group in encoded_facts['groups']:
        for index, row in zip(group['indices'], group['rows']):
            restored[index] = dict(zip(group['columns'], row))
    assert restored == context['canonical_intent']['facts']
    assert brief['context']['predicate_cards'] == context['predicate_cards']
    assert context == before and reader.bytes == len(payload.encode())


def blocked_issue():
    return {'check_id': 'dependent', 'mandatory': True, 'status': 'UNAVAILABLE',
        'reason': 'dependency_not_established', 'stage': 'loaded', 'family': 'spatial',
        'route': 'recover_observation', 'sufficiency': 'insufficient',
        'related_check_ids': ['root_failure'], 'requirement_refs': ['placement'],
        'observed': None, 'evidence_refs': [], 'observed_evidence_kinds': [],
        'binding_refs': [{'description': 'repeated metadata '*1000}]}


def test_blocked_check_projection_preserves_every_identity_and_full_owner():
    dependent = blocked_issue()
    failure = dict(dependent, check_id='root_failure', status='FAIL',
        reason='observed_requirement_violation', observed={'mode': 'static'})
    owner = {'feedback': {'issues': [failure, dependent], 'check_report_digest': 'original'}}
    before = copy.deepcopy(owner)
    view = compact_context(owner)
    assert owner == before and view['feedback']['issues'][0] == failure
    summary = view['feedback']['issues'][1]
    assert summary['check_id'] == 'dependent' and summary['related_check_ids'] == ['root_failure']
    assert summary['status'] == 'UNAVAILABLE' and summary['mandatory'] is True
    assert summary['owner_issue_sha256'] == hashlib.sha256(encoded(dependent)).hexdigest()
    assert len(view['model_delivery']['blocked_check_summaries']) == 1
    assert view['feedback']['check_report_digest'] == 'original'


@pytest.mark.parametrize('change', [{'status': 'FAIL'}, {'reason': 'missing_observation'},
    {'observed': 0}, {'evidence_refs': [{'path': 'actual'}]}, {'observed_evidence_kinds': ['position']},
    {'related_check_ids': []}])
def test_projection_never_summarizes_observed_or_independent_faults(change):
    issue = dict(blocked_issue(), **change)
    view = compact_context({'feedback': {'issues': [issue]}})
    assert view['feedback']['issues'] == [issue]
    assert view['model_delivery']['blocked_check_summaries'] == []


@pytest.mark.skipif(not os.environ.get('CBA_INTERFACE_CONTEXT_ROOT'), reason='actual blocked repair context opt-in')
def test_real_failed_repair_context_fits_without_erasing_the_observed_fault():
    root = Path(os.environ['CBA_INTERFACE_CONTEXT_ROOT'])
    for name in ('repair_01', 'repair_02'):
        path = root/name/'repair_ledger/call_1/owner_context.json'
        owner = json.loads(path.read_text())
        view = compact_context(owner)
        assert len(encoded(view)) <= 128*1024
        assert len(view['model_delivery']['blocked_check_summaries']) == 35
        assert len(view['feedback']['issues']) == len(owner['feedback']['issues'])
        original = next(i for i in owner['feedback']['issues'] if i['status'] == 'FAIL')
        actual = next(i for i in view['feedback']['issues'] if i['status'] == 'FAIL')
        assert actual == original


def test_reader_rejects_arbitrary_paths_and_never_delivers_giant_single_line(tmp_path):
    document = tmp_path/'huge.json'
    document.write_text('a'*100000)
    reader = BoundedReader({'skill_mode': 'off'}, {'documentation_paths': [str(document)]})
    result = json.loads(reader.call({'requests': [{'kind': 'file', 'path': str(document)}]}))
    assert result[0]['line_bytes'] > 100000 and 'text' not in result[0]
    assert 'not in' in reader.call({'requests': [{'kind': 'file', 'path': '/etc/passwd'}]})
    assert 'not in' in reader.call({'requests': [{'kind': 'file', 'path': str(document.parent/'../huge.json')}]})


def test_bounded_context_reads_are_paged_and_projected():
    reader = BoundedReader({'checks': [{'id': i, 'detail': 'x'*1000} for i in range(60)]}, {'documentation_paths': []})
    large = json.loads(reader.call({'requests': [{'kind': 'context', 'path': '/checks'}]}))[0]
    assert large['delivery_status'] == 'partial'
    assert 0 < len(large['value']) < 60 and large['next_request']['start'] == len(large['value'])
    small = json.loads(reader.call({'requests': [{'kind': 'context', 'path': '/checks', 'start': 2, 'count': 2, 'fields': ['id']}]}))[0]
    assert small['value'] == [{'id': 2}, {'id': 3}] and small['total_items'] == 60


def test_total_bytes_and_tool_count_are_enforced():
    reader = BoundedReader({'text': 'abc'*1000}, {'documentation_paths': []}, total=4000)
    reader.call({'requests': [{'kind': 'context', 'path': '/text'}]})
    with pytest.raises(ReadBudgetExceeded):
        reader.call({'requests': [{'kind': 'context', 'path': '/text', 'reread':True}]})
    reader = BoundedReader({}, {'documentation_paths': []}, max_calls=1)
    reader.call({'requests': [{'kind': 'catalog', 'path': ''}]})
    with pytest.raises(ReadBudgetExceeded):
        reader.call({'requests': [{'kind': 'catalog', 'path': ''}]})


def test_cumulative_notifications_not_summed_and_cached_not_double_counted():
    guard = LiveBudget(100000)
    for _ in range(2):
        guard.update({'total': counter(20000, 2000, 18000), 'last': counter(15000, 1000, 14000)})
    assert guard.input+guard.output == 22000
    assert guard.reason() is None
    guard.update({'total': counter(82000, 5000, 70000), 'last': counter(20000, 1000)})
    assert guard.reason() == 'live_token_stop_line'


def test_next_request_reserve_stops_before_tool_response_release():
    guard = LiveBudget(100000)
    guard.update({'total': counter(58000, 2000), 'last': counter(35000, 1000)})
    assert guard.reason() is None
    assert guard.reason(100, before_tool=True) == 'insufficient_reserve_for_next_model_response'


@pytest.mark.parametrize('bad', [counter(-1, 3), counter(5, 2, 10), dict(counter(4, 3), totalTokens=100)])
def test_invalid_usage_fails_closed(bad):
    with pytest.raises(ValueError):
        LiveBudget(10000).update({'total': bad, 'last': counter(1, 1)})


def test_usage_cannot_rewind():
    guard = LiveBudget(10000)
    guard.update({'total': counter(100, 20), 'last': counter(100, 20)})
    with pytest.raises(ValueError, match='decreased'):
        guard.update({'total': counter(90, 20), 'last': counter(90, 20)})


def test_total_only_last_snapshot_neither_charges_nor_refunds_a_response():
    guard=LiveBudget(1000000);guard.start(16000)
    total=dict(counter(195506,5758),reasoningOutputTokens=743,cacheWriteInputTokens=0)
    guard.update(dict(total=total,last=total));guard.released(1000)
    forecast=guard.forecast();pending=list(guard.pending)
    snapshot=dict(counter(0,0),totalTokens=16172,cacheWriteInputTokens=0)
    for _ in range(2):guard.update(dict(total=total,last=snapshot))
    assert guard.input+guard.output==201264 and guard.forecast()==forecast
    assert guard.pending==pending and guard.settled_rounds==1
    assert guard.usage_quality()['unchanged_total_partial_last_notifications']==2
    assert not guard.usage_quality()['last_breakdown_complete']
    guard.update(dict(total=dict(total,inputTokens=196506,totalTokens=202264),last=counter(1000,0)))
    assert guard.input+guard.output==202264 and guard.settled_rounds==2


@pytest.mark.parametrize('case',['first','advanced','corrupt_total','partial_nonzero','negative','cached','reasoning','cache_write'])
def test_partial_last_exception_does_not_admit_untrusted_usage(case):
    guard=LiveBudget(1000000)
    total=counter(195506,5758)
    if case!='first':guard.update(dict(total=total,last=total))
    last=dict(counter(0,0),totalTokens=16172)
    if case=='advanced':total=dict(total,inputTokens=195507,totalTokens=201265)
    if case=='corrupt_total':total=dict(total,totalTokens=201265)
    if case=='partial_nonzero':last['inputTokens']=1
    if case=='negative':last['outputTokens']=-1
    if case=='cached':last['cachedInputTokens']=1
    if case=='reasoning':last['reasoningOutputTokens']=1
    if case=='cache_write':last['cacheWriteInputTokens']=1
    before=(guard.input,guard.output,guard.updates,list(guard.pending))
    with pytest.raises(ValueError):guard.update(dict(total=total,last=last))
    assert (guard.input,guard.output,guard.updates,guard.pending)==before


def test_server_disables_unbounded_shell_and_does_not_change_model():
    command = server_command({'cli': '/codex', 'model': 'gpt-5.6-sol', 'reasoning_effort': 'xhigh'})
    assert 'features.shell_tool=false' in command and 'features.unified_exec=false' in command
    assert 'model="gpt-5.6-sol"' in command
    assert command[-3:] == ['app-server', '--listen', 'stdio://']


def test_initial_briefing_is_counted_once_and_only_reads_approved_sources(tmp_path):
    path=tmp_path/'api.py'
    path.write_text('def api():\n    pass\n')
    context={'skill_mode':'off','proposal_contract':{'type':'construction'},'source_inventory':{},
        'construction_policy':{'dependencies':{'lib':{'category':'library'},'asset':{'category':'asset','path':'approved'}}}}
    before=copy.deepcopy(context)
    reader=BoundedReader(context,{'documentation_paths':[str(path)]})
    text=initial_briefing(reader)
    value=json.loads(text)
    assert context==before
    assert reader.calls==0 and reader.bytes==len(text.encode())
    assert 'lib' not in value['context']['construction_policy']['dependencies']
    assert 'asset' in value['context']['construction_policy']['dependencies']
    assert value['files'][0]['text']=='1: def api():\n2:     pass'
    assert value['deferred_context_pointers']


def test_production_bootstrap_defers_cards_without_removing_task_or_sources(tmp_path):
    api=tmp_path/'production_api.md'; api.write_text('registered recipe API\n')
    payloads={'/skill/SKILL.md':b'generic entry point\n',
        '/skill/references/material-selection.md':b'material provenance\n',
        '/skill/references/procedures/constraint-selection.md':b'constraint diagnosis\n'}
    context={'task_type':'initial_production_recipe','skill_mode':'on',
        'request':{'original_text':'central fixed patch, free outer cloth'},
        'geometry_specification':{'segments':[20,20]},'proposal_contract':{'type':'production_recipe'},
        'skill':{'file_hashes':{p[7:]:hashlib.sha256(b).hexdigest() for p,b in payloads.items()},
            'loaded_resource_paths':[p[7:] for p in payloads]}}
    class Reader(BoundedReader):
        def _file_payload(self,path):
            return payloads[path] if path in payloads else super()._file_payload(path)
    reader=Reader(context,{'documentation_paths':[str(api)]})
    before=copy.deepcopy(context); text=initial_briefing(reader); value=json.loads(text)
    assert context==before and value['delivery_profile']=='initial-production-progressive-v1'
    assert value['context']['request']==context['request']
    assert value['context']['geometry_specification']==context['geometry_specification']
    assert {f['path'] for f in value['files']}=={'/skill/SKILL.md',str(api)}
    assert reader.calls==0 and reader.bytes==len(text.encode())
    for path in payloads:
        row=reader.read_one({'kind':'file','path':path})
        if path!='/skill/SKILL.md': assert 'text' in row and not row.get('already_delivered_ranges')


def test_approved_source_alias_reads_snapshot_never_original_host_path(tmp_path):
    path = tmp_path/'snapshot.py'; path.write_text('approved snapshot\n')
    original = tmp_path/'host.py'; original.write_text('not the frozen snapshot\n')
    entry = {'view_path':str(path),'path':str(original),'repository_relative':'source/host.py',
             'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    reader = BoundedReader({'skill_mode':'off','source_view':{'files':{'source':entry}}}, {'documentation_paths':[]})
    for alias in (str(path), str(original), 'source/host.py'):
        row = reader.read_one({'kind':'file','path':alias})
        assert row['text'] == '1: approved snapshot'
        assert row['path'] == str(path) and row['requested_path'] == alias
    with pytest.raises(ValueError, match='not in'):
        reader.read_one({'kind':'file','path':str(original.parent/'../host.py')})
    path.write_text('changed snapshot\n')
    with pytest.raises(ValueError, match='changed'):
        reader.read_one({'kind':'file','path':str(original)})


def test_ambiguous_original_alias_does_not_grant_a_file(tmp_path):
    files = {}
    for name in ('a','b'):
        path = tmp_path/(name+'.py'); path.write_text(name)
        files[name] = {'view_path':str(path),'path':'/shared/ambiguous.py','repository_relative':'same.py',
                      'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    reader = BoundedReader({'skill_mode':'off','source_view':{'files':files}}, {'documentation_paths':[]})
    assert not reader.aliases
    with pytest.raises(ValueError, match='not in'):
        reader.read_one({'kind':'file','path':'/shared/ambiguous.py'})


def test_construction_briefing_retains_constraints_and_defers_extra_sources(tmp_path):
    doc = tmp_path/'public_api.md'; doc.write_text('generic proposal contract\n')
    source = tmp_path/'observer.py'; source.write_text('def observer():\n    pass\n'*1000)
    context = {'task_type':'initial_scene_construction','skill_mode':'off','proposal_contract':{'type':'construction'},
        'construction_view':{'roles':{'a':{'mode':'dynamic_constraint'}},'references':[],
            'checks':[{'check_id':'fixed','predicate_id':'boundary.selection','predicate_version':'1.0',
                'mandatory':True,'subjects':['a'],'stage':'loaded','phase_ref':'loaded',
                'parameters':{'vertex_ids':[0,3,6]},'evidence_requirements':['constraint'],
                'dependencies':[],'source_refs':['owner'],'requirement_refs':['fixed_requirement']}]},
        'construction_policy':{'dependencies':{'library':{'category':'library'},'private_runtime':{'category':'source'},
            'asset':{'category':'asset','path':'approved'}}}}
    before = copy.deepcopy(context)
    reader = BoundedReader(context, {'documentation_paths':[str(doc),str(source)]})
    value = json.loads(initial_briefing(reader))
    assert context == before and value['delivery_profile'] == 'initial-construction-progressive-v2'
    assert len(json.dumps(value).encode()) < 48*1024
    check = value['context']['construction_view']['checks'][0]
    for key in ('check_id','predicate_id','parameters','mandatory','subjects','stage','dependencies','evidence_requirements'):
        assert check[key] == before['construction_view']['checks'][0][key]
    assert [f['path'] for f in value['files']] == [str(doc)]
    assert 'private_runtime' not in value['context']['construction_policy']['dependencies']
    assert value['context']['construction_view']['references'] == []
    assert '/construction_view/references' not in value['deferred_context_pointers']
    full = reader.read_one({'kind':'context','path':'/construction_view/checks'})
    assert full['value'] == before['construction_view']['checks']
    assert reader.read_one({'kind':'file','path':str(source),'count':1})['text'] == '1: def observer():'


def test_construction_bootstrap_never_falls_back_to_an_oversized_context(tmp_path):
    context = {'task_type':'initial_scene_construction','skill_mode':'off','large':'x'*(60*1024)}
    reader = BoundedReader(context, {'documentation_paths':[]})
    with pytest.raises(ReadBudgetExceeded, match='required_context_exceeds'):
        initial_briefing(reader, max_bytes=48*1024)
    assert reader.bytes == 0 and not reader.bootstrap_context
    assert reader.context['large'] == context['large']


def test_contract_first_delivery_is_lossless_and_leaves_room_for_source(tmp_path):
    from clothbenchagent.codex_monitor import columnar_records, decode_factored_records
    from clothbenchagent.capability_graph.adapter_check import mapping_contract_context
    rows = [{'check_id': 'c'+str(i), 'predicate_id':'boundary.selection', 'predicate_version':'1.0',
        'subjects':['cloth'], 'stage':'loaded', 'phase_ref':'loaded', 'mandatory':True,
        'parameters':{'vertex_ids':[0,3,6],'epsilon':0.00001}, 'dependencies':[],
        'source_refs':['author'], 'requirement_refs':['fixed'], 'evidence_requirements':['constraint']}
        for i in range(52)]
    rows.append({'check_id':'null-is-not-missing', 'parameters':None})
    packed = columnar_records(rows)
    restored = [None]*packed['count']
    for group in packed['groups']:
        for index,values in zip(group['indices'],group['rows']):
            restored[index] = dict(zip(group['columns'],values))
    assert restored == rows
    assert len(json.dumps(packed)) < len(json.dumps(rows))*0.7
    source = tmp_path/'driver.py'
    source.write_text('def load_and_run():\n    pass\n'*60)
    context = {'task_type':'initial_scene_construction','skill_mode':'off',
        'mapping_contract':mapping_contract_context(),
        'construction_view':{'roles':{'cloth':{'mode':'static'}},'checks':rows,
            'sources':{'background':'x'*6000},'parameters':{'dt':0.02}},
        'source_view':{'files':{'source':{'view_path':'/inputs/driver.py','path':str(source),
            'repository_relative':'driver.py','sha256':hashlib.sha256(source.read_bytes()).hexdigest()}}}}
    reader=BoundedReader(context,{'documentation_paths':[]})
    reader._file_payload=lambda path: source.read_bytes()
    before=copy.deepcopy(context)
    payload=initial_briefing(reader)
    value=json.loads(payload)
    assert context == before and len(payload.encode()) <= 48*1024
    assert value['delivery_profile']=='initial-construction-contract-first-v4'
    assert value['context']['mapping_contract'] == mapping_contract_context()
    assert decode_factored_records(value['context']['construction_view']['checks']) == rows
    assert value['context']['construction_view']['parameters']=={'dt':0.02}
    assert '/construction_view/sources' in value['deferred_context_pointers']
    assert value['source_entrypoint']['status']=='complete'
    assert reader.read_one({'kind':'file','path':'/inputs/driver.py'})['text']==''


def test_oversized_requested_window_returns_explicit_bounded_page(tmp_path):
    source = tmp_path/'source.py'; source.write_text('line\n'*450)
    reader = BoundedReader({}, {'documentation_paths':[str(source)]})
    result = reader.read_one({'kind':'file','path':str(source),'count':400})
    assert result['page_limited'] and result['effective_count']==300 and result['requested_count']==400
    assert len(result['text'].splitlines())==300 and result['next_line']==301
    assert result['delivered_ranges']==[[1,300]]
    context = BoundedReader({'items':list(range(500))}, {'documentation_paths':[]})
    result = context.read_one({'kind':'context','path':'/items','count':500})
    assert result['value']==list(range(300)) and result['page_limited']


@pytest.mark.parametrize('count',[0,-1,10001,True,1.5])
def test_window_paging_does_not_admit_invalid_counts(count):
    reader = BoundedReader({}, {'documentation_paths':[]})
    with pytest.raises(ValueError, match='invalid read window'):
        reader.read_one({'kind':'file','path':'/unapproved','count':count})


def test_source_dedup_is_exact_by_file_hash_and_line_with_explicit_reread(tmp_path):
    source = tmp_path/'source.py'; source.write_text('a\nb\nc\nd\n')
    reader = BoundedReader({}, {'documentation_paths':[str(source)]})
    def read(start,count,reread=False):
        return json.loads(reader.call({'requests':[{'kind':'file','path':str(source),'start':start,'count':count,'reread':reread}]}))[0]
    assert read(1,2)['text']=='1: a\n2: b'
    result = read(2,3)
    assert result['text']=='3: c\n4: d' and result['already_delivered_ranges']==[[2,2]]
    assert result['delivered_ranges']==[[3,4]] and result['next_line'] is None
    result = read(1,4)
    assert result['text']=='' and result['already_delivered_ranges']==[[1,4]]
    assert read(1,4,True)['text']=='1: a\n2: b\n3: c\n4: d'
    source.write_text('changed\n')
    assert 'changed' in read(1,4)['error']


def test_bootstrap_marks_only_sources_actually_preloaded(tmp_path):
    small = tmp_path/'api.md'; small.write_text('api\n')
    deferred = tmp_path/'implementation.py'; deferred.write_text('def api(): pass\n')
    reader = BoundedReader({'task_type':'initial_scene_construction','skill_mode':'off'},
        {'documentation_paths':[str(small),str(deferred)]})
    initial_briefing(reader)
    row=reader.read_one({'kind':'file','path':str(small)})
    assert row['text']=='' and row['already_delivered_ranges']==[[1,1]]
    assert reader.read_one({'kind':'file','path':str(deferred)})['text']=='1: def api(): pass'


def test_withheld_and_batch_overflow_sources_are_not_marked_delivered(tmp_path):
    first = tmp_path/'first.py'; first.write_text('first '+'a'*99+'\n')
    second = tmp_path/'second.py'; second.write_text('second '+'b'*200+'\n')
    reader = BoundedReader({}, {'documentation_paths':[str(first),str(second)]})
    arguments={'requests':[{'kind':'file','path':str(first)}]}
    prepared=reader.call(arguments,commit=False)
    assert not reader.delivered_lines
    assert reader.read_one(arguments['requests'][0])['text']
    reader.mark_delivered(prepared)
    assert not reader.read_one(arguments['requests'][0])['text']
    # Two individually admissible records cannot both fit in one byte window.
    third=tmp_path/'third.py'
    for p in (first,second,third): p.write_text('x'*800+'\n')
    reader = BoundedReader({}, {'documentation_paths':[str(p) for p in (first,second,third)]},per_call=3000)
    payload=reader.call({'requests':[{'kind':'file','path':str(p)} for p in (first,second,third)]})
    rows=json.loads(payload)
    assert len(rows) == 3 and {r['request_index'] for r in rows} == {0,1,2}
    assert any(r.get('error','').startswith('batch byte share') for r in rows)
    delivered={r['path'] for r in rows if r.get('text')}
    omitted=[p for p in (first,second,third) if str(p) not in delivered]
    assert omitted
    for p in omitted: assert reader.read_one({'kind':'file','path':str(p)})['text']


def test_repeated_request_within_withheld_batch_does_not_duplicate_or_commit(tmp_path):
    path=tmp_path/'source.py'; path.write_text('content\n')
    reader=BoundedReader({}, {'documentation_paths':[str(path)]})
    request={'kind':'file','path':str(path)}
    prepared=reader.call({'requests':[request,request]},commit=False)
    rows=json.loads(prepared)
    assert rows[0]['text']=='1: content' and rows[1]['text']==''
    assert rows[1]['already_delivered_ranges']==[[1,1]] and not reader.delivered_lines
    assert reader.read_one(request)['text']=='1: content'
    reader.mark_delivered(prepared)
    assert reader.read_one(request)['text']==''


def test_rejected_total_byte_budget_cannot_pollute_delivery_cache(tmp_path):
    source=tmp_path/'source.py'; source.write_text('content\n')
    reader=BoundedReader({}, {'documentation_paths':[str(source)]},total=10)
    with pytest.raises(ReadBudgetExceeded): reader.call({'requests':[{'kind':'file','path':str(source)}]})
    assert not reader.delivered_lines


def test_delivered_invalid_argument_error_is_not_a_source_receipt():
    reader=BoundedReader({}, {'documentation_paths':[]})
    reader.mark_delivered(json.dumps({'error':'invalid tool request','instruction':'use schema'}))
    assert not reader.delivered_lines
    with pytest.raises(ValueError, match='delivered response'):
        reader.mark_delivered({'path':'/not-a-source'})


def test_source_alias_and_canonical_name_share_one_delivery_cache(tmp_path):
    source=tmp_path/'source.py'; source.write_text('content\n')
    entry={'view_path':str(source),'path':'/original/source.py','repository_relative':'source.py',
           'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
    reader=BoundedReader({'source_view':{'files':{'source':entry}}},{'documentation_paths':[]})
    reader.call({'requests':[{'kind':'file','path':'/original/source.py'}]})
    assert reader.read_one({'kind':'file','path':str(source)})['text']==''
    assert reader.read_one({'kind':'file','path':'source.py'})['already_delivered_ranges']==[[1,1]]
