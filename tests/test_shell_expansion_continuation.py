"""Synthetic continuation/accounting controls; these are NOT autonomous trials."""
import copy
from pathlib import Path

import pytest

from clothbenchagent.workflow_budget import WorkflowJournal
from clothbenchagent.contracts.scene_package import immutable_json
from tools.continue_shell_expansion import (remaining_budgets, cumulative_usage,
    settled_rows, verify_old_ledgers, relocated_policy, verify_origin)


def budget_fixture():
    total = {'limits': {'production_runs': 2, 'solver_runs': 9, 'proposal_calls': 8,
                       'tool_calls': 24, 'tokens': 600000, 'active_seconds': 12000}}
    authority = {'execution_budget': total, 'campaign': {
        'limits': {'max_calls': 8, 'max_seconds': 4500, 'max_tokens': 600000},
        'skill_mode': 'off', 'service_retry': {'fixture': True}}}
    result = {'solver_executions': 0, 'repair_attempts': 0, 'scene_run_dir': None,
              'agent_calls': 1, 'agent_seconds': 69.978,
              'execution_budget': {'totals': {'production_runs': 1, 'solver_runs': 0,
                  'proposal_calls': 2, 'tool_calls': 4, 'tokens': 228996, 'active_seconds': 129.821}},
              'proposal_budget': {'totals': {'calls': 2, 'seconds': 128.915, 'tokens': 228996}}}
    instance = {'budgets': {'max_agent_calls': 6, 'max_agent_seconds': 3600}}
    return authority, result, instance


def test_failed_calls_and_time_are_not_refunded(tmpdir):
    a, r, i = budget_fixture(); original = copy.deepcopy((a, r, i))
    total, campaign = remaining_budgets(Path(str(tmpdir)), a, r, i)
    assert campaign['limits']['max_calls'] == 5  # 6 downstream - 1 interrupted
    assert campaign['limits']['max_seconds'] == 3530
    assert total['limits']['active_seconds'] == 11870
    assert total['limits']['proposal_calls'] == 6  # total pipeline 8 - 2
    assert total['limits']['tool_calls'] == 20
    assert total['limits']['production_runs'] == 0
    assert total['limits']['solver_runs'] == 9
    assert total['token_mode'] == campaign['token_mode'] == 'observe_only'
    assert (a, r, i) == original


@pytest.mark.parametrize('field,value', [('solver_executions', 1), ('repair_attempts', 1), ('scene_run_dir', '/some/scene')])
def test_native_or_repair_work_cannot_be_forgotten(tmpdir, field, value):
    a, r, i = budget_fixture(); r[field] = value
    with pytest.raises(ValueError, match='only pre-native'):
        remaining_budgets(Path(str(tmpdir)), a, r, i)


@pytest.mark.parametrize('field', ['proposal_calls', 'solver_runs', 'tool_calls', 'active_seconds'])
def test_prior_overrun_blocks_continuation(tmpdir, field):
    a, r, i = budget_fixture()
    r['execution_budget']['totals'][field] = a['execution_budget']['limits'][field] + 1
    with pytest.raises(ValueError, match='already exceeded'):
        remaining_budgets(Path(str(tmpdir)), a, r, i)


def test_package_call_limit_cannot_be_reset(tmpdir):
    a, r, i = budget_fixture(); r['agent_calls'] = 6
    with pytest.raises(ValueError, match='no remaining'):
        remaining_budgets(Path(str(tmpdir)), a, r, i)


def test_historical_unknown_usage_never_becomes_exact():
    prior = {'calls': [1, 2], 'total_tokens': 194465, 'complete': False}
    current = {'calls': [3], 'total_tokens': 250000, 'complete': True}
    result = cumulative_usage(prior, current, 228996, 250000)
    assert result['observed_total_tokens'] == 444465
    assert result['accounted_tokens'] == 478996
    assert result['exact_total_tokens'] is None and result['usage_complete'] is False
    assert result['prior_calls'] + result['new_calls'] == 3


def test_readonly_missing_journal_is_not_created(tmpdir):
    root = Path(str(tmpdir)) / 'absent'
    with pytest.raises(ValueError, match='missing'): settled_rows(root)
    assert not root.exists()


def test_unresolved_prior_work_cannot_be_restarted(tmpdir):
    root = Path(str(tmpdir)); journal = WorkflowJournal(root, {'fixture': True}, {'calls': 2})
    ident, _ = journal.reserve('old', {'fixture': True}, {'calls': 1})
    with pytest.raises(ValueError, match='unreconciled'): settled_rows(root)
    journal.finish(ident, 'ERROR', {'calls': 1}, {'fixture': True})
    before = (root / 'budget.sqlite').read_bytes()
    assert settled_rows(root) == journal.rows()
    assert (root / 'budget.sqlite').read_bytes() == before


def test_relocation_changes_only_candidate_destination_and_total_ledger(tmpdir, monkeypatch):
    from tools import continue_shell_expansion as mod
    base = Path(str(tmpdir)); monkeypatch.setattr(mod, 'ROOT', base)
    old = base / 'old'; new = base / 'new'
    policy = {'candidate_namespace': 'old/candidates', 'dependencies': {'fixture': 'unchanged'},
              'plan': {'execution_budget': {'old': True}, 'stages': {'formal': {'steps': 60}},
                       'repair_policy': {'fields': ['mode']}, 'physics': {'dt': .02}}}
    immutable_json(old / 'construction_policy.json', policy)
    updated = relocated_policy(old, new, {'new': True})
    expected = copy.deepcopy(policy); expected['candidate_namespace'] = 'new/candidates'
    expected['plan']['execution_budget'] = {'new': True}
    assert updated == expected
    assert policy['plan']['execution_budget'] == {'old': True}


