"""Short-run gates: synthetic contracts and opt-in real solver fixtures.

These externally authored fixtures are not autonomous Agent experiments.
"""
import json
import os
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workflow_mainline import intent,propose
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_short_run import plan,bind,status,validate_plan,verify_freeze


def request():
    return dict(schema_version='workspace-shell-requirements-v1',geometry=dict(size=[.3,.2],segments=[4,3],center=[0,.8,0]),
        mode='free_dynamics',dt=.005,steps=3,duration=.015,gravity=[0.,-3.,0.],collision=False,
        material=dict(density=500.,youngs_modulus=20000.,poisson_ratio=.25,thickness=.001),
        native_parameters={},stationary_tolerance_m=1e-8)


def short_plan():return dict(axis='integration_steps',count=2,reason='External three-step protocol fixture; check the first two actual steps.',expected_checks=['actual loading and constrained dynamics'])


def workspace(tmp_path,monkeypatch=None):
    from tests.test_native_workspace import NATIVE
    if monkeypatch is not None:
        monkeypatch.setattr('clothbenchagent.native_workspace.registration',lambda _:dict(port=NATIVE['port']))
    task=tmp_path/'task';task.mkdir();immutable_json(task/'requirements.json',request())
    w=create(tmp_path/'w','EXTERNAL short-to-long gate fixture, no model.',sources={'task':str(task)},
        native=NATIVE,mainline=True,short_run_admission=True,limits=dict(max_job_seconds=120,max_total_job_seconds=600))
    propose(w,intent('target','READY'))
    immutable_json(w.work/'short.json',short_plan())
    key=plan(w,'work/short.json')['short_run']
    return w,key


@pytest.mark.parametrize('change',[dict(count=True),dict(count=0),dict(count=4),dict(axis='frames'),dict(expected_checks=[]),dict(reason='')])
def test_short_plan_is_explicit_bounded_and_cannot_erase_task(change):
    row=short_plan();row.update(change)
    with pytest.raises(ValueError):validate_plan(row,request())


def test_wearable_horizon_covers_motion_not_only_unsewn_initial_state():
    req=dict(schema_version='workspace-garment-requirements-v2',motion_frames=20)
    with pytest.raises(ValueError):validate_plan(short_plan(),req)
    assert validate_plan(dict(short_plan(),axis='motion_steps'),req)['count']==2


def test_target_gate_required_and_shared_four_attempts_cannot_reset(tmp_path,monkeypatch):
    w,key=workspace(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='plan_short_run'):bind(w,None,'native')
    with pytest.raises(ValueError,match='diagnostic'):bind(w,key,'exploratory')
    for i in range(4):
        bound=bind(w,key,'native');assert bound['candidate_number']==i+1
        folder=w.owner/'jobs'/('job_%04d'%(i+1));folder.mkdir()
        immutable_json(folder/'spec.json',dict(kind='native',seconds=1,short_run=bound))
        immutable_json(folder/'job_result.json',dict(status='INPUT_REJECTED' if i==0 else 'PROCESS_FAILED'))
    assert status(w)['remaining_candidate_attempts']==0
    immutable_json(w.work/'different_plan.json',dict(short_plan(),reason='Different wording must not reset repair count.'))
    other=plan(w,'work/different_plan.json')['short_run']
    with pytest.raises(ValueError,match='three repairs'):bind(w,other,'native')


def test_infrastructure_outcome_is_not_a_physical_repair(tmp_path,monkeypatch):
    w,key=workspace(tmp_path,monkeypatch);bound=bind(w,key,'native')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native',seconds=1,short_run=bound))
    immutable_json(folder/'job_result.json',dict(status='SUPERVISOR_ERROR',failure_scope='infrastructure'))
    assert status(w)['remaining_candidate_attempts']==4
    assert bind(w,key,'native')['candidate_number']==1
    for i in (2,3):
        folder=w.owner/'jobs'/('job_%04d'%i);folder.mkdir()
        immutable_json(folder/'spec.json',dict(kind='native',seconds=1,short_run=bound))
        immutable_json(folder/'job_result.json',dict(status='SUPERVISOR_ERROR',failure_scope='infrastructure'))
    assert status(w)['remaining_infrastructure_jobs']==0
    with pytest.raises(ValueError,match='infrastructure retry allowance'):bind(w,key,'native')


