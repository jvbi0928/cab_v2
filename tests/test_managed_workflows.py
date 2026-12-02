"""Durability contracts plus explicitly opted-in real isolation/Blender tests."""
import copy
import json
import os
from pathlib import Path
import subprocess

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.workflow_budget import WorkflowJournal, WorkflowBudgetExceeded, process_identity, reconcile_stopped
from clothbenchagent.production_workflow import ProductionWorkflow, recipe_invalidation
from clothbenchagent.proposal_provider import IsolatedProposalCommand
from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_production import authoring_fixture


def authority():
    request, proposal, audit, policy = authoring_fixture()
    policy['budgets'].update(max_tool_calls=30, max_wall_seconds=120, max_asset_repairs=2, max_retries=1,
                             max_agent_calls=2, max_agent_tokens=1000)
    return {'schema_version': 'managed-production-v1', 'request': request, 'initial_proposal': proposal,
        'intent_audit': audit, 'policy': policy, 'asset_registry': {}, 'asset_root': '/home/gts/ClothBenchAgent',
        'allowed_recipe_fields': ['/recipe/0/parameters/size/0'], 'max_attempt_seconds': 30, 'skill_mode': 'off'}


def provider_fixture(tmp_path, required=True):
    adapter = Path(__file__).parent/'fixtures/proposal_adapter_fixture.py'
    spec = {'schema_version': 'isolated-proposal-command-v1', 'ledger_root': str(tmp_path/'provider_ledger'),
        'argv': ['/usr/bin/python3', str(adapter.resolve())], 'executable_sha256': file_digest('/usr/bin/python3'),
        'runtime_roots': ['/usr', '/bin', '/lib', '/lib64'],
        'read_files': [{'path': str(adapter.resolve()), 'sha256': file_digest(adapter)}], 'network': 'disabled',
        'environment': {}, 'usage_required': required,
        'limits': {'max_calls': 4, 'max_seconds': 30, 'seconds_per_call': 5, 'max_tokens': 1000,
                   'tokens_per_call': 100, 'max_output_bytes': 1024*1024, 'max_memory_bytes': 1024**3}}
    path = tmp_path/'provider.json'
    immutable_json(path, spec)
    return IsolatedProposalCommand(path, tmp_path/'ignored_callsite', tmp_path, 30), path


def context(action='echo'):
    return {'owner_task_identity': 'synthetic-test-task', 'skill_mode': 'off', 'skill': None, 'procedures': [],
            'agent_call_timeout_seconds': 3, 'fixture_action': action}


def test_budget_reservations_survive_reopen_and_unknown_is_not_free(tmp_path):
    limits = {'calls': 2, 'seconds': 10, 'tokens': 100}
    journal = WorkflowJournal(tmp_path/'j', {'task': 1}, limits)
    reservation = {'calls': 1, 'seconds': 5, 'tokens': 50}
    ident, old = journal.reserve('one', {'a': 1}, reservation)
    assert not old and journal.totals() == reservation
    reopened = WorkflowJournal(tmp_path/'j', {'task': 1}, limits)
    with pytest.raises(RuntimeError, match='unreconciled'):
        reopened.reserve('two', {}, reservation)
    with pytest.raises(ValueError, match='different work'):
        reopened.reserve('one', {'a': 2}, reservation)
    reopened.finish(ident, 'ERROR', reservation, {'usage': None})
    assert reopened.reserve('one', {'a': 1}, reservation) == (ident, True)
    second, _ = reopened.reserve('two', {}, reservation)
    reopened.finish(second, 'COMPLETE', reservation, {})
    with pytest.raises(WorkflowBudgetExceeded):
        reopened.reserve('three', {}, reservation)
    with pytest.raises(ValueError, match='identity'):
        WorkflowJournal(tmp_path/'j', {'task': 1}, dict(limits, calls=3))


def test_child_liveness_prevents_recovery_and_unknown_process_stops(tmp_path):
    journal = WorkflowJournal(tmp_path/'j', {}, {'calls': 2})
    ident, _ = journal.reserve('one', {}, {'calls': 1})
    p = tmp_path/'process.json'
    immutable_json(p, process_identity(os.getpid()))
    with pytest.raises(RuntimeError, match='still alive'):
        reconcile_stopped(journal, ident, p)
    with pytest.raises(ValueError):
        reconcile_stopped(journal, ident, tmp_path/'missing.json')
    child = subprocess.Popen(['/usr/bin/true'])
    child.wait()
    stopped = tmp_path/'stopped.json'
    immutable_json(stopped, {'pid': child.pid, 'boot_id': 'explicit-other-boot-fixture', 'start_ticks': '0'})
    reconcile_stopped(journal, ident, stopped)
    assert journal.rows()[0]['status'] == 'INTERRUPTED'
    assert journal.totals()['calls'] == 1


