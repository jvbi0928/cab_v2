"""Policy disclosure and bounded job waiting, not model/physics successes."""
import copy
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from clothbenchagent.contracts.scene_package import immutable_json


def test_garment_checker_consumes_the_declared_engineering_policy():
    from tests.test_garment_public_entry import fixture
    from clothbenchagent.workspace_scene import normalize_reading,requirements,workspace_policy
    from clothbenchagent.workspace_garments import check_policy
    request,raw=fixture();policy=workspace_policy();policy['wearable_component_enabled']=True
    plan,_=normalize_reading(request,raw,policy);req=requirements(plan,policy)
    actual=check_policy(req,['work/pose.obj'])
    assert actual==dict(req['checking_policy'],motion_assets=['work/pose.obj'])
    assert req['checking_policy']['qualification_seconds']==0.
    assert req['checking_policy']['static_seconds']==req['static_seconds']
    assert req['checking_policy_version']=='garment-continuous-window-v2'
    assert req['checking_policy']['geometry_seam_tolerance_m']==.002
    bad=copy.deepcopy(req);bad['checking_policy']['geometry_seam_tolerance_m']=.004
    with pytest.raises(ValueError):check_policy(bad,['work/pose.obj'])
    missing=copy.deepcopy(req);missing.pop('checking_policy')
    with pytest.raises(ValueError):check_policy(missing,['work/pose.obj'])


def test_terminal_wait_ignores_stdout_wakeup_but_remains_bounded(tmp_path,monkeypatch):
    from clothbenchagent import agent_workspace
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';(folder/'process').mkdir(parents=True)
    (folder/'process/stdout.txt').write_text('early output\n')
    tick=[0.]
    monkeypatch.setattr(agent_workspace.time,'monotonic',lambda:tick[0])
    monkeypatch.setattr(agent_workspace.time,'sleep',lambda seconds:tick.__setitem__(0,tick[0]+seconds))
    result=w.poll('job_0001',0,60,until='output')
    assert tick[0]==0 and result['stdout']=='early output\n'
    result=w.poll('job_0001',0,2,until='terminal')
    assert tick[0]==pytest.approx(2.) and result['status']=='RUNNING'
    assert result['stdout']=='early output\n' and result['next_offset']==13
    immutable_json(folder/'job_result.json',dict(status='COMPLETE',scene_accepted=False))
    result=w.poll('job_0001',13,60,until='terminal')
    assert tick[0]==pytest.approx(2.) and result['status']=='FINISHED'
    for kwargs in [dict(wait_seconds=61),dict(wait_seconds=True),dict(until='forever')]:
        with pytest.raises(ValueError):w.poll('job_0001',0,**kwargs)


def test_terminal_wait_surfaces_unresolved_supervisor_without_sleep(tmp_path,monkeypatch):
    from clothbenchagent import agent_workspace
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'supervisor_identity.json',dict(exited_before_identity=True))
    waits=[];monkeypatch.setattr(agent_workspace.time,'sleep',lambda seconds:waits.append(seconds))
    result=w.poll('job_0001',0,60,until='terminal')
    assert not waits and result['status']=='UNRESOLVED_SUPERVISOR_EXIT'


@pytest.mark.parametrize('status,diagnostic,expected',[
    ('TARGET_BINDING_VERIFIED','NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',True),
    ('TARGET_BINDING_REJECTED','NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',False),
    ('TARGET_BINDING_VERIFIED','REVIEW_REQUIRED',True)])
def test_verified_feedback_explains_handoff_before_owner_playback(tmp_path,status,diagnostic,expected):
    from clothbenchagent.workspace_evidence import check_feedback
    w=bench(tmp_path);job=w.owner/'jobs/job_0001';job.mkdir()
    immutable_json(job/'spec.json',dict(kind='native',seconds=30))
    report=w.owner/'scene_checks/job_0001';report.mkdir(parents=True)
    immutable_json(report/'scene_check.json',dict(job='job_0001',status=status,diagnostic_status=diagnostic))
    result=check_feedback(w,'job_0001')
    assert ('handoff_next_action' in result)==expected
    if expected:assert 'AFTER' in result['handoff_next_action']
    assert not result['scene_accepted'] and not result['physics_certified']
