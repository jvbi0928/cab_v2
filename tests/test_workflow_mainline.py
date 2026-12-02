"""Mainline/return-point enforcement fixtures, never autonomous scene evidence."""
import json
from types import SimpleNamespace
import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent import workflow_state as flow


def intent(role='component',stage='PREPARING'):
    return dict(stage=stage,role=role,purpose='Measure the requested initial geometry',
        obligation_ids=['task:goal'],question='Are units and origin consistent?',expected_result='Measured coordinate summary',
        exit_condition='Summary or explicit missing capability',return_stage='PREPARING',
        operation_budget=1,related_job=None,repeat_reason=None)


def propose(w,row,name='intent.json'):
    immutable_json(w.work/name,row)
    return flow.plan(w,'work/'+name)


def finish(w,name='return.json'):
    immutable_json(w.work/name,dict(outcome='Measurement finished',evidence='Retained job receipt',next_action='Build the target driver'))
    return flow.return_to_mainline(w,'work/'+name)


def test_no_execution_without_mainline_or_nested_research(tmp_path):
    w=create(tmp_path/'w','Original user task',mainline=True)
    with pytest.raises(ValueError,match='mainline'):w.start_job(['python3','a.py'],1)
    assert not w.jobs()
    propose(w,intent())
    with pytest.raises(ValueError,match='nested'):propose(w,intent(),'another.json')
    assert flow.summary(Workspace(w.root))['task_id']==flow.summary(w)['task_id']
    assert flow.state(w)['request']=='Original user task'


@pytest.mark.parametrize('change',[
    lambda i:i.update(obligation_ids=['new:other_scene']),
    lambda i:i.update(stage='CLOSED'),lambda i:i.update(role='target'),
    lambda i:i.update(operation_budget=999),lambda i:i.update(return_stage='unrelated'),
    lambda i:i.update(stage='PACKAGING'),
])
def test_goal_stage_and_subtask_budget_are_not_agent_redefinable(tmp_path,change):
    w=create(tmp_path/'w','one task',mainline=True);row=intent();change(row)
    with pytest.raises(ValueError):propose(w,row)
    assert flow.state(w)['active_intent'] is None


def test_full_task_can_link_all_known_obligations_without_arbitrary_twelve_id_limit(tmp_path):
    source=tmp_path/'task';source.mkdir()
    immutable_json(source/'requirements.json',{'field_'+str(i):i for i in range(18)})
    w=create(tmp_path/'w','One task with many existing conditions',sources={'task':str(source)},mainline=True)
    known=flow.summary(w)['obligation_ids']
    result=flow.plan(w,dict(role='target',purpose='Execute all required conditions',obligation_ids=known))
    assert len(result['active_intent']['obligation_ids'])==19
    assert not w.jobs() and not result['relevance_certified']


@pytest.mark.parametrize('ids,code,rule',[
    (['task:goal','task:goal'],'INVALID_PROPOSAL_STRUCTURE','uniqueItems'),
    (['new:unrelated'],'UNKNOWN_TASK_OBLIGATION',None),([], 'INVALID_PROPOSAL_STRUCTURE','minItems'),
])
def test_obligation_errors_report_actual_reason_without_closing_current_intent(tmp_path,ids,code,rule):
    w=create(tmp_path/'w','one goal',mainline=True)
    with pytest.raises(ValueError) as exc:flow.plan(w,dict(role='component',purpose='Measure geometry',obligation_ids=ids))
    assert exc.value.tool_help['code']==code and flow.state(w)['active_intent'] is None
    if rule:
        assert exc.value.tool_help['field']=='document.obligation_ids'
        assert exc.value.tool_help['errors'][0]['rule']==rule


def test_target_diagnostic_identity_and_return_point_survive_restart(tmp_path):
    w=create(tmp_path/'w','one task',mainline=True)
    propose(w,intent('target','READY'))
    binding=flow.authorize_execution(w,'native','f'*64)
    f=w.owner/'jobs/job_0001';f.mkdir();immutable_json(f/'spec.json',dict(kind='native',seconds=1))
    flow.execution_started(w,'job_0001',binding)
    with pytest.raises(ValueError,match='settled'):finish(w)
    immutable_json(f/'job_result.json',dict(status='COMPLETE'))
    flow.execution_settled(w,'job_0001');finish(w,'return2.json')
    diagnostic=intent('diagnostic','EVALUATING');diagnostic['related_job']='job_0001'
    propose(w,diagnostic,'diagnostic.json')
    binding=flow.authorize_execution(w,'native','a'*64)
    flow.execution_started(w,'job_0002',binding)
    restored=flow.state(Workspace(w.root))
    assert restored['selected_target']=='job_0001' and restored['job_roles']['job_0002']=='diagnostic'
    assert restored['active_intent']['executions']==1
    with pytest.raises(ValueError,match='exhausted'):flow.authorize_execution(w,'native','b'*64)


