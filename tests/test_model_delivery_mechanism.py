"""Cross-task delivery regressions; not evidence of autonomous physics success."""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from clothbenchagent.codex_monitor import (BoundedReader, DeliveryPreflightError,
    initial_briefing, registered_source_windows, run_monitored)
from clothbenchagent.model_context import compact_context
from tests.test_scene_package_pipeline import tmp_path


def request(path, kind='file', **kwargs):
    return dict(kind=kind, path=path, **kwargs)


@pytest.mark.parametrize('task', ['initial_scene_construction', 'repair', 'another_backend_task'])
@pytest.mark.parametrize('roles,stages', [(1,1), (3,3), (12,5)])
def test_inventory_projection_is_access_based_not_scenario_based(task, roles, stages):
    deps = {str(i):dict(category='source',path='/private/'+str(i)) for i in range(1000)}
    deps['binary'] = dict(category='library', path='/runtime/solver')
    policy = dict(dependencies=deps, plan=dict(stages={str(i):dict(argv=['{input:binary}']) for i in range(stages)}))
    context = dict(task_type=task, source_view={'files':{'2':{}}}, source_inventory=deps,
        construction_policy=policy, repair_policy=copy.deepcopy(policy),
        checks=[dict(subject=str(i), stage=str(j), parameters={'epsilon':1e-9}, dependencies=['raw'])
                for i in range(roles) for j in range(stages)])
    before = copy.deepcopy(context)
    view = compact_context(context)
    assert context == before and view['checks'] == context['checks']
    assert set(view['source_inventory']) == {'2'}
    for key in ('construction_policy','repair_policy'):
        assert set(view[key]['dependencies']) == {'2','binary'}
    assert len(view['model_delivery']['inventory_projection']) == 3


def test_no_materialized_view_means_no_inventory_projection():
    context = {'task_type':'repair','source_inventory':{'x':{'path':'unreadable'}}}
    assert compact_context(context)['source_inventory'] == context['source_inventory']


def test_repair_input_inventory_uses_same_projection_without_changing_evidence():
    deps={str(i):dict(category='source',path='/owner/framework/'+str(i)) for i in range(2000)}
    deps.update(config=dict(category='config',path='/candidate/config.json'),
        mesh=dict(category='asset',path='/fresh/cloth.obj'),python=dict(category='executable',path='/runtime/python'))
    context=dict(task_type='diagnostic_scene_repair',source_view={'files':{'2':{}}},input_inventory=deps,
        source_inventory=deps,repair_policy={'allowed_json_fields':{'config':['/mode']}},
        feedback={'issues':[{'status':'FAIL','observed':{'mass':1.5},'expected':{'mass':1.},'raw_refs':['retained']} ]},
        construction_view={'checks':[{'parameters':{'tolerance':1e-12},'mandatory':True}]})
    before=copy.deepcopy(context);view=compact_context(context,max_bytes=16000)
    assert before==context
    assert set(view['input_inventory'])=={'2','config','mesh','python'}
    assert view['feedback']==context['feedback'] and view['construction_view']==context['construction_view']
    assert any(r['json_pointer']=='/input_inventory' for r in view['model_delivery']['inventory_projection'])


@pytest.mark.parametrize('count', [2,4,8,16])
def test_batched_large_files_all_progress_with_exact_continuations(tmp_path, count):
    paths = []
    for i in range(count):
        p = tmp_path/('module_'+str(i)+'.py')
        p.write_text(''.join('# {} {}\n'.format(j, 'x'*60) for j in range(280)))
        paths.append(str(p))
    reader = BoundedReader({}, {'documentation_paths':paths})
    reads = [request(p,count=280,start=1) for p in paths]
    payload = reader.call({'requests':reads})
    rows = json.loads(payload)
    assert len(payload.encode()) <= reader.per_call and len(rows) == count
    for i,row in enumerate(rows):
        assert row['request_index'] == i and row['delivery_status'] == 'partial'
        assert row['requested_count'] == 280 and row['page_limited']
        assert row['text'] and row['delivered_ranges'][0][0] == 1
        next_request = row['next_request']
        assert next_request['start'] == row['delivered_ranges'][-1][1]+1
        assert next_request['count']+next_request['start'] == 281
        assert reader.read_one(next_request)['delivered_ranges'][0][0] == next_request['start']


def test_a_large_dictionary_cannot_starve_a_small_later_request():
    reader = BoundedReader({'huge':{'text':'a'*40000},'small':{'gravity':-9.81}}, {'documentation_paths':[]})
    rows = json.loads(reader.call({'requests':[request('/huge','context'),request('/small','context')]}))
    assert len(rows) == 2 and rows[0]['error']
    assert rows[1]['value'] == {'gravity':-9.81}
    assert rows[1]['delivery_status'] == 'complete'


