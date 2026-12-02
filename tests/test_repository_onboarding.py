"""Owner lifecycle tests; synthetic fixtures here are NOT native evidence."""
import copy
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_revision import parent
from tests.test_repository_environment import workspace,bundle
from tests.test_repository_adapter_protocol import executable
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.adapter_base_validation import fixture_cases,decide,CAPABILITIES
from clothbenchagent.repository_onboarding import policy,select_probe,publish_profile,require_trial,advance
from clothbenchagent.contracts.repository_profile import validate_repository_profile,load_registered_repository_profile


@pytest.mark.parametrize('seconds',[0,True,59,7201,1.5])
def test_owner_grant_must_be_explicit_and_bounded(seconds):
    with pytest.raises(ValueError):policy(seconds)


def test_trial_scope_cannot_be_incomplete_or_duplicate():
    for request,caps in [(None,['x']),('task',None),('task',['x','x']),('', ['x'])]:
        with pytest.raises(ValueError):policy(300,request,caps)
    assert policy(300)['model_calls_allowed']==0
    assert not policy(300)['target_execution_allowed']


def test_fixtures_change_topology_material_pins_and_unequal_steps_without_changing_source_task(tmp_path):
    from clothbenchagent.artifact_geometry import read
    from tests.test_adapter_reference_validation import observation_fixture
    _,_,configuration,_=observation_fixture()
    source=dict(configuration=configuration);original=copy.deepcopy(source)
    cases=fixture_cases(source)
    assert source==original
    counts=[];materials=[]
    for case in cases:
        path=tmp_path/(case['id']+'.obj');path.write_text(case['mesh']);geo=read(path,'obj-tri-v1')
        counts.append((len(geo['vertices']),len(geo['faces'])))
        assert len(set(case['steps']))>1
        assert max(case['task']['configuration']['fixed_vertex_ids'])<len(geo['vertices'])
        materials.append(case['task']['configuration']['young_modulus_pa'])
    assert counts==[(9,8),(12,12),(42,60)] and len(set(materials))==3


@pytest.mark.parametrize('missing',['original','grid','readback'])
def test_base_suite_never_promotes_partial_or_unknown_results(missing):
    original=dict(qualification=dict(status='VALIDATED_PROBE_ONLY'))
    cases={name:dict(decision=dict(status='PASS')) for name in ('hinged_grid','asymmetric_grid','larger_grid')}
    if missing=='original':original['qualification']['status']='INCOMPLETE'
    if missing=='grid':cases.pop('larger_grid')
    if missing=='readback':cases['asymmetric_grid']['decision']['status']='UNKNOWN'
    report=decide(original,cases,dict(capabilities=[dict(id=k) for k in CAPABILITIES]))
    assert report['state']=='DRAFT' and not report['capabilities']


def test_success_does_not_promote_untested_collision_or_claim_target():
    original=dict(qualification=dict(status='VALIDATED_PROBE_ONLY'))
    cases={name:dict(decision=dict(status='PASS')) for name in ('hinged_grid','asymmetric_grid','larger_grid')}
    report=decide(original,cases,dict(capabilities=[dict(id=k) for k in CAPABILITIES+['oipc_shell_self_collision']]))
    assert report['state']=='BASE_VALIDATED'
    assert report['unqualified_capabilities']==['oipc_shell_self_collision']
    assert not report['trial_admitted'] and not report['scene_accepted'] and not report['adapter_registered']


def test_unknown_capability_dependency_is_not_promoted():
    original=dict(qualification=dict(status='VALIDATED_PROBE_ONLY'))
    cases={name:dict(decision=dict(status='PASS')) for name in ('hinged_grid','asymmetric_grid','larger_grid')}
    manifest=dict(capabilities=[dict(id=k,prerequisites=['unknown']) for k in CAPABILITIES]+[dict(id='unknown',prerequisites=[])])
    assert decide(original,cases,manifest)['capabilities']==[]


def job(w,index,key,status):
    path=w.owner/'jobs'/('job_%04d'%index);path.mkdir()
    immutable_json(path/'spec.json',dict(kind='adapter_probe',adapter_probe=dict(bundle_digest=key)))
    if status:immutable_json(path/'job_result.json',dict(status=status))
    return path.name


