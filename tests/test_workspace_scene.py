"""Synthetic checker/entry tests, NOT autonomous or physical experiments."""
import copy
import json
import zipfile

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.workspace_scene import requirements,reference_vertices,checked_faces,expected_supports,interpret,check_job


def policy():
    return dict(dt=.02,cloth=dict(density=500,youngs_modulus=20000,poisson_ratio=.25,thickness=.001),
        mu=.1,ipc_offset=0.,ipc_thickness=.001,stationary_tolerance_m=1e-10,geometry_tolerance_m=1e-6,
        native_material_source=dict(description='synthetic fixture, not native calibration'))


def plan():
    return dict(groups=[dict(shape='rectangle',count=1,geometry=dict(size=[.8,.45],segments=[6,3]),
        placement=dict(center=[.13,1.23,-.21],yaw=0,step=[0,0,0],yaw_step=0),mode='dynamic_constraint',
        fixed_regions=[dict(minimum=[0,0],maximum=[1/6,1])])],closed_world=True,relations=[],
        initial_velocity=[0,0,0],duration=.15,gravity=[0,-7,0],requested_execution=dict(dt=.01,output_interval=.01))


def faces(nu,nv,reverse=False):
    result=[];s=nu+1
    for z in range(nv):
        for x in range(nu):
            a=z*s+x;b=a+1;c=a+s;d=c+1
            result+= [[a,c,b],[b,c,d]] if reverse else [[a,c,d],[a,d,b]]
    return result


@pytest.mark.parametrize('nu,nv',[(1,1),(4,7),(80,80)])
@pytest.mark.parametrize('diagonal',[False,True])
def test_grid_is_not_tied_to_scene_dimensions_diagonal_or_vertex_order(nu,nv,diagonal):
    p=plan();p['groups'][0]['geometry']['segments']=[nu,nv]
    r=requirements(p,policy());v=reference_vertices(r);f=faces(nu,nv,diagonal);count=len(v)
    reordered=[list(reversed(v)),[[count-1-i for i in t] for t in f]]
    assert checked_faces(r,*reordered)==f


def test_grid_rejects_wrong_position_missing_overlap_orientation():
    r=requirements(plan(),policy());v=reference_vertices(r);f=faces(6,3)
    changed=copy.deepcopy(v);changed[-1][0]+=.001
    for points,tri in [(changed,f),(v,f[:-1]),(v,f[:-1]+[f[0]]),(v,[t[::-1] for t in f])]:
        with pytest.raises(ValueError):checked_faces(r,points,tri)


def test_supports_come_from_closed_geometric_regions_not_model_ids():
    r=requirements(plan(),policy())
    assert expected_supports(r)==[0,1,7,8,14,15,21,22]
    assert r['dt']==.01 and r['steps']==15 and r['duration']==.15
    r['fixed_regions']=[dict(minimum=[0,0],maximum=[1,1])]
    with pytest.raises(ValueError):expected_supports(r)


@pytest.mark.parametrize('change',[lambda p:p['groups'].append(copy.deepcopy(p['groups'][0])),
    lambda p:p.update(closed_world=False),lambda p:p.update(initial_velocity=[1,0,0]),
    lambda p:p['groups'][0]['placement'].update(yaw=90),lambda p:p['requested_execution'].update(output_interval=.02),
    lambda p:p.update(duration=.151)])
def test_unsupported_requirements_stop_instead_of_substitution(change):
    p=plan();change(p)
    with pytest.raises(ValueError):requirements(p,policy())


def raw_reading():
    quote='All synthetic fixture requirements.'
    return dict(schema_version='text-scene-plan-v3',length_unit='m',time_unit='s',
        groups=[dict(label='sheet',shape='rectangle',count=1,geometry=dict(size=[.8,.45],segments=[6,3]),
            placement=dict(center=[.13,1.23,-.21],step=[0,0,0],yaw=0,yaw_step=0,pitch=0),
            mode='dynamic_constraint',fixed_regions=[dict(minimum=[0,0],maximum=[1/6,1])],fixed_boxes=[],
            sources={k:quote for k in ('shape','count','geometry','placement','mode','fixed_regions')})],
        duration=.15,gravity=[0,-7,0],initial_velocity=[0,0,0],closed_world=True,
        material_policy='native_engineering_defaults',material_source=quote,
        global_sources={k:quote for k in ('duration','gravity','initial_velocity','closed_world')},relations=[],unresolved=[],
        requested_execution=dict(dt=.01,output_interval=.01,sources=dict(dt=quote,output_interval=quote)))


