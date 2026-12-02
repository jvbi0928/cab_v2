"""Lifecycle failure injection, not evidence of a real model solving a scene."""
import fcntl
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workflow_mainline import intent,propose
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workflow_state as flow
from clothbenchagent import workflow_scheduler as scheduler
from clothbenchagent.workspace_finalization import close_report


def job(w,name='job_0001',role='target',terminal=True,kind='exploratory'):
    if flow.state(w)['active_intent'] is None:propose(w,intent('target','READY'))
    folder=w.owner/'jobs'/name;folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind=kind,seconds=2,mainline=dict(role=role)))
    binding=dict(intent_id=flow.state(w)['active_intent']['intent_id'],role=role)
    flow.execution_started(w,name,binding)
    if terminal:immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    return folder


def scene_report(w,handoff=True,selected=True):
    immutable_json(w.owner/'scene_result.json',dict(status='TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED',
        selected_job='job_0001' if selected else None,internal_task_complete=handoff))
    folder=w.owner/'scene_checks/job_0001';folder.mkdir(parents=True)
    immutable_json(folder/'scene_check.json',dict(job='job_0001',status='TARGET_BINDING_VERIFIED',
        diagnostic_status='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS'))


def test_tool_reserve_stays_inside_total_grant_and_cannot_run_scripts(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True,limits={'max_tool_calls':20})
    for i in range(16):assert w.dispatch(str(i),dict(op='workflow_status'))['success']
    result=w.dispatch('new-job',dict(op='exec',argv=['python3','other.py'],seconds=1))
    assert not result['success'] and not w.jobs()
    assert flow.state(w)['finalization_reason']
    assert w.dispatch('handoff',dict(op='write',path='work/handoff.md',content='Incomplete; no target executed.',expected_sha256=None))['success']
    assert w.dispatch('read',dict(op='read',path='work/handoff.md'))['success']
    assert not w.dispatch('hidden-code',dict(op='write',path='work/other.py',content='print(1)',expected_sha256=None))['success']
    with pytest.raises(ValueError,match='tool budget'):w.dispatch('21',dict(op='workflow_status'))
    assert len(list((w.owner/'tools').iterdir()))==20


def test_incomplete_author_cannot_prevent_owner_closure_or_become_success(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True,limits={'max_tool_calls':1})
    job(w);scene_report(w,handoff=False)
    w.dispatch('last',dict(op='workflow_status'))
    result=close_report(w)
    assert result['stage']=='CLOSED' and not result['agent_handoff_complete']
    assert 'agent_handoff' in result['unmet_obligations'] and not result['scene_accepted']
    assert flow.state(Workspace(w.root))['completion']['target_status']=='TARGET_BINDING_VERIFIED'
    assert close_report(w)==result


def test_regular_reads_announce_handoff_without_resetting_or_spending_extra_tools(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True,limits={'max_tool_calls':20})
    (w.work/'notes.md').write_text('Known facts; no simulation acceptance.')
    for i in range(20):
        result=w.dispatch(str(i),dict(op='read',path='work/notes.md'))
        assert result['success']
        controls=[json.loads(x['text'])['owner_workflow_control'] for x in result['contentItems']
            if x['type']=='inputText' and 'owner_workflow_control' in x['text']]
        if i>=11:
            assert len(controls)==1 and controls[0]['tool_budget']['total_remaining']==19-i
            assert not controls[0]['budget_extended']
        if i>=15:assert controls[0]['finalization_reason']
        if i==19:assert 'no further tool calls' in controls[0]['instruction']
        assert w.dispatch(str(i),dict(op='read',path='work/notes.md'))==result
    assert len(list((w.owner/'tools').iterdir()))==20
    with pytest.raises(ValueError,match='tool budget'):w.dispatch('over',dict(op='read',path='work/notes.md'))


