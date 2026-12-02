"""Explicit development metering/continuation; no actual model success claim."""
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import FAKE_SERVER
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workspace_session as session


def authorization():
    return dict(schema_version='owner-metered-validation-v1',reason='Synthetic explicit owner authorization',
        token_policy='metered_validation',additional_model_turns=8,additional_author_seconds=3600,
        additional_tool_calls=100,additional_job_count=2,additional_job_seconds=100)


def metered_workspace(tmp_path,monkeypatch,script=FAKE_SERVER):
    w=create(tmp_path/'w','Synthetic no-token-ceiling validation',mainline=True)
    auth=tmp_path/'auth.json';auth.write_text('{}')
    session.configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=None,token_policy='metered_validation')
    peer=tmp_path/'peer.py';peer.write_text(script)
    monkeypatch.setattr(session,'model_command',lambda *a:['/usr/bin/python3',str(peer),str(tmp_path/'counter')])
    return w


def test_metered_mode_counts_large_observed_usage_without_token_stop_or_reset(tmp_path,monkeypatch):
    script=FAKE_SERVER.replace("'inputTokens':100", "'inputTokens':90000000").replace("'totalTokens':110", "'totalTokens':90000010")
    w=metered_workspace(tmp_path,monkeypatch,script)
    first=session.Session(w.root).turn(seconds=5)
    second=session.Session(w.root).run_task('Continue the same synthetic metering task.',seconds=5)
    assert first['status']=='AGENT_TURN_COMPLETE' and second['status']=='AGENT_TASK_COMPLETE'
    assert first['usage']['total_tokens']==90000010 and second['usage']['total_tokens']==180000020
    assert first['interrupted'] is None and first['handoff_reservation'] is None
    assert not first['cooperative_handoff'] and not second['session_unpriced_token_tail_turns']
    assert first['thread_id']==second['thread_id'] and not w.jobs()
    assert load(w.owner/'model_config.json')['max_tokens'] is None
    assert load(w.owner/'turns/turn_0001/request.json')['token_grant'] is None


def test_unmetered_tail_is_explicitly_unknown_not_a_fabricated_zero_cost(tmp_path,monkeypatch):
    script=FAKE_SERVER.replace("send({'method':'turn/completed','params':{'turn':{'id':turn,'status':'completed'}}})",'sys.exit(3)')
    w=metered_workspace(tmp_path,monkeypatch,script)
    result=session.Session(w.root).run_task(seconds=2)
    assert result['status']=='AGENT_TASK_INCOMPLETE' and not result['usage_complete']
    assert result['usage']['total_tokens']==110
    assert result['turns'][0]['unknown_token_tail_unbounded']
    assert result['session_unpriced_token_tail_turns']==1
    assert result['unknown_token_reserve']==0  # No invented numeric bound; explicit unknown flag above.


def test_lost_client_reconciliation_preserves_unbounded_tail(tmp_path,monkeypatch):
    w=metered_workspace(tmp_path,monkeypatch)
    folder=w.owner/'turns/turn_0001';folder.mkdir()
    immutable_json(folder/'request.json',dict(seconds=3,token_grant=None))
    immutable_json(folder/'turn_launch.json',dict(synthetic=True))
    session.Session(w.root).reconcile()
    result=load(folder/'result.json')
    assert result['unknown_token_tail_unbounded'] and not result['usage_complete']
    assert result['unknown_token_reserve']==0 and result['charged_seconds']==3


@pytest.mark.parametrize('policy,limit',[('conservative',None),('observed_development',None),('metered_validation',10000)])
def test_no_implicit_switch_between_bounded_and_metered_modes(tmp_path,policy,limit):
    w=create(tmp_path/'w','Synthetic invalid mode');auth=tmp_path/'auth.json';auth.write_text('{}')
    with pytest.raises(ValueError):session.configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=limit,token_policy=policy)
    assert not (w.owner/'model_config.json').exists()


@pytest.mark.parametrize('seconds',[0,901,1800,True,1.5])
def test_invalid_turn_duration_cannot_launch_reserved_handoff(tmp_path,monkeypatch,seconds):
    from clothbenchagent.workflow_state import state
    w=metered_workspace(tmp_path,monkeypatch)
    client=session.Session(w.root)
    def forbidden(*args,**kwargs):raise AssertionError('invalid input must not reach a model launch')
    monkeypatch.setattr(session,'model_command',forbidden)
    original=state(w)
    with pytest.raises(ValueError,match='invalid seconds_per_turn'):client.run_task(seconds=seconds)
    with pytest.raises(ValueError,match='invalid seconds_per_turn'):client.turn(seconds=seconds)
    assert state(w)==original
    assert not list((w.owner/'turns').iterdir())
    assert not (w.owner/'tasks').exists()


def test_explicit_recovery_grant_preserves_old_costs_task_and_preparation(tmp_path,monkeypatch):
    from tests.test_workspace_revision import parent
    from clothbenchagent import repository_target_recovery as recovery,workspace_scene
    from clothbenchagent.workspace_revision import accounting
    from clothbenchagent.validation_authorization import model_bounds
    root=tmp_path/'original';root.mkdir();w=parent(root);req={'synthetic':True}
    immutable_json(root/'handoff.json',dict(cumulative_token_ceiling=1000,target_token_ceiling=900,
        extension=dict(additional_tokens=0,additional_tool_calls=0,reason='Original synthetic grant')))
    immutable_json(root/'requirements.json',req)
    for name in ('normalized_plan.json','engineering_policy.json','reading_provenances.json','request.json'):
        immutable_json(root/name,{'synthetic':True})
    source=immutable_json(w.owner/'scene_result.json',{'status':'TARGET_NOT_VERIFIED'})
    report={'synthetic_ledger':True}
    immutable_json(root/'result.json',dict(status='TARGET_NOT_VERIFIED',workspace_result_sha256=file_digest(source),
        requirements_digest=digest(req),interpretation_budget=report))
    monkeypatch.setattr(recovery,'settle_parser',lambda _:dict(charged_tokens=30,report=report))
    monkeypatch.setattr(workspace_scene,'requirements',lambda *a:dict(req))
    (w.work/'original.py').write_text('retained original candidate, not rewritten')
    before=accounting(w.root)
    with pytest.raises(ValueError,match='exhausted'):recovery.reserve_recovery(root,tmp_path/'refused')
    assert not (w.owner/'revision_successor.json').exists()
    a=authorization();h=recovery.reserve_recovery(root,tmp_path/'child',a)
    assert h['inherited_accounting']==before and h['target_token_ceiling'] is None
    assert h['cumulative_token_ceiling'] is None and h['validation_authorization']==a
    assert h['extension']['additional_tokens']==0 and h['extension']['additional_tool_calls']==100
    assert load(tmp_path/'child/requirements.json')==req
    assert load(tmp_path/'child/preparation_sources/manifest.json')['work_inventory']['original.py']['sha256']==file_digest(w.work/'original.py')
    limits=model_bounds(load(w.owner/'model_config.json'),a)
    assert limits['max_tokens'] is None and limits['max_turns']==14
    with pytest.raises(ValueError,match='already handed off'):recovery.reserve_recovery(root,tmp_path/'branch',a)