@pytest.mark.parametrize('outcome',['infrastructure','negative_check'])
def test_short_checker_has_bounded_separate_service_retries_and_never_restarts_native(tmp_path,monkeypatch,outcome):
    from types import SimpleNamespace
    from clothbenchagent.short_run_runtime import service
    from clothbenchagent.workspace_short_run import POLICY
    folder=tmp_path/'job_0001';folder.mkdir();(folder/'native').mkdir()
    immutable_json(folder/'native/short_ready.json',dict(external_fixture=True))
    immutable_json(folder/'native_config.json',dict(identity={'run_id':'job_0001'}))
    calls=[]
    def process(argv,cwd,env,timeout,output,monitor=None):
        calls.append(argv);limits=json.loads(argv[4]);monitor()
        assert limits['max_address_space_bytes']==POLICY['check_memory_bytes']
        assert limits['max_cpu_seconds']==int(argv[-1])+10
        assert timeout<=20 and 'clothbenchagent.short_run_runtime' in argv
        if outcome=='negative_check':
            immutable_json(output.parent/'output/report.json',dict(status='SHORT_CHECK_REJECTED',issues=['external fixture']))
        return dict(returncode=1 if outcome=='infrastructure' else 0,timed_out=False)
    monkeypatch.setattr('clothbenchagent.process_receipt.run_process',process)
    service(SimpleNamespace(root=tmp_path),folder,{},20)
    decision=load(folder/'short_gate/decision.json')
    assert len(calls)==(3 if outcome=='infrastructure' else 1)
    assert decision['status']==('SHORT_CHECK_INFRASTRUCTURE_BLOCKED' if outcome=='infrastructure' else 'SHORT_CHECK_REJECTED')
    assert not (folder/'short_gate/frozen_candidate.json').exists()


@pytest.mark.parametrize('passed',[False,True])
def test_garment_short_check_retains_full_lineage_and_thresholds_but_limits_motion_scope(tmp_path,monkeypatch,passed):
    from types import SimpleNamespace
    from clothbenchagent.short_run_runtime import check
    req=dict(schema_version='workspace-garment-requirements-v2',motion_frames=20,static_seconds=.2,qualification_seconds=.2)
    w=SimpleNamespace(root=tmp_path,owner=tmp_path/'owner')
    immutable_json(tmp_path/'source/task/requirements.json',req)
    binding=dict(plan=dict(short_plan(),axis='motion_steps'),plan_id='external_fixture')
    immutable_json(w.owner/'jobs/job_0001/spec.json',dict(short_run=binding))
    head=dict(identity={'run_id':'job_0001'},completed_steps=42,last_time=1.68)
    observations=[({'phase':'initialization'},{}),({'phase':'static'},{}),({'phase':'motion','phase_step':2},{})]
    monkeypatch.setattr('clothbenchagent.short_run_runtime.waiting',lambda w,j,h=None:head)
    monkeypatch.setattr('clothbenchagent.native_state_journal.verified_retained_prefix',lambda *a:iter(observations))
    monkeypatch.setattr('clothbenchagent.workspace_decisions.effective_requirements',lambda w,r,s:r)
    validated=[]
    monkeypatch.setattr('clothbenchagent.workspace_garments.validate_parameter_stream',lambda r,rows:validated.extend(rows))
    poses=['work/pose%d.obj'%i for i in range(20)]
    monkeypatch.setattr('clothbenchagent.workspace_garments.component_lineage',lambda w,r,s,f:dict(motion_assets=poses))
    policy=dict(motion_assets=poses,static_seconds=.2,qualification_seconds=.2,static_seam_max_m=.002,motion_seam_max_m=.003)
    monkeypatch.setattr('clothbenchagent.workspace_garments.check_policy',lambda r,p:dict(policy))
    def audit(w,j,p,out,seconds,prefix_head):
        assert p==dict(policy,motion_assets=poses[:2]) and prefix_head==head and seconds==90
        return dict(status='GARMENT_DECLARED_CHECKS_VERIFIED' if passed else 'GARMENT_CHECKS_FAILED')
    monkeypatch.setattr('clothbenchagent.workspace_garment_audit.run',audit)
    result=check(w,'job_0001',tmp_path/'output',seconds=90)
    assert result['status']==('SHORT_CHECK_PASSED' if passed else 'SHORT_CHECK_REJECTED')
    assert validated==observations and result['evidence']['asset_lineage']['motion_assets']==poses
    assert result['whole_task_verified'] is result['scene_accepted'] is False
    assert load(tmp_path/'source/task/requirements.json')==req


