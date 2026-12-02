"""Synthetic permission/lineage checks, not native simulation evidence."""
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_environment import environment
from clothbenchagent.agent_workspace import create
from clothbenchagent.repository_experiment import validate_authorization,stage_message


AUTH=dict(schema_version='owner-repository-experiment-v1',reason='Owner requests actual execution; retain diagnostic warning.')


def test_experiment_is_explicit_and_never_registered(tmp_path):
    env=environment(tmp_path)
    w=create(tmp_path/'experiment','Run the requested task.',repository_environment=env,
             mainline=True,experiment_authorization=AUTH)
    assert w.authority['experiment_authorization']==AUTH
    assert w.authority['adapter_target'] is None
    assert w.authority['short_run_policy'] is None
    assert not w.authority['repository_environment']['adapter_registered']
    assert 'NOT adapter qualification' in stage_message()
    assert 'NOT the independent owner' in stage_message()


@pytest.mark.parametrize('options',[{},dict(adapter_target={}),dict(onboarding={}),dict(short_run_admission=True)])
def test_experiment_does_not_silently_bypass_other_admission(tmp_path,options):
    env=environment(tmp_path)
    kw=dict(repository_environment=env)
    if not options:kw={}
    kw.update(options)
    with pytest.raises(ValueError,match='separate'):
        create(tmp_path/'bad','Test',experiment_authorization=AUTH,**kw)
    assert not (tmp_path/'bad').exists()


def test_bounded_owner_reason_required():
    with pytest.raises(ValueError):validate_authorization(dict(AUTH,reason=''))


def test_revision_keeps_costs_and_adds_only_explicit_grant(tmp_path,monkeypatch):
    from tests.test_workspace_revision import parent
    from tests.test_repository_adapter_protocol import executable
    from clothbenchagent import adapter_reference_validation as audit,workspace_session
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent.workspace_revision import prepare,accounting,verify
    from clothbenchagent.contracts.scene_package import immutable_json
    w=parent(tmp_path);doc=executable(w);submit(w,doc)
    monkeypatch.setattr(audit,'archived_probe',lambda root,job:dict(manifest=doc,identity={'fixture':True}))
    captured={}
    def configure(child,**args):
        captured.update(args)
        immutable_json(child.owner/'model_config.json',dict(args,max_tokens=None))
    monkeypatch.setattr(workspace_session,'configure',configure)
    d=tmp_path/'env';d.mkdir();env=environment(d)
    grant=dict(schema_version='owner-metered-validation-v1',reason='Explicit test grant',token_policy='metered_validation',
        additional_model_turns=2,additional_author_seconds=100,additional_tool_calls=3,
        additional_job_count=4,additional_job_seconds=500)
    cost=accounting(w.root)
    child=prepare(w.root,'fixture',tmp_path/'child','Execute, do not qualify.',{},env,{},'cold',
        experiment_authorization=AUTH,validation_authorization=grant)
    assert verify(child)==cost
    assert child.limits['max_jobs']==cost['remaining_job_count']+4
    assert child.limits['max_tool_calls']==cost['remaining_tool_calls']+3
    assert captured['max_tokens'] is None and captured['max_turns']==8
    assert captured['inherited_accounting']['unknown_token_reserve']==680