def test_delivery_failure_does_not_change_native_or_agent_status(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);folder=job(w);scene_report(w)
    identity=file_digest(folder/'job_result.json')
    assert close_report(w,True)['stage']=='PACKAGING'
    result=close_report(w,True,dict(status='DELIVERY_FAILED',error='encoder failure'))
    assert result['stage']=='CLOSED' and result['agent_handoff_complete']
    assert result['target_status']=='TARGET_BINDING_VERIFIED' and result['unmet_obligations']==['playback_delivery']
    assert file_digest(folder/'job_result.json')==identity and not result['physics_certified']


@pytest.mark.parametrize('change',['none','no_delivery_form','no_delivery','stale_report','no_handoff','rejected','incomplete_author','wrong_target'])
def test_checked_author_handoff_does_not_reopen_an_already_packaged_review(tmp_path,change):
    from clothbenchagent.workspace_finalization import authoring_stop_reason
    w=create(tmp_path/'w','Synthetic lifecycle, not physical proof',mainline=True)
    job(w,kind='native');flow.execution_settled(w,'job_0001')
    flow.return_to_mainline(w,dict(outcome='Native job settled',next_action='Review then deliver retained warnings'))
    if change!='no_delivery_form':
        flow.plan(w,dict(role='delivery',purpose='Package check results with unresolved warnings'))
        flow.return_to_mainline(w,dict(outcome='Warnings retained, not a pass',next_action='Owner delivery'))
    else:
        flow.plan(w,dict(role='analysis',purpose='Read the actual check before handoff',return_stage='PACKAGING'))
        flow.return_to_mainline(w,dict(outcome='Current warnings retained in handoff',next_action='Owner delivery'))
    check=w.owner/'scene_checks/job_0001/scene_check.json';check.parent.mkdir(parents=True)
    immutable_json(check,dict(job='job_0001',status='BINDING_REJECTED' if change=='rejected' else 'TARGET_BINDING_VERIFIED',
        diagnostic_status='REVIEW_REQUIRED',issues=[],flags=[{'kind':'unresolved_warning'}]))
    check_sha=file_digest(check)
    if change!='no_handoff':(w.work/'handoff.md').write_text('Not physics-certified. Retain the warning and render actual states.')
    if change!='no_delivery':
        tool=w.owner/'tools'/'read-check';tool.mkdir()
        immutable_json(tool/'request.json',dict(arguments=dict(op='checks',job='job_0001')))
        immutable_json(tool/'result.json',dict(success=True,contentItems=[dict(type='inputText',text=json.dumps(dict(
            job='job_0001',report_sha256='f'*64 if change=='stale_report' else check_sha)))]))
    task=dict(status='INTERRUPTED' if change=='incomplete_author' else 'AGENT_TASK_COMPLETE')
    selected='job_0002' if change=='wrong_target' else 'job_0001'
    reason=authoring_stop_reason(w,task,selected)
    assert bool(reason)==(change in ('none','no_delivery_form'))
    assert file_digest(check)==check_sha and load(check)['diagnostic_status']=='REVIEW_REQUIRED'
    assert len(w.jobs())==1 and flow.state(w)['stage']=='PACKAGING'


def test_unresolved_delivery_service_cannot_be_closed_as_finished(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);job(w);scene_report(w)
    (w.owner/'postprocess/delivery_job_0001/attempt_0001').mkdir(parents=True)
    result=close_report(w,True,dict(status='DELIVERY_FAILED',service_state='SERVICE_UNRESOLVED'))
    assert result['stage']=='PAUSED' and 'unresolved_postprocess' in result['unmet_obligations']
    assert result['active_or_unresolved_postprocess']==['delivery_job_0001']


