"""Cumulative accounting and explicit recovery; fixtures are not model evidence."""
import copy
import json
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded
from clothbenchagent.scene_verifier.session import SceneSession
from tests.test_scene_package_pipeline import tmp_path, session_fixture
from tests.test_construction_recovery import InjectedCrash


def budget_spec(root):
    return {'schema_version': 'execution-budget-v1', 'root': str(root/'total_budget'), 'task_id': 'explicit-engineering-fixture',
            'limits': {'production_runs': 2, 'solver_runs': 4, 'proposal_calls': 3, 'tool_calls': 30,
                       'tokens': 300, 'active_seconds': 120}}


def budget_session(root, spec=None):
    template = session_fixture(root, skill_mode='off')
    plan = copy.deepcopy(template.plan)
    plan['execution_budget'] = spec or budget_spec(root)
    return SceneSession(root/'budget_session', template.instance, template.files, template.mapping_definition,
                        template.capabilities, plan, template.repository_root, skill_mode='off')


def test_leaf_roles_share_one_total_and_replay_does_not_double_charge(tmp_path):
    spec = budget_spec(tmp_path)
    owner = ExecutionBudget(spec)
    calls = []
    for kind in ('production', 'proposal', 'solver'):
        def operation(a):
            calls.append(a)
            return {'synthetic': True}
        owner.run(kind, tmp_path/kind, 'one', {'kind': kind}, 1, operation,
                  tool_calls=5 if kind=='production' else 0, tokens=10 if kind=='proposal' else 0)
    assert len(calls) == 3
    restored = ExecutionBudget(spec)
    assert restored.run('solver', tmp_path/'solver', 'one', {'kind': 'solver'}, 1,
                        lambda a: pytest.fail('must not run again')) == {'synthetic': True}
    totals = restored.summary()['totals']
    assert totals['production_runs'] == totals['proposal_calls'] == totals['solver_runs'] == 1
    assert totals['tool_calls'] == 5 and totals['tokens'] == 10
    with pytest.raises(ValueError, match='different work'):
        restored.run('solver', tmp_path/'solver', 'one', {'changed': True}, 1, lambda a: None)


def test_total_exhaustion_stops_before_callback_and_cannot_reset(tmp_path):
    spec = budget_spec(tmp_path)
    spec['limits']['solver_runs'] = 0
    owner = ExecutionBudget(spec)
    with pytest.raises(WorkflowBudgetExceeded):
        owner.run('solver', tmp_path/'solver', 'one', {}, 1, lambda a: pytest.fail('not authorized'))
    assert owner.journal.rows() == []
    changed = copy.deepcopy(spec)
    changed['limits']['solver_runs'] = 99
    with pytest.raises(ValueError, match='identity'):
        ExecutionBudget(changed)


def test_unknown_crash_keeps_reservation_and_blocks_other_roles(tmp_path):
    owner = ExecutionBudget(budget_spec(tmp_path))
    with pytest.raises(InjectedCrash):
        owner.run('production', tmp_path/'p', 'one', {}, 5,
                  lambda a: (_ for _ in ()).throw(InjectedCrash()), tool_calls=7)
    assert owner.journal.totals()['active_seconds'] == 5
    with pytest.raises(ValueError, match='missing owner receipt'):
        owner.reconcile(1)
    with pytest.raises(RuntimeError, match='unreconciled'):
        owner.run('proposal', tmp_path/'q', 'two', {}, 1, lambda a: None, tokens=3)