def test_recipe_dependency_invalidation_does_not_reuse_outputs():
    a = authority()['initial_proposal']
    b = copy.deepcopy(a)
    b['recipe'][0]['parameters']['size'][0] = 2
    r = recipe_invalidation(a, b)
    assert r['changed_operations'] == ['cloth']
    assert r['affected_operations'] == ['cloth', 'export', 'place']
    assert r['downstream_evidence_reuse'] is False


@pytest.mark.parametrize('bad', ['intent', 'check', 'mode', 'tool', 'unlisted_recipe'])
def test_managed_production_cannot_redefine_task_or_expand_recipe_authority(tmp_path, bad):
    a = authority()
    owner = ProductionWorkflow(tmp_path/'production', a)
    proposal = copy.deepcopy(a['initial_proposal'])
    if bad == 'intent': proposal['requirements'][0]['mandatory'] = False
    elif bad == 'check': proposal['scene_package']['checks'][0]['mandatory'] = False
    elif bad == 'mode': proposal['scene_package']['roles']['cloth']['mode'] = 'static'
    elif bad == 'tool': proposal['recipe'][0]['tool_version'] = '99'
    else: proposal['recipe'][1]['parameters']['radius'] = 4
    result = owner.attempt(proposal, 'one')
    assert result['status'] == 'REJECTED' and result['charged']['tool_calls'] == 0
    assert owner.journal.totals()['attempts'] == 1
    assert not list(owner.root.rglob('invocation.json'))
    reopened = ProductionWorkflow(owner.root)
    assert reopened.attempt(proposal, 'one') == result


def test_provider_factory_and_reopening_cannot_reset_budgets(tmp_path):
    provider, spec = provider_fixture(tmp_path)
    from clothbenchagent.agent_run import SceneProposalCommand
    second = SceneProposalCommand(spec, tmp_path/'another_callsite', tmp_path, 10)
    assert isinstance(second, IsolatedProposalCommand)
    provider.journal.reserve('one', {}, {'calls': 1, 'seconds': 5, 'tokens': 100})
    assert second.journal.totals() == provider.journal.totals()


def test_one_writer_and_failed_settlement_cannot_be_rewritten(tmp_path):
    journal = WorkflowJournal(tmp_path/'j', {}, {'calls': 1})
    with journal.writer():
        with pytest.raises(RuntimeError, match='active writer'):
            with journal.writer():
                pytest.fail('concurrent write admitted')
    ident, _ = journal.reserve('one', {}, {'calls': 1})
    journal.finish(ident, 'ERROR', {'calls': 1}, {'reason': 'synthetic failure'})
    with pytest.raises(ValueError, match='rewritten'):
        journal.finish(ident, 'COMPLETE', {'calls': 0}, {})


@pytest.mark.parametrize('proposal', [None, [], {'recipe': None}, {'recipe': [{}]}])
def test_malformed_recipe_is_settled_not_orphaned(tmp_path, proposal):
    owner = ProductionWorkflow(tmp_path/'production', authority())
    result = owner.attempt(proposal, 'one')
    assert result['status'] == 'REJECTED'
    assert result['charged']['tool_calls'] == 0
    assert owner.journal.rows()[0]['status'] != 'RESERVED'
    assert owner.attempt(proposal, 'one') == result


def test_retries_and_repairs_are_separate_and_never_reset(tmp_path):
    a = authority()
    owner = ProductionWorkflow(tmp_path/'production', a)
    bad = copy.deepcopy(a['initial_proposal'])
    bad['requirements'][0]['mandatory'] = False
    first = owner.attempt(bad, 'one')
    owner.attempt(bad, 'two')
    with pytest.raises(WorkflowBudgetExceeded):
        ProductionWorkflow(owner.root).attempt(bad, 'three')
    assert owner.journal.totals()['retries'] == 1
    assert owner.journal.totals()['asset_repairs'] == 0
    assert owner.attempt(bad, 'one') == first


def test_retained_agent_response_reused_after_crash_before_production(tmp_path):
    owner = ProductionWorkflow(tmp_path/'production', authority())
    calls = []
    def synthetic_provider(c):
        calls.append(c)
        return owner.authority['initial_proposal']
    first = owner._propose(synthetic_provider, context(), 2)
    reopened = ProductionWorkflow(owner.root)
    assert reopened._propose(synthetic_provider, dict(context(), agent_call_timeout_seconds=1), 2) == first
    assert len(calls) == 1 and reopened.agent_journal.totals()['calls'] == 1
    assert reopened.agent_journal.totals()['tokens'] == 1000
    assert 'unknown' in reopened.agent_journal.rows()[0]['receipt']['usage_basis']
    (owner.root/'agent_response_1.json').write_text('{}')
    with pytest.raises(ValueError, match='response changed'):
        reopened._propose(synthetic_provider, context(), 2)