@pytest.mark.parametrize('change',['none','one_remaining','infrastructure','missing_evidence','wrong_job','incomplete_author','accepted_target','active_job'])
def test_exhausted_failed_short_candidates_end_outer_authoring_not_owner_checks(tmp_path,monkeypatch,change):
    from tests.test_workspace_short_run import workspace
    from clothbenchagent.workspace_finalization import authoring_stop_reason
    w,key=workspace(tmp_path,monkeypatch)
    count=3 if change=='one_remaining' else 4
    for i in range(count):
        folder=w.owner/'jobs'/('job_%04d'%(i+1));folder.mkdir()
        immutable_json(folder/'spec.json',dict(kind='native',short_run={'plan_id':key},mainline={'role':'target'}))
        immutable_json(folder/'job_result.json',dict(status='PROCESS_FAILED',
            failure_scope='infrastructure' if change=='infrastructure' and i==0 else 'candidate'))
    selected=folder.name
    flow.execution_started(w,selected,dict(intent_id=flow.state(w)['active_intent']['intent_id'],role='target'))
    check=w.owner/'scene_checks'/selected/'scene_check.json';check.parent.mkdir(parents=True)
    immutable_json(check,dict(job='job_9999' if change=='wrong_job' else selected,
        status='EVIDENCE_UNAVAILABLE_OR_REJECTED' if change=='missing_evidence' else 'BINDING_REJECTED',
        failure_scope='evidence_verification' if change=='missing_evidence' else 'candidate',
        candidate_violation_established=change!='missing_evidence'))
    if change=='active_job':(w.owner/'jobs/job_9999').mkdir()
    before=file_digest(check)
    reason=authoring_stop_reason(w,dict(status='INTERRUPTED' if change=='incomplete_author' else 'AGENT_TASK_COMPLETE'),
        selected if change=='accepted_target' else None)
    assert bool(reason)==(change=='none')
    assert file_digest(check)==before  # No reclassification or ledger reset.


def test_unresolved_job_cannot_be_closed_or_replaced_by_diagnostic(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);job(w);job(w,'job_0002','diagnostic',terminal=False)
    scene_report(w)
    result=close_report(w)
    assert result['stage']=='PAUSED' and result['selected_target']=='job_0001'
    assert result['active_or_unresolved_jobs']==['job_0002']


def test_report_cannot_select_a_different_job_than_mainline(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);job(w);scene_report(w)
    job(w,'job_0002','target')
    with pytest.raises(ValueError,match='target differs'):close_report(w)


def test_pending_wait_resumes_same_call_no_new_job_or_tool_charge(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);folder=job(w)
    args=dict(op='await_job',job=folder.name);call=w.owner/'tools'/digest('lost-wait');call.mkdir()
    immutable_json(call/'request.json',dict(call_id='lost-wait',arguments=args))
    restored=Workspace(w.root)
    assert restored.reconcile_waits()==[dict(call_id='lost-wait',success=True)]
    assert len(w.jobs())==1 and len(list((w.owner/'tools').iterdir()))==1
    result=restored.dispatch('lost-wait',args)
    assert result==load(call/'result.json') and flow.state(w)['stage']=='EVALUATING'
    assert load(folder/'terminal_processed.json')['model_calls']==0


def test_active_wait_lease_cannot_be_stolen(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);job(w)
    args=dict(op='await_job',job='job_0001');call=w.owner/'tools'/digest('wait');call.mkdir()
    immutable_json(call/'request.json',dict(call_id='wait',arguments=args))
    with (call/'wait.lock').open('a+b') as lease:
        fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(ValueError,match='active client'):w.dispatch('wait',args)
        assert not (call/'result.json').exists()
    assert w.dispatch('wait',args)['success']


def test_terminal_event_is_idempotent_and_binds_receipt(tmp_path):
    w=create(tmp_path/'w','one goal',mainline=True);folder=job(w)
    first=scheduler.consume_terminal(w,folder.name)
    assert scheduler.consume_terminal(Workspace(w.root),folder.name)==first
    assert not list((w.owner/'tools').iterdir())
    (folder/'job_result.json').write_text('{"status":"FORGED"}')
    with pytest.raises(ValueError,match='binding changed'):scheduler.consume_terminal(w,folder.name)


