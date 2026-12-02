"""Frozen single-invocation entry, without model calls or native execution."""
import json
import copy
from types import SimpleNamespace

import pytest

from clothbenchagent.contracts.strict_io import load
from tests.test_scene_package_pipeline import tmp_path
from tools import run_text_e2e as entry
from tools import run_text_native_pipeline as native
from clothbenchagent.contracts import repository_profile


def project(tmp_path, monkeypatch):
    files = {
        'docs/development_texts/two_pins_complete_zh.txt': 'base',
        'docs/development_texts/two_pins_review_v1.json': '{}',
        'docs/development_texts/two_pins_self_collision_amendment_v1.json':
            '{"append_text":"amendment"}',
        'docs/explicit.txt': 'explicit stage scopes',
        'clothbenchagent/example.py': '# core',
        'clothbenchagent/schemas/example.json': '{}',
        'tools/downstream.py': '# downstream',
        'profile/profile.json': '{}',
        'output/text_scene_pipeline_20261104_r03/authoring_summary.json': '{}',
        'output/initialization_repair_validation_20261105/schema_contract_reaudit/summary.json': '{}',
        'output/text_native_resume_20261105_r01/result.json': '{}',
        'output/text_e2e_clear_20261105_r01/workflow_result.json': '{}',
    }
    for name in ('production_recipe_api', 'construction_proposal_api',
                 'cipc_shell_bridge_api', 'text_native_execution_api'):
        files['docs/'+name+'.md'] = 'contract'
    for name, value in files.items():
        path = tmp_path/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
    monkeypatch.setattr(entry, 'ROOT', tmp_path)
    monkeypatch.setattr(entry.shutil, 'disk_usage', lambda _: SimpleNamespace(free=8*1024**3))
    return tmp_path/'trial'


def test_explicit_text_no_silent_amendment_and_freezes_downstream(tmp_path, monkeypatch):
    root = project(tmp_path, monkeypatch)
    plan = entry.prepare(root, tmp_path/'docs/explicit.txt', profile_root=tmp_path/'profile')
    assert plan['request']['original_text'] == 'explicit stage scopes'
    assert 'tools/downstream.py' in plan['source_files']
    assert 'profile/profile.json' in plan['source_files']
    assert not plan['labels_visible_to_models'] and not plan['candidate_takeover']
    assert plan['native_profile_root'] == str(tmp_path/'profile')
    assert entry.verify(root, True) == plan
    (tmp_path/'tools/downstream.py').write_text('# altered implementation')
    assert entry.verify(root, False) == plan
    with pytest.raises(ValueError, match='implementation/input changed'):
        entry.verify(root, True)


def test_default_input_keeps_historical_append_behavior(tmp_path, monkeypatch):
    root = project(tmp_path, monkeypatch)
    plan = entry.prepare(root)
    assert plan['request']['original_text'] == 'base\n\namendment\n'
    assert plan['native_profile_root'] is None
    with pytest.raises(ValueError, match='freeze a native profile'):
        entry.run_all(root)


def test_v3_freezes_new_protocol_and_preserves_global_budget_and_prior_failure(tmp_path, monkeypatch):
    root=project(tmp_path,monkeypatch)
    plan=entry.prepare(root,tmp_path/'docs/explicit.txt',profile_root=tmp_path/'profile',protocol_version='v3')
    assert plan['protocol_version']=='v3' and plan['max_authoring_calls']==6
    assert plan['campaign']['limits']['max_tokens']==600000
    assert plan['campaign']['execution_budget']['limits']['proposal_calls']==12
    assert any('text_e2e_clear_20261105_r01' in p for p in plan['history'])
    assert plan['campaign']['token_allocation']['stages']['author_extract']['reserve_after_tokens']==300000
    assert entry.verify(root,True)==plan


def grant_file(tmp_path):
    from clothbenchagent.stage_token_allocation import STAGES
    path=tmp_path/'grant.json'
    value=dict(schema_version='text-e2e-budget-authorization-v1',token_limit=800000,
        experiment_root=str(tmp_path/'trial'),
        user_message='approved synthetic test grant',approved_scope='one fresh offline unit-test trial',
        history_records=['output/text_e2e_clear_20261105_r01/workflow_result.json'],
        token_allocation=dict(schema_version='stage-token-allocation-v1',stages={
            k:dict(max_tokens_per_call=350000,minimum_tokens_per_call=12000,reserve_after_tokens=200000)
            for k in STAGES}))
    path.write_text(json.dumps(value));return path


