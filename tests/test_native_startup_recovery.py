"""Startup faults are OWNER-injected mechanism tests, not autonomous trials."""
import copy
import errno
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from clothbenchagent import native_startup_recovery as recovery
from clothbenchagent import native_workspace
from clothbenchagent.agent_workspace import inventory
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.local_ipc import InfrastructureUnavailable
from clothbenchagent.process_receipt import run_process


def recovery_fixture(tmp_path, monkeypatch):
    w=bench(tmp_path)
    w.authority.update(native={'fixture':True},native_startup_recovery=copy.deepcopy(recovery.POLICY))
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    monkeypatch.setattr(native_workspace,'verify_registration',lambda *args:None)
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    (w.work/'driver.py').write_text('print("unchanged fixture")\n')
    (folder/'candidate_sources.zip').write_bytes(b'synthetic retained archive')
    spec=dict(kind='native',seconds=60,authority_digest=digest(w.authority),
        input_inventory=inventory(w.work,w.limits),native_assets={},
        candidate_sources_sha256=file_digest(folder/'candidate_sources.zip'))
    immutable_json(folder/'spec.json',spec)
    clock=SimpleNamespace(now=0.)
    def sleep(seconds):clock.now+=seconds
    monkeypatch.setattr(recovery,'time',SimpleNamespace(monotonic=lambda:clock.now,sleep=sleep))
    return w,folder,spec,clock


def failed_launch(folder):
    native=folder/'native';native.mkdir()
    # Real process receipt for a trivial terminated fixture, not a solver.
    run_process(['/bin/true'],native,{},2,native)
    lease=folder/'removed-channel'
    immutable_json(folder/'channel_lease.json',dict(path=str(lease),device=0,inode=0,uid=0))
    immutable_json(folder/'channel_lease_cleanup.json',dict(status='REMOVED_OWN_EPHEMERAL_CHANNEL',path=str(lease)))


@pytest.mark.parametrize('code,number,before,allowed',[
    ('local_socket_unavailable',errno.EAGAIN,True,True),
    ('local_socket_unavailable',errno.EPERM,True,False),
    ('local_socket_unavailable',errno.ENOSPC,True,False),
    ('local_socket_unavailable',None,True,False),
    ('native_worker_spawn_failed',errno.ENOMEM,True,True),
    ('native_worker_preflight_failed',errno.EAGAIN,True,False),
    ('native_worker_readiness_timeout',None,True,True),
    ('native_worker_readiness_timeout',None,False,False),
    ('transport_identity_changed',None,True,False),
    ('infrastructure_unspecified',None,False,False),
])
def test_typed_recovery_allowlist_not_text_matching(code,number,before,allowed):
    assert recovery.eligible(InfrastructureUnavailable('retry me timeout temporary',code,before,number)) is allowed


def test_same_job_recovers_without_candidate_edit_or_reset(tmp_path,monkeypatch):
    w,folder,spec,clock=recovery_fixture(tmp_path,monkeypatch);calls=[]
    def launch(workspace,job,original,seconds,**kwargs):
        calls.append(seconds);assert original==spec and job==folder
        assert kwargs['startup_deadline']==60
        if len(calls)==1:
            failed_launch(folder);clock.now+=3
            raise InfrastructureUnavailable('synthetic readiness timeout','native_worker_readiness_timeout',True)
        assert not (folder/'native').exists()
        return dict(status='COMPLETE',scene_accepted=False)
    result=recovery.run(w,folder,spec,launch)
    assert calls==[60,56]
    assert result['startup_recovery']['retries']==1 and not result['scene_accepted']
    assert len(w.jobs())==1 and inventory(w.work,w.limits)==spec['input_inventory']
    retained=folder/'native_startup_recovery/failed_0001'
    assert (retained/'native/process_result.json').is_file()
    for path,entry in load(retained/'manifest.json')['files'].items():
        assert file_digest(retained/path)==entry['sha256']
    assert load(folder/'native_startup_recovery/attempt_0001.json')['candidate_repair_refunded'] is False
    with pytest.raises(InfrastructureUnavailable,match='already exists'):
        recovery.run(w,folder,spec,launch)
    assert len(calls)==2