def test_terminal_checker_real_subprocess_no_model(tmp_path):
    """Actual worker invocation; deliberately no native simulation in this fixture."""
    source=tmp_path/'task';source.mkdir();immutable_json(source/'requirements.json',dict(synthetic=True))
    w=create(tmp_path/'w','one goal',mainline=True,sources={'task':str(source)});folder=job(w,kind='native')
    scheduler.supervise_terminal(w,folder.name)
    receipt=load(folder/'terminal_service/receipt.json')
    assert receipt['completed']
    attempt=w.owner/'postprocess/check_job_0001/attempt_0001'
    assert load(attempt/'result.json')['process']['returncode']==0
    processed=load(folder/'terminal_processed.json')
    assert receipt['model_calls']==0 and processed['checks']['status']=='EVIDENCE_UNAVAILABLE_OR_REJECTED'
    assert (w.root/processed['checks']['report']).is_file()
    assert not list((w.owner/'tools').iterdir())
    assert flow.state(w)['stage']=='EVALUATING'


def test_failed_check_service_keeps_pending_event_and_original_result(tmp_path,monkeypatch):
    from clothbenchagent import workspace_postprocess
    source=tmp_path/'task';source.mkdir();immutable_json(source/'requirements.json',dict(synthetic=True))
    w=create(tmp_path/'w','one goal',mainline=True,sources={'task':str(source)});folder=job(w,kind='native')
    original=file_digest(folder/'job_result.json')
    real=workspace_postprocess.run
    monkeypatch.setattr(workspace_postprocess,'run',lambda *a,**k:dict(status='SERVICE_FAILED',service='synthetic'))
    scheduler.supervise_terminal(w,folder.name)
    assert (folder/'terminal_event.json').exists() and not (folder/'terminal_processed.json').exists()
    assert file_digest(folder/'job_result.json')==original
    monkeypatch.setattr(workspace_postprocess,'run',real)
    assert scheduler.consume_terminal(w,folder.name)['status']=='PROCESSED'


def test_target_cancellation_keeps_typed_evidence_without_certifying_stop_reason(tmp_path):
    from clothbenchagent.workspace_progress import request_cancel
    w=create(tmp_path/'w','one goal',mainline=True);folder=job(w,terminal=False)
    for category in (None,'slow','user_stop','resource_limit'):
        with pytest.raises(ValueError,match='cancellation requires'):
            request_cancel(w,folder.name,'Still running',category,[])
    assert not (folder/'cancel_request.json').exists()
    p=w.root/'evidence/measured.json';immutable_json(p,dict(job=folder.name,error='invalid coordinate'))
    ref=dict(path='evidence/measured.json',sha256=file_digest(p))
    result=request_cancel(w,folder.name,'Measured invalid coordinates','execution_error',[ref])
    assert result['status']=='CONCERN_RECORDED_CONTINUE_TARGET'
    assert not (folder/'cancel_request.json').exists()
    saved=load(w.root/result['concern'])
    assert saved['evidence']==[ref] and not saved['justification_certified']
    other=request_cancel(w,folder.name,'Different explanation','execution_error',[ref])
    assert other['concern']!=result['concern']
    assert load(w.root/result['concern'])==saved  # A new concern never overwrites the first.


@pytest.mark.parametrize('location,sha', [('work/data.json',None),('evidence/data.json','a'*64)])
def test_cancel_cannot_use_mutable_or_mismatched_evidence(tmp_path,location,sha):
    from clothbenchagent.workspace_progress import request_cancel
    w=create(tmp_path/'w','one goal',mainline=True);job(w,terminal=False)
    p=w.root/location;immutable_json(p,dict(error='fixture'))
    with pytest.raises(ValueError):request_cancel(w,'job_0001','Error','execution_error',
        [dict(path=location,sha256=sha or file_digest(p))])