def test_text_readings_normalize_without_calling_old_asset_or_driver_pipeline(tmp_path,monkeypatch):
    from clothbenchagent import text_scene_plan
    def forbidden(*a,**k):raise AssertionError('old compiler must not be used')
    monkeypatch.setattr(text_scene_plan,'compile_plan',forbidden)
    calls=[]
    def reader(context):calls.append(context);return raw_reading()
    request=dict(original_text='All synthetic fixture requirements.')
    r=interpret(tmp_path,request,policy(),[reader,reader])
    assert len(calls)==2 and r['groups'][0]['geometry']['segments']==[6,3]
    assert calls[0]['task_type']=='repository_independent_text_authoring'
    assert not (tmp_path/'production').exists()


def test_text_disagreement_does_not_choose_an_owner_preferred_answer(tmp_path):
    def a(context):return raw_reading()
    def b(context):
        value=raw_reading();value['groups'][0]['geometry']['size'][0]=.9;return value
    with pytest.raises(ValueError,match='readings disagree'):
        interpret(tmp_path,dict(original_text='All synthetic fixture requirements.'),policy(),[a,b])
    assert not (tmp_path/'normalized_plan.json').exists()


def test_equal_effective_clock_avoids_reconciliation_but_preserves_source_spans(tmp_path):
    calls=[]
    def explicit(context):calls.append('explicit');return raw_reading()
    def implicit(context):
        calls.append('implicit');value=raw_reading()
        del value['requested_execution']['output_interval'];del value['requested_execution']['sources']['output_interval']
        return value
    r=interpret(tmp_path,dict(original_text='All synthetic fixture requirements.'),policy(),[implicit,explicit])
    assert calls==['implicit','explicit']
    assert r['requested_execution']==dict(dt=.01)
    spans=json.loads((tmp_path/'reading_provenances.json').read_text())
    assert 'output_interval' not in spans[0]['execution_spans'] and 'output_interval' in spans[1]['execution_spans']


def test_clock_equivalence_never_erases_real_requested_differences():
    from clothbenchagent.workspace_scene import effective_reading
    first=plan();second=copy.deepcopy(first);second['requested_execution']['output_interval']=.02
    assert effective_reading(first,policy())!=effective_reading(second,policy())
    second=copy.deepcopy(first);second['requested_execution']['dt']=.02
    assert effective_reading(first,policy())!=effective_reading(second,policy())


def test_reader_knows_downstream_responsibilities_without_target_answers():
    from clothbenchagent.workspace_scene import reading_contract
    request=dict(original_text='Synthetic requirements, including complete state records and video.')
    context=reading_contract(request,policy())
    assert context['request']==request
    assert 'NOT a replacement' in context['stage_responsibilities']['original_text']
    assert 'may fail' in context['stage_responsibilities']['delivery']
    assert 'predeformed' in context['stage_responsibilities']['unsupported']
    assert 'scene_answer' not in context and 'driver' not in context


def test_stage_responsibilities_do_not_discard_unresolved_physical_intent(tmp_path):
    calls=[]
    def reader(context):
        calls.append(context)
        response=raw_reading();response['unresolved']=['Synthetic unsupported moving constraint requirement.']
        return response
    with pytest.raises(ValueError,match='unsupported moving constraint'):
        interpret(tmp_path,dict(original_text='All synthetic fixture requirements.'),policy(),[reader,reader])
    assert len(calls)==2 and all('stage_responsibilities' in c for c in calls)
    assert not (tmp_path/'normalized_plan.json').exists()


def test_candidate_fake_states_are_not_evidence(tmp_path):
    w=bench(tmp_path);(w.work/'states.jsonl').write_text('{"status":"PASS"}\n')
    result=check_job(w,requirements(plan(),policy()),'job_0001',w.owner/'check')
    assert result['status']=='EVIDENCE_UNAVAILABLE_OR_REJECTED' and not result['scene_accepted']