def test_context_dedup_tracks_selections_not_merely_equal_values():
    reader = BoundedReader({'a':[0]*100}, {'documentation_paths':[]})
    first = request('/a','context',start=0,count=10)
    second = dict(first,start=10)
    assert json.loads(reader.call({'requests':[first]}))[0]['value'] == [0]*10
    assert json.loads(reader.call({'requests':[second]}))[0]['value'] == [0]*10
    assert json.loads(reader.call({'requests':[first]}))[0]['delivery_status'] == 'already_delivered'
    assert json.loads(reader.call({'requests':[dict(first,reread=True)]}))[0]['value'] == [0]*10


def test_withheld_context_and_partial_pages_never_claim_delivery():
    reader = BoundedReader({'items':[{'id':i,'text':'x'*1000} for i in range(80)]}, {'documentation_paths':[]})
    req = request('/items','context',count=80)
    prepared = reader.call({'requests':[req]}, commit=False)
    assert not reader.delivered_context and not reader.bootstrap_context
    first = json.loads(prepared)[0]
    reader.mark_delivered(prepared)
    assert first['delivery_status'] == 'partial'
    assert 'value' in reader.read_one(dict(first['next_request'],count=1))  # unseen suffix, not falsely cached


def test_bootstrap_dedup_preserves_deferred_fields_and_hash_changes():
    context = {'task_type':'initial_scene_construction','skill_mode':'off',
        'construction_view':{'roles':{'a':{'count':1}},'references':['not preloaded']},
        'odd/key':{'~value':0}}
    reader = BoundedReader(context, {'documentation_paths':[]})
    initial_briefing(reader)
    assert reader.read_one(request('/construction_view/roles/a','context'))['delivery_status'] == 'already_delivered'
    assert reader.read_one(request('/construction_view/references','context'))['value'] == ['not preloaded']
    assert reader.read_one(request('/odd~1key/~0value','context'))['delivery_status'] == 'already_delivered'
    assert reader.read_one(request('/odd~1key/~0value','context',reread=True))['value'] == 0
    context['odd/key']['~value'] = 1
    assert reader.read_one(request('/odd~1key/~0value','context'))['value'] == 1


def test_lossless_columnar_bootstrap_counts_as_delivered_but_not_removed_metadata():
    rows = [dict(check_id=str(i), mandatory=True, parameters={'target':i}) for i in range(50)]
    reader = BoundedReader(dict(task_type='initial_scene_construction', mapping_contract={'v':1},
        construction_view={'checks':rows}), {'documentation_paths':[]})
    initial_briefing(reader)
    assert reader.read_one(request('/construction_view/checks','context'))['delivery_status'] == 'already_delivered'
    assert reader.read_one(request('/construction_view/checks','context',count=100,reread=True))['value'] == rows


@pytest.mark.parametrize('task', ['initial_scene_construction','repair','repository_independent_text_authoring','new_task'])
def test_all_tasks_fail_closed_if_required_context_cannot_fit(task):
    reader = BoundedReader({'task_type':task, 'essential':'x'*100000}, {'documentation_paths':[]})
    with pytest.raises(DeliveryPreflightError) as caught:
        initial_briefing(reader)
    assert caught.value.report['model_started'] is False
    assert caught.value.report['required_bytes'] > caught.value.report['limit_bytes']
    assert reader.bytes == 0 and reader.calls == 0


@pytest.mark.parametrize('task',['repository_independent_text_authoring','repair','new_task'])
def test_large_failed_response_is_explicitly_partitioned_not_discarded_or_premarked(task):
    response={'parameters':[dict(id=i,value='detail '*200) for i in range(100)]}
    context=dict(task_type=task,protocol_correction=dict(error='invalid citation',invalid_response=response),
                 required_rule='Do not change any numerical requirement')
    reader=BoundedReader(context,{'documentation_paths':[]})
    briefing=json.loads(initial_briefing(reader))
    pointer='/protocol_correction/invalid_response'
    assert pointer in briefing['deferred_context_pointers']
    assert briefing['context']['required_rule']==context['required_rule']
    assert briefing['deferred_payloads'][0]['delivery_status']=='not_delivered'
    assert context['protocol_correction']['invalid_response']==response
    actual=reader.read_one(request(pointer+'/parameters','context',count=1))
    assert actual['value']==response['parameters'][:1]
    assert actual.get('delivery_status')!='already_delivered'


