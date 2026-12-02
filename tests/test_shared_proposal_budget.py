"""Budget/recovery tests. Adapters are synthetic, never real model inference."""
import copy
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.shared_proposal_budget import SharedProposalCommand
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded
from tests.test_scene_package_pipeline import tmp_path
from tests.test_managed_workflows import provider_fixture, context
from tests.test_construction_recovery import InjectedCrash


def shared_fixture(root, stage='construction', campaign=None, task='synthetic-test-task', mode='off', access=None):
    folder = root/stage
    folder.mkdir()
    child, command = provider_fixture(folder)
    spec = load(command)
    if access:
        spec.update(schema_version='isolated-proposal-command-v2', candidate_access=access,
                    ledger_root=str(folder/'source_child'))
        command = immutable_json(folder/'child_v2.json', spec)
    campaign = campaign or {'root': str(root/'campaign'), 'campaign_id': 'synthetic-cross-stage-test', 'skill_mode': mode,
                            'limits': {'max_calls': 3, 'max_seconds': 20, 'max_tokens': 300}}
    wrapper = {'schema_version': 'shared-proposal-command-v1', 'campaign': campaign,
               'stage': {'id': stage, 'task_identity': task},
               'provider': {'command_file': str(command), 'sha256': file_digest(command)}}
    path = immutable_json(folder/'shared.json', wrapper)
    return SharedProposalCommand(path, folder/'ignored', folder, 20), path


def stage_context(stage='construction', **extra):
    c = context()
    c.update(task_type={'production': 'production_recipe_repair', 'construction': 'initial_scene_construction',
                        'repair': 'diagnostic_scene_repair'}[stage])
    c.update(extra)
    return c


def synthetic_child(monkeypatch, owner, tokens=3):
    """In-process unit double; no process, token billing or physics claim."""
    seen = []
    def invoke(c, key):
        seen.append(copy.deepcopy(c))
        owner.child.last_receipt = {'provider_key': key, 'context_digest': digest(c),
            'charged': {'calls': 1, 'seconds': 0, 'tokens': tokens}, 'usage_basis': 'synthetic unit double'}
        return {'type': 'investigation', 'findings': 'synthetic'}
    monkeypatch.setattr(owner.child, 'invoke', invoke)
    return seen


def test_all_three_stages_share_calls_and_tokens_across_reopen(tmp_path, monkeypatch):
    first, path = shared_fixture(tmp_path, 'production')
    campaign = first.spec['campaign']
    second, _ = shared_fixture(tmp_path, 'construction', campaign)
    third, _ = shared_fixture(tmp_path, 'repair', campaign)
    for stage, owner in [('production', first), ('construction', second), ('repair', third)]:
        seen = synthetic_child(monkeypatch, owner)
        owner.invoke(stage_context(stage), stage)
        assert len(seen) == 1
    from clothbenchagent.agent_run import SceneProposalCommand
    reopened = SceneProposalCommand(path, tmp_path/'new_callsite', tmp_path/'production', 20)
    assert isinstance(reopened, SharedProposalCommand)
    totals = reopened.summary()['totals']
    assert totals['calls'] == 3 and totals['tokens'] == 9
    with pytest.raises(WorkflowBudgetExceeded):
        reopened.invoke(stage_context('production'), 'fourth')
    assert len(reopened.child.journal.rows()) == 0  # unit double did not execute


def test_remaining_token_allowance_is_delivered_before_child_runs(tmp_path, monkeypatch):
    owner, _ = shared_fixture(tmp_path)
    seen = synthetic_child(monkeypatch, owner, 290)
    # Actual adapter overrun is retained, cannot become an accepted proposal.
    with pytest.raises(WorkflowBudgetExceeded):
        owner.invoke(stage_context(), 'overrun')
    assert owner.journal.rows()[0]['status'] == 'BUDGET_EXCEEDED'
    assert owner.summary()['totals']['tokens'] == 290
    synthetic_child(monkeypatch, owner, 3)
    owner.invoke(stage_context(), 'remaining')
    assert load(owner.root/'call_2/binding.json')['child_context']['agent_token_allowance'] == 10
    assert seen[0]['agent_token_allowance'] == 100