def test_session_last_turn_is_reserved_same_thread_handoff(tmp_path,monkeypatch):
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_session import configure,Session
    w=create(tmp_path/'w','one goal',mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=1000000,max_turns=2,token_policy='observed_session')
    server=tmp_path/'server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    first=Session(w.root).turn(seconds=10)
    second=Session(w.root).turn('Complete the handoff.',seconds=10)
    assert first['phase']=='authoring' and second['phase']=='finalization'
    assert first['status']=='AGENT_TURN_COMPLETE'
    assert first['thread_id']==second['thread_id']
    assert second['status']=='AGENT_TURN_COMPLETE'
    # V4 authoring/closure share the same original grant; the reserved last
    # lifecycle turn still uses only what remains, never an added token grant.
    assert load(w.owner/'turns/turn_0001/request.json')['token_grant']==1000000
    with pytest.raises(ValueError,match='budget'):Session(w.root).turn('Again',10)
    assert flow.state(w)['finalization_reason']


def test_unknown_model_tail_preserved_but_reserved_handoff_can_still_run(tmp_path,monkeypatch):
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_session import configure,Session
    w=create(tmp_path/'w','one goal',mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    # Legacy frozen v3 keeps its partitioned post-interruption reserve. V4
    # closes in the current turn and does not promise a free unknown-tail retry.
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=1000000,max_turns=3,
        token_policy='observed_session',handoff_policy_version='minimal-handoff-v3')
    script=FAKE_SERVER.replace("  send({'method':'item/completed'", "  if n==1:continue\n  send({'method':'item/completed'")
    script+=" elif m=='turn/interrupt':\n  send({'id':i,'result':{}})\n  send({'method':'turn/completed','params':{'turn':{'id':turn,'status':'interrupted'}}})\n"
    server=tmp_path/'server.py';server.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    result=Session(w.root).run_task(seconds=1)
    assert result['status']=='AGENT_TASK_COMPLETE' and len(result['turns'])==2,result
    assert result['turns'][-1]['phase']=='finalization'
    assert result['turns'][0]['interrupted']=='wall_clock_limit'
    assert result['unknown_token_reserve']==979890 and result['usage']['total_tokens']==220
    assert not result['usage_complete'] and not result['scene_accepted']
    assert load(w.owner/'turns/turn_0002/request.json')['token_grant']==20000


def test_owner_wait_cost_does_not_spend_reserved_author_time(tmp_path,monkeypatch):
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_session import configure,Session
    w=create(tmp_path/'w','one goal',mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=1000000,max_seconds=20,max_turns=3,token_policy='observed_session')
    server=tmp_path/'server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    first=Session(w.root).turn(seconds=5)
    # Synthetic durable ledger: a long owner wait, not extra author time.
    ledger=w.owner/'turns/turn_0001/result.json';value=load(ledger)
    value.update(charged_seconds=103,owner_wait_seconds=100)
    ledger.write_text(json.dumps(value))
    second=Session(w.root).turn('Continue same task',seconds=5)
    assert second['status']=='AGENT_TURN_COMPLETE' and second['phase']=='authoring'
    assert load(ledger)['charged_seconds']==103


def test_context_reserve_covers_replayed_input_and_survives_compaction():
    from clothbenchagent.workspace_session import ObservedSessionBudget
    def counter(i,o):
        return dict(inputTokens=i,outputTokens=o,cachedInputTokens=0,reasoningOutputTokens=0,totalTokens=i+o)
    b=ObservedSessionBudget(23980000);b.start(12000)
    policy=dict(version='context-aware-handoff-v2',tokens=20000,model_responses=13)
    b.protect_handoff(policy,24000000)
    b.update(dict(total=counter(193303,2120),last=counter(193303,2120)))
    row=b.handoff_reservation()
    assert row['reserved_tokens']>=13*(193303+8192)>20000
    assert b.handoff_reason() is None
    # A smaller request is not permission to erase the retained larger context.
    b.update(dict(total=counter(193403,2130),last=counter(100,10)))
    saved=b.handoff_context()
    resumed=ObservedSessionBudget(23980000);resumed.start(9000)
    resumed.protect_handoff(policy,24000000,saved)
    assert resumed.handoff_context()['input_high_water']==193303
    assert resumed.handoff_reservation()['reserved_tokens']>=row['reserved_tokens']
    b.input=22000000
    assert b.reason() is None and b.handoff_reason()=='handoff_token_reserve'
    # Reservation is not an actual charge or a change to the original allowance.
    assert b.input==22000000 and b.allowance==23980000