def test_same_failed_execution_needs_explicit_reason_and_role_matches_kind(tmp_path):
    w=create(tmp_path/'w','one task',mainline=True)
    f=w.owner/'jobs/job_0001';f.mkdir()
    immutable_json(f/'spec.json',dict(kind='exploratory',seconds=1,execution_fingerprint='a'*64))
    immutable_json(f/'job_result.json',dict(status='PROCESS_FAILED'))
    propose(w,intent())
    with pytest.raises(ValueError,match='unchanged failed'):flow.authorize_execution(w,'exploratory','a'*64)
    with pytest.raises(ValueError,match='role'):flow.authorize_execution(w,'native','b'*64)
    finish(w)
    row=intent();row['repeat_reason']='Infrastructure was repaired; this is an explicitly recorded retry.'
    propose(w,row,'retry.json')
    assert flow.authorize_execution(w,'exploratory','a'*64)['repeated_jobs']==['job_0001']


def test_broker_uses_mainline_for_real_job_submission(tmp_path,monkeypatch):
    from clothbenchagent import agent_workspace
    w=create(tmp_path/'w','one task',mainline=True);propose(w,intent())
    launches=[]
    def popen(argv,**kwargs):launches.append(argv);return SimpleNamespace(pid=99999999)
    monkeypatch.setattr(agent_workspace.subprocess,'Popen',popen)
    result=w.start_job(['python3','candidate.py'],1)
    assert len(launches)==1 and result['role']=='component'
    assert flow.state(w)['job_roles'][result['job']]=='component'


def test_wait_performs_many_supervisor_checks_without_many_tool_calls(tmp_path,monkeypatch):
    from clothbenchagent import workflow_scheduler
    w=create(tmp_path/'w','one task',mainline=True)
    f=w.owner/'jobs/job_0001';f.mkdir();immutable_json(f/'spec.json',dict(kind='exploratory',seconds=60))
    polls=[]
    def poll(job,offset,wait_seconds=0,until='output'):
        polls.append(job)
        if len(polls)==4:immutable_json(f/'job_result.json',dict(status='COMPLETE'))
        return dict(job=job,status='FINISHED' if len(polls)==4 else 'RUNNING',next_offset=offset+1)
    monkeypatch.setattr(w,'poll',poll)
    result=w.dispatch('one-model-request',dict(op='await_job',job='job_0001'))
    assert result['success'] and len(polls)==4
    assert len(list((w.owner/'tools').iterdir()))==1
    assert w.dispatch('one-model-request',dict(op='await_job',job='job_0001'))==result
    assert len(polls)==4


def test_completed_target_checks_are_generated_once_and_readable(tmp_path,monkeypatch):
    from clothbenchagent import workspace_scene,workflow_scheduler
    source=tmp_path/'task';source.mkdir();immutable_json(source/'requirements.json',{'synthetic':True})
    w=create(tmp_path/'w','one task',sources={'task':str(source)},mainline=True)
    f=w.owner/'jobs/job_0001';f.mkdir()
    immutable_json(f/'spec.json',dict(kind='native',seconds=1,mainline={'role':'target'}))
    immutable_json(f/'job_result.json',dict(status='PROCESS_FAILED'))
    first=workflow_scheduler.settled_checks(w,'job_0001')
    assert workflow_scheduler.settled_checks(w,'job_0001')==first
    assert len(list((w.owner/'postprocess/check_job_0001').glob('attempt_*')))==1
    assert (w.root/first['report']).is_file() and first['scene_accepted'] is False


def test_session_pending_wait_reply_does_not_consume_active_model_timeout(tmp_path,monkeypatch):
    """Only model-idle wait time is free; active acknowledgement stays charged."""
    import time
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_session import configure,Session
    w=create(tmp_path/'w','Complete this original task',mainline=True)
    auth=tmp_path/'test_auth.json';auth.write_text('{}')
    monkeypatch.setattr(workspace_session,'OWNER_HANDOFF',dict(workspace_session.OWNER_HANDOFF,yield_after_seconds=.05))
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=1000000,token_policy='observed_session')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='exploratory',seconds=30))
    calls=[]
    def poll(self,job,offset,wait_seconds=0,until='output'):
        time.sleep(.4);calls.append(job)
        if len(calls)==4:immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
        return dict(status='FINISHED' if len(calls)==4 else 'RUNNING',next_offset=0)
    monkeypatch.setattr(Workspace,'poll',poll)
    block="""  if n==1:
   send({'id':900,'method':'item/tool/call','params':{'threadId':'synthetic-thread','turnId':turn,'tool':'workspace','callId':'wait-one','arguments':{'op':'await_job','job':'job_0001'}}})
   reply=json.loads(sys.stdin.readline())
   assert reply['id']==900 and reply['result']['success']
   assert json.loads(reply['result']['contentItems'][0]['text'])['control']=='OWNER_TOOL_PENDING'
"""
    script=FAKE_SERVER.replace("  send({'method':'item/completed'",block+"  send({'method':'item/completed'")
    script=script.replace("'inputTokens':100", "'inputTokens':100*n").replace("'totalTokens':110", "'totalTokens':100*n+10")
    server=tmp_path/'server.py';server.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    result=Session(w.root).turn(seconds=1)
    assert result['status']=='AGENT_TURN_COMPLETE',result
    assert result['owner_wait_seconds']>=1.3 and result['author_active_seconds']<1
    assert result['provider_turns']==2 and result['charged_seconds']>=result['owner_wait_seconds']
    assert result['tool_calls']==1 and len(calls)==4
    assert result['interrupted'] is None and result['scene_accepted'] is False
