"""Cooperative closure regression; deliberately no real-model/E2E claim."""
import json
import time
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.codex_monitor import write
from clothbenchagent import workflow_state, workspace_session as session
from clothbenchagent import workspace_tool_handoff as owner_handoff
from clothbenchagent.workspace_session_handoff import VERSION


def setup_peer(tmp_path, monkeypatch, case='normal', token_policy='observed_session'):
    source=tmp_path/'source';source.mkdir();(source/'api.py').write_text('SYNTHETIC = True\n')
    w=create(tmp_path/'w','Synthetic lifecycle test, not a simulation',
        sources={'example':str(source)},mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    session.configure(w,cli='/usr/bin/python3',auth_file=str(auth),
        max_tokens=200000,tokens_per_turn=200000,token_policy=token_policy)
    peer=Path(__file__).parent/'fixtures/workspace_soft_handoff_peer.py'
    monkeypatch.setattr(session,'model_command',lambda *a:['/usr/bin/python3',str(peer),case])
    client=session.Session(w.root)
    client.config['owner_tool_handoff']=dict(owner_handoff.POLICY,yield_after_seconds=.03)
    write(w.owner/'model_config.json',client.config)
    return w,client


def events(w):
    return [json.loads(s) for s in (w.owner/'turns/turn_0001/events.jsonl').read_text().splitlines()]


@pytest.mark.parametrize('policy',['conservative','observed_session'])
@pytest.mark.parametrize('case',['normal','unsupported','new_work'])
def test_soft_boundary_closes_in_original_turn_with_no_unknown_tail(tmp_path,monkeypatch,policy,case):
    w,client=setup_peer(tmp_path,monkeypatch,case,policy)
    cfg=load(w.owner/'model_config.json')
    assert cfg['finalization_reserve']['version']==VERSION
    value=client.turn(seconds=5)
    assert value['status']=='AGENT_TURN_COMPLETE',value
    assert value['cooperative_handoff'] and not value['interrupted']
    assert value['usage_complete'] and value['unknown_token_reserve']==0
    assert value['usage']['total_tokens']==42000 and value['provider_turns']==1
    assert value['steer_status']==('rejected_tool_feedback_fallback' if case=='unsupported' else 'acknowledged')
    assert workflow_state.state(w)['finalization_reason']
    assert (w.work/'handoff.md').is_file() and not (w.work/'new_experiment.py').exists()
    assert not w.jobs() and not value['scene_accepted']
    assert not any(r.get('event')=='INTERRUPT_REQUESTED' for r in events(w))
    assert sum(r.get('event')=='SOFT_HANDOFF_STEER_SENT' for r in events(w))==1
    assert load(w.owner/'model_config.json')==cfg


def test_completed_turn_race_never_opens_an_extra_turn(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'race')
    value=client.turn(seconds=5)
    assert value['status']=='AGENT_TURN_COMPLETE' and value['provider_turns']==1
    assert not value['interrupted'] and value['usage_complete']
    assert value['cooperative_handoff'] and not (w.work/'handoff.md').exists()
    # A completed protocol response is not an actual task/author handoff.
    assert not value['scene_accepted']


@pytest.mark.parametrize('case',['hard','ignore','disconnect','foreign'])
def test_soft_closure_does_not_disable_hard_or_integrity_limits(tmp_path,monkeypatch,case):
    w,client=setup_peer(tmp_path,monkeypatch,case)
    value=client.turn(seconds=1)
    assert value['status']=='AGENT_TURN_INCOMPLETE' and value['unknown_inflight_tail']
    assert not value['usage_complete'] and not value['scene_accepted']
    assert value['cooperative_handoff']
    if case=='hard':
        assert value['interrupted']=='observed_session_token_limit'
        assert value['usage']['total_tokens']==210000  # Actual overshoot is NOT hidden.
    elif case=='ignore':assert value['interrupted']=='wall_clock_limit'
    else:
        assert value['error'] and value['unknown_token_reserve']==160000
        if case=='foreign':assert 'foreign cooperative handoff' in value['error']


def slow_tool(client,monkeypatch):
    actual=client.workspace.dispatch;calls=[]
    def dispatch(key,args):
        calls.append(args)
        if args['op']=='read':
            # A real owner lock, not just a mocked finalization call. Transport
            # must drain usage, steer, then wait without acquiring this mutex.
            with client.workspace.lock():time.sleep(.3)
        return actual(key,args)
    monkeypatch.setattr(client.workspace,'dispatch',dispatch)
    return calls


@pytest.mark.parametrize('case',['slow','late_ack'])
def test_pending_owner_tool_survives_soft_closure_without_replay_or_deadlock(tmp_path,monkeypatch,case):
    w,client=setup_peer(tmp_path,monkeypatch,case)
    calls=slow_tool(client,monkeypatch)
    value=client.turn(seconds=5)
    assert value['status']=='AGENT_TURN_COMPLETE',value
    assert value['usage']['total_tokens']==46000 and value['usage_complete']
    assert value['provider_turns']==2 and len(value['owner_handoffs'])==1
    assert [c['op'] for c in calls]==['read','write']
    assert not value['interrupted'] and value['unknown_token_reserve']==0
    assert value['steer_status']=='acknowledged'
    assert len(list((w.owner/'tools').iterdir()))==2
    assert not owner_handoff.pending_feedback(w,'synthetic-thread')[0]
    rows=events(w)
    start=next(i for i,r in enumerate(rows) if r.get('event')=='OWNER_WAIT_STARTED')
    end=next(i for i,r in enumerate(rows) if r.get('event')=='OWNER_WAIT_COMPLETED')
    assert not any(r.get('event') in ('SOFT_HANDOFF_STEER_SENT','OWNER_RESUME_REQUESTED') for r in rows[start+1:end])


def test_next_turn_refusal_does_not_invent_unknown_usage_or_discard_tool_result(tmp_path,monkeypatch):
    w,client=setup_peer(tmp_path,monkeypatch,'idle_stop','conservative')
    calls=slow_tool(client,monkeypatch)
    value=client.turn(seconds=5)
    assert value['status']=='AGENT_TURN_INCOMPLETE',value
    assert value['stop_kind']=='next_turn_admission' and value['provider_turns']==1
    assert value['usage_complete'] and not value['unknown_inflight_tail']
    assert value['usage']['total_tokens']==185000 and value['unknown_token_reserve']==0
    assert len(calls)==1 and len(owner_handoff.pending_feedback(w,'synthetic-thread')[0])==1
    assert not any(r.get('event')=='INTERRUPT_REQUESTED' for r in events(w))


def test_resumed_context_replay_is_reserved_even_in_finalization():
    budget=session.SerialToolBudget(100000);budget.start(1000)
    assert budget.reason(before_tool=True) is None
    # In finalization no further soft threshold is installed, but replay of the
    # existing conversation still costs tokens. Never pretend it is just 1 KB.
    budget.protect_handoff(None,100000,dict(input_high_water=80000,output_high_water=100))
    budget.restored_context_input_bound=budget.context_input_high_water
    assert budget.reason(before_tool=True)=='insufficient_reserve_for_next_model_response'
    assert budget.input+budget.output==0  # Reservation is not measured spend.


def test_hard_model_stop_retains_unyielded_owner_call_and_real_process_result(tmp_path,monkeypatch):
    import subprocess
    w,client=setup_peer(tmp_path,monkeypatch,'slow_hard')
    actual=client.workspace.dispatch;finished=[]
    def dispatch(key,args):
        child=subprocess.run(['/usr/bin/python3','-B','-c',
            'import time; time.sleep(.3); print("original-owner-child-finished")'],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=3)
        finished.append(child)
        return actual(key,args)
    monkeypatch.setattr(client.workspace,'dispatch',dispatch)
    # The stop must precede the usual delayed-tool yield; this is not testing
    # the already-covered normal OWNER_TOOL_PENDING route.
    client.config['owner_tool_handoff']['yield_after_seconds']=5
    write(w.owner/'model_config.json',client.config)
    result=client.turn(seconds=5)
    assert result['interrupted']=='observed_session_token_limit'
    assert result['unknown_inflight_tail'] and not result['usage_complete']
    assert len(finished)==1 and finished[0].returncode==0
    assert finished[0].stdout.strip()==b'original-owner-child-finished'
    rows,paths=owner_handoff.pending_feedback(w,'synthetic-thread')
    assert len(rows)==len(paths)==1 and rows[0]['success']
    assert len(list((w.owner/'tools').iterdir()))==1
    assert any(r.get('event')=='OWNER_RESULT_RETAINED_AFTER_MODEL_STOP' for r in events(w))
