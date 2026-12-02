"""Synthetic closure/selection fixtures, not native or autonomous success evidence."""
import json
import subprocess
import sys

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_finalization import job
from tests.test_workspace_postprocess import interrupted_attempt
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workspace_scene_recovery as recovery
from clothbenchagent import workspace_postprocess as service
from clothbenchagent import workflow_state as flow
from clothbenchagent.workspace_finalization import close_report


def fixture(tmp_path,roles=('target',),handoff=True,delivery=False,with_checkpoint=True):
    root=tmp_path/'trial';root.mkdir();req=dict(synthetic=True)
    source=tmp_path/'task';source.mkdir();immutable_json(source/'requirements.json',req)
    immutable_json(root/'requirements.json',req)
    w=create(root/'workspace','External lifecycle fixture, no author or native solver.',
        sources={'task':str(source)},mainline=True)
    for n,role in enumerate(roles,1):job(w,'job_%04d'%n,role=role,kind='native')
    original=dict(status='STOPPED',error='ServiceUnavailable: synthetic interrupted checker',
        internal_task_complete=handoff,requirements_digest=digest(req),workflow_class='external_lifecycle_fixture',
        usage=dict(total_tokens=123),usage_complete=False,unknown_token_reserve=17,same_thread=True,
        attempts=[dict(task=dict(status='AGENT_TASK_COMPLETE' if handoff else 'AGENT_TASK_INCOMPLETE'),checks=[])],
        scene_accepted=False,physics_certified=False)
    if with_checkpoint:original['postprocess_checkpoint']=recovery.checkpoint(w,req,'job_0001',
        dict(status='SERVICE_INTERRUPTED'),delivery)
    immutable_json(w.owner/'scene_result.json',original)
    immutable_json(root/'result.json',dict(status='STOPPED',workspace_result_sha256=file_digest(w.owner/'scene_result.json')))
    return w,req,root


def checked_fixture(w,req,monkeypatch,statuses=None,diagnostic='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS'):
    """Mock ONLY provenance for classification fixtures; real path tested separately."""
    for name in recovery.check_jobs(w):
        folder=w.owner/'scene_checks'/name;folder.mkdir(parents=True)
        immutable_json(folder/'scene_check.json',dict(job=name,requirements_digest=digest(req),
            status=(statuses or {}).get(name,'TARGET_BINDING_VERIFIED'),diagnostic_status=diagnostic))
    monkeypatch.setattr('clothbenchagent.workspace_scene.retained_check',
        lambda work,requirements,name:load(work.owner/'scene_checks'/name/'scene_check.json'))


def no_author_or_solver(monkeypatch):
    def forbidden(*a,**kw):raise AssertionError('recovery must never invoke author or solver')
    monkeypatch.setattr(Workspace,'start_job',forbidden)
    monkeypatch.setattr('clothbenchagent.workspace_session.Session.run_task',forbidden)


def test_real_checker_retry_closes_negative_report_without_rewriting_stop(tmp_path,monkeypatch):
    w,req,root=fixture(tmp_path);folder,attempt,_=interrupted_attempt(w,req)
    no_author_or_solver(monkeypatch)
    frozen={p:file_digest(p) for p in (root/'result.json',w.owner/'scene_result.json',w.owner/'jobs/job_0001/job_result.json')}
    first=close_report(w)
    assert first['stage']=='PAUSED' and 'scene_postprocess_resume' in first['unmet_obligations']
    assert recovery.continue_scene(root)['status']=='SCENE_RECOVERY_PENDING'
    assert not (w.owner/'scene_recovery.json').exists()
    result=recovery.continue_scene(root,retry=True,seconds=20)
    assert result['status']=='SCENE_RECOVERY_COMPLETE' and result['scene_status']=='TARGET_NOT_VERIFIED'
    assert result['selected_job'] is None and result['completion']['stage']=='CLOSED'
    assert 'target_binding' in result['completion']['unmet_obligations']
    actual,_,_=recovery.resolve(w)
    assert actual['usage']==dict(total_tokens=123) and not actual['usage_complete']
    assert actual['unknown_token_reserve']==17 and actual['workflow_class']=='external_lifecycle_fixture'
    assert actual['original_stop']['status']=='STOPPED' and not actual['author_reviewed_recovered_checks']
    assert not actual['scene_accepted'] and not actual['physics_certified']
    assert len(list(folder.glob('attempt_*')))==2
    assert load(folder/'attempt_0002/request.json')['previous_charged_seconds']==3
    assert (attempt/'payload/unfinished.txt').read_text()=='retained incomplete evidence'
    events=len(list((w.owner/'workflow').glob('event_*')))
    assert recovery.continue_scene(root,retry=True)==result
    assert len(list((w.owner/'workflow').glob('event_*')))==events
    assert all(file_digest(p)==sha for p,sha in frozen.items()) and len(w.jobs())==1
    assert not list((w.owner/'tools').iterdir()) and not (root/'delivery').exists()