def test_explicit_new_budget_is_frozen_in_both_ledgers_and_never_reuses_answers(tmp_path,monkeypatch):
    root=project(tmp_path,monkeypatch);grant=grant_file(tmp_path)
    old=(tmp_path/'output/text_e2e_clear_20261105_r01/workflow_result.json').read_bytes()
    plan=entry.prepare(root,tmp_path/'docs/explicit.txt',protocol_version='v3',budget_file=grant)
    assert plan['campaign']['limits']['max_tokens']==800000
    assert plan['campaign']['execution_budget']['limits']['tokens']==800000
    assert plan['frontend_mode']=='fresh_model_authoring' and 'continuation' not in plan
    assert plan['budget_authorization']['path']=='grant.json'
    assert old==(tmp_path/'output/text_e2e_clear_20261105_r01/workflow_result.json').read_bytes()
    assert entry.verify(root,True)==plan
    bad=copy.deepcopy(plan);bad['campaign']['limits']['max_tokens']+=1
    (root/'plan.json').write_text(json.dumps(bad))
    with pytest.raises(ValueError,match='frozen budget grant'):entry.verify(root,True)


@pytest.mark.parametrize('fault',['bool','missing_stage','outside_history','new_grant_on_revision','another_directory'])
def test_budget_grant_is_explicit_and_cannot_reset_a_revision(tmp_path,monkeypatch,fault):
    root=project(tmp_path,monkeypatch);grant=grant_file(tmp_path)
    value=load(grant);kwargs={}
    if fault=='bool':value['token_limit']=True
    if fault=='missing_stage':value['token_allocation']['stages'].pop('repair')
    if fault=='outside_history':value['history_records']=['../outside.json']
    if fault=='new_grant_on_revision':kwargs['previous']=tmp_path/'old'
    if fault=='another_directory':value['experiment_root']=str(tmp_path/'different_trial')
    grant.write_text(json.dumps(value))
    with pytest.raises(ValueError):entry.prepare(root,protocol_version='v3',budget_file=grant,**kwargs)
    assert not root.exists()


def test_v3_source_revision_deducts_parent_costs_and_keeps_the_exact_request(tmp_path,monkeypatch):
    from tools import continue_text_e2e as continuation
    from clothbenchagent.contracts.scene_package import file_digest
    parent=project(tmp_path,monkeypatch)
    old=entry.prepare(parent,tmp_path/'docs/explicit.txt',profile_root=tmp_path/'profile',protocol_version='v3')
    costs=dict(execution_budget=dict(totals={k:0 for k in old['campaign']['execution_budget']['limits']}),
               proposal_budget=dict(totals=dict(calls=2,seconds=360,tokens=87433)))
    costs['execution_budget']['totals'].update(proposal_calls=2,active_seconds=360,tokens=87433)
    history={str(parent/'plan.json'):file_digest(parent/'plan.json')}
    monkeypatch.setattr(continuation,'parent_state',lambda _: (copy.deepcopy(old),copy.deepcopy(costs),dict(history)))
    root=tmp_path/'revision'
    revised=entry.prepare(root,tmp_path/'docs/explicit.txt',profile_root=tmp_path/'profile',protocol_version='v3',previous=parent)
    assert revised['request']==old['request']
    assert revised['campaign']['limits']['max_tokens']==512567
    assert revised['campaign']['limits']['max_calls']==10
    assert revised['campaign']['execution_budget']['limits']['tokens']==512567
    assert revised['continuation']['cumulative_costs']==costs
    assert entry.verify(root,True)==revised
    (tmp_path/'docs/explicit.txt').write_text('changed requirements')
    with pytest.raises(ValueError,match='cannot change input'):
        entry.prepare(tmp_path/'wrong',tmp_path/'docs/explicit.txt',profile_root=tmp_path/'profile',protocol_version='v3',previous=parent)


def test_frontend_replay_delegates_exact_retained_data_without_new_model_invocation(tmp_path,monkeypatch):
    from tools import continue_text_e2e as continuation
    root=tmp_path/'child';parent=tmp_path/'parent'
    (parent/'authoring').mkdir(parents=True)
    retained={'synthetic_unit_fixture':'exact retained data'}
    (parent/'authoring/canonical_intent.json').write_text(json.dumps(retained))
    monkeypatch.setattr(entry,'verify',lambda *_:dict(frontend_mode='retained_compilation_replay',
        continuation=dict(parent=str(parent))))
    def forbidden(*args,**kwargs):pytest.fail('replay must not invoke a new model')
    monkeypatch.setattr(entry,'provider',forbidden)
    def replay(target):
        assert target==root
        assert load(root/'authoring/canonical_intent.before_scope_review.json')==retained
        return True
    monkeypatch.setattr(continuation,'recompile',replay)
    assert entry.author(root)
    with pytest.raises(ValueError,match='no implicit retry'):entry.author(root)


