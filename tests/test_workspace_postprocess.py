"""Owner lifecycle fixtures; synthetic failures never count as model/solver success."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent.contracts.scene_package import immutable_json,digest,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workspace_postprocess as service


def fixture(tmp_path):
    req={'synthetic':True};source=tmp_path/'task';source.mkdir()
    immutable_json(source/'requirements.json',req)
    w=create(tmp_path/'w','External lifecycle fixture, no model or simulation.',sources={'task':str(source)})
    job=w.owner/'jobs/job_0001';job.mkdir()
    immutable_json(job/'spec.json',dict(kind='native',seconds=1))
    immutable_json(job/'job_result.json',dict(status='PROCESS_FAILED',scene_accepted=False))
    return w,req,job


def interrupted_attempt(w,req,child=None,seconds=3):
    """Explicit synthetic missing-supervisor record, not a solver receipt."""
    spec=service.definition(w,'check','job_0001',req)
    folder=w.owner/'postprocess/check_job_0001';folder.mkdir(parents=True)
    immutable_json(folder/'spec.json',spec)
    attempt=folder/'attempt_0001';attempt.mkdir()
    immutable_json(attempt/'request.json',dict(spec_sha256=file_digest(folder/'spec.json'),seconds=seconds,previous_charged_seconds=0,retry_of=None))
    immutable_json(attempt/'launch.json',dict(identity=dict(exited_before_identity=True)))
    process=attempt/'process';process.mkdir()
    immutable_json(process/'process_identity.json',child or dict(exited_before_identity=True))
    (attempt/'payload').mkdir();(attempt/'payload/unfinished.txt').write_text('retained incomplete evidence')
    return folder,attempt,spec


def test_actual_detached_checker_rejoins_after_caller_exit_without_new_job(tmp_path):
    w,req,job=fixture(tmp_path);before=file_digest(job/'job_result.json')
    argv=[sys.executable,'-B',str(service.ROOT/'tools/resume_workspace_postprocess.py'),
        '--workspace',str(w.root),'--kind','check','--job',job.name,'--no-wait']
    client=subprocess.run(argv,cwd=str(service.ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
    assert client.returncode in (0,2),client.stderr
    first=json.loads(client.stdout);assert first['service']=='check_job_0001'
    result=service.run(Workspace(w.root),'check',job.name,req)
    assert result['status']=='SERVICE_COMPLETE' and result['published']
    folder=w.owner/'postprocess/check_job_0001'
    assert len(list(folder.glob('attempt_*')))==1
    assert service.run(w,'check',job.name,req,retry=True)==result
    assert load(w.owner/'scene_checks/job_0001/scene_check.json')['status']=='EVIDENCE_UNAVAILABLE_OR_REJECTED'
    assert len(w.jobs())==1 and file_digest(job/'job_result.json')==before
    assert not list((w.owner/'tools').iterdir())


def test_two_actual_clients_share_one_checker_attempt(tmp_path):
    w,req,job=fixture(tmp_path)
    argv=[sys.executable,'-B',str(service.ROOT/'tools/resume_workspace_postprocess.py'),
        '--workspace',str(w.root),'--kind','check','--job',job.name]
    clients=[subprocess.Popen(argv,cwd=str(service.ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
    for c in clients:
        out,err=c.communicate(timeout=20);assert c.returncode==0,(out,err)
    assert len(list((w.owner/'postprocess/check_job_0001').glob('attempt_*')))==1


def test_interrupted_output_is_retained_and_retry_uses_remaining_budget(tmp_path):
    w,req,job=fixture(tmp_path);folder,attempt,spec=interrupted_attempt(w,req)
    result=service.run(w,'check',job.name,req)
    assert result['status']=='SERVICE_INTERRUPTED' and result['charged_seconds']==3
    assert not (w.owner/'scene_checks'/job.name).exists()
    before=file_digest(attempt/'payload/unfinished.txt')
    result=service.run(w,'check',job.name,req,retry=True)
    assert result['status']=='SERVICE_COMPLETE' and result['attempt']=='attempt_0002'
    request=load(folder/'attempt_0002/request.json')
    assert request['previous_charged_seconds']==3 and request['seconds']==service.POLICY['check_seconds']-3
    assert file_digest(attempt/'payload/unfinished.txt')==before and len(w.jobs())==1


def test_live_or_unknown_worker_never_allows_duplicate_retry(tmp_path):
    w,req,job=fixture(tmp_path)
    child=subprocess.Popen(['/usr/bin/sleep','20'])
    try:
        folder,attempt,spec=interrupted_attempt(w,req,service.process_identity(child.pid))
        for _ in range(2):assert service.run(w,'check',job.name,req,retry=True)['status']=='SERVICE_UNRESOLVED'
        assert len(list(folder.glob('attempt_*')))==1
        with pytest.raises(ValueError,match='postprocessing'):w.start_job(['python3','other.py'],1)
    finally:child.terminate();child.wait()
    assert service.run(w,'check',job.name,req)['status']=='SERVICE_INTERRUPTED'


def test_launch_failure_is_explicit_and_attempt_cap_cannot_reset(tmp_path,monkeypatch):
    w,req,job=fixture(tmp_path)
    def fail(*a,**k):raise OSError('injected launcher outage')
    monkeypatch.setattr(service.subprocess,'Popen',fail)
    for i in range(service.POLICY['max_attempts']):
        result=service.run(w,'check',job.name,req,retry=True)
        assert result['status']=='SERVICE_START_FAILED' and result['charged_seconds']==0
    assert service.run(w,'check',job.name,req,retry=True)['status']=='SERVICE_BUDGET_EXHAUSTED'
    assert len(list((w.owner/'postprocess/check_job_0001').glob('attempt_*')))==3


def test_total_seconds_exhaustion_is_not_a_new_simulation_attempt(tmp_path):
    w,req,job=fixture(tmp_path);folder,attempt,spec=interrupted_attempt(w,req,seconds=service.POLICY['check_seconds'])
    result=service.run(w,'check',job.name,req,retry=True)
    assert result['status']=='SERVICE_BUDGET_EXHAUSTED' and len(w.jobs())==1


@pytest.mark.parametrize('target',['requirements','simulation_receipt','output','process_receipt'])
def test_recovery_rejects_changed_bindings_and_outputs(tmp_path,target):
    w,req,job=fixture(tmp_path);result=service.run(w,'check',job.name,req)
    if target=='requirements':req=dict(changed=True)
    elif target=='simulation_receipt':(job/'job_result.json').write_text('{}')
    elif target=='output':(w.owner/'scene_checks/job_0001/scene_check.json').write_text('{}')
    else:(w.owner/'postprocess/check_job_0001/attempt_0001/process/process_result.json').write_text('{}')
    with pytest.raises((ValueError,KeyError)):service.run(w,'check',job.name,req,retry=True)
    assert len(list((w.owner/'postprocess/check_job_0001').glob('attempt_*')))==1


def test_publication_interruption_reuses_complete_worker_without_rerunning_it(tmp_path,monkeypatch):
    w,req,job=fixture(tmp_path)
    real=service.publish;calls=[]
    def fail(workspace,folder,attempt,spec,result):
        calls.append(attempt)
        # Crash before the atomic publication; successful worker is retained.
        (attempt/'publication').mkdir(exist_ok=True)
        raise OSError('injected publication interruption')
    monkeypatch.setattr(service,'publish',fail)
    with pytest.raises(OSError):service.run(w,'check',job.name,req)
    assert not (w.owner/'scene_checks'/job.name).exists()
    monkeypatch.setattr(service,'publish',real)
    assert service.run(w,'check',job.name,req)['status']=='SERVICE_COMPLETE'
    assert len(list((w.owner/'postprocess/check_job_0001').glob('attempt_*')))==1


def test_actual_worker_timeout_does_not_publish_partial_check(tmp_path,monkeypatch):
    w,req,job=fixture(tmp_path);folder,attempt,spec=interrupted_attempt(w,req,seconds=1)
    # This fixture calls the real process monitor with an explicitly synthetic
    # sleep command. It is not a production command hook or native simulation.
    (attempt/'process/process_identity.json').unlink();(attempt/'process').rmdir()
    monkeypatch.setattr(service,'command',lambda *a:[sys.executable,'-c','import time; time.sleep(10)'])
    service.supervise(w,folder,attempt)
    result=load(attempt/'result.json')
    assert result['status']=='SERVICE_FAILED' and result['process']['timed_out']
    assert result['charged_seconds']>=1 and not (w.owner/'scene_checks'/job.name).exists()


def test_service_record_is_not_visible_until_atomic_publication(tmp_path,monkeypatch):
    target=tmp_path/'record.json';original=service.os.rename
    def interrupted(*a):raise OSError('injected interruption before publication')
    monkeypatch.setattr(service.os,'rename',interrupted)
    with pytest.raises(OSError):service.record(target,dict(complete=True))
    assert not target.exists() and list(tmp_path.glob('record.json.pending.*'))
    monkeypatch.setattr(service.os,'rename',original)
    service.record(target,dict(complete=True));assert load(target)==dict(complete=True)
    with pytest.raises(ValueError):service.record(target,dict(complete=False))


@pytest.mark.parametrize('seconds',[True,0,-1,1.5])
def test_service_request_requires_bounded_explicit_types(tmp_path,seconds):
    w,req,job=fixture(tmp_path)
    with pytest.raises(ValueError):service.run(w,'check',job.name,req,seconds=seconds)