def test_pinned_short_prefix_survives_continuation_but_rejects_tampering(tmp_path):
    from tests.test_native_state_journal import write,sample
    from clothbenchagent.native_state_journal import checkpoint,verified_retained_prefix,verified_prefix
    root=tmp_path/'states';writer,identity=write(root,count=3)
    head,_=checkpoint(root,identity)
    writer.append(*sample(3));writer.finish(True)
    assert len(list(verified_retained_prefix(root,identity,head)))==3
    assert len(list(verified_prefix(root,identity)))==4
    with pytest.raises(ValueError,match='changed'):list(verified_prefix(root,identity,head))
    p=root/'states.jsonl';p.write_bytes(p.read_bytes().replace(b'"sequence":1',b'"sequence":9',1))
    with pytest.raises(ValueError,match='changed'):list(verified_retained_prefix(root,identity,head))


def test_parameter_correction_before_pass_retains_old_job_binding_and_freezes_after_pass(tmp_path,monkeypatch):
    from tests.test_workspace_investigation import candidate
    from clothbenchagent.workspace_decisions import commit_parameters,selected_choice,effective_requirements
    from tests.test_native_workspace import NATIVE
    monkeypatch.setattr('clothbenchagent.native_workspace.registration',lambda _:dict(port=NATIVE['port']))
    source=tmp_path/'source';source.mkdir();(source/'material.py').write_text('# synthetic engineering evidence\n# E and bending coefficient are coupled\n')
    contract=dict(schema_version='agent-parameter-contract-v1',user_values={'thickness':.001},defaults_allowed=True)
    w=create(tmp_path/'parameters','Synthetic short-admission choices',{'native':str(source)},native=NATIVE,
        mainline=True,short_run_admission=True,parameter_contract=contract)
    candidate(w);commit_parameters(w,'work/selection.json');first=selected_choice(w)
    f=w.owner/'jobs/job_0001';f.mkdir();immutable_json(f/'spec.json',dict(kind='native',engineering_choice=first))
    immutable_json(f/'job_result.json',dict(status='PROCESS_FAILED'))
    candidate(w,youngs_modulus=10000);commit_parameters(w,'work/selection.json');second=selected_choice(w)
    req=dict(parameter_contract=contract,material=None,native_parameters=None)
    assert effective_requirements(w,req,dict(engineering_choice=first))['material']['youngs_modulus']==20000
    assert effective_requirements(w,req,dict(engineering_choice=second))['material']['youngs_modulus']==10000
    candidate(w,thickness=.002)
    with pytest.raises(ValueError,match='user parameter'):commit_parameters(w,'work/selection.json')
    (f/'short_gate').mkdir();immutable_json(f/'short_gate/frozen_candidate.json',dict(external_fixture=True))
    candidate(w,youngs_modulus=9000)
    with pytest.raises(ValueError,match='passing short run'):commit_parameters(w,'work/selection.json')


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in real short barrier/native state continuity; external fixture')
@pytest.mark.parametrize('mode',['pass','bad_gravity','early_close','edit_after_freeze'])
def test_real_short_gate_freezes_then_continues_same_process_or_retains_failure(tmp_path,mode):
    from tests.test_native_workspace import DRIVER,mesh_text
    from clothbenchagent.workflow_scheduler import await_job
    from clothbenchagent.native_workspace import observation_source
    from clothbenchagent.workspace_short_run import feedback
    w,key=workspace(tmp_path)
    program=DRIVER
    if mode=='bad_gravity':program=program.replace('sim.gravity=v(0,-3,0)','sim.gravity=v(0,-4,0)')
    if mode=='early_close':program=program.replace('range(3)','range(1)')
    if mode=='edit_after_freeze':program=program.replace('    for _ in range(3):sim.advance_one_time_step(.005)',
        '    for _ in range(2):sim.advance_one_time_step(.005)\n    Path("driver.py").write_text("changed")\n    sim.advance_one_time_step(.005)')
    (w.work/'mesh.obj').write_text(mesh_text());(w.work/'driver.py').write_text(program)
    with pytest.raises(ValueError,match='plan_short_run'):w.start_job(['python3','driver.py'],120,native_assets=['work/mesh.obj'])
    assert not w.jobs()
    job=w.start_job(['python3','driver.py'],120,native_assets=['work/mesh.obj'],short_run=key)['job']
    settled=await_job(w,job);folder=w.owner/'jobs'/job
    result=load(folder/'job_result.json');actual=feedback(w,job)
    assert len(w.jobs())==1
    assert (folder/'candidate_inputs/driver.py').read_text()==program
    assert not list(w.owner.glob('**/long_driver.py'))
    if mode=='pass':
        assert result['status']=='COMPLETE',settled
        assert actual['status']=='SHORT_PASSED_CONTINUE_SAME_STATE',actual
        frozen=load(folder/'short_gate/frozen_candidate.json')
        assert frozen['head']['completed_steps']==2
        rows=list(observation_source(w,job)[0]);assert [s['sequence'] for s,r in rows]==[0,1,2,3]
        assert len({r['trace']['process_integrator_calls'] for s,r in rows})==4
        assert settled['checks']['status']=='TARGET_BINDING_VERIFIED',settled
        assert verify_freeze(w,job)['prefix_states']==3
        before=file_digest(folder/'job_result.json')
        (folder/'candidate_inputs/driver.py').write_text('tampered outside candidate sandbox')
        with pytest.raises(ValueError,match='snapshot changed'):verify_freeze(w,job)
        assert file_digest(folder/'job_result.json')==before
    else:
        assert result['status']=='PROCESS_FAILED',settled
        rows=list(observation_source(w,job,diagnostic_prefix=True)[0])
        assert rows[-1][0]['sequence']==(1 if mode=='early_close' else 2)
        if mode=='bad_gravity':
            assert actual['status']=='SHORT_CHECK_REJECTED' and actual['issues'],actual
            assert not (folder/'short_gate/frozen_candidate.json').exists()
        if mode=='edit_after_freeze':
            assert actual['status']=='SHORT_PASSED_CONTINUE_SAME_STATE'
            assert (folder/'candidate_inputs/driver.py').read_text()==program
        assert not result['scene_accepted']


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in real post-prefix failure/revision; external fixture, no model')
def test_real_terminal_long_failure_revises_new_candidate_with_shared_count(tmp_path):
    from tests.test_native_workspace import DRIVER,mesh_text
    from clothbenchagent.workflow_scheduler import await_job
    from clothbenchagent.native_workspace import observation_source
    from clothbenchagent.workspace_candidate_revision import permission
    from clothbenchagent import workflow_state as flow
    w,key=workspace(tmp_path)
    broken=DRIVER.replace('    print(client.status())',
        '    raise RuntimeError("EXTERNAL fixture: failure after the continued third native step")')
    (w.work/'mesh.obj').write_text(mesh_text());(w.work/'driver.py').write_text(broken)
    first=w.start_job(['python3','driver.py'],120,native_assets=['work/mesh.obj'],short_run=key)['job']
    await_job(w,first)
    parent=w.owner/'jobs'/first
    assert load(parent/'job_result.json')['status']=='PROCESS_FAILED'
    assert verify_freeze(w,first)['prefix_states']==3
    states=list(observation_source(w,first,diagnostic_prefix=True)[0])
    assert [s['sequence'] for s,r in states]==[0,1,2,3]
    before={p.relative_to(parent).as_posix():file_digest(p) for p in
        (parent/'spec.json',parent/'candidate_inputs/driver.py',parent/'short_gate/frozen_candidate.json',parent/'job_result.json')}
    assert permission(w)['allowed']
    flow.return_to_mainline(w,dict(outcome='Retained real terminal failure after short admission.',next_action='Repair fixture and submit a new candidate.'))
    flow.plan(w,dict(role='target',purpose='Fix the terminal exception without changing task, material, or checks.'))
    (w.work/'driver.py').write_text(DRIVER)
    second=w.start_job(['python3','driver.py'],120,native_assets=['work/mesh.obj'],short_run=key)['job']
    settled=await_job(w,second)
    child=w.owner/'jobs'/second
    assert load(child/'job_result.json')['status']=='COMPLETE',settled
    assert settled['checks']['status']=='TARGET_BINDING_VERIFIED',settled
    assert verify_freeze(w,second)['candidate_number']==2
    assert load(child/'spec.json')['short_run']['revision_parent']['previous_job']==first
    assert status(w)['remaining_candidate_attempts']==2
    assert not permission(w)['allowed']  # A successful candidate cannot be replaced for a warning.
    assert before=={name:file_digest(parent/name) for name in before}
    assert (parent/'candidate_inputs/driver.py').read_text()==broken
    assert len(w.jobs())==2