def test_retained_real_correction_no_longer_exceeds_required_bootstrap_cap():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]/'output/text_e2e_recovery_20261105_r02'
    path=root/'authoring/calls/4/context.json'
    if not path.is_file():pytest.skip('local experiment not distributed with source')
    context=json.loads(path.read_text())
    reader=BoundedReader(context,{'documentation_paths':[]})
    briefing=json.loads(initial_briefing(reader))
    assert len(json.dumps(briefing,ensure_ascii=False,separators=(',',':')).encode())<=96*1024
    assert '/protocol_correction/invalid_response' in briefing['deferred_context_pointers']
    assert reader.context['protocol_correction']['invalid_response']==context['protocol_correction']['invalid_response']
    old=json.loads((root/'author_compile_ledger/call_2/output/delivery_preflight.json').read_text())
    assert old['status']=='BLOCKED' and not old['model_started']


def test_retained_mode_fault_repair_delivers_every_check_without_raising_cap():
    from tools.profile_cipc_construction_delivery import OfflineReader
    root=Path(__file__).resolve().parents[1]/'output/natural_scene_study_20261106_v1/runs/T05/repair_ledger/call_1'
    if not (root/'context.json').is_file():pytest.skip('local experiment not distributed with source')
    context=json.loads((root/'context.json').read_text())
    manifest=json.loads((root/'inputs/manifest.json').read_text())
    launch=json.loads((root/'launch.json').read_text())
    config=json.loads(Path(launch['argv'][-1]).read_text())
    local={v['view_path']:root/'inputs'/k for k,v in manifest['files'].items()}
    before=copy.deepcopy(context)
    reader=OfflineReader(context,config,local)
    brief=initial_briefing(reader)
    assert len(brief.encode())<=96*1024 and context==before
    for i in range(len(context['construction_view']['checks'])):
        assert reader.read_one(request('/construction_view/checks/'+str(i),'context'))['delivery_status']=='already_delivered'
    old=json.loads((root/'output/delivery_preflight.json').read_text())
    assert old['reason']=='required_context_exceeds_bootstrap_cap' and not old['model_started']


def test_delivery_preflight_rejects_before_process_and_records_exact_zero(tmp_path, monkeypatch):
    from clothbenchagent import codex_monitor as module
    def forbidden(*args, **kwargs):
        pytest.fail('must not start app server or model')
    monkeypatch.setattr(module.subprocess,'Popen',forbidden)
    monkeypatch.setenv('CBA_TOKEN_ALLOWANCE','200000')
    monkeypatch.setenv('CBA_CONTEXT_DIGEST','bound-context')
    monkeypatch.setenv('CBA_USAGE_PATH',str(tmp_path/'usage.json'))
    with pytest.raises(DeliveryPreflightError):
        run_monitored({'documentation_paths':[]}, {'required':'x'*100000}, {}, tmp_path, tmp_path, {})
    audit = json.loads((tmp_path/'delivery_preflight.json').read_text())
    usage = json.loads((tmp_path/'usage.json').read_text())
    assert audit['status'] == 'BLOCKED' and audit['model_started'] is False
    assert usage['input_tokens'] == usage['output_tokens'] == 0
    assert usage['context_digest'] == audit['context_digest'] == 'bound-context'


@pytest.mark.parametrize('task', ['initial_scene_construction','repair'])
def test_source_windows_use_registered_anchors_without_new_read_grants(tmp_path, task):
    source = tmp_path/'solver.py'
    source.write_text('# header\n'*100+'def apply():\n    pass\n')
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    anchors = {'consumer':dict(path='solver.py',sha256=sha,line=101,symbol='def apply'),
               'unreadable':dict(path='private.py',sha256='0'*64,line=1,symbol='secret')}
    reader = BoundedReader(dict(task_type=task, public_contract={'registered_source_anchors':anchors}),
        {'documentation_paths':[str(source)]})
    windows = registered_source_windows(reader)
    assert windows == [request(str(source), start=101, count=60)]
    assert set(reader.files) == {str(source)}
    briefing = json.loads(initial_briefing(reader))
    assert len(briefing['files']) == 1
    assert briefing['files'][0]['delivered_ranges'] == [[101,102]]
    assert briefing['files'][0]['text'].startswith('101: def apply')
    if task == 'initial_scene_construction':
        assert briefing['file_delivery'][0]['status'] == 'partial'  # tail is not entire file!


def test_source_anchor_mismatch_is_an_error_not_a_guessed_line(tmp_path):
    source = tmp_path/'source.py'; source.write_text('def actual(): pass\n')
    anchor = dict(path='source.py',sha256=hashlib.sha256(source.read_bytes()).hexdigest(),line=1,symbol='invented')
    reader = BoundedReader({'registered_source_anchors':{'bad':anchor}}, {'documentation_paths':[str(source)]})
    with pytest.raises(ValueError,match='anchor differs'):
        initial_briefing(reader)