def test_execution_and_physical_repair_share_the_same_budget(tmp_path,monkeypatch):
    owner,_=shared_fixture(tmp_path,'repair')
    seen=synthetic_child(monkeypatch,owner)
    owner.invoke(stage_context('repair'),'physical')
    owner.invoke(stage_context('repair',task_type='execution_input_repair'),'execution')
    assert len(seen)==2 and owner.summary()['totals']['calls']==2


@pytest.mark.parametrize('stage',['production','construction'])
def test_execution_repair_cannot_use_another_stage_budget(tmp_path,monkeypatch,stage):
    owner,_=shared_fixture(tmp_path,stage)
    seen=synthetic_child(monkeypatch,owner)
    with pytest.raises(ValueError,match='wrong shared budget stage'):
        owner.invoke(stage_context(stage,task_type='execution_input_repair'),'wrong')
    assert not seen and not owner.journal.rows()


@pytest.mark.parametrize('bad', ['task', 'mode', 'stage', 'tokens', 'time'])
def test_bad_context_rejected_before_shared_reservation(tmp_path, monkeypatch, bad):
    owner, _ = shared_fixture(tmp_path)
    seen = synthetic_child(monkeypatch, owner)
    c = stage_context()
    if bad == 'task': c['owner_task_identity'] = 'another-task'
    elif bad == 'mode': c['skill_mode'] = 'on'
    elif bad == 'stage': c['task_type'] = 'diagnostic_scene_repair'
    elif bad == 'tokens': c['agent_token_allowance'] = 0
    else: c['agent_call_timeout_seconds'] = 0
    with pytest.raises(ValueError):
        owner.invoke(c, 'invalid')
    assert owner.journal.rows() == [] and seen == []


def test_immutable_members_and_budget_cannot_be_swapped_to_reset_cost(tmp_path):
    owner, path = shared_fixture(tmp_path)
    spec = load(path)
    spec['campaign']['limits']['max_calls'] += 1
    altered = immutable_json(tmp_path/'more.json', spec)
    with pytest.raises(ValueError, match='identity'):
        SharedProposalCommand(altered, tmp_path/'unused', tmp_path/'construction', 20)
    spec = load(path)
    spec['stage']['task_identity'] = 'replacement-task'
    altered = immutable_json(tmp_path/'task.json', spec)
    with pytest.raises(ValueError):
        SharedProposalCommand(altered, tmp_path/'unused', tmp_path/'construction', 20)
    assert owner.journal.rows() == []


def test_response_replay_is_free_but_different_work_and_tampering_rejected(tmp_path, monkeypatch):
    owner, _ = shared_fixture(tmp_path)
    seen = synthetic_child(monkeypatch, owner)
    c = stage_context()
    result = owner.invoke(c, 'one')
    assert owner.invoke(c, 'one') == result
    assert len(seen) == 1 and owner.journal.totals()['calls'] == 1
    with pytest.raises(ValueError, match='different work'):
        owner.invoke(dict(c, extra=True), 'one')
    (owner.root/'call_1/response.json').write_text('{}')
    with pytest.raises(ValueError, match='response changed'):
        owner.invoke(c, 'one')


def test_pending_work_blocks_other_stages_and_one_writer(tmp_path):
    owner, _ = shared_fixture(tmp_path)
    other, _ = shared_fixture(tmp_path, 'repair', owner.spec['campaign'])
    owner.journal.reserve('pending', stage_context(), {'calls': 1, 'seconds': 3, 'tokens': 100})
    with pytest.raises(RuntimeError, match='unreconciled'):
        other.invoke(stage_context('repair'), 'another')
    with owner.journal.writer():
        with pytest.raises(RuntimeError, match='active writer'):
            other.invoke(stage_context('repair'), 'another')


