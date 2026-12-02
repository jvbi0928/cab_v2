"""Lifecycle/budget evidence tests, not autonomous simulation proof."""
import json
from pathlib import Path
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest
from clothbenchagent.contracts.strict_io import load


def test_two_response_handoff_does_not_fund_every_optional_tool():
    from clothbenchagent.workspace_session import SerialToolBudget
    def counter(i,o):
        return dict(inputTokens=i,outputTokens=o,cachedInputTokens=0,reasoningOutputTokens=0,totalTokens=i+o)
    budgets=[]
    for version,n in (('context-aware-handoff-v2',13),('minimal-handoff-v3',2)):
        b=SerialToolBudget(1490000);b.start(56000)
        b.protect_handoff(dict(version=version,tokens=20000,model_responses=n),1510000)
        b.update(dict(total=counter(35525,513),last=counter(18086,329)))
        b.released(80000);budgets.append(b)
    assert budgets[0].handoff_reason()=='handoff_token_reserve'
    assert budgets[1].handoff_reason() is None
    assert budgets[1].handoff_reservation()['reserved_tokens']>=2*(18086+8192)
    assert budgets[0].input==budgets[1].input
    budgets[1].input=1400000
    assert budgets[1].handoff_reason()=='handoff_token_reserve'


def test_known_prelaunch_refusal_does_not_consume_model_launch(tmp_path):
    from tests.test_workspace_revision import parent
    from clothbenchagent.workspace_revision import accounting
    w=parent(tmp_path);before=accounting(w.root)
    p=w.owner/'turns/turn_0002';p.mkdir()
    immutable_json(p/'request.json',dict(token_grant=20))
    immutable_json(p/'result.json',dict(status='TOKEN_BUDGET_EXHAUSTED',model_started=False,charged_seconds=0))
    after=accounting(w.root)
    assert after['charged_model_turns']==before['charged_model_turns']
    assert after['usage']==before['usage'] and after['unknown_token_reserve']==before['unknown_token_reserve']
    immutable_json(p/'process_launch_reservation.json',dict(status='ABOUT_TO_LAUNCH_MODEL_PROCESS'))
    assert accounting(w.root)['charged_model_turns']==before['charged_model_turns']+1


def test_qualified_session_prompt_has_no_obsolete_onboarding_stop(tmp_path,monkeypatch):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent import workspace_session
    from tests.test_agent_workspace import FAKE_SERVER
    w=create(tmp_path/'w','Synthetic target',mainline=True)
    # Synthetic owner authority, no installed physical adapter claim.
    w.authority.update(adapter_target={'synthetic':True},repository_environment={'synthetic':True})
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    auth=tmp_path/'auth.json';auth.write_text('{}')
    workspace_session.configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=2000000)
    server=tmp_path/'server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    workspace_session.Session(w.root).turn(seconds=10)
    msg=load(w.owner/'turns/turn_0001/request.json')['message']
    assert 'Current execution stage: QUALIFIED_ADAPTER_TARGET' in msg
    assert 'Current execution stage: repository investigation' not in msg
    assert 'target-child handoff are not connected yet' not in msg
    assert load(w.owner/'model_config.json')['finalization_reserve']['model_responses']==2


@pytest.mark.parametrize('fault',['none','evidence','charge','incomplete'])
def test_parser_settlement_never_releases_unknown_or_changed_evidence(tmp_path,fault):
    from clothbenchagent.repository_target_recovery import verify_settlement
    p=immutable_json(tmp_path/'receipt.json',{'synthetic':True})
    row=dict(schema_version='parser-reservation-settlement-v1',charged_tokens=30,previous_reservation=100,
        released_reservation=70,report={'token_accounting':dict(complete=True,confirmed_total_tokens=30)},bindings={str(p):file_digest(p)})
    if fault=='charge':row['charged_tokens']=29
    if fault=='incomplete':row['report']['token_accounting']['complete']=False
    if fault=='evidence':p.write_text('{}')
    doc=immutable_json(tmp_path/'settlement.json',row)
    if fault=='none':assert verify_settlement(doc)['released_reservation']==70
    else:
        with pytest.raises(ValueError):verify_settlement(doc)


@pytest.mark.parametrize('fault',['none','work','jobs','changed_requirements','changed_result'])
def test_preexecution_revision_keeps_exact_task_and_one_shared_budget(tmp_path,monkeypatch,fault):
    from tests.test_workspace_revision import parent
    from clothbenchagent import repository_target_recovery as recovery,workspace_scene
    from clothbenchagent.workspace_revision import accounting
    root=tmp_path/'original';root.mkdir();w=parent(root);req={'synthetic':True}
    immutable_json(root/'handoff.json',dict(cumulative_token_ceiling=10000,target_token_ceiling=8500,
        extension=dict(additional_tokens=100,additional_tool_calls=10,reason='Synthetic original grant')))
    immutable_json(root/'requirements.json',req)
    for name in ('normalized_plan.json','engineering_policy.json','reading_provenances.json','request.json'):
        immutable_json(root/name,{'synthetic':True})
    source=immutable_json(w.owner/'scene_result.json',{'status':'TARGET_NOT_VERIFIED'})
    report={'synthetic_ledger':True}
    immutable_json(root/'result.json',dict(status='TARGET_NOT_VERIFIED',workspace_result_sha256=file_digest(source),
        requirements_digest=digest(req),interpretation_budget=report))
    monkeypatch.setattr(recovery,'settle_parser',lambda _:dict(charged_tokens=30,report=report))
    monkeypatch.setattr(workspace_scene,'requirements',lambda *a:dict(req))
    if fault=='work':(w.work/'candidate.py').write_text('must not discard')
    if fault=='jobs':(w.owner/'jobs/job_0001').mkdir()
    if fault=='changed_requirements':(root/'requirements.json').write_text('{}')
    if fault=='changed_result':source.write_text('{}')
    destination=tmp_path/'child'
    if fault not in ('none','work'):
        with pytest.raises(ValueError):recovery.reserve_recovery(root,destination)
        assert not destination.exists() and not (w.owner/'revision_successor.json').exists()
        return
    before=accounting(w.root);old_hash=file_digest(source)
    h=recovery.reserve_recovery(root,destination)
    assert h['target_token_ceiling']==9970
    assert h['inherited_accounting']==before
    assert h['extension']['additional_tokens']==h['extension']['additional_tool_calls']==0
    assert load(destination/'requirements.json')==req and file_digest(source)==old_hash
    preparation=load(destination/'preparation_sources/manifest.json')
    assert h['preparation_digest']==digest(preparation)
    if fault=='work':
        assert preparation['work_inventory']['candidate.py']['sha256']==file_digest(w.work/'candidate.py')
        assert (w.work/'candidate.py').read_text()=='must not discard'
    with pytest.raises(ValueError,match='already handed off'):
        recovery.reserve_recovery(root,tmp_path/'branch')
