"""Synthetic real subprocess protocol tests; NOT model/simulation evidence."""
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench, FAKE_SERVER
from clothbenchagent import workspace_session
from clothbenchagent.workspace_session import configure, Session
from clothbenchagent.workspace_service_recovery import transient_code, verified_failure


def service_fixture(tmp_path, monkeypatch, info=None, always=False, policy='observed_development',
          final=False, max_seconds=300):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=100000,
              token_policy=policy,max_seconds=max_seconds)
    info={'httpConnectionFailed':{'httpStatusCode':None}} if info is None else info
    script=FAKE_SERVER.replace("'params':{'turn':", "'params':{'threadId':'synthetic-thread','turn':")
    block="""  if CONDITION:
   FINAL
   send({'method':'turn/completed','params':{'threadId':'synthetic-thread','turn':{'id':turn,'status':'failed','error':{'codexErrorInfo':INFO,'message':'Synthetic typed service error'}}}})
   continue
""".replace('CONDITION','True' if always else 'n==1').replace('INFO',repr(info)).replace('FINAL',
        "send({'method':'item/completed','params':{'item':{'type':'agentMessage','phase':'final_answer','text':'already handed off'}}})" if final else 'pass')
    script=script.replace("  send({'method':'item/completed'",block+"  send({'method':'item/completed'")
    path=tmp_path/'synthetic_server.py';path.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(path),str(tmp_path/'counter')])
    waits=[];monkeypatch.setattr(workspace_session.time,'sleep',lambda delay:waits.append(delay))
    return w,waits


def test_settled_service_failure_resumes_same_thread_and_retains_job_and_usage(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch)
    # The job fixture has no actual simulator. Recovery must not invoke launch.
    monkeypatch.setattr(type(w),'running',lambda self:['job-existing'])
    monkeypatch.setattr(type(w),'poll',lambda *args:dict(status='RUNNING'))
    result=Session(w.root).run_task(seconds=10)
    assert result['status']=='AGENT_TASK_COMPLETE' and len(result['turns'])==2
    first,last=result['turns']
    assert first['thread_id']==last['thread_id']=='synthetic-thread' and last['resumed']
    assert waits==[15] and result['unknown_token_reserve']==99890 and not result['usage_complete']
    assert result['usage']['total_tokens']==220 and not result['scene_accepted']
    receipt=result['service_recoveries'][0]
    assert receipt['code']=='httpConnectionFailed' and receipt['active_jobs']==['job-existing']
    assert not receipt['candidate_edited'] and not receipt['usage_refunded']
    request=json.loads((w.owner/'turns/turn_0002/request.json').read_text())
    assert request['prior_unknown_token_reserve']==99890
    assert 'job-existing' in request['message'] and 'Do not restart completed work' in request['message']
    assert not (w.work/'driver.py').exists()


def test_retries_bounded_across_task_invocations_not_reset(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch,always=True)
    first=Session(w.root).run_task(seconds=10)
    assert first['status']=='AGENT_TASK_INCOMPLETE' and len(first['turns'])==3
    assert waits==[15,30] and first['error']=='bounded model service recovery exhausted'
    second=Session(w.root).run_task('Explicit owner continuation',seconds=10)
    assert len(second['turns'])==1 and not second['service_recoveries'] and waits==[15,30]
    assert len(list((w.owner/'service_recovery').glob('retry_*.json')))==2


@pytest.mark.parametrize('info', ['unauthorized','usageLimitExceeded','rateLimitExceeded','badRequest',
    'other',{'httpConnectionFailed':{'httpStatusCode':401}},
    {'httpConnectionFailed':{'httpStatusCode':429}}, {'httpConnectionFailed':{}},
    {'httpConnectionFailed':{'httpStatusCode':True}},
    {'unknown':{'httpStatusCode':503}}])
def test_nontransient_or_unreviewed_protocol_does_not_retry(tmp_path,monkeypatch,info):
    w,waits=service_fixture(tmp_path,monkeypatch,info=info)
    result=Session(w.root).run_task(seconds=10)
    assert len(result['turns'])==1 and not waits and not result['service_recoveries']


@pytest.mark.parametrize('info',['serverOverloaded','internalServerError',
    {'responseStreamConnectionFailed':{'httpStatusCode':503}},
    {'responseStreamDisconnected':{'httpStatusCode':None}}])
def test_reviewed_typed_transient_codes(info):
    assert transient_code(info) is not None


def test_no_retry_after_final_answer(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch,final=True)
    result=Session(w.root).run_task(seconds=10)
    assert len(result['turns'])==1 and not waits


def test_unknown_tail_in_strict_policy_is_never_refunded(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch,policy='observed_session')
    result=Session(w.root).run_task(seconds=10)
    assert len(result['turns'])==1 and result['status']=='AGENT_TASK_INCOMPLETE'
    assert result['unknown_token_reserve']==99890 and result['usage']['total_tokens']==110
    assert 'unknown-tail' in result['error']


def test_unresolved_job_stops_recovery(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch)
    monkeypatch.setattr(type(w),'running',lambda self:['unknown'])
    monkeypatch.setattr(type(w),'poll',lambda *args:dict(status='UNRESOLVED_SUPERVISOR_EXIT'))
    result=Session(w.root).run_task(seconds=10)
    assert len(result['turns'])==1 and not waits


def test_backoff_requires_available_time_budget(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch,max_seconds=20)
    result=Session(w.root).run_task(seconds=10)
    assert len(result['turns'])==1 and not waits and 'time grant' in result['error']


def test_modified_event_or_result_cannot_authorize_retry(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch)
    session=Session(w.root);value=session.turn(seconds=10)
    assert verified_failure(w.owner,value,session.config)['code']=='httpConnectionFailed'
    changed=dict(value,thread_id='foreign')
    with pytest.raises(ValueError,match='identity mismatch'):
        verified_failure(w.owner,changed,session.config)
    events=w.owner/'turns/turn_0001/events.jsonl'
    events.write_text(events.read_text()+'{}\n')
    with pytest.raises(ValueError,match='identity mismatch'):
        verified_failure(w.owner,value,session.config)


def test_foreign_notification_cannot_authorize_retry(tmp_path,monkeypatch):
    w,waits=service_fixture(tmp_path,monkeypatch)
    path=tmp_path/'synthetic_server.py'
    path.write_text(path.read_text().replace("'threadId':'synthetic-thread','turn':", "'threadId':'foreign','turn':"))
    result=Session(w.root).run_task(seconds=10)
    assert len(result['turns'])==1 and not waits and 'foreign turn' in result['error']
