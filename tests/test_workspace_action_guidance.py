"""Interface/retained-evidence tests, not autonomous simulation successes."""
import copy
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench,invoke
from tests.test_garment_initialization import measurement
from tests.test_workspace_reference_feedback import workspace,reply,advisory
from tests.test_workflow_mainline import intent
from clothbenchagent.agent_workspace import create,WORKSPACE_TOOL
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_initialization import InitializationController,policy
from clothbenchagent.workspace_reference_feedback import attach


def test_json_navigation_never_expands_geometry_and_preserves_indices(tmp_path):
    w=bench(tmp_path);p=w.work/'mesh.json'
    p.write_text(json.dumps(dict(panels=[dict(name='left',vertices=[[1,2,3]]*10000)],**{'a/b~c':None})))
    r,row=invoke(w,'root',op='json_read',path='work/mesh.json')
    assert r['success'] and row['sha256']==file_digest(p)
    assert row['entries'][0]['summary']==dict(type='array',length=1)
    assert len(json.dumps(row))<1500
    _,panel=invoke(w,'panel',op='json_read',path='work/mesh.json',pointer='/panels/0')
    assert panel['entries'][0]['summary']['value']=='left'
    assert panel['entries'][1]['summary']==dict(type='array',length=10000)
    _,page=invoke(w,'page',op='json_read',path='work/mesh.json',pointer='/panels/0/vertices',offset=9998,count=1)
    assert page['next_offset']==9999 and page['entries'][0]['key']==9998
    _,escaped=invoke(w,'escape',op='json_read',path='work/mesh.json',pointer='/a~1b~0c')
    assert escaped['summary']==dict(type='null',value=None)
    r,missing=invoke(w,'missing',op='json_read',path='work/mesh.json',pointer='/panels/01')
    assert not r['success'] and missing['help']['field']=='/panels'
    parent=missing['help']['parent']
    assert parent['sha256']==file_digest(p) and parent['pointer']=='/panels'
    assert parent['entries']==[dict(key=0,pointer='/panels/0',summary=dict(type='object',length=2))]
    assert not w.jobs()


def test_missing_json_field_supplies_bounded_actual_children_not_geometry(tmp_path):
    w=bench(tmp_path);p=w.work/'report.json'
    p.write_text(json.dumps({'phase/'+str(i):{'positions':[[1,2,3]]*1000} for i in range(40)}))
    r,error=invoke(w,'missing',op='json_read',path='work/report.json',pointer='/invented')
    assert not r['success'] and error['help']['code']=='JSON_PATH_NOT_FOUND'
    parent=error['help']['parent']
    assert len(parent['entries'])==16 and parent['next_offset']==16
    assert parent['entries'][0]['pointer']=='/phase~10'
    assert all(e['summary']==dict(type='object',length=1) for e in parent['entries'])
    assert len(json.dumps(error))<12000 and 'positions' not in json.dumps(error)
    r,error=invoke(w,'count',op='json_read',path='work/report.json',count=100)
    assert not r['success'] and error['help']['code']=='INVALID_TOOL_ARGUMENT_STRUCTURE'
    assert error['help']['field']=='arguments.count'
    assert error['help']['expected']['maximum']==32
    assert error['help']['attempted_operation_executed'] is False
    assert not w.jobs()


@pytest.mark.parametrize('text',['{"a":1,"a":2}','{"a":NaN}','[1,','['*2000+']'*2000])
def test_json_navigation_rejects_invalid_ambiguous_or_unbounded_data(tmp_path,text):
    w=bench(tmp_path);(w.work/'bad.json').write_text(text)
    r,_=invoke(w,'bad',op='json_read',path='work/bad.json')
    assert not r['success']


@pytest.mark.parametrize('args',[dict(pointer='x'),dict(pointer='/a~2'),dict(offset=-1),dict(count=33),dict(count=True),dict(offset=False)])
def test_json_navigation_validates_window_and_pointer(tmp_path,args):
    w=bench(tmp_path);(w.work/'a.json').write_text('{}')
    r,_=invoke(w,'bad',op='json_read',path='work/a.json',**args)
    assert not r['success']