def test_poll_wait_is_bounded_and_returns_immediately_for_terminal(tmp_path):
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    for wait in (-1,61,True,1.5):
        with pytest.raises(ValueError,match='wait'):w.poll('job_0001',0,wait)
    assert w.poll('job_0001',0,20)['status']=='FINISHED'


def test_job_retains_source_revision_not_only_its_hash(tmp_path,monkeypatch):
    from clothbenchagent import agent_workspace
    w=bench(tmp_path);(w.work/'driver.py').write_text('print("original")\n')
    class Process:pid=123
    monkeypatch.setattr(agent_workspace.subprocess,'Popen',lambda *a,**kw:Process())
    monkeypatch.setattr(agent_workspace,'process_identity',lambda pid:dict(pid=pid))
    job=w.start_job(['python3','driver.py'],1)['job'];folder=w.owner/'jobs'/job
    (w.work/'driver.py').write_text('changed later')
    with zipfile.ZipFile(str(folder/'candidate_sources.zip')) as archive:
        assert archive.read('driver.py')==b'print("original")\n'
    spec=json.loads((folder/'spec.json').read_text())
    assert spec['candidate_sources_sha256']==file_digest(folder/'candidate_sources.zip')


def test_infrastructure_failure_is_not_sent_as_driver_repair(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_scene import execute
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native',seconds=1))
    immutable_json(folder/'job_result.json',dict(status='SUPERVISOR_ERROR',failure_scope='infrastructure'))
    calls=[]
    def task(*a,**k):
        calls.append(k)
        return dict(status='AGENT_TASK_COMPLETE',usage={},usage_complete=True,unknown_token_reserve=0,thread_id='synthetic')
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    result=execute(w,requirements(plan(),policy()))
    assert len(calls)==1 and result['status']=='INFRASTRUCTURE_BLOCKED'
    assert not result['scene_accepted'] and not (w.owner/'scene_checks').exists()
    w.authority['native']={'synthetic':True}
    with pytest.raises(ValueError,match='infrastructure unavailable'):
        w.start_job(['python3','driver.py'],1,native_assets=['work/a.obj'])
    assert len(w.jobs())==1


def test_missing_diagnostic_evidence_is_not_mapping_only_success(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session,workspace_scene
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native',seconds=1))
    immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    def task(*a,**k):
        return dict(status='AGENT_TASK_COMPLETE',usage={},usage_complete=True,unknown_token_reserve=0,thread_id='synthetic')
    def check(w,req,job,path):
        path.mkdir(parents=True)
        result=dict(job=job,status='TARGET_BINDING_VERIFIED',diagnostic_status='INSUFFICIENT_EVIDENCE',scene_accepted=False)
        immutable_json(path/'scene_check.json',result)
        return result
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    # This test isolates result classification, not native provenance. Checks
    # now execute in another process; mock the owner-service boundary explicitly.
    def checked_service(work,kind,job,req,**kwargs):
        check(work,req,job,work.owner/'scene_checks'/job)
        return dict(status='SERVICE_COMPLETE')
    monkeypatch.setattr('clothbenchagent.workspace_postprocess.run',checked_service)
    monkeypatch.setattr(workspace_scene,'retained_check',lambda work,req,job:
        json.loads((work.owner/'scene_checks'/job/'scene_check.json').read_text()))
    result=workspace_scene.execute(w,requirements(plan(),policy()),attempts=1)
    assert result['status']=='TARGET_EXECUTED_DIAGNOSTIC_EVIDENCE_INSUFFICIENT'
    assert not result['scene_accepted']


def test_postprocess_failure_does_not_trigger_model_driver_repair(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session,workspace_scene
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native',seconds=1))
    immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    calls=[];before=file_digest(folder/'job_result.json')
    def task(*a,**k):
        calls.append(1)
        return dict(status='AGENT_TASK_COMPLETE',usage={},usage_complete=True,unknown_token_reserve=0,thread_id='synthetic')
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    monkeypatch.setattr('clothbenchagent.workspace_postprocess.run',lambda *a,**k:dict(status='SERVICE_FAILED'))
    result=workspace_scene.execute(w,requirements(plan(),policy()),attempts=3)
    assert len(calls)==1 and result['status']=='STOPPED'
    assert 'ServiceUnavailable' in result['error'] and 'not candidate simulation' in result['error']
    assert result['postprocess_checkpoint']['blocked_job']=='job_0001'
    assert result['postprocess_checkpoint']['jobs']['job_0001']['job_result.json']==before
    assert file_digest(folder/'job_result.json')==before and len(w.jobs())==1


def test_incomplete_repair_does_not_retain_previous_task_complete_flag(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session,workspace_scene
    w=bench(tmp_path)
    def job(name,status):
        folder=w.owner/'jobs'/name;folder.mkdir()
        immutable_json(folder/'spec.json',dict(kind='native',seconds=1))
        immutable_json(folder/'job_result.json',dict(status=status))
    job('job_0001','COMPLETE');calls=[]
    def task(*a,**k):
        calls.append(1)
        if len(calls)==2:job('job_0002','PROCESS_FAILED')
        return dict(status='AGENT_TASK_COMPLETE' if len(calls)==1 else 'AGENT_TASK_INCOMPLETE',
            usage={},usage_complete=len(calls)==1,unknown_token_reserve=0,thread_id='synthetic')
    def check(w,req,name,path):
        path.mkdir(parents=True)
        result=dict(job=name,status='TARGET_BINDING_VERIFIED' if name=='job_0001' else 'BINDING_REJECTED',
            diagnostic_status='REVIEW_REQUIRED',scene_accepted=False)
        immutable_json(path/'scene_check.json',result)
        return result
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    monkeypatch.setattr(workspace_scene,'check_job',check)
    def service(work,kind,name,req,**kwargs):
        check(work,req,name,work.owner/'scene_checks'/name)
        return dict(status='SERVICE_COMPLETE')
    monkeypatch.setattr('clothbenchagent.workspace_postprocess.run',service)
    monkeypatch.setattr(workspace_scene,'retained_check',lambda work,req,name:
        json.loads((work.owner/'scene_checks'/name/'scene_check.json').read_text()))
    result=workspace_scene.execute(w,requirements(plan(),policy()),attempts=2)
    assert len(calls)==2 and result['status']=='STOPPED'
    assert result['internal_task_complete'] is False and result['scene_accepted'] is False


def test_evidence_verification_error_does_not_repeat_author_or_solver(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session,workspace_scene
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='adapter_target',seconds=1))
    immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    calls=[]
    def task(*a,**k):
        calls.append(1)
        return dict(status='AGENT_TASK_COMPLETE',usage={},usage_complete=True,unknown_token_reserve=0,thread_id='synthetic')
    def service(work,kind,name,req,**kwargs):
        immutable_json(work.owner/'scene_checks'/name/'scene_check.json',dict(job=name,
            status='EVIDENCE_UNAVAILABLE_OR_REJECTED',issues=[dict(error='Synthetic metadata replay mismatch')],scene_accepted=False))
        return dict(status='SERVICE_COMPLETE')
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    monkeypatch.setattr('clothbenchagent.workspace_postprocess.run',service)
    monkeypatch.setattr(workspace_scene,'retained_check',lambda work,req,name:
        json.loads((work.owner/'scene_checks'/name/'scene_check.json').read_text()))
    result=workspace_scene.execute(w,requirements(plan(),policy()),attempts=3)
    assert len(calls)==1 and len(w.jobs())==1
    assert result['status']=='TARGET_CHECK_UNAVAILABLE' and result['blocked_job']=='job_0001'
    assert result['candidate_violation_established'] is False


def test_unavailable_local_transport_is_classified_before_model_and_cleaned(tmp_path,monkeypatch):
    from clothbenchagent import local_ipc
    def unavailable(*a,**kw):raise PermissionError('synthetic missing socket capability')
    monkeypatch.setattr(local_ipc.socket,'socket',unavailable)
    with pytest.raises(local_ipc.InfrastructureUnavailable,match='Unix socket unavailable') as error:
        with local_ipc.channel(tmp_path/'lease.json'):raise AssertionError('unreachable')
    assert error.value.code=='local_socket_unavailable' and error.value.before_execution is True
    lease=json.loads((tmp_path/'lease.json').read_text())
    from pathlib import Path
    assert not Path(lease['path']).exists()
    assert (tmp_path/'lease_cleanup.json').exists()


def test_unspecified_infrastructure_error_does_not_claim_no_candidate_execution():
    from clothbenchagent.local_ipc import InfrastructureUnavailable
    error=InfrastructureUnavailable('cleanup failed')
    assert error.code=='infrastructure_unspecified' and error.before_execution is False


@pytest.mark.parametrize('handoff_complete',[True,False])
def test_settled_finalization_never_starts_another_task_without_target(tmp_path,monkeypatch,handoff_complete):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session,workspace_scene
    w=bench(tmp_path);calls=[]
    def task(*a,**kw):
        calls.append(1)
        if len(calls)>1:raise AssertionError('reserved finalization must not be retried')
        return dict(status='AGENT_TASK_COMPLETE' if handoff_complete else 'AGENT_TASK_INCOMPLETE',
            usage={'total_tokens':123},usage_complete=handoff_complete,unknown_token_reserve=7,
            thread_id='retained-thread',turns=[dict(phase='finalization',thread_id='retained-thread')])
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    result=workspace_scene.execute(w,requirements(plan(),policy()),attempts=3)
    assert len(calls)==1 and len(result['attempts'])==1
    assert result['status']=='TARGET_NOT_VERIFIED' and not result['scene_accepted']
    assert result['internal_task_complete']==handoff_complete
    assert result['authoring_stop_reason'] and result['usage']['total_tokens']==123
    assert result['same_thread'] and result['unknown_token_reserve']==7


def test_mainline_finalization_state_also_stops_outer_author_retry(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent.agent_workspace import create
    from clothbenchagent import workflow_state,workspace_session,workspace_scene
    w=create(tmp_path/'mainline','Synthetic unfinished target',mainline=True);calls=[]
    def task(*a,**kw):
        calls.append(1)
        with w.lock():workflow_state.begin_finalization(w,'synthetic allocation exhausted')
        return dict(status='AGENT_TASK_COMPLETE',usage={},usage_complete=True,
                    unknown_token_reserve=0,thread_id='same',turns=[])
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    result=workspace_scene.execute(w,requirements(plan(),policy()))
    assert len(calls)==1 and result['status']=='TARGET_NOT_VERIFIED'
    assert result['authoring_stop_reason']=='synthetic allocation exhausted'
    assert workflow_state.state(w)['stage']=='CLOSED'
    assert 'target_binding' in workflow_state.state(w)['completion']['unmet_obligations']


def test_scene_accounting_retains_cumulative_usage_after_rejected_launch():
    from clothbenchagent.workspace_scene import task_accounting
    first=dict(usage={'total_tokens':100},usage_complete=True,unknown_token_reserve=0,thread_id='same')
    second=dict(usage={'total_tokens':160},usage_complete=False,unknown_token_reserve=40,thread_id='same')
    rejected=dict(usage=None,usage_complete=False,unknown_token_reserve=0,thread_id=None,turns=[])
    result=task_accounting([first,second,rejected])
    assert result['usage']=={'total_tokens':160}  # Neither null nor 100+160.
    assert result['same_thread'] and result['observed_thread_ids']==['same']
    assert not result['usage_complete'] and result['unknown_token_reserve']==40
    changed=dict(rejected,thread_id='different')
    assert not task_accounting([first,changed])['same_thread']
    empty=task_accounting([])
    assert empty['usage'] is None and not empty['same_thread'] and not empty['usage_complete']


def test_one_author_task_exhausting_all_candidates_does_not_repeat_outer_tasks(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from tests.test_workspace_short_run import workspace,request
    from clothbenchagent import workspace_scene,workspace_session,workflow_state,workflow_scheduler
    from clothbenchagent.contracts.strict_io import load
    w,key=workspace(tmp_path,monkeypatch);calls=[]
    def run_task(*a,**kw):
        calls.append(1)
        assert len(calls)==1,'exhausted candidate allowance must not spawn another model task'
        for i in range(4):
            folder=w.owner/'jobs'/('job_%04d'%(i+1));folder.mkdir()
            immutable_json(folder/'spec.json',dict(kind='native',short_run={'plan_id':key},mainline={'role':'target'}))
            immutable_json(folder/'job_result.json',dict(status='PROCESS_FAILED',failure_scope='candidate'))
            check=w.owner/'scene_checks'/folder.name/'scene_check.json';check.parent.mkdir(parents=True)
            immutable_json(check,dict(job=folder.name,status='BINDING_REJECTED',
                failure_scope='candidate',candidate_violation_established=True))
        workflow_state.execution_started(w,folder.name,dict(
            intent_id=workflow_state.state(w)['active_intent']['intent_id'],role='target'))
        return dict(status='AGENT_TASK_COMPLETE',usage={'total_tokens':123},usage_complete=True,
            unknown_token_reserve=0,thread_id='same',turns=[])
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=run_task))
    monkeypatch.setattr(workflow_scheduler,'consume_terminal',lambda *a:None)
    monkeypatch.setattr(workspace_scene,'retained_check',lambda work,req,job:load(work.owner/'scene_checks'/job/'scene_check.json'))
    result=workspace_scene.execute(w,request(),attempts=3)
    assert len(calls)==1 and len(result['attempts'])==1
    assert result['status']=='TARGET_NOT_VERIFIED' and not result['scene_accepted']
    assert 'allowance exhausted' in result['authoring_stop_reason']
    assert len(w.jobs())==4 and result['usage']['total_tokens']==123


def test_scene_accounting_does_not_repeat_inherited_uncertainty_per_author_task():
    from clothbenchagent.workspace_scene import task_accounting
    first=dict(usage={'total_tokens':100},usage_complete=False,unknown_token_reserve=680,
        session_unknown_token_reserve=680,session_usage_complete=False,thread_id='same')
    second=dict(first,usage={'total_tokens':200})
    third=dict(first,usage=None,thread_id=None,turns=[])
    value=task_accounting([first,second,third])
    assert value['unknown_token_reserve']==680  # NOT 680 * three task wrappers.
    assert value['usage']=={'total_tokens':200} and not value['usage_complete']


@pytest.mark.parametrize('wearable',[False,True])
@pytest.mark.parametrize('frozen',[False,True])
def test_continuation_obeys_freeze_and_registered_probe_domain(tmp_path,wearable,frozen):
    from types import SimpleNamespace
    from clothbenchagent.workspace_short_run import POLICY
    from clothbenchagent.workspace_scene import continuation_message
    job=tmp_path/'job';job.mkdir()
    if frozen:
        (job/'short_gate').mkdir()
        immutable_json(job/'short_gate/frozen_candidate.json',{'synthetic':'policy wording test only'})
    w=SimpleNamespace(authority={'short_run_policy':POLICY},jobs=lambda:[job])
    req={'schema_version':'workspace-garment-requirements-v2' if wearable else 'workspace-shell-requirements-v1'}
    text=continuation_message(w,req,{'status':'REVIEW_REQUIRED'},diagnostic=True)
    if frozen:
        assert '不得替换目标驱动' in text and '剩余候选额度内自行修复' not in text
    else:
        assert '剩余候选额度内自行修复' in text
    if wearable:assert '不要调用 plan_parameter_probe' in text
    else:assert 'native_exec(probe=返回ID)' in text


def test_core_source_scope_includes_dependencies_not_only_fem_or_selected_answer(tmp_path):
    from tools.run_workspace_scene import native_sources
    from clothbenchagent.agent_workspace import create
    repository=tmp_path/'repo'
    for path,text in [('Python/Drivers/base.py','pass\n'),('Library/FEM/shell.h','#include <Math/solve.h>\n'),
                      ('Library/Math/solve.h','// synthetic generic solver\n'),
                      ('Library/Geometry/new_helper.h','// unknown dependency also visible\n'),
                      ('Assets/old_scene.py','secret old answer\n'),('output/old_driver.py','secret old driver\n')]:
        target=repository/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)
    w=create(tmp_path/'trial','Synthetic source authorization test',native_sources(repository))
    assert (w.root/'source/library/Math/solve.h').is_file()
    assert (w.root/'source/library/Geometry/new_helper.h').is_file()
    assert not any('old_' in name for name in w.authority['source_inventory'])
    assert w.authority['source_inventory']['library/Math/solve.h']['sha256']==file_digest(repository/'Library/Math/solve.h')
    (w.root/'source/library/Math/solve.h').write_text('changed')
    with pytest.raises(ValueError,match='source snapshot changed'):w.verify()
