"""Controller scheduling/failure injection, NOT autonomous simulation evidence."""
import json
import time
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from clothbenchagent import workspace_session as session
from clothbenchagent import workspace_tool_handoff as handoff
from clothbenchagent.contracts.scene_package import digest,immutable_json
from clothbenchagent.contracts.strict_io import load


def setup_peer(tmp_path,monkeypatch,case='complete',max_tokens=1000000,**config):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    session.configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=max_tokens,
                      token_policy='observed_development',**config)
    peer=Path(__file__).parent/'fixtures/workspace_handoff_peer.py'
    monkeypatch.setattr(session,'model_command',lambda *a:['/usr/bin/python3',str(peer),case])
    # Accelerated scheduling only, not an invented job completion.
    policy=dict(handoff.POLICY,yield_after_seconds=.05)
    client=session.Session(w.root);client.config['owner_tool_handoff']=policy
    from clothbenchagent.codex_monitor import write
    write(w.owner/'model_config.json',client.config)
    return w,client


def slow_dispatch(monkeypatch,client,fail=False):
    actual=client.workspace.dispatch;observed=[];calls=[]
    def dispatch(key,args):
        calls.append((key,args))
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            state=load(client.owner/'session_state.json')
            if state['usage']['input_tokens']>=125:
                observed.append(state['usage']['input_tokens']);break
            time.sleep(.01)
        # Keep this operation alive past the peer's handoff completion.
        time.sleep(.3)
        if fail:raise RuntimeError('synthetic tool worker failure')
        return actual(key,args)
    monkeypatch.setattr(client.workspace,'dispatch',dispatch)
    return calls,observed


def test_usage_drains_during_slow_tool_and_same_process_resumes_once(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,max_turns=1)
    calls,observed=slow_dispatch(monkeypatch,client)
    result=client.run_task(seconds=10)
    assert observed and observed[0]>=125
    assert result['status']=='AGENT_TASK_COMPLETE' and result['usage_complete']
    assert len(result['turns'])==1 and len(calls)==1
    turn=result['turns'][0]
    assert turn['provider_turns']==2 and len(turn['owner_handoffs'])==1
    assert turn['owner_wait_seconds']>.1
    assert turn['usage']['total_tokens']==270  # process total, NOT 160+270
    assert not turn['unknown_inflight_tail'] and turn['unknown_token_reserve']==0
    assert not w.jobs() and len(list((w.owner/'tools').iterdir()))==1
    records=[json.loads(s) for s in (w.owner/'turns/turn_0001/events.jsonl').read_text().splitlines()]
    start=next(i for i,r in enumerate(records) if r.get('event')=='OWNER_WAIT_STARTED')
    end=next(i for i,r in enumerate(records) if r.get('event')=='OWNER_WAIT_COMPLETED')
    assert not any(r.get('method') in ('item/tool/call','turn/started') or r.get('event')=='OWNER_RESUME_REQUESTED'
                   for r in records[start+1:end])
    receipt=next((w.root/'evidence/owner_handoffs').glob('*/result.json'))
    assert 'return x * 7' in load(receipt)['result']['contentItems'][0]['text']


def test_repeated_handoffs_keep_epoch_and_do_not_reset_grants(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'two_waits',max_turns=1)
    calls,_=slow_dispatch(monkeypatch,client)
    result=client.turn(seconds=10)
    assert result['status']=='AGENT_TURN_COMPLETE' and len(calls)==2
    assert result['provider_turns']==3 and result['usage']['total_tokens']==380
    assert len(result['owner_handoffs'])==2
    with pytest.raises(ValueError,match='budget'):client.turn('No additional author grant',seconds=10)


def test_disobedient_followups_never_execute_or_relaunch_jobs(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'ignore')
    calls,_=slow_dispatch(monkeypatch,client)
    value=client.run_task(seconds=10)
    assert value['status']=='AGENT_TASK_INCOMPLETE' and len(value['turns'])==1
    assert value['turns'][0]['interrupted']=='owner_handoff_not_yielded'
    assert len(calls)==1 and not w.jobs()
    assert not value['usage_complete'] and value['unknown_token_reserve']>0