def test_json_input_and_output_bytes_are_bounded(tmp_path):
    from clothbenchagent.workspace_json import MAX_BYTES
    w=bench(tmp_path);p=w.work/'a.json'
    p.write_text(json.dumps(['中文'*10000]*32))
    r,row=invoke(w,'large-values',op='json_read',path='work/a.json',count=32)
    assert r['success'] and len(json.dumps(row,ensure_ascii=False).encode())<16384
    assert row['next_offset'] is not None
    assert all(e['summary']['truncated'] for e in row['entries'])
    # Sparse oversized input: rejected before allocation/parsing.
    with p.open('wb') as f:f.truncate(MAX_BYTES+1)
    r,row=invoke(w,'too-large',op='json_read',path='work/a.json')
    assert not r['success'] and '32 MiB' in row['error']


def test_json_read_respects_active_job_and_visibility_boundaries(tmp_path,monkeypatch):
    w=bench(tmp_path);(w.work/'data.json').write_text('{}')
    (w.root/'evidence/data.json').write_text('{}')
    monkeypatch.setattr(w,'running',lambda:['job_0001'])
    assert not invoke(w,'work',op='json_read',path='work/data.json')[0]['success']
    assert invoke(w,'evidence',op='json_read',path='evidence/data.json')[0]['success']
    assert invoke(w,'help',op='tool_help',operation='json_read')[0]['success']
    monkeypatch.setattr(w,'running',lambda:[])
    assert not invoke(w,'owner',op='json_read',path='owner/authority.json')[0]['success']
    (w.work/'redirect.json').symlink_to(w.owner/'authority.json')
    assert not invoke(w,'redirect',op='json_read',path='work/redirect.json')[0]['success']


def test_tool_help_uses_same_argument_inventory_as_dispatch(tmp_path):
    from clothbenchagent.workspace_tool_contract import FIELDS,REQUIRED
    w=bench(tmp_path)
    assert set(WORKSPACE_TOOL['inputSchema']['properties']['op']['enum'])==set(FIELDS)
    for i,op in enumerate(sorted(FIELDS)):
        r,row=invoke(w,'help-%d'%i,op='tool_help',operation=op)
        assert r['success'],row
        assert set(row['arguments'])==FIELDS[op]
        assert set(row['required'])==REQUIRED.get(op,set())
    r,row=invoke(w,'missing-arg',op='read')
    assert not r['success'] and row['help']['missing']==['path']


def test_mainline_contract_supplies_exact_existing_ids_without_new_grants(tmp_path):
    w=create(tmp_path/'w','original task',mainline=True)
    _,help_row=invoke(w,'help',op='tool_help',operation='workflow_plan')
    assert help_row['current_mainline']['obligation_ids']==['task:goal']
    row=intent();row['obligation_ids']=['invented']
    immutable_json(w.work/'bad.json',row)
    r,error=invoke(w,'bad',op='workflow_plan',path='work/bad.json')
    assert not r['success'] and error['help']['expected']==['task:goal']
    assert help_row['document']['required']==sorted(row)
    assert not w.jobs()


def test_clean_status_does_not_launch_irrelevant_retrieval(tmp_path):
    w,_,_=workspace(tmp_path);primary=reply(dict(status='COMPLETE',issue_count=0))
    assert attach(w,dict(op='checks',job='job_0001'),primary)==primary
    assert not (w.owner/'knowledge_queries').exists()