def test_enrolled_child_cannot_bypass_global_budget_via_standalone_entry(tmp_path):
    from clothbenchagent.proposal_provider import IsolatedProposalCommand
    owner, _ = shared_fixture(tmp_path)
    standalone = IsolatedProposalCommand(owner.child_file, tmp_path/'ignored', tmp_path/'construction', 20)
    with pytest.raises(ValueError, match='shared budget owner'):
        standalone.invoke(stage_context(), 'bypass')
    with pytest.raises(ValueError, match='no shared reservation'):
        owner.child.invoke(stage_context(), 'bypass')
    assert owner.journal.rows() == standalone.journal.rows() == []


def test_shared_cli_reports_cost_without_invoking_adapter(tmp_path, capsys):
    from clothbenchagent.cli import main
    owner, path = shared_fixture(tmp_path)
    assert main(['scene-package', 'proposal-budget', '--proposal-command', str(path),
                 '--repository-root', str(tmp_path/'construction'), '--output-root', str(tmp_path/'unused'),
                 '--caller-seconds', '20']) == 0
    assert 'proposal calls only' in capsys.readouterr()[0]
    assert owner.journal.rows() == owner.child.journal.rows() == []


def test_shared_exhaustion_is_budget_outcome_at_construction_boundary(tmp_path, monkeypatch):
    from tests.test_scene_construction import build_fixture
    owner = build_fixture(tmp_path)
    campaign = {'root': str(tmp_path/'campaign'), 'campaign_id': 'explicit-one-call-test', 'skill_mode': 'off',
                'limits': {'max_calls': 1, 'max_seconds': 20, 'max_tokens': 100}}
    provider, _ = shared_fixture(tmp_path, campaign=campaign, task=owner.instance['instance_digest'])
    seen = synthetic_child(monkeypatch, provider)
    provider.invoke(stage_context(owner_task_identity=owner.instance['instance_digest']), 'already-spent')
    result = owner.run(provider)
    assert result['status'] == 'BUDGET_EXHAUSTED', result
    assert len(seen) == provider.journal.totals()['calls'] == 1


def test_shared_exhaustion_is_budget_outcome_at_repair_boundary(tmp_path):
    from tests.test_scene_construction import build_fixture, construction_proposal
    owner = build_fixture(tmp_path)
    def exhausted(c):
        raise WorkflowBudgetExceeded('synthetic shared proposal cap reached')
    result = owner.run(lambda c: construction_proposal(owner, c, offset=1), True, exhausted)
    assert result['status'] == 'BUDGET_EXHAUSTED', result
    assert result['scene_result']['solver_executions'] == 1 and result['repair_attempts'] == 0


