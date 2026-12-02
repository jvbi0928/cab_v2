"""Delivery/navigation tests, not autonomous construction or physics evidence."""
import copy
import hashlib
import json

import pytest

from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from tests.test_scene_package_pipeline import tmp_path
from tools.profile_cipc_construction_delivery import OfflineReader


def reader_for(path, context=None, **kwargs):
    return BoundedReader(context or {}, {'documentation_paths':[str(path)]}, **kwargs)


def test_python_navigation_never_executes_or_marks_source_delivered(tmp_path):
    path=tmp_path/'driver.py'
    path.write_text("raise RuntimeError('must not execute')\n"
        "class Driver:\n    def load(self):\n        return 1\n"
        "async def run():\n    return 2\n")
    reader=reader_for(path)
    report=json.loads(reader.call({'requests':[{'kind':'symbols','path':str(path),'count':2}]}))[0]
    assert [(s['name'],s['start_line'],s['window_end_line']) for s in report['symbols']]==[
        ('Driver',2,4),('Driver.load',3,4)]
    assert report['total_symbols']==3 and report['next_start']==2
    next_page=reader.read_one({'kind':'symbols','path':str(path),'start':2,'count':2})
    assert next_page['symbols'][0]['name']=='run' and next_page['next_start'] is None
    assert not reader.delivered_lines
    assert reader.read_one({'kind':'file','path':str(path),'start':3,'count':1})['text']=='3:     def load(self):'


@pytest.mark.parametrize('read_request,failure',[
    ({'kind':'symbols','path':'/not-authorized.py'},'not in'),
    ({'kind':'symbols','reread':True},'reread'),
    ({'kind':'symbols','start':-1},'window'),
    ({'kind':'symbols','count':True},'window')])
def test_navigation_does_not_bypass_read_permissions_or_windows(tmp_path,read_request,failure):
    path=tmp_path/'source.py'; path.write_text('def main(): pass\n')
    reader=reader_for(path)
    value=dict(path=str(path)); value.update(read_request)
    with pytest.raises(ValueError,match=failure): reader.read_one(value)


@pytest.mark.parametrize('fault',['changed','syntax','non_python'])
def test_navigation_fails_explicitly_and_preserves_line_fallback(tmp_path,fault):
    path=tmp_path/('source.md' if fault=='non_python' else 'source.py')
    path.write_text('not python !\n' if fault=='syntax' else 'def main(): pass\n')
    reader=reader_for(path)
    if fault=='changed': path.write_text('def other(): pass\n')
    with pytest.raises(ValueError): reader.read_one({'kind':'symbols','path':str(path)})
    if fault!='changed': assert reader.read_one({'kind':'file','path':str(path)})['text']