def test_preparation_delivery_precedes_driver_execution_in_full_library(tmp_path):
    from clothbenchagent.experience import store
    from tests.test_prevention_repair_knowledge import snapshot
    s=snapshot(tmp_path)
    w=create(tmp_path/'w','生成普通布料并运行',mainline=True,
        knowledge_snapshot=tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'))
    row=intent();row.update(role='diagnostic',purpose='test a native step',question='is this driver executable?')
    immutable_json(w.work/'plan.json',row)
    r=w.dispatch('planned',dict(op='workflow_plan',path='work/plan.json'))
    refs=advisory(r)['engineering_reference_feedback']['matches']
    assert any(m['card'].get('revision',{}).get('entry_id')=='prevention.driver_lifecycle' for m in refs)
    assert not w.jobs() and not (w.work/'driver.py').exists()
    assert store.read_snapshot(tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'))==s


def test_automatic_retrieval_abstains_from_task_only_cases(tmp_path):
    from clothbenchagent.experience.retrieve import search
    w,s,keys=workspace(tmp_path)
    q='服装人体坐标对齐'
    assert search(s,q,'PREPARING',None)['matches']
    assert not search(s,q,'PREPARING',None,focus='unmatched_error_identifier',prefer_methods=True)['matches']


def test_gate_exposes_actual_failed_clause_without_rejecting_open_seam_alone():
    c=InitializationController(policy());m=measurement(c,seam_max_m=.16)
    m['geometry']['nonadjacent_cloth_intersections']=1
    result=c.observe(m)
    assert result['failure']=='invalid_or_unsafe_native_state'
    assert result['violations']==[dict(field='geometry.nonadjacent_cloth_intersections',actual=1,expected=dict(type='integer',value=0),unit='count')]
    assert not result['physics_accepted'] and result['next_command'] is None
    from clothbenchagent.workspace_reference_feedback import bounded_facts
    facts=bounded_facts(result)
    assert dict(field='violations[0].actual',value=1) in facts
    assert dict(field='violations[0].expected.value',value=0) in facts
    c=InitializationController(policy());assert not c.observe(measurement(c,seam_max_m=.16))['violations']


@pytest.mark.parametrize('bad',[None,[],dict(native_step=None,geometry=None),dict(native_step=dict(residual=float('nan')))])
def test_missing_gate_fields_are_explicit_and_json_serializable(bad):
    c=InitializationController(policy());result=c.observe(bad)
    assert result['violations'] and result['phase_after']=='failed'
    assert len(json.dumps(result,allow_nan=False))<10000


def geometry_fixture(w):
    folder=w.owner/'jobs/job_0001';native=folder/'native';native.mkdir(parents=True)
    ident=dict(run_id='job_0001');immutable_json(folder/'native_config.json',dict(identity=ident))
    artifacts={}
    for i,n in [(58,0),(59,1)]:
        name='geometry_%06d/receipt.json'%i;p=native/name;p.parent.mkdir()
        immutable_json(p,dict(status='MEASURED',identity=ident,position=dict(step=i,time=i*.01),input_sha256='a'*64,
            geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=n,
                examples=[['cloth_seam_related',5375,6900]] if n else [])))
        artifacts[name]=dict(sha256=file_digest(p),bytes=p.stat().st_size)
    immutable_json(native/'process_result.json',dict(result=dict(returncode=1),artifacts=artifacts))
    return native


def test_retained_geometry_locates_failed_query_without_new_simulation(tmp_path):
    from clothbenchagent.workspace_geometry_feedback import retained
    w=bench(tmp_path);native=geometry_fixture(w)
    result=retained(w,'job_0001')
    assert result['first_bad_query']['position']['step']==59
    assert result['previous_clean_query']['position']['step']==58
    assert result['first_bad_query']['examples'][0]['surface_face']==5375
    assert result['query_count']==2 and result['bad_query_count']==1
    (native/'geometry_000059/receipt.json').write_text('{}')
    with pytest.raises(ValueError,match='changed'):retained(w,'job_0001')


def test_diagnostics_without_geometry_do_not_claim_zero(tmp_path):
    from clothbenchagent.workspace_geometry_feedback import retained
    assert retained(bench(tmp_path),'job_0001')['status']=='UNAVAILABLE'