def test_unknown_child_state_keeps_full_reservation_and_does_not_retry(tmp_path, monkeypatch):
    owner, _ = shared_fixture(tmp_path)
    import clothbenchagent.shared_proposal_budget as module
    original = module.immutable_json
    def lose_receipt(path, value):
        if Path(path).name == 'receipt.json': raise InjectedCrash()
        return original(path, value)
    monkeypatch.setattr(module, 'immutable_json', lose_receipt)
    monkeypatch.setattr(owner.child, 'invoke', lambda *a: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.invoke(stage_context(), 'lost')
    with pytest.raises(ValueError, match='launch state unknown'):
        owner.reconcile(1)
    assert owner.journal.rows()[0]['status'] == 'RESERVED'
    assert owner.journal.totals()['tokens'] == 100


def test_owner_receipt_reconciles_crash_before_shared_commit(tmp_path, monkeypatch):
    owner, path = shared_fixture(tmp_path)
    synthetic_child(monkeypatch, owner)
    monkeypatch.setattr(owner.journal, 'finish', lambda *a: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.invoke(stage_context(), 'one')
    reopened = SharedProposalCommand(path, tmp_path/'ignored', tmp_path/'construction', 20)
    reopened.reconcile(1)
    reopened.reconcile(1)
    assert reopened.journal.rows()[0]['status'] == 'COMPLETE'
    assert reopened.journal.totals()['calls'] == 1 and reopened.journal.totals()['tokens'] == 3


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real kernel isolation requires opt-in')
def test_three_real_isolated_adapters_share_budget_and_fourth_is_not_launched(tmp_path):
    first, _ = shared_fixture(tmp_path, 'production')
    second, _ = shared_fixture(tmp_path, 'construction', first.spec['campaign'])
    third, _ = shared_fixture(tmp_path, 'repair', first.spec['campaign'])
    for stage, owner in [('production', first), ('construction', second), ('repair', third)]:
        c = stage_context(stage)
        if stage == 'production':
            c['previous_proposal'] = {'recipe': [{'parameters': {'size': [2, 1]}}]}
        assert isinstance(owner.invoke(c, stage), dict)
    assert first.journal.totals()['calls'] == 3 and first.journal.totals()['tokens'] == 9
    with pytest.raises(WorkflowBudgetExceeded):
        third.invoke(stage_context('repair'), 'fourth')
    assert all(len(p.child.journal.rows()) == 1 for p in (first, second, third))


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real kernel isolation requires opt-in')
def test_real_isolated_child_receipt_recovers_lost_shared_parent(tmp_path, monkeypatch):
    import clothbenchagent.shared_proposal_budget as module
    owner, path = shared_fixture(tmp_path)
    original = module.immutable_json
    def lose_receipt(path, value):
        if Path(path).name == 'receipt.json': raise InjectedCrash()
        return original(path, value)
    monkeypatch.setattr(module, 'immutable_json', lose_receipt)
    with pytest.raises(InjectedCrash):
        owner.invoke(stage_context(), 'one')
    assert len(owner.child.journal.rows()) == 1
    monkeypatch.setattr(module, 'immutable_json', original)
    reopened = SharedProposalCommand(path, tmp_path/'ignored', tmp_path/'construction', 20)
    reopened.reconcile(1)
    assert reopened.invoke(stage_context(), 'one')['type'] == 'investigation'
    assert len(reopened.child.journal.rows()) == reopened.journal.totals()['calls'] == 1
    assert reopened.journal.totals()['seconds'] == 3  # unknown outer duration charged fully
    assert reopened.journal.totals()['tokens'] == 3


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real kernel isolation requires opt-in')
@pytest.mark.parametrize('mode', ['on', 'off'])
def test_isolated_construction_and_repair_spend_one_shared_budget(tmp_path, monkeypatch, mode):
    from tests.test_scene_construction import build_fixture, construction_proposal
    owner = build_fixture(tmp_path, mode)
    access = {'repository_root': str(owner.repository), 'file_ids': {'config': 'config', 'driver': 'source'},
              'max_file_bytes': 1024*1024, 'max_total_bytes': 2*1024*1024}
    construction, _ = shared_fixture(tmp_path, task=owner.instance['instance_digest'], mode=mode, access=access)
    repair, _ = shared_fixture(tmp_path, 'repair', construction.spec['campaign'], owner.instance['instance_digest'], mode, access)
    original = owner.context
    def initial(candidate, feedback=None):
        c = original(candidate, feedback)
        c['fixture_response'] = construction_proposal(owner, c, offset=1)
        return c
    monkeypatch.setattr(owner, 'context', initial)
    original_repair = repair.__class__.invoke
    # Fixture action is added by the test at the owner/provider interface, not
    # concealed in the shipped wrapper as a model's diagnosis.
    def fixture_repair(c):
        return original_repair(repair, dict(c, fixture_action='repair_offset_from_view'), 'known-offset-test')
    result = owner.run(construction, True, fixture_repair)
    assert result['status'] == 'ACCEPTED', result
    assert result['evidence_basis'] == 'synthetic_fixture'
    assert result['agent_calls'] == construction.journal.totals()['calls'] == 2
    assert construction.journal.totals()['tokens'] == 6
    assert result['repair_attempts'] == 1 and result['solver_executions'] == 4
    assert len(construction.child.journal.rows()) == len(repair.child.journal.rows()) == 1