def test_replay_closes_spent_frontend_allocations_without_resetting_downstream_reserves(tmp_path,monkeypatch):
    from tools import continue_text_e2e as continuation
    from clothbenchagent.contracts.scene_package import digest,file_digest
    parent=project(tmp_path,monkeypatch)
    old=entry.prepare(parent,tmp_path/'docs/explicit.txt',profile_root=tmp_path/'profile',protocol_version='v3')
    folder=parent/'authoring/calls/3';folder.mkdir(parents=True)
    response={'unit_test_only':'retained response'}
    (folder/'response.json').write_text(json.dumps(response))
    (folder/'receipt.json').write_text(json.dumps(dict(status='RETURNED',kind='compile_registered_outlets',response_digest=digest(response))))
    (parent/'authoring/canonical_intent.json').write_text('{}')
    costs=dict(execution_budget=dict(totals={k:0 for k in old['campaign']['execution_budget']['limits']}),
        proposal_budget=dict(totals=dict(calls=7,seconds=1600,tokens=306871)))
    costs['execution_budget']['totals'].update(proposal_calls=7,active_seconds=1600,tokens=306871)
    history={str(p):file_digest(p) for p in parent.rglob('*') if p.is_file()}
    monkeypatch.setattr(continuation,'parent_state',lambda _:(copy.deepcopy(old),copy.deepcopy(costs),dict(history)))
    plan=entry.prepare(tmp_path/'replay',tmp_path/'docs/explicit.txt',profile_root=tmp_path/'profile',
                       protocol_version='v3',previous=parent,replay_frontend=True)
    assert plan['frontend_mode']=='retained_compilation_replay'
    assert plan['campaign']['limits']['max_tokens']==293129
    stages=plan['campaign']['token_allocation']['stages']
    assert set(stages)=={'production','construction','repair'}
    assert stages['construction']['reserve_after_tokens']==60000
    assert plan['continuation']['cumulative_costs']==costs


@pytest.mark.parametrize('outcome', ['ACCEPTED', 'BUDGET_EXHAUSTED', 'frontend_stop',
                                     'preflight_error', 'downstream_error'])
def test_frozen_run_sequence_and_honest_failure(tmp_path, monkeypatch, outcome):
    root = project(tmp_path, monkeypatch)
    entry.prepare(root, tmp_path/'docs/explicit.txt', profile_root=tmp_path/'profile')
    calls = []

    def preflight(profile, registry, roots):
        calls.append('preflight')
        if outcome == 'preflight_error':
            raise ValueError('profile mismatch')

    def author(folder):
        assert folder == root
        calls.append('author')
        return outcome != 'frontend_stop'

    def run(folder, profile_root):
        assert folder == root and profile_root == tmp_path/'profile'
        calls.append('native')
        if outcome == 'downstream_error':
            raise RuntimeError('native failed')
        return dict(status=outcome, reason='retained native outcome')

    monkeypatch.setattr(repository_profile, 'register_repository_profile', preflight)
    monkeypatch.setattr(entry, 'author', author)
    monkeypatch.setattr(native, 'run', run)
    assert entry.run_all(root) is (outcome == 'ACCEPTED')
    result = load(root/'workflow_result.json')
    expected = ('ERROR' if outcome.endswith('error') else
                'UNRESOLVED' if outcome == 'frontend_stop' else outcome)
    assert result['status'] == expected
    assert not result['candidate_takeover'] and not result['scientific_signoff']
    assert not result['history_reclassified']
    assert calls == (['preflight'] if outcome == 'preflight_error' else
                     ['preflight', 'author'] if outcome == 'frontend_stop' else
                     ['preflight', 'author', 'native'])
    assert result['execution_budget']['totals']['solver_runs'] == 0  # no fake native execution
    before = (root/'workflow_result.json').read_bytes()
    with pytest.raises(ValueError, match='no implicit restart'):
        entry.run_all(root)
    assert (root/'workflow_result.json').read_bytes() == before