def test_navigation_alias_reads_snapshot_and_remains_bounded(tmp_path):
    path=tmp_path/'source.py'; path.write_text(''.join('def f{}(): pass\n'.format(i) for i in range(500)))
    entry={'view_path':'/inputs/source.py','path':'/original/source.py','repository_relative':'source.py',
        'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    context={'source_view':{'files':{'source':entry}}}
    reader=OfflineReader(context,{'documentation_paths':[]},{'/inputs/source.py':path})
    row=reader.read_one({'kind':'symbols','path':'source.py','count':500})
    assert row['path']=='/inputs/source.py' and row['requested_path']=='source.py'
    assert row['page_limited'] and row['effective_count']==300
    assert 0<len(row['symbols'])<=300 and row['next_start']==len(row['symbols'])
    payload=reader.call({'requests':[{'kind':'symbols','path':'/original/source.py','count':500}]})
    assert len(payload.encode())<=reader.per_call and not reader.delivered_lines
    assert set(reader.files)=={'/inputs/source.py'}


def test_entrypoint_partial_is_reported_and_only_delivered_lines_are_cached(tmp_path):
    path=tmp_path/'entry.py'; path.write_text(''.join('# {:04d} '.format(i)+'x'*80+'\n' for i in range(250)))
    entry={'view_path':'/inputs/entry.py','path':'/original/entry.py','repository_relative':'entry.py',
        'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    context={'task_type':'initial_scene_construction','skill_mode':'off','source_view':{'files':{'entry':entry}},
        'essential_context':'x'*6000,'construction_policy':{'files':{'driver':{'path':'driver.py','category':'source'}}}}
    before=copy.deepcopy(context)
    reader=OfflineReader(context,{'documentation_paths':[]},{'/inputs/entry.py':path})
    payload=initial_briefing(reader,max_bytes=10000)
    briefing=json.loads(payload); status=briefing['source_entrypoint']
    assert len(payload.encode())<=10000 and status['status']=='partial'
    end=status['delivered_ranges'][0][1]
    assert 1<=end<250 and status['next_line']==end+1
    assert briefing['file_delivery']==[{'path':'/inputs/entry.py','status':'partial'}]
    assert reader.delivered_lines[('/inputs/entry.py',entry['sha256'])]==set(range(1,end+1))
    row=reader.read_one({'kind':'file','path':'entry.py','start':end,'count':2})
    assert row['already_delivered_ranges']==[[end,end]] and row['delivered_ranges']==[[end+1,end+1]]
    assert context==before and '/source_view' in briefing['deferred_context_pointers']
    assert reader.read_one({'kind':'context','path':'/source_view'})['delivery_status']=='use_paged_catalog'
    # Metadata is still exact and available entry-by-entry, not lost because
    # the bulk manifest now redirects to a bounded catalogue.
    for file_id,original in before['source_view']['files'].items():
        assert reader.read_one({'kind':'context','path':'/source_view/files/'+file_id})['value']==original
    assert reader.catalog()['files'][0]['sha256']==entry['sha256']


def test_initial_projection_keeps_exact_stage_commands_feedback_and_task_fields(tmp_path):
    doc=tmp_path/'api.md'; doc.write_text('public generic contract\n')
    view={'roles':{'body':{'mode':'free_dynamics'}},'assets':[{'asset_id':'new-mesh','sha256':'a'*64}],
        'phases':{'probe':{'end':.3}},'requirements':[{'requirement_id':'req','mandatory':True}],
        'checks':[{'check_id':'a','mandatory':True,'parameters':{'minimum':.1},'dependencies':['b']}],
        'budgets':{'max_solver_executions':2}}
    stage={'argv':['{input:python}','{input:driver}','--config','{input:config}'], 'timeout_seconds':17,
           'sources':[{'path':'observations.jsonl','adapter_id':'native'}]}
    plan={'stages':{'probe':stage},'execution_budget':{'tokens':123},'production_binding':{'root':'not-a-model-input'},
          'execution_environment':{'hardware':'cpu'},'repair_policy':{'allowed_json_fields':{}}}
    context={'task_type':'initial_scene_construction','skill_mode':'off','construction_view':view,
             'construction_policy':{'plan':plan},'construction_feedback':{'reason':'retain failed evidence'},
             'capability_contract':{'version':'v','required_by_role':{'body':['operation']}}}
    before=copy.deepcopy(context); reader=reader_for(doc,context)
    result=json.loads(initial_briefing(reader))
    projected=result['context']
    assert projected['construction_view']==view and projected['construction_feedback']==context['construction_feedback']
    assert projected['capability_contract']==context['capability_contract']
    assert projected['construction_policy']['plan']['stages']=={'probe':stage}
    for key in ('execution_budget','production_binding','execution_environment','repair_policy'):
        pointer='/construction_policy/plan/'+key
        assert pointer in result['deferred_context_pointers']
        assert reader.read_one({'kind':'context','path':pointer})['value']==plan[key]
    assert context==before
    assert result['source_entrypoint']['status']=='no_approved_source'
    assert all(row['status']=='complete' for row in result['file_delivery'])


def test_public_navigation_is_identical_with_skill_on_and_off(tmp_path):
    card=tmp_path/'SKILL.md'; card.write_text('skill-private-marker\n')
    digest=hashlib.sha256(card.read_bytes()).hexdigest()
    public=tmp_path/'api.md'; public.write_text('public generic contract\n')
    base={'task_type':'initial_scene_construction','construction_view':{'roles':{}},'proposal_contract':{'type':'construction'}}
    on=dict(base,skill_mode='on',skill={'name':'test','version':'1','bundle_digest':digest,'initial_programs':[],
        'file_hashes':{'SKILL.md':digest},'loaded_resource_paths':['SKILL.md']})
    off=dict(base,skill_mode='off')
    a=json.loads(initial_briefing(OfflineReader(on,{'documentation_paths':[str(public)]},{'/skill/SKILL.md':card})))
    b=json.loads(initial_briefing(reader_for(public,off)))
    assert a['authoring_inputs']==b['authoring_inputs']
    assert a['context']['proposal_contract']==b['context']['proposal_contract']
    assert 'skill-private-marker' in json.dumps(a) and 'skill-private-marker' not in json.dumps(b)
    assert not any(row['path'].startswith('/skill/') for row in b['file_delivery'])


def test_source_cannot_fit_is_explicit_not_claimed_as_preloaded(tmp_path):
    path=tmp_path/'entry.py'; path.write_text('# '+'x'*15000+'\n')
    entry={'view_path':'/inputs/entry.py','path':'/original/entry.py','repository_relative':'entry.py',
           'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    reader=OfflineReader({'task_type':'initial_scene_construction','skill_mode':'off','source_view':{'files':{'entry':entry}}},
                         {'documentation_paths':[]},{'/inputs/entry.py':path})
    result=json.loads(initial_briefing(reader,max_bytes=3000))
    assert result['source_entrypoint']['status']=='not_delivered'
    assert result['file_delivery'][0]['status']=='not_delivered'
    assert not reader.delivered_lines and not result['files']