@pytest.mark.parametrize('defect',['candidate','connection','cancel','live_channel','missing_receipt','tampered_output','changed_input','changed_asset','short_decision'])
def test_uncertain_or_changed_attempt_is_never_replayed(tmp_path,monkeypatch,defect):
    w,folder,spec,clock=recovery_fixture(tmp_path,monkeypatch);calls=[]
    if defect=='changed_asset':
        p=folder/'frozen.obj';p.write_text('old')
        spec['native_assets']={'work/a.obj':dict(path=str(p),sha256=file_digest(p))}
        (folder/'spec.json').write_text(json.dumps(spec))
    def launch(*args,**kwargs):
        calls.append(1);failed_launch(folder)
        if defect=='candidate':(folder/'process').mkdir()
        if defect=='connection':(folder/'native/native_calls.jsonl').write_text('')
        if defect=='cancel':immutable_json(folder/'cancel_request.json',{})
        if defect=='live_channel':(folder/'removed-channel').mkdir()
        if defect=='missing_receipt':(folder/'native/process_result.json').rename(folder/'retained_but_unavailable.json')
        if defect=='tampered_output':(folder/'native/stdout.txt').write_text('changed')
        if defect=='changed_input':(w.work/'driver.py').write_text('changed')
        if defect=='changed_asset':(folder/'frozen.obj').write_text('changed')
        if defect=='short_decision':immutable_json(folder/'short_gate/decision.json',{})
        raise InfrastructureUnavailable('synthetic','native_worker_readiness_timeout',True)
    with pytest.raises(InfrastructureUnavailable):recovery.run(w,folder,spec,launch)
    assert len(calls)==1
    summary=load(folder/'native_startup_recovery/summary.json')
    assert summary['reason']=='RECOVERY_EVIDENCE_UNVERIFIED'
    assert (folder/'native').exists() and not (folder/'native_startup_recovery/failed_0001').exists()


def test_retry_limit_and_original_time_are_not_reset(tmp_path,monkeypatch):
    w,folder,spec,clock=recovery_fixture(tmp_path,monkeypatch);calls=[]
    def launch(*args,**kwargs):
        calls.append(args[-1]);failed_launch(folder)
        raise InfrastructureUnavailable('synthetic','native_worker_readiness_timeout',True)
    with pytest.raises(InfrastructureUnavailable):recovery.run(w,folder,spec,launch)
    assert calls==[60,59,57]
    assert load(folder/'native_startup_recovery/summary.json')['reason']=='STARTUP_RETRY_LIMIT'
    assert len(list((folder/'native_startup_recovery').glob('attempt_*.json')))==3


def test_no_recovery_when_original_budget_spent(tmp_path,monkeypatch):
    w,folder,spec,clock=recovery_fixture(tmp_path,monkeypatch);calls=[]
    def launch(*args,**kwargs):
        calls.append(1);failed_launch(folder);clock.now=59
        raise InfrastructureUnavailable('synthetic','native_worker_readiness_timeout',True)
    with pytest.raises(InfrastructureUnavailable):recovery.run(w,folder,spec,launch)
    assert len(calls)==1
    assert load(folder/'native_startup_recovery/summary.json')['reason']=='ORIGINAL_STARTUP_BUDGET_EXHAUSTED'


def test_old_workspace_does_not_silently_enable_retry(tmp_path,monkeypatch):
    w,folder,spec,_=recovery_fixture(tmp_path,monkeypatch);w.authority.pop('native_startup_recovery');calls=[]
    def launch(*args,**kwargs):
        calls.append(1)
        raise InfrastructureUnavailable('synthetic','native_worker_readiness_timeout',True)
    with pytest.raises(InfrastructureUnavailable):recovery.run(w,folder,spec,launch)
    assert len(calls)==1 and not (folder/'native_startup_recovery').exists()


