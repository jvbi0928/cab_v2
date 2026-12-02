"""Synthetic settled-parent fixtures: accounting/lineage, not model execution."""
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_environment import workspace
from tests.test_repository_adapter_protocol import executable
from clothbenchagent.contracts.scene_package import digest,immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_revision import accounting,prepare,verify


def parent(tmp_path):
    w=workspace(tmp_path)
    cfg=dict(model='fixture',reasoning_effort='fixture',max_tokens=10000,max_turns=6,max_seconds=3600,
        tokens_per_turn=5000,cli='/not-used',auth_file='/not-used',token_policy='conservative')
    immutable_json(w.owner/'model_config.json',cfg)
    immutable_json(w.owner/'session_state.json',dict(usage=dict(input_tokens=300,output_tokens=20,total_tokens=320,cached_input_tokens=100)))
    turn=w.owner/'turns/turn_0001';turn.mkdir(parents=True)
    immutable_json(turn/'request.json',dict(token_grant=1000))
    immutable_json(turn/'result.json',dict(charged_seconds=20,owner_wait_seconds=4,unknown_token_reserve=680,usage_complete=False))
    return w


def test_accounting_keeps_unknown_tails_and_charges_wait_separately(tmp_path):
    w=parent(tmp_path);cost=accounting(w.root)
    assert cost['usage']['total_tokens']==320 and cost['unknown_token_reserve']==680
    assert cost['charged_author_seconds']==16 and cost['charged_model_turns']==1
    assert not cost['usage_complete'] and cost['remaining_tool_calls']==w.limits['max_tool_calls']
    (w.owner/'turns/turn_0002').mkdir()
    with pytest.raises(ValueError,match='unsettled'):accounting(w.root)


def test_prepared_without_model_can_handoff_without_fabricated_session(tmp_path):
    w=workspace(tmp_path)
    inherited=dict(usage=dict(input_tokens=300,output_tokens=20,total_tokens=320,cached_input_tokens=100),
        unknown_token_reserve=80,unpriced_token_tail_turns=2,charged_author_seconds=16,
        charged_model_turns=1,usage_complete=False)
    immutable_json(w.owner/'model_config.json',dict(inherited_accounting=inherited,token_policy='metered_validation'))
    cost=accounting(w.root)
    assert cost['usage']==inherited['usage'] and cost['unknown_token_reserve']==80
    assert cost['charged_model_turns']==1 and cost['charged_author_seconds']==16
    assert cost['unpriced_token_tail_turns']==2 and not cost['usage_complete']
    assert cost['model_state_origin']=='unstarted_configuration_inherited_usage_only'
    assert not (w.owner/'session_state.json').exists()


@pytest.mark.parametrize('kind',['turns','tasks','tools','jobs','service_recovery'])
def test_missing_state_after_any_activity_is_never_a_zero_usage_handoff(tmp_path,kind):
    w=workspace(tmp_path)
    immutable_json(w.owner/'model_config.json',dict(token_policy='metered_validation'))
    folder=w.owner/kind;folder.mkdir(exist_ok=True);(folder/'activity').mkdir()
    with pytest.raises(ValueError):accounting(w.root)


def test_revision_restores_exact_candidate_without_reset_or_parallel_budget_branch(tmp_path,monkeypatch):
    from clothbenchagent import adapter_reference_validation as audit,workspace_session
    from clothbenchagent.repository_adapter_bundle import submit
    w=parent(tmp_path);doc=executable(w);key=submit(w,doc)['bundle_digest']
    evidence=dict(manifest=doc,identity={'fixture':True})
    monkeypatch.setattr(audit,'archived_probe',lambda root,job:evidence)
    def configure(child,**args):
        cfg=load(w.owner/'model_config.json');cfg['inherited_accounting']=args['inherited_accounting']
        immutable_json(child.owner/'model_config.json',cfg)
    monkeypatch.setattr(workspace_session,'configure',configure)
    original=file_digest(w.owner/'authority.json');cost=accounting(w.root)
    env=load(w.owner/'authority.json')['repository_environment']
    # Registration has extra owner metadata; use original environment specification.
    from tests.test_repository_environment import environment
    envroot=tmp_path/'newenv';envroot.mkdir();env=environment(envroot)
    child=prepare(w.root,'job_fixture',tmp_path/'child','source-derived revision',{'repository':env['repository']},env,{},'cold')
    assert verify(child)==cost
    assert file_digest(w.owner/'authority.json')==original
    assert (child.work/'bridge.py').read_bytes()==(w.owner/'adapter_candidates'/key/'files/work/bridge.py').read_bytes()
    assert not (child.owner/'adapter_candidates').exists()
    assert child.limits['max_jobs']==cost['remaining_job_count']
    with pytest.raises(ValueError,match='already handed off'):
        prepare(w.root,'job_fixture',tmp_path/'sibling','test',{},env,{},'cold')
    with pytest.raises(ValueError,match='handed off'):w.start_job(['python3','anything.py'],1)
    changed=load(w.owner/'session_state.json');changed['usage']['input_tokens']+=1;changed['usage']['total_tokens']+=1
    (w.owner/'session_state.json').write_text(json.dumps(changed))
    with pytest.raises(ValueError,match='parent revision changed'):verify(child)