@pytest.mark.parametrize('diagnostic,handoff,status',[
    ('NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',True,'TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED'),
    ('REVIEW_REQUIRED',True,'TARGET_EXECUTED_REVIEW_REQUIRED'),
    ('INSUFFICIENT_EVIDENCE',True,'TARGET_EXECUTED_DIAGNOSTIC_EVIDENCE_INSUFFICIENT'),
    ('NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',False,'TARGET_EXECUTED_AGENT_HANDOFF_INCOMPLETE')])
def test_recovered_classification_preserves_diagnostics_and_handoff(tmp_path,monkeypatch,diagnostic,handoff,status):
    w,req,root=fixture(tmp_path,handoff=handoff)
    checked_fixture(w,req,monkeypatch,diagnostic=diagnostic);no_author_or_solver(monkeypatch)
    result=recovery.continue_scene(root)
    assert result['scene_status']==status and result['selected_job']=='job_0001'
    assert result['completion']['agent_handoff_complete']==handoff
    assert ('agent_handoff' in result['completion']['unmet_obligations'])==(not handoff)
    assert result['completion']['scene_result_sha256']==file_digest(w.owner/'scene_result.json')
    assert result['completion']['scene_recovery_sha256']==file_digest(w.owner/'scene_recovery.json')


def test_failed_newer_target_cannot_be_replaced_by_older_success_or_diagnostic(tmp_path,monkeypatch):
    w,req,root=fixture(tmp_path,roles=('target','target','diagnostic'),delivery=True)
    checked_fixture(w,req,monkeypatch,{'job_0002':'EVIDENCE_UNAVAILABLE_OR_REJECTED'})
    no_author_or_solver(monkeypatch)
    result=recovery.continue_scene(root)
    assert result['scene_status']=='TARGET_NOT_VERIFIED' and result['selected_job'] is None
    assert result['completion']['selected_target']=='job_0002'
    assert result['completion']['delivery_status']=='UNAVAILABLE_NO_VERIFIED_TARGET'
    assert recovery.resolve(w)[0]['diagnostic_jobs']==['job_0003']


@pytest.mark.parametrize('change',['new_job','job_spec','requirements','root_result','mainline'])
def test_changed_checkpoint_inputs_refuse_continuation(tmp_path,change):
    w,req,root=fixture(tmp_path)
    if change=='new_job':job(w,'job_0002',kind='native')
    elif change=='job_spec':(w.owner/'jobs/job_0001/spec.json').write_text('{}')
    elif change=='requirements':(root/'requirements.json').write_text('{}')
    elif change=='root_result':(root/'result.json').write_text('{}')
    else:
        old=flow.state(w);flow._append(w,dict(old,selected_target='job_0002'),'synthetic_change',old)
    with pytest.raises(ValueError,match='changed'):recovery.continue_scene(root)
    assert not (w.owner/'scene_recovery.json').exists()


def test_arbitrary_stopped_report_is_not_eligible_for_recovery(tmp_path):
    w,req,root=fixture(tmp_path,with_checkpoint=False)
    with pytest.raises(ValueError,match='explicit stopped check checkpoint'):recovery.continue_scene(root)
    assert not (w.owner/'postprocess').exists()