def test_context_reserve_accounts_for_released_tool_growth_and_legacy_scope():
    from clothbenchagent.workspace_session import ObservedSessionBudget
    from tests.test_agent_workspace import counter
    b=ObservedSessionBudget(23980000);b.start(12000)
    b.protect_handoff(dict(version='context-aware-handoff-v2',tokens=20000,model_responses=13),24000000)
    b.update(dict(total=counter(193303),last=counter(193303)))
    before=b.handoff_reservation()['reserved_tokens'];b.released(64000)
    assert b.handoff_reservation()['reserved_tokens']>before
    legacy=ObservedSessionBudget(100000);legacy.start(1000)
    legacy.protect_handoff(dict(tokens=20000),120000,b.handoff_context())
    assert legacy.handoff_reservation() is None and legacy.handoff_reason() is None


def test_large_context_enters_same_thread_handoff_before_observed_limit(tmp_path,monkeypatch):
    """Real protocol subprocess, synthetic usage: never an autonomous scene pass."""
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_session import configure,Session
    w=create(tmp_path/'w','one goal',mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=24000000,
        max_turns=4,token_policy='observed_development',handoff_policy_version='context-aware-handoff-v2')
    old="  send({'method':'thread/tokenUsage/updated','params':{'threadId':'synthetic-thread','turnId':turn,'tokenUsage':{'total':total,'last':last}}})"
    burst="""  for k in range(1,110 if n==1 else 2):
   last={'inputTokens':193303,'outputTokens':2120,'cachedInputTokens':190000,'reasoningOutputTokens':0,'totalTokens':195423}
   total={key:value*k for key,value in last.items()}
   send({'method':'thread/tokenUsage/updated','params':{'threadId':'synthetic-thread','turnId':turn,'tokenUsage':{'total':total,'last':last}}})
  if n==1:continue"""
    script=FAKE_SERVER.replace(old,burst)
    script+=" elif m=='turn/interrupt':\n  send({'id':i,'result':{}})\n  send({'method':'turn/completed','params':{'turn':{'id':turn,'status':'interrupted'}}})\n"
    server=tmp_path/'server.py';server.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    result=Session(w.root).run_task(seconds=10)
    assert result['status']=='AGENT_TASK_COMPLETE' and len(result['turns'])==2,result
    first,last=result['turns']
    assert first['interrupted']=='handoff_token_reserve' and last['phase']=='finalization'
    assert first['thread_id']==last['thread_id']=='synthetic-thread'
    assert first['handoff_reservation']['reserved_tokens']>2500000
    assert result['usage']['total_tokens']==195423*110<24000000
    assert not result['usage_complete'] and result['unknown_token_reserve']>0
    assert not result['scene_accepted'] and not (w.work/'driver.py').exists()
    assert load(w.owner/'session_state.json')['handoff_context']['input_high_water']==193303