def test_latest_failure_is_not_hidden_by_old_success(tmp_path):
    from clothbenchagent.repository_adapter_bundle import submit
    w=workspace(tmp_path);key=submit(w,executable(w))['bundle_digest']
    first=job(w,1,key,'COMPLETE')
    assert select_probe(w)==first
    job(w,2,key,'PROCESS_FAILED')
    with pytest.raises(ValueError,match='no fallback'):select_probe(w)


def test_unprobed_candidate_is_not_silently_ignored(tmp_path):
    from clothbenchagent.repository_adapter_bundle import submit
    w=workspace(tmp_path);doc=executable(w);key=submit(w,doc)['bundle_digest']
    job(w,1,key,'COMPLETE');doc['version']='1.0.1';submit(w,doc)
    with pytest.raises(ValueError,match='unprobed candidate'):select_probe(w)


def profile_fixture(tmp_path,monkeypatch,trial=True):
    from clothbenchagent import adapter_base_validation
    w=workspace(tmp_path);doc=bundle(w);doc['capabilities'].append(dict(id='untested',prerequisites=[],limitations=[]))
    out=tmp_path/'activity';out.mkdir()
    report=dict(bundle_digest=digest(doc),environment_identity=w.authority['repository_environment']['identity'],
        decision=dict(state='BASE_VALIDATED',capabilities=['conversion'],unqualified_capabilities=['untested']),
        limitations=['Synthetic lifecycle validation; no physics evidence.'])
    immutable_json(out/'base/report.json',report)
    monkeypatch.setattr(adapter_base_validation,'verify',lambda path:report)
    grant=policy(300,'A synthetic integration target.', ['conversion']) if trial else policy(300)
    plan=dict(policy=grant);immutable_json(out/'onboarding_plan.json',plan)
    probe=dict(root=str(w.root),manifest=doc,environment=w.authority['repository_environment'])
    registered=publish_profile(out,probe,report,digest(plan),grant)
    p=load(registered['profile_path']);roots=load(out/'profile_roots.json')
    return out,p,roots,report,grant,digest(plan)


def test_existing_profile_registry_carries_scoped_trial_not_reusable_registration(tmp_path,monkeypatch):
    out,p,roots,report,grant,activity=profile_fixture(tmp_path,monkeypatch)
    loaded=load_registered_repository_profile(out/'profiles',p['profile_id'],p['profile_version'],roots)
    assert loaded==p
    q=p['adapter_qualification']
    assert p['artifacts']['trial_request']['basis']=='source_audit'
    assert q['capability_states']==dict(conversion='TRIAL_ADMITTED',untested='DRAFT')
    result=require_trial(out/'profiles',p['profile_id'],p['profile_version'],roots,grant['request'],['conversion'],
        q['bundle_digest'],q['environment_identity'],activity)
    assert result['state']=='TRIAL_ADMITTED' and not result['adapter_registered'] and not result['scene_accepted']
    assert not result['target_execution_allowed']


@pytest.mark.parametrize('changed',['request','capabilities','bundle','environment','activity'])
def test_trial_does_not_authorize_other_task_capability_or_identity(tmp_path,monkeypatch,changed):
    out,p,roots,report,grant,activity=profile_fixture(tmp_path,monkeypatch)
    args=[grant['request'],['conversion'],report['bundle_digest'],report['environment_identity'],activity]
    index=['request','capabilities','bundle','environment','activity'].index(changed)
    args[index]=['untested'] if changed=='capabilities' else 'different'
    with pytest.raises(ValueError):require_trial(out/'profiles',p['profile_id'],p['profile_version'],roots,*args)


@pytest.mark.parametrize('state',['BASE_VALIDATED','TRIAL_ADMITTED','REGISTERED'])
def test_profile_cannot_promote_untested_capability(tmp_path,monkeypatch,state):
    out,p,roots,_,_,_=profile_fixture(tmp_path,monkeypatch)
    p['adapter_qualification']['capability_states']['untested']=state
    assert not validate_repository_profile(p,roots)['registration_ready']


def test_base_only_profile_is_not_a_trial(tmp_path,monkeypatch):
    out,p,roots,report,_,activity=profile_fixture(tmp_path,monkeypatch,trial=False)
    with pytest.raises(ValueError,match='no integration-scoped'):
        require_trial(out/'profiles',p['profile_id'],p['profile_version'],roots,'task',['conversion'],
            report['bundle_digest'],report['environment_identity'],activity)