@pytest.mark.parametrize('which',['check','recovery','job'])
def test_recovery_view_is_reverified_and_tampering_refused(tmp_path,monkeypatch,which):
    w,req,root=fixture(tmp_path);checked_fixture(w,req,monkeypatch)
    recovery.continue_scene(root)
    path={'check':w.owner/'scene_checks/job_0001/scene_check.json','recovery':w.owner/'scene_recovery.json',
        'job':w.owner/'jobs/job_0001/job_result.json'}[which]
    data=load(path);data['injected_change']=True;path.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='changed'):recovery.resolve(w)


def test_concurrent_cli_continuations_publish_one_scene_view_and_one_check(tmp_path):
    w,req,root=fixture(tmp_path)
    argv=[sys.executable,'-B',str(service.ROOT/'tools/resume_workspace_postprocess.py'),
        '--workspace',str(w.root),'--kind','scene']
    clients=[subprocess.Popen(argv,cwd=str(service.ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
    rows=[]
    for child in clients:
        out,err=child.communicate(timeout=30);assert child.returncode==0,(out,err);rows.append(json.loads(out))
    assert rows[0]==rows[1] and rows[0]['scene_status']=='TARGET_NOT_VERIFIED'
    assert len(list((w.owner/'postprocess/check_job_0001').glob('attempt_*')))==1
    assert len(w.jobs())==1 and load(root/'result.json')['status']=='STOPPED'


def test_unresolved_foreign_service_does_not_publish_or_close(tmp_path,monkeypatch):
    w,req,root=fixture(tmp_path);checked_fixture(w,req,monkeypatch)
    (w.owner/'postprocess/delivery_job_0001/attempt_0001').mkdir(parents=True)
    result=recovery.continue_scene(root)
    assert result['status']=='SCENE_RECOVERY_PENDING'
    assert not (w.owner/'scene_recovery.json').exists()


def test_atomic_scene_publication_can_be_retried_after_caller_interruption(tmp_path,monkeypatch):
    w,req,root=fixture(tmp_path);checked_fixture(w,req,monkeypatch)
    real=service.record
    def interrupt(path,value):
        if path.name=='scene_recovery.json':raise OSError('synthetic caller failure before scene publication')
        return real(path,value)
    monkeypatch.setattr(service,'record',interrupt)
    with pytest.raises(OSError,match='caller failure'):recovery.continue_scene(root)
    assert not (w.owner/'scene_recovery.json').exists()
    monkeypatch.setattr(service,'record',real)
    assert recovery.continue_scene(root)['status']=='SCENE_RECOVERY_COMPLETE'
    assert load(root/'result.json')['status']=='STOPPED' and len(w.jobs())==1


@pytest.mark.parametrize('kind',['scene','delivery'])
def test_cli_cannot_substitute_a_sibling_workspace(tmp_path,kind):
    w,req,root=fixture(tmp_path)
    other=create(root/'alternative','Distinct workspace; never act on its sibling.')
    argv=[sys.executable,'-B',str(service.ROOT/'tools/resume_workspace_postprocess.py'),
        '--workspace',str(other.root),'--kind',kind]
    result=subprocess.run(argv,cwd=str(service.ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    assert result.returncode==2 and b'no sibling workspace substitution' in result.stderr
    assert not (w.owner/'scene_recovery.lock').exists() and not (w.owner/'postprocess').exists()


def test_cli_scene_selection_cannot_be_overridden_by_job_argument(tmp_path):
    w,req,root=fixture(tmp_path)
    argv=[sys.executable,'-B',str(service.ROOT/'tools/resume_workspace_postprocess.py'),
        '--workspace',str(w.root),'--kind','scene','--job','job_9999']
    result=subprocess.run(argv,cwd=str(service.ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    assert result.returncode==2 and b'scene selection is evidence-bound' in result.stderr
    assert not (w.owner/'postprocess').exists()
