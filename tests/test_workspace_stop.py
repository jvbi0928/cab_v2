"""Owner cancellation tests. Real subprocesses, no model/native physics claims."""
import threading
import time
import sys
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from tests.test_workspace_postprocess import fixture, interrupted_attempt
from clothbenchagent.workspace_stop import request, requested, guard, monitor, OwnerStop
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.process_receipt import run_process


def test_permanent_owner_stop_is_idempotent_and_blocks_launch(tmp_path):
    w=bench(tmp_path);assert requested(w) is None
    a=request(w,'User requested stop');sha=file_digest(w.owner/'user_stop.json')
    assert request(w,'Repeated request')==a
    assert file_digest(w.owner/'user_stop.json')==sha
    with pytest.raises(OwnerStop):guard(w)
    with pytest.raises(OwnerStop):w.start_job(['/usr/bin/true'],1)
    assert not w.jobs()


def test_real_monitored_child_exits_with_user_stop_receipt(tmp_path):
    w=bench(tmp_path);out=tmp_path/'process';out.mkdir()
    def stop_after_launch():
        until=time.monotonic()+10
        while not (out/'process_identity.json').exists():
            if time.monotonic()>until:return
            time.sleep(.01)
        request(w,'Stop active synthetic child')
    worker=threading.Thread(target=stop_after_launch);worker.start()
    try:r=run_process([sys.executable,'-c','import time; time.sleep(20)'],tmp_path,
                     {'PATH':'/usr/bin:/bin'},10,out,monitor=lambda:monitor(w))
    finally:worker.join(timeout=10)
    assert not worker.is_alive()
    assert r['stop_category']=='explicit_user_stop' and not r['timed_out'] and r['returncode']!=0
    assert (out/'process_result.json').exists()


def test_timeout_is_not_user_cancellation(tmp_path):
    w=bench(tmp_path);out=tmp_path/'process';out.mkdir()
    r=run_process([sys.executable,'-c','import time; time.sleep(5)'],tmp_path,
                  {'PATH':'/usr/bin:/bin'},.05,out,monitor=lambda:monitor(w))
    assert r['timed_out'] and requested(w) is None


def test_stop_prevents_check_render_and_playback_even_before_expensive_validation(tmp_path,monkeypatch):
    from clothbenchagent import workspace_postprocess as s
    w,req,job=fixture(tmp_path);before=file_digest(job/'job_result.json');request(w,'Stop')
    def forbidden(*a,**kw):raise AssertionError('No new expensive work after owner stop')
    monkeypatch.setattr(s,'definition',forbidden)
    monkeypatch.setattr('clothbenchagent.workspace_failure_playback.latest_failed_target',forbidden)
    for kind in ('check','diagnostic','delivery'):
        assert s.run(w,kind,job.name,req,retry=True)['status']=='SERVICE_CANCELLED_USER'
    assert s.failed_target_playback(w)['status']=='DIAGNOSTIC_PLAYBACK_CANCELLED_USER'
    assert file_digest(job/'job_result.json')==before
    assert not (w.owner/'postprocess').exists()


def test_running_service_is_cancelled_and_settles_its_own_receipt(tmp_path,monkeypatch):
    from clothbenchagent import workspace_postprocess as s
    w,req,job=fixture(tmp_path);folder,attempt,spec=interrupted_attempt(w,req)
    # Replace synthetic pre-existing missing-child markers, not production data.
    (attempt/'process/process_identity.json').unlink();(attempt/'process').rmdir()
    monkeypatch.setattr(s,'command',lambda *a:[sys.executable,'-c','import time; time.sleep(20)'])
    request(w,'Stop service');s.supervise(w,folder,attempt)
    result=load(attempt/'result.json')
    assert result['status']=='SERVICE_CANCELLED_USER'
    assert result['process']['stop_category']=='explicit_user_stop'
    assert not (w.owner/'scene_checks'/job.name).exists()


def test_scene_stop_never_calls_model_or_reclassifies_as_physics_failure(tmp_path,monkeypatch):
    from clothbenchagent.workspace_scene import execute
    w=bench(tmp_path);request(w,'Stop before authoring')
    def forbidden(*a,**kw):raise AssertionError('Model must not restart')
    monkeypatch.setattr('clothbenchagent.workspace_session.Session.run_task',forbidden)
    row=execute(w,{},delivery_required=True)
    assert row['status']=='USER_STOPPED' and not row['scene_accepted']
    assert not row['simulation_failure_established'] and row['attempts']==[]


def test_terminal_event_kept_without_followup_checker(tmp_path,monkeypatch):
    from clothbenchagent import workflow_scheduler as s
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent.agent_workspace import create
    w=create(tmp_path/'main','Synthetic stop lifecycle',mainline=True);job=w.owner/'jobs/job_0001';job.mkdir()
    immutable_json(job/'spec.json',dict(kind='native'))
    immutable_json(job/'job_result.json',dict(status='CANCELLED'))
    request(w,'Stop before followup')
    def forbidden(*a,**kw):raise AssertionError('No automatic checks after stop')
    monkeypatch.setattr(s,'settled_checks',forbidden)
    s.supervise_terminal(w,job.name)
    assert (job/'terminal_event.json').exists()
    assert s.consume_terminal(w,job.name)['status']=='USER_STOPPED'


def test_active_model_transport_stops_without_resuming_or_refunding_tail(tmp_path,monkeypatch):
    from tests.test_workspace_tool_handoff import setup_peer
    w,client=setup_peer(tmp_path,monkeypatch)
    original=client.workspace.dispatch;calls=[]
    def stop_during_tool(key,args):
        calls.append(key)
        request(w,'Owner stop while original read tool is pending')
        time.sleep(.25)
        return original(key,args)
    monkeypatch.setattr(client.workspace,'dispatch',stop_during_tool)
    result=client.run_task(seconds=10)
    assert len(result['turns'])==1 and len(calls)==1
    turn=result['turns'][0]
    assert turn['interrupted']=='explicit_user_stop'
    assert turn['provider_turns']==1 and turn['unknown_inflight_tail']
    assert turn['unknown_token_reserve']>0
    assert len(list((w.owner/'tools').glob('*/result.json')))==1
    with pytest.raises(OwnerStop):client.run_task(seconds=10)


def test_finalization_after_stop_does_not_schedule_pending_delivery(tmp_path):
    from clothbenchagent.agent_workspace import create
    from tests.test_workspace_finalization import job,scene_report
    from clothbenchagent.workspace_finalization import close_report
    w=create(tmp_path/'w','Synthetic completed target cancelled before rendering',mainline=True)
    folder=job(w);scene_report(w)
    before=file_digest(folder/'job_result.json')
    request(w,'Do not render')
    result=close_report(w,delivery_required=True)
    assert result['stage']=='CLOSED' and result['delivery_status']=='CANCELLED_BY_USER'
    assert result['owner_stop']['status']=='USER_STOPPED'
    assert 'No automatic' in result['next_action']
    assert file_digest(folder/'job_result.json')==before