def test_budget_exhaustion_and_unsettled_jobs_cannot_be_hidden_by_new_revision(tmp_path):
    w=parent(tmp_path);job=w.owner/'jobs/job_0001';job.mkdir()
    with pytest.raises(ValueError,match='settle parent jobs'):accounting(w.root)


def test_missing_or_altered_handoff_claim_is_not_a_second_grant(tmp_path):
    w=parent(tmp_path);cost=accounting(w.root)
    root=tmp_path/'child';owner=root/'owner';owner.mkdir(parents=True)
    immutable_json(owner/'revision.json',dict(inherited_accounting=cost))
    immutable_json(w.owner/'revision_successor.json',dict(child=str(tmp_path/'somewhere_else'),parent_accounting_digest=digest(cost)))
    class Child:pass
    child=Child();child.root=root;child.owner=owner
    with pytest.raises(ValueError,match='unique parent budget'):verify(child)


def test_extension_uses_latest_cost_parent_but_original_adapter_only(tmp_path,monkeypatch):
    from clothbenchagent import adapter_reference_validation as audit,workspace_session
    from clothbenchagent.repository_adapter_bundle import submit
    from tests.test_repository_environment import environment
    (tmp_path/'budget').mkdir();(tmp_path/'author').mkdir()
    budget=parent(tmp_path/'budget');author=parent(tmp_path/'author')
    doc=executable(author);key=submit(author,doc)['bundle_digest']
    (author.work/'notes.md').write_text('repository interface notes')
    (budget.work/'notes.md').write_text('previous target answer must not be seeded')
    (budget.work/'old_scene.obj').write_text('not authorized')
    seen=[]
    def archived(root,job):
        seen.append(Path(root));return dict(manifest=doc,identity={'fixture':True})
    from pathlib import Path
    monkeypatch.setattr(audit,'archived_probe',archived)
    def configure(child,**args):
        cfg=load(budget.owner/'model_config.json');cfg['inherited_accounting']=args['inherited_accounting']
        immutable_json(child.owner/'model_config.json',cfg)
    monkeypatch.setattr(workspace_session,'configure',configure)
    envroot=tmp_path/'env';envroot.mkdir();env=environment(envroot)
    cost=accounting(budget.root)
    child=prepare(budget.root,'old_probe',tmp_path/'child','extend repository capability',{},env,{},'cold',
                  adapter_source=author.root)
    assert seen==[author.root]
    assert verify(child)==cost
    assert (child.work/'bridge.py').read_bytes()==(author.owner/'adapter_candidates'/key/'files/work/bridge.py').read_bytes()
    assert (child.root/'source/revision/notes.md').read_text()=='repository interface notes'
    assert not (child.work/'old_scene.obj').exists()
    assert not (author.owner/'revision_successor.json').exists()
    assert (budget.owner/'revision_successor.json').exists()


@pytest.mark.parametrize('mode',['engineering','cold'])
def test_explicit_knowledge_revision_is_frozen_not_implicit_or_budget_reset(tmp_path,monkeypatch,mode):
    from clothbenchagent import adapter_reference_validation as audit,workspace_session
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent.repository_target_handoff import ENV_FIELDS
    from tests.test_sewing_knowledge_delivery import library
    w=parent(tmp_path);doc=executable(w);submit(w,doc)
    monkeypatch.setattr(audit,'archived_probe',lambda *args:dict(manifest=doc,identity='fixture'))
    def config(child,**args):
        immutable_json(child.owner/'model_config.json',dict(load(w.owner/'model_config.json'),
            inherited_accounting=args['inherited_accounting']))
    monkeypatch.setattr(workspace_session,'configure',config)
    snapshot,path=library(tmp_path);cost=accounting(w.root);original=file_digest(w.owner/'authority.json')
    env={k:w.authority['repository_environment'][k] for k in ENV_FIELDS}
    args=(w.root,'fixture',tmp_path/'child','Explicit knowledge revision',{},env,{},mode)
    if mode=='cold':
        with pytest.raises(ValueError,match='engineering mode'):prepare(*args,knowledge_snapshot=path)
        assert not (w.owner/'revision_successor.json').exists()
        return
    c=prepare(*args,knowledge_snapshot=path)
    assert verify(c)==cost and file_digest(w.owner/'authority.json')==original
    record=load(c.owner/'revision.json')['knowledge_revision']
    assert record['previous'] is None and record['snapshot_id']==snapshot['snapshot_id']
    assert c.authority['knowledge_snapshot']['sha256']==record['frozen_sha256']
    assert load(c.owner/'knowledge_snapshot.json')==snapshot