def test_bootstrap_keeps_referenced_libraries_after_shared_projection():
    context = dict(task_type='initial_scene_construction',source_view={'files':{}},
        construction_policy=dict(dependencies={'binary':{'category':'library'},'unrelated':{'category':'library'}},
            plan={'stages':{'probe':{'argv':['{input:binary}']}}}))
    reader = BoundedReader(compact_context(context), {'documentation_paths':[]})
    briefing = json.loads(initial_briefing(reader))
    assert set(briefing['context']['construction_policy']['dependencies']) == {'binary'}


@pytest.mark.skipif(not os.environ.get('CBA_DELIVERY_CALL_ROOT'), reason='retained real invocation offline replay opt-in')
def test_retained_call_delivery_preserves_authority_and_accounts_for_every_request():
    """Solver-neutral fixture: any retained monitored provider call directory.

    Original records are read only. Replaying old requests does not predict a
    future model's choices, token consumption, or successful simulation.
    """
    from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.proposal_access import verify_source_view
    root = Path(os.environ['CBA_DELIVERY_CALL_ROOT']).absolute()
    manifest = load(root/'inputs/manifest.json')
    verify_source_view(root/'inputs', manifest)
    owner = load(root/'owner_context.json')
    assert digest(owner) == manifest['owner_context_digest']
    old_context = load(root/'context.json')
    assert old_context['source_view']['manifest_digest'] == digest(manifest)
    assert old_context['source_view']['files'] == manifest['files']
    launch = load(root/'launch.json')
    pinned = {item['path']:item['sha256'] for item in launch['read_files']}
    config_path = launch['argv'][-1]
    assert file_digest(config_path) == pinned[config_path]
    config = load(config_path)
    for path in config['documentation_paths']:
        assert file_digest(path) == pinned[path]
    protected = [root/'owner_context.json',root/'context.json',root/'inputs/manifest.json',
                 root/'output/codex_events.jsonl',root/'output/codex_invocation.json']
    before = {str(p):file_digest(p) for p in protected}
    context = dict(owner,source_view=old_context['source_view'])
    view = compact_context(context)
    local = {item['view_path']:root/'inputs'/key for key,item in manifest['files'].items()}
    if context.get('skill_mode') == 'on':
        local.update({'/skill/'+name:root/'skill'/name for name in context['skill']['file_hashes']})
    class Reader(BoundedReader):
        def _file_payload(self, path):
            return local[path].read_bytes() if path in local else super()._file_payload(path)
    reader = Reader(view, config)
    bootstrap = initial_briefing(reader)
    pending, results = {}, []
    # Read events privately; persist only public delivery statistics, never
    # reasoning messages, credentials, responses or generated candidate code.
    for line in (root/'output/codex_events.jsonl').open():
        event = json.loads(line)
        params = event.get('params',{})
        if event.get('method') == 'item/tool/call' and params.get('tool') == 'read_evidence':
            pending[params['callId']] = params['arguments']
        elif event.get('method') == 'cba/toolResult':
            requests = pending.pop(params['callId'])
            payload = reader.call(requests)
            rows = json.loads(payload)
            assert len(rows) == len(requests['requests'])
            assert {row['request_index'] for row in rows} == set(range(len(rows)))
            results.append(dict(requests=len(rows),recorded_bytes=params['bytes'],replayed_bytes=len(payload.encode()),
                statuses=[row['delivery_status'] for row in rows],
                errors=[row['error'] for row in rows if row.get('error')]))
    old = load(root/'output/codex_invocation.json')
    report = dict(scope='fixed recorded requests only; not new model or native execution',
        source_call=str(root),source_hashes=before,model_calls=0,solver_calls=0,actual_token_savings=None,
        prior_bootstrap_bytes=old['bootstrap_bytes'],bootstrap_bytes=len(bootstrap.encode()),
        prior_total_delivery_bytes=old['bootstrap_bytes']+sum(row['recorded_bytes'] for row in results),
        replay_total_delivery_bytes=reader.bytes,calls=results,
        task_context_unchanged=(owner == load(root/'owner_context.json')),
        limitation='Source prioritization/pages changed. Smaller bytes do not prove equal source coverage or model success.')
    assert before == {str(p):file_digest(p) for p in protected}
    verify_source_view(root/'inputs', manifest)
    assert report['task_context_unchanged'] and results
    destination = os.environ.get('CBA_DELIVERY_REPORT')
    if destination:
        immutable_json(Path(destination), report)