def test_incomplete_audit_is_retained_and_duplicate_call_never_relaunches(tmp_path,monkeypatch):
    from clothbenchagent import adapter_base_validation,adapter_reference_validation
    w=parent(tmp_path);manifest=executable(w)
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda root,key:dict(identity='fixture',manifest=manifest))
    count=[]
    def fail(*args):
        count.append(1);raise RuntimeError('synthetic infrastructure interruption')
    monkeypatch.setattr(adapter_base_validation,'run',fail)
    out=tmp_path/'activity';grant=policy(300)
    first=advance(w.root,out,grant,job='job_0001')
    assert first['status']=='OWNER_VALIDATION_INCOMPLETE' and first['model_invocations']==0
    assert first['inherited_integration_accounting']['usage']['total_tokens']==320
    assert first['inherited_integration_accounting']['unknown_token_reserve']==680
    assert advance(w.root,out,grant,job='job_0001')==first and len(count)==1
    with pytest.raises(ValueError,match='no budget-reset'):
        advance(w.root,tmp_path/'reset',grant,job='job_0001')


def test_explicit_new_owner_grant_does_not_reset_exhausted_model_grant(tmp_path,monkeypatch):
    from clothbenchagent import adapter_base_validation,adapter_reference_validation
    w=parent(tmp_path);cfg=load(w.owner/'model_config.json');cfg['max_tokens']=1
    (w.owner/'model_config.json').write_text(json.dumps(cfg))
    manifest=executable(w)
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda root,key:dict(identity='fixture',manifest=manifest))
    def run(*args):raise RuntimeError('synthetic refusal; no model invocation')
    monkeypatch.setattr(adapter_base_validation,'run',run)
    sha=file_digest(w.owner/'model_config.json')
    result=advance(w.root,tmp_path/'activity',policy(300),job='job_0001')
    assert file_digest(w.owner/'model_config.json')==sha and result['model_invocations']==0


def test_owner_wall_grant_refuses_new_launch_before_spending_it(tmp_path,monkeypatch):
    from clothbenchagent import adapter_base_validation,adapter_reference_validation,repository_onboarding
    w=parent(tmp_path);manifest=executable(w)
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda root,key:dict(identity='fixture',manifest=manifest))
    ticks=iter([0.,1.,2.])
    monkeypatch.setattr(repository_onboarding.time,'monotonic',lambda:next(ticks))
    def run(root,key,out,checkpoint):
        checkpoint(60)
        raise AssertionError('must not launch beyond grant')
    monkeypatch.setattr(adapter_base_validation,'run',run)
    result=advance(w.root,tmp_path/'activity',policy(60),job='job_0001')
    assert 'wall-time grant exhausted' in result['error'] and result['launch_reservations']==0


def test_automatic_owner_stage_runs_even_when_model_handoff_incomplete(tmp_path,monkeypatch,capsys):
    import sys
    from types import SimpleNamespace
    from tools import run_agent_workspace as cli
    from clothbenchagent import repository_onboarding
    from tests.test_repository_environment import environment
    from clothbenchagent.agent_workspace import create
    spec=environment(tmp_path)
    w=create(tmp_path/'workspace','synthetic task',repository_environment=spec,onboarding=policy(300))
    message=tmp_path/'resume.txt';message.write_text('Synthetic handoff only.')
    monkeypatch.setattr(cli,'Session',lambda root:SimpleNamespace(run_task=lambda *a,**k:dict(status='AGENT_TASK_INCOMPLETE')))
    called=[]
    def owner(*args):
        called.append(args);return dict(status='BASE_VALIDATED',scene_accepted=False)
    monkeypatch.setattr(repository_onboarding,'advance',owner)
    monkeypatch.setattr(sys,'argv',['run_agent_workspace.py','--output',str(w.root),'--resume-message',str(message)])
    assert cli.main()==2 and len(called)==1
    result=json.loads(capsys.readouterr().out)
    assert result['status']=='AGENT_TASK_INCOMPLETE'
    assert result['repository_onboarding']['status']=='AGENT_STAGE_INCOMPLETE'
    assert result['repository_onboarding']['independent_validation']=='BASE_VALIDATED'
    saved=list((w.owner/'onboarding_stage_results').glob('*.json'))
    assert len(saved)==1 and load(saved[0])==result['repository_onboarding']