def test_model_disconnect_does_not_kill_owner_tool_or_erase_usage(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'disconnect')
    calls,observed=slow_dispatch(monkeypatch,client)
    value=client.turn(seconds=10)
    assert value['status']=='AGENT_TURN_INCOMPLETE' and value['unknown_inflight_tail']
    assert value['usage']['total_tokens']==135 and observed and len(calls)==1
    assert len(list((w.owner/'tools').glob('*/result.json')))==1
    rows,paths=handoff.pending_feedback(w,'synthetic-thread')
    assert len(rows)==len(paths)==1 and rows[0]['success']


def test_worker_exception_not_forged_into_success(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch)
    calls,_=slow_dispatch(monkeypatch,client,fail=True)
    value=client.turn(seconds=10)
    assert value['status']=='AGENT_TURN_INCOMPLETE'
    assert 'synthetic tool worker failure' in value['error'] and len(calls)==1


def test_stop_line_received_while_tool_busy_not_after_it_returns(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,max_tokens=130)
    calls,observed=slow_dispatch(monkeypatch,client)
    value=client.turn(seconds=10)
    assert value['interrupted']=='observed_session_token_limit' and len(calls)==1 and observed
    records=[json.loads(s) for s in (w.owner/'turns/turn_0001/events.jsonl').read_text().splitlines()]
    stop=next(r for r in records if r.get('event')=='INTERRUPT_REQUESTED')
    assert stop['usage']['total_tokens']==135
    assert value['status']=='AGENT_TURN_INCOMPLETE' and value['unknown_inflight_tail']


def test_late_usage_drains_while_model_idle_before_resume(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'late_usage')
    slow_dispatch(monkeypatch,client)
    value=client.turn(seconds=10)
    assert value['status']=='AGENT_TURN_COMPLETE'
    records=[json.loads(s) for s in (w.owner/'turns/turn_0001/events.jsonl').read_text().splitlines()]
    begin=next(r for r in records if r.get('event')=='OWNER_WAIT_STARTED')
    end=next(r for r in records if r.get('event')=='OWNER_WAIT_COMPLETED')
    assert begin['usage']['total_tokens']==160 and end['usage']['total_tokens']==185
    assert value['usage']['total_tokens']==270


def test_missing_resumed_usage_is_unknown_not_free_or_complete(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'missing_resume_usage')
    slow_dispatch(monkeypatch,client)
    value=client.turn(seconds=10)
    assert value['status']=='AGENT_TURN_INCOMPLETE' and not value['usage_complete']
    assert value['unknown_inflight_tail'] and value['unknown_token_reserve']>0
    assert value['usage']['total_tokens']==160 and value['provider_turns']==2


def test_recovery_supplies_retained_result_without_reexecuting_call(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'disconnect')
    calls,_=slow_dispatch(monkeypatch,client)
    assert client.turn(seconds=10)['status']=='AGENT_TURN_INCOMPLETE'
    from tests.test_agent_workspace import FAKE_SERVER
    peer=tmp_path/'resume_peer.py'
    script=FAKE_SERVER.replace("  n+=1;counter.write_text(str(n));turn='synthetic-turn-'+str(n)",
        "  assert 'Owner wait completed' in r['params']['input'][0]['text']\n  n+=1;counter.write_text(str(n));turn='synthetic-turn-'+str(n)")
    peer.write_text(script)
    monkeypatch.setattr(session,'model_command',lambda *a:['/usr/bin/python3',str(peer),str(tmp_path/'counter')])
    value=client.turn('Resume original task',seconds=10)
    assert value['status']=='AGENT_TURN_COMPLETE' and value['resumed']
    assert len(calls)==1 and value['usage']['total_tokens']==245
    assert handoff.pending_feedback(w,'synthetic-thread')==([],[])
    assert len(list((w.owner/'turns').glob('*/handoff_*.consumed.json')))==1
    # A consumed marker cannot silently hide a different original operation.
    path=next(p for p in (w.owner/'turns').glob('*/handoff_*.json') if not p.name.endswith('.consumed.json'))
    binding=load(path);binding['arguments']['path']='source/example/changed.py'
    from clothbenchagent.codex_monitor import write
    write(path,binding)
    with pytest.raises(ValueError,match='consumption binding'):handoff.pending_feedback(w,'synthetic-thread')