def test_spawn_error_preserves_typed_os_evidence(tmp_path,monkeypatch):
    from clothbenchagent import process_receipt
    folder=tmp_path/'spawn';folder.mkdir()
    def fail(*args,**kwargs):raise BlockingIOError(errno.EAGAIN,'synthetic resource temporary unavailable')
    monkeypatch.setattr(process_receipt.subprocess,'Popen',fail)
    result=process_receipt.run_process(['/bin/true'],folder,{},1,folder)
    assert result['error_stage']=='process_spawn' and result['os_errno']==errno.EAGAIN
    assert not (folder/'process_identity.json').exists()
    assert process_receipt.read_process_receipt(folder,['/bin/true'],folder,digest({}))==result


def test_archive_io_failure_remains_infrastructure_and_never_replays(tmp_path,monkeypatch):
    w,folder,spec,_=recovery_fixture(tmp_path,monkeypatch);calls=[]
    def launch(*args,**kwargs):
        calls.append(1);failed_launch(folder)
        raise InfrastructureUnavailable('synthetic','native_worker_readiness_timeout',True)
    def fail(*args):raise OSError(errno.ENOSPC,'synthetic archive disk full')
    monkeypatch.setattr(recovery,'archive',fail)
    with pytest.raises(InfrastructureUnavailable) as exc:recovery.run(w,folder,spec,launch)
    assert exc.value.code=='native_startup_archive_unresolved' and len(calls)==1
    assert (folder/'native/process_result.json').exists()


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in actual isolated native worker with owner-injected startup fault')
def test_real_native_worker_after_one_typed_startup_fault(tmp_path,monkeypatch):
    from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
    from clothbenchagent.agent_workspace import create
    from clothbenchagent import process_receipt
    w=create(tmp_path/'real','Owner fault injection, not model autonomy',native=NATIVE)
    (w.work/'mesh.obj').write_text(mesh_text());(w.work/'driver.py').write_text(DRIVER)
    folder=w.owner/'jobs/job_0001';folder.mkdir();inputs=folder/'inputs';inputs.mkdir()
    (folder/'candidate_sources.zip').write_bytes(b'owner fixture archive')
    spec=dict(argv=['/usr/bin/python3','driver.py'],kind='native',seconds=60,
        authority_digest=digest(w.authority),input_inventory=inventory(w.work,w.limits),
        native_assets=native_workspace.freeze_assets(w,['work/mesh.obj'],inputs),
        candidate_sources_sha256=file_digest(folder/'candidate_sources.zip'))
    immutable_json(folder/'spec.json',spec)
    original=process_receipt.run_process;calls=[]
    def injected(argv,cwd,env,timeout,output,monitor=None):
        if Path(output)==folder/'native' and not calls:
            calls.append('injected_spawn_failure')
            invocation=dict(argv=argv,cwd=str(cwd),environment_digest=digest(env),timeout=timeout)
            immutable_json(Path(output)/'process_invocation.json',invocation)
            result=dict(returncode=None,timed_out=False,error='owner injected EAGAIN',
                error_stage='process_spawn',error_type='BlockingIOError',os_errno=errno.EAGAIN,wall_seconds=0)
            immutable_json(Path(output)/'process_result.json',dict(invocation_digest=digest(invocation),
                result=result,artifacts=process_receipt._artifacts(output)))
            return result
        calls.append('actual_native' if Path(output)==folder/'native' else 'actual_candidate')
        return original(argv,cwd,env,timeout,output,monitor)
    monkeypatch.setattr(process_receipt,'run_process',injected)
    result=native_workspace.run(w,folder,spec)
    assert result['status']=='COMPLETE',result
    assert calls==['injected_spawn_failure','actual_native','actual_candidate']
    assert result['startup_recovery']['retries']==1
    immutable_json(folder/'job_result.json',result)
    rows=list(native_workspace.observations(w,'job_0001'))
    assert len(rows)==4 and rows[-1][0]['process_integrator_calls']==3
    assert load(folder/'native_startup_recovery/failed_0001/native/process_result.json')['result']['os_errno']==errno.EAGAIN