def test_owner_receipt_recovers_crash_before_ledger_settlement(tmp_path, monkeypatch):
    owner = ProductionWorkflow(tmp_path/'production', authority())
    def interrupted(*args, **kwargs):
        raise RuntimeError('synthetic crash at ledger settlement')
    monkeypatch.setattr(owner.agent_journal, 'finish', interrupted)
    with pytest.raises(RuntimeError, match='synthetic crash'):
        owner._propose(lambda c: owner.authority['initial_proposal'], context(), 2)
    reopened = ProductionWorkflow(owner.root)
    assert reopened.agent_journal.rows()[0]['status'] == 'RESERVED'
    reopened.reconcile_agent(1)
    assert reopened.agent_journal.rows()[0]['status'] == 'COMPLETE'
    assert reopened._propose(None, context(), 2) == owner.authority['initial_proposal']


def test_provider_setup_error_is_recorded_without_launch(tmp_path):
    provider, _ = provider_fixture(tmp_path)
    with pytest.raises(ValueError, match='Skill-off'):
        provider.invoke(dict(context(), skill={'forbidden': True}), 'one')
    row = provider.journal.rows()[0]
    assert row['status'] == 'ERROR' and row['charged']['calls'] == 1
    assert not (provider.root/'call_1/process.json').exists()


def test_actual_wall_overrun_is_retained_and_not_promoted(tmp_path, monkeypatch):
    import clothbenchagent.production_workflow as workflow
    owner = ProductionWorkflow(tmp_path/'production', authority())
    ticks = iter([0.0, 31.0])
    monkeypatch.setattr(workflow.time, 'monotonic', lambda: next(ticks))
    result = owner.attempt(None, 'one')  # Malformed input; no Blender launch.
    assert result['status'] == 'BUDGET_EXCEEDED'
    assert result['production_status'] == 'REJECTED'
    assert owner.journal.totals()['seconds'] == 31


requires_sandbox = pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real kernel isolation explicitly opted in')


@requires_sandbox
@pytest.mark.parametrize('skill', ['on', 'off'])
def test_real_kernel_isolation_denies_authority_and_private_reads(tmp_path, skill):
    provider, spec = provider_fixture(tmp_path)
    private = tmp_path/'private.txt'
    private.write_text('not-authorized')
    c = dict(context('isolation'), private_path=str(private), authority_path=str(provider.root/'provider_spec.json'), skill_mode=skill)
    if skill == 'on':
        from clothbenchagent.skill_runtime import build_skill_context
        c['skill'] = build_skill_context('initial_scene_mapping')
    result = provider.invoke(c, 'one')
    assert result == {'private_read_denied': True, 'context_write_denied': True, 'authority_write_denied': True,
                      'skill_visible': skill == 'on'}
    assert provider.journal.totals()['tokens'] == 3
    assert provider.invoke(c, 'one') == result
    assert provider.journal.totals()['calls'] == 1


@requires_sandbox
@pytest.mark.parametrize('action', ['exit', 'malformed', 'missing_usage', 'overrun', 'sleep'])
def test_real_provider_failures_remain_charged(tmp_path, action):
    provider, _ = provider_fixture(tmp_path)
    c = context(action)
    if action == 'sleep': c['agent_call_timeout_seconds'] = .2
    with pytest.raises((ValueError, RuntimeError, TimeoutError)):
        provider.invoke(c, 'one')
    row = provider.journal.rows()[0]
    assert row['status'] == 'ERROR' and row['charged']['calls'] == 1
    assert row['charged']['tokens'] > 0
    assert row['receipt']['returncode'] is not None
    assert (provider.root/'call_1/stderr.txt').exists()


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS') != '1', reason='real Blender explicitly opted in')
def test_real_blender_failed_intent_then_corrected_materialization(tmp_path):
    a = authority()
    a['initial_proposal']['recipe'][0]['parameters']['size'][0] = 2
    owner = ProductionWorkflow(tmp_path/'production', a)
    failed = owner.attempt(a['initial_proposal'], 'one')
    assert failed['status'] == 'INTENT_REJECTED'
    proposal = copy.deepcopy(a['initial_proposal'])
    proposal['recipe'][0]['parameters']['size'][0] = 1
    result = ProductionWorkflow(owner.root).attempt(proposal, 'two')
    assert result['status'] == 'PRODUCED'
    assert owner.journal.totals()['asset_repairs'] == 1
    assert owner.journal.totals()['tool_calls'] == 8
    assert Path(failed['production_root']).is_dir()
    assert Path(result['production_root']).is_dir()
    assert load_result(failed)['assets']['cloth']['sha256'] != load_result(result)['assets']['cloth']['sha256']
    assert result['downstream_repair_budget_reset'] is False