def test_saved_summary_cannot_refund_durable_costs(tmpdir):
    root = Path(str(tmpdir)); journal = WorkflowJournal(root / 'execution_budget', {'fixture': True}, {'calls': 2})
    ident, _ = journal.reserve('old', {}, {'calls': 1})
    journal.finish(ident, 'ERROR', {'calls': 1}, {})
    with pytest.raises(ValueError, match='differs from durable'):
        verify_old_ledgers(root, {'execution_budget': {'work': [], 'totals': {'calls': 0}}})


def test_continuation_origin_requires_versioned_authority(tmpdir):
    root = Path(str(tmpdir))
    immutable_json(root / 'batch_plan.json', {'schema_version': 'other', 'cases': ['sphere_drape']})
    with pytest.raises(ValueError, match='wrong continuation identity'):
        verify_origin(root, 'sphere_drape')


def origin_fixture(tmpdir, monkeypatch):
    import json
    from tools import continue_shell_expansion as mod
    from clothbenchagent.contracts.scene_package import file_digest
    base = Path(str(tmpdir)); monkeypatch.setattr(mod, 'ROOT', base)
    previous = base / 'prior'; old = previous / 'runs/sphere_drape'
    batch = base / 'continuation'; root = batch / 'runs/sphere_drape'
    a, r, i = budget_fixture()
    r.update(status='BUDGET_EXHAUSTED', reason='provider stopped live before more work: insufficient_reserve_for_next_model_response')
    policy = {'candidate_namespace': 'prior/candidates', 'plan': {'execution_budget': a['execution_budget'],
              'stages': {'formal': {'steps': 60, 'dt': .02}}, 'repair_policy': {'fields': ['mode']}}}
    immutable_json(previous / 'batch_plan.json', {'schema_version': 'shell-expansion-batch-v1'})
    for name, value in [('authority.json', a), ('result.json', r), ('construction_policy.json', policy)]:
        immutable_json(old / name, value)
    for name in mod.COPIED:
        immutable_json(old / name, i if name == 'frozen_instance.json' else {'fixture': name})
        immutable_json(root / name, i if name == 'frozen_instance.json' else {'fixture': name})
    total, campaign = remaining_budgets(root, a, r, i)
    for name in ('specification.json', 'request.json', 'owner_package.json', 'owner_intent.json'):
        immutable_json(batch / 'protocols/sphere_drape' / name, {'fixture': name})
    plan = {'schema_version': mod.SCHEMA, 'cases': ['sphere_drape', 'incline_slide'],
            'prior_batch': str(previous), 'prior_plan_sha256': file_digest(previous / 'batch_plan.json'),
            'history': {'sphere_drape': {'inventory': mod.inventory(old),
                        'remaining_execution_budget': total, 'remaining_campaign': campaign}}}
    immutable_json(batch / 'batch_plan.json', plan)
    immutable_json(root / 'authority.json', {'batch_plan_sha256': file_digest(batch / 'batch_plan.json'),
        'execution_budget': total, 'campaign': campaign, 'continuation_origin': str(old),
        'candidate_takeover': False, 'no_external_mesh_inputs': True})
    immutable_json(root / 'construction_policy.json', relocated_policy(old, root, total))
    # Only historical SQLite/source validation is stubbed; actual immutable input,
    # inventory, remaining-budget and policy comparisons run below.
    monkeypatch.setattr(mod, 'verify_retained_plan', lambda p: {'schema_version': 'shell-expansion-batch-v1'})
    monkeypatch.setattr(mod, 'verify_old_ledgers', lambda p, result: None)
    assert verify_origin(batch, 'sphere_drape') == old
    return batch, root, old, json


def test_modified_original_evidence_blocks_continuation(tmpdir, monkeypatch):
    batch, root, old, _ = origin_fixture(tmpdir, monkeypatch)
    (old / 'result.json').write_text('{}')
    with pytest.raises(ValueError, match='cost evidence changed'): verify_origin(batch, 'sphere_drape')


def test_changed_task_is_not_a_continuation(tmpdir, monkeypatch):
    batch, root, old, _ = origin_fixture(tmpdir, monkeypatch)
    (root / 'frozen_instance.json').write_text('{}')
    with pytest.raises(ValueError, match='changed task/input'): verify_origin(batch, 'sphere_drape')


def test_physics_cannot_be_relaxed_for_continuation(tmpdir, monkeypatch):
    batch, root, old, json = origin_fixture(tmpdir, monkeypatch)
    path = root / 'construction_policy.json'; policy = json.loads(path.read_text())
    policy['plan']['stages']['formal']['steps'] = 5
    path.write_text(json.dumps(policy))
    with pytest.raises(ValueError, match='changed physics'): verify_origin(batch, 'sphere_drape')


def test_remaining_budget_cannot_be_increased(tmpdir, monkeypatch):
    batch, root, old, json = origin_fixture(tmpdir, monkeypatch)
    path = batch / 'batch_plan.json'; plan = json.loads(path.read_text())
    plan['history']['sphere_drape']['remaining_campaign']['limits']['max_calls'] += 1
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match='refunded or changed'): verify_origin(batch, 'sphere_drape')