def test_pending_non_idempotent_write_cannot_be_replayed(tmp_path):
    w=bench(tmp_path)
    args=dict(op='write',path='work/a',content='x',expected_sha256=None)
    binding=dict(call_id='lost-write',arguments=args,thread_id='thread',turn_id='turn')
    folder=w.owner/'tools'/digest(binding['call_id']);folder.mkdir()
    immutable_json(folder/'request.json',dict(call_id=binding['call_id'],arguments=args))
    with pytest.raises(ValueError,match='unsettled owner handoff'):handoff.feedback(w,binding)
    assert not (w.work/'a').exists()


def test_feedback_bounded_and_binds_original_result(tmp_path):
    w=bench(tmp_path);args=dict(op='read',path='source/example/api.py')
    key='retained';value=w.dispatch(key,args)
    binding=dict(call_id=key,arguments=args,thread_id='thread',turn_id='turn')
    row=handoff.feedback(w,binding,10)
    assert row['text_truncated'] and len(row['text'].encode())<=10
    assert load(w.root/row['result_path'])['result']==value
    assert handoff.feedback(w,binding,10)==row
    from clothbenchagent.codex_monitor import write
    write(w.owner/'tools'/digest(key)/'result.json',handoff.envelope(dict(changed=True)))
    with pytest.raises(ValueError,match='published owner handoff result changed'):handoff.feedback(w,binding)


def test_image_handoff_keeps_original_payload_in_native_input_shape(tmp_path):
    w=bench(tmp_path);args=dict(op='image',path='work/test.png');key='image-fixture'
    folder=w.owner/'tools'/digest(key);folder.mkdir()
    immutable_json(folder/'request.json',dict(call_id=key,arguments=args))
    url='data:image/png;base64,synthetic-not-an-actual-image'
    immutable_json(folder/'result.json',dict(success=True,contentItems=[
        dict(type='inputText',text='Synthetic protocol payload only'),dict(type='inputImage',imageUrl=url)]))
    row=handoff.feedback(w,dict(call_id=key,arguments=args,thread_id='thread',turn_id='turn'))
    inputs=handoff.resume_input([row])
    assert inputs[1:]==[dict(type='image',url=url)]
    assert url not in inputs[0]['text']


def test_large_primary_feedback_does_not_hide_attached_references(tmp_path):
    w=bench(tmp_path);args=dict(op='checks',job='job_0001');key='reference-feedback'
    folder=w.owner/'tools'/digest(key);folder.mkdir()
    immutable_json(folder/'request.json',dict(call_id=key,arguments=args))
    primary=dict(status='SHORT_CHECK_REJECTED',issues=[dict(error='surface intersections detected',step=1)],
        unused_large_detail='x'*30000)
    reference=dict(engineering_reference_feedback=dict(matches=[dict(card_id='a'*64,
        card=dict(statement='inspect the first bad transition'))]),scope='advisory only')
    result=dict(success=True,contentItems=[dict(type='inputText',text=json.dumps(v)) for v in (primary,reference)])
    immutable_json(folder/'result.json',result)
    row=handoff.feedback(w,dict(call_id=key,arguments=args,thread_id='thread',turn_id='turn'))
    assert row['text_truncated'] and row['text_representation']=='bounded_structured_summary'
    bounded=json.loads(row['text'])
    assert bounded['engineering_references']==[reference]
    assert any(f['value']=='surface intersections detected' for f in bounded['primary_summaries'][0]['facts'])
    assert load(w.root/row['result_path'])['result']==result