def load_result(result):
    return json.loads((Path(result['production_root'])/'production_result.json').read_text())


@requires_sandbox
@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS') != '1', reason='real Blender explicitly opted in')
def test_real_isolated_recorded_adapter_repairs_actual_blender_production(tmp_path):
    a = authority()
    a['initial_proposal']['recipe'][0]['parameters']['size'][0] = 2
    owner = ProductionWorkflow(tmp_path/'production', a)
    provider, _ = provider_fixture(tmp_path)
    result = owner.run(provider)
    assert result['status'] == 'PRODUCED'
    assert owner.journal.totals()['attempts'] == 2
    assert owner.agent_journal.totals()['calls'] == 1
    assert owner.agent_journal.totals()['tokens'] == 3
    assert ProductionWorkflow(owner.root).run()['status'] == 'PRODUCED'
    asset = Path(result['production_root'])/'artifacts/cloth.obj'
    asset.write_text(asset.read_text()+'\n# deliberate integrity-test mutation\n')
    with pytest.raises(ValueError, match='artifact changed'):
        ProductionWorkflow(owner.root).run()


@requires_sandbox
def test_provider_receipt_recovers_real_completed_call_without_new_launch(tmp_path, monkeypatch):
    provider, _ = provider_fixture(tmp_path)
    original = provider.journal.finish
    def interrupted(*args, **kwargs):
        raise RuntimeError('synthetic crash after real child exit')
    monkeypatch.setattr(provider.journal, 'finish', interrupted)
    with pytest.raises(RuntimeError, match='synthetic crash'):
        provider.invoke(context(), 'one')
    monkeypatch.setattr(provider.journal, 'finish', original)
    provider.reconcile(1)
    result = provider.invoke(context(), 'one')
    assert result['findings'] == 'synthetic fixture'
    assert provider.journal.totals()['calls'] == 1
    assert provider.last_receipt['charged']['tokens'] == 3


@requires_sandbox
def test_parent_recovers_from_provider_journal_after_response_boundary_crash(tmp_path, monkeypatch):
    owner = ProductionWorkflow(tmp_path/'production', authority())
    provider, _ = provider_fixture(tmp_path)
    # Reserve a parent call and launch the genuine isolated fixture, then
    # deliberately omit its parent response/settlement (process-crash window).
    c = context()
    allocation = {'calls': 1, 'seconds': 5, 'tokens': 100}
    ident, _ = owner.agent_journal.reserve('proposal_1', c, allocation)
    key = 'crash-window-fixture'
    immutable_json(owner.root/'agent_context_1.json', {'context': c, 'for_attempt': 2,
                   'provider_root': str(provider.root), 'provider_key': key})
    expected = provider.invoke(c, key)
    reopened = ProductionWorkflow(owner.root)
    reopened.reconcile_agent(ident, provider)
    assert reopened._propose(provider, c, 2) == expected
    assert provider.journal.totals()['calls'] == 1
    assert reopened.agent_journal.totals() == {'calls': 1, 'seconds': 5, 'tokens': 3}


@requires_sandbox
def test_missing_optional_usage_is_unknown_and_fully_charged(tmp_path):
    provider, _ = provider_fixture(tmp_path, required=False)
    provider.invoke(context('missing_usage'), 'one')
    assert provider.journal.totals()['tokens'] == 100
    assert provider.last_receipt['usage'] is None
    assert 'unknown' in provider.last_receipt['usage_basis']


@pytest.mark.skipif(not os.environ.get('CBA_MANAGED_MSC_ROOT'), reason='retained real MSC production test not supplied')
def test_retained_msc_production_evidence_has_seven_real_assets_and_no_model_claim():
    from clothbenchagent.contracts.strict_io import load
    root = Path(os.environ['CBA_MANAGED_MSC_ROOT'])
    report = load(root/'report.json')
    assert report['actual_blender_invocations'] == 2
    assert report['real_model_api_calls'] == 0 and report['native_solver_executions'] == 0
    assert report['publication_ready'] is False
    assert len(report['assets']) == 7
    assert report['assets']['ball']['tet_count'] == 6000
    assert report['assets']['ball']['vertex_count'] == 1331
    owner = ProductionWorkflow(root/'production')
    assert owner.run()['status'] == 'PRODUCED'
    assert [r['status'] for r in owner.journal.rows()] == ['INTENT_REJECTED', 'PRODUCED']
    assert owner.journal.totals()['tool_calls'] == 18
    assert owner.agent_journal.totals()['calls'] == 1
    definition = load(root/'test_definition.json')
    for name, expected in definition['source_sha256'].items():
        assert file_digest(Path(definition['baseline'])/name) == expected