def test_receipt_before_commit_recovers_without_refund_or_repeat(tmp_path, monkeypatch):
    owner = ExecutionBudget(budget_spec(tmp_path))
    monkeypatch.setattr(owner.journal, 'finish', lambda *a: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.run('production', tmp_path/'p', 'one', {}, 1, lambda a: {'ok': True}, tool_calls=3)
    restored = ExecutionBudget(budget_spec(tmp_path))
    restored.reconcile(1)
    restored.reconcile(1)
    assert restored.journal.totals()['production_runs'] == 1
    assert restored.run('production', tmp_path/'p', 'one', {}, 1, lambda a: pytest.fail('no replay')) == {'ok': True}


def test_real_owner_solver_entry_consumes_total_budget(tmp_path):
    owner = budget_session(tmp_path)
    result = owner.run()
    assert result['status'] == 'ACCEPTED', result
    totals = ExecutionBudget(owner.plan['execution_budget']).journal.totals()
    assert totals['solver_runs'] == result['solver_executions'] == 3
    assert totals['active_seconds'] >= result['solver_seconds']
    assert totals['production_runs'] == totals['proposal_calls'] == 0


@pytest.mark.parametrize('window', ['after_process', 'after_execution_record', 'before_parse'])
def test_completed_solver_crash_recovers_without_duplicate_execution(tmp_path, monkeypatch, window):
    import clothbenchagent.scene_verifier.session as module
    owner = budget_session(tmp_path)
    original_run, original_write, original_extract = module._run_process, module.immutable_json, module.extract_observations
    if window == 'after_process':
        def run(*a):
            original_run(*a)
            raise InjectedCrash()
        monkeypatch.setattr(module, '_run_process', run)
    elif window == 'after_execution_record':
        def write(path, value):
            result = original_write(path, value)
            if Path(path).parent.name == 'execution_records': raise InjectedCrash()
            return result
        monkeypatch.setattr(module, 'immutable_json', write)
    else:
        monkeypatch.setattr(module, 'extract_observations', lambda *a: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.evaluate_stage('loaded')
    monkeypatch.setattr(module, '_run_process', original_run)
    monkeypatch.setattr(module, 'immutable_json', original_write)
    monkeypatch.setattr(module, 'extract_observations', original_extract)
    with pytest.raises(ValueError, match='unaccounted subprocess'):
        SceneSession.resume(owner.root)
    restored = SceneSession.resume(owner.root, reconcile_executions=True)
    assert restored.solver_executions == 1
    assert restored.has_permit('loaded')
    result = restored.run()
    assert result['status'] == 'ACCEPTED', result
    assert result['solver_executions'] == 3
    total = ExecutionBudget(owner.plan['execution_budget'])
    assert total.journal.totals()['solver_runs'] == 3
    assert len(list((owner.root/'executions').iterdir())) == 3
    if window == 'after_process':
        assert total.journal.rows()[0]['charged']['active_seconds'] == 5


@pytest.mark.parametrize('bad', ['raw', 'input', 'launch', 'missing_receipt'])
def test_interrupted_native_recovery_rejects_changed_evidence(tmp_path, monkeypatch, bad):
    import clothbenchagent.scene_verifier.session as module
    owner = budget_session(tmp_path)
    original = module._run_process
    def crash(*a):
        original(*a)
        raise InjectedCrash()
    monkeypatch.setattr(module, '_run_process', crash)
    with pytest.raises(InjectedCrash): owner.evaluate_stage('loaded')
    output = next((owner.root/'executions').iterdir())
    if bad == 'raw': (output/'raw.json').write_text('{}')
    elif bad == 'input': Path(owner.files['config']['path']).write_text('{}')
    elif bad == 'launch': next((owner.root/'execution_launches').iterdir()).write_text('{}')
    else: (output/'process_result.json').rename(output/'lost_receipt.fixture')
    with pytest.raises((ValueError, KeyError)):
        SceneSession.resume(owner.root, reconcile_executions=True)
    assert ExecutionBudget(owner.plan['execution_budget']).journal.rows()[0]['status'] == 'RESERVED'


def test_cli_execution_budget_does_not_launch_anything(tmp_path, capsys):
    from clothbenchagent.cli import main
    path = immutable_json(tmp_path/'total.json', budget_spec(tmp_path))
    assert main(['scene-package', 'execution-budget', '--authority', str(path)]) == 0
    assert ExecutionBudget(budget_spec(tmp_path)).journal.rows() == []


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS') != '1', reason='real Blender opt-in required')
def test_real_blender_entry_and_solver_share_same_total(tmp_path):
    from clothbenchagent.scene_production import SceneProduction
    from tests.test_scene_production import authoring_fixture
    request, proposal, audit, policy = authoring_fixture()
    spec = budget_spec(tmp_path)
    policy['execution_budget'] = spec
    production = SceneProduction(tmp_path/'production', request, policy)
    result = production.run(proposal, audit)
    assert result['status'] == 'PRODUCED', result
    assert production.run(proposal, audit) == result
    scene = budget_session(tmp_path, spec)
    assert scene.run()['status'] == 'ACCEPTED'
    totals = ExecutionBudget(spec).journal.totals()
    assert totals['production_runs'] == 1 and totals['solver_runs'] == 3
    assert totals['tool_calls'] == len(proposal['recipe'])
    # The solver is synthetic and NOT consuming these Blender assets; this
    # test proves shared accounting, not a physical production-to-MSC chain.


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real isolation opt-in required')
def test_isolated_shared_proposal_debits_total_once(tmp_path):
    from tests.test_shared_proposal_budget import shared_fixture, stage_context
    spec = budget_spec(tmp_path)
    campaign = {'root': str(tmp_path/'campaign'), 'campaign_id': 'fixture-total-linked', 'skill_mode': 'off',
                'limits': {'max_calls': 3, 'max_seconds': 20, 'max_tokens': 300}, 'execution_budget': spec}
    provider, _ = shared_fixture(tmp_path, campaign=campaign)
    c = stage_context()
    assert provider.invoke(c, 'one') == provider.invoke(c, 'one')
    totals = ExecutionBudget(spec).journal.totals()
    assert totals['proposal_calls'] == provider.journal.totals()['calls'] == 1
    assert totals['tokens'] == 3