def test_retained_context_selects_handoff_before_launching_another_author_turn(tmp_path,monkeypatch):
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_session import configure,Session
    w=create(tmp_path/'w','one goal',mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=24000000,
        max_turns=4,token_policy='observed_development',handoff_policy_version='context-aware-handoff-v2')
    server=tmp_path/'server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    first=Session(w.root).turn(seconds=10)
    assert first['status']=='AGENT_TURN_COMPLETE'
    # A synthetic recovered ledger, not a rewrite of any real experiment.
    path=w.owner/'session_state.json';prior=load(path)
    prior['usage'].update(input_tokens=22000000,output_tokens=0,total_tokens=22000000)
    prior['handoff_context']=dict(input_high_water=193303,output_high_water=2120)
    path.write_text(json.dumps(prior))
    second=Session(w.root).turn('Resume the same original task.',seconds=10)
    assert second['phase']=='finalization' and second['status']=='AGENT_TURN_COMPLETE'
    assert len(list((w.owner/'turns').iterdir()))==2
    assert (tmp_path/'counter').read_text()=='2'
    assert second['thread_id']==first['thread_id']
    assert load(w.owner/'turns/turn_0002/request.json')['token_grant']==2000000


def test_new_failed_repair_never_renders_previous_target(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent import workspace_session,workspace_scene
    w=create(tmp_path/'w','one goal',mainline=True);calls=[]
    def task(*a,**k):
        calls.append(1);name='job_%04d'%len(calls);job(w,name,kind='native')
        return dict(status='AGENT_TASK_COMPLETE' if len(calls)==1 else 'AGENT_TASK_INCOMPLETE',
            usage={},usage_complete=len(calls)==1,unknown_token_reserve=0,thread_id='synthetic')
    def check(w,req,name,path):
        path.mkdir(parents=True)
        value=dict(job=name,status='TARGET_BINDING_VERIFIED' if name=='job_0001' else 'EVIDENCE_UNAVAILABLE_OR_REJECTED',
            requirements_digest=digest(req),diagnostic_status='REVIEW_REQUIRED',scene_accepted=False)
        immutable_json(path/'scene_check.json',value);return value
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=task))
    monkeypatch.setattr(workspace_scene,'check_job',check)
    def service(work,kind,name,req,**kwargs):
        check(work,req,name,work.owner/'scene_checks'/name)
        return dict(status='SERVICE_COMPLETE')
    monkeypatch.setattr('clothbenchagent.workspace_postprocess.run',service)
    monkeypatch.setattr(workspace_scene,'retained_check',lambda work,req,name:
        load(work.owner/'scene_checks'/name/'scene_check.json'))
    result=workspace_scene.execute(w,{},attempts=2,delivery_required=True)
    assert len(calls)==2 and result['status']=='TARGET_CHECK_UNAVAILABLE' and not result.get('selected_job')
    closed=flow.state(w)['completion']
    assert closed['selected_target']=='job_0002' and closed['target_status']=='EVIDENCE_UNAVAILABLE_OR_REJECTED'
    assert closed['delivery_status']=='UNAVAILABLE_NO_VERIFIED_TARGET' and not closed['agent_handoff_complete']


def test_supervised_diagnostic_cancellation_retains_real_process_exit_receipt(tmp_path):
    """Real disposable process, no model or solver; typed cancellation path."""
    from clothbenchagent.process_receipt import run_process,read_process_receipt
    from clothbenchagent.workspace_progress import request_cancel,check_cancel
    w=create(tmp_path/'w','one goal',mainline=True);folder=job(w,terminal=False,role='diagnostic')
    evidence=w.root/'evidence/error.json';immutable_json(evidence,dict(error='synthetic fixture'))
    request_cancel(w,folder.name,'Injected execution error','execution_error',
        [dict(path='evidence/error.json',sha256=file_digest(evidence))])
    out=folder/'process';out.mkdir()
    argv=['/usr/bin/python3','-c','import time; time.sleep(30)']
    env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}
    result=run_process(argv,w.work,env,5,out,monitor=lambda:check_cancel(w,folder))
    assert result['returncode']!=0 and not result['timed_out']
    assert result['stop_category']=='agent_requested_cancellation'
    assert 'AGENT_REQUESTED_CANCEL' in result['monitor_error']
    assert (out/'process_result.json').is_file()
    read_process_receipt(out,argv,w.work,digest(env))
    assert not (folder/'job_result.json').exists()  # only the job supervisor may publish this
