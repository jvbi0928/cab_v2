"""Real owner files and synthetic providers/solver; no model/physics claims."""
import json
import os
from pathlib import Path

import pytest

from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.contracts.strict_io import load
from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_construction import build_fixture, construction_proposal


class InjectedCrash(BaseException):
    pass


def test_saved_proposal_survives_crash_without_another_provider_call(tmp_path, monkeypatch):
    owner = build_fixture(tmp_path, calls=1)
    calls = []
    def provider(c):
        calls.append(c)
        return construction_proposal(owner, c)
    def crash(*args, **kwargs):
        raise InjectedCrash()
    monkeypatch.setattr(owner, '_admit', crash)
    with pytest.raises(InjectedCrash):
        owner.run(provider)
    resumed = SceneConstruction.resume(owner.root)
    result = resumed.run(None, run_after_build=True)
    assert result['status'] == 'ACCEPTED', result
    assert len(calls) == result['agent_calls'] == result['construction_agent_calls'] == 1
    assert result['solver_executions'] == 3


def test_partial_candidate_materialization_is_verified_before_recovery(tmp_path, monkeypatch):
    owner = build_fixture(tmp_path)
    def partial(proposal, candidate, recovering=False):
        (candidate/'config.json').write_text(proposal['files']['config'])
        raise InjectedCrash()
    monkeypatch.setattr(owner, '_admit', partial)
    with pytest.raises(InjectedCrash):
        owner.run(lambda c: construction_proposal(owner, c))
    resumed = SceneConstruction.resume(owner.root)
    result = resumed.run(None)
    assert result['status'] == 'BUILT', result
    assert resumed.calls == 1


def test_retained_proposal_tampering_does_not_trigger_replacement_call(tmp_path, monkeypatch):
    owner = build_fixture(tmp_path)
    monkeypatch.setattr(owner, '_admit', lambda *a, **kw: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.run(lambda c: construction_proposal(owner, c))
    (owner.root/'responses/1.json').write_text('{}')
    result = SceneConstruction.resume(owner.root).run(None)
    assert result['status'] == 'ERROR' and 'proposal changed' in result['reason']
    assert result['agent_calls'] == 1


def test_call_receipt_reconciles_crash_before_budget_settlement(tmp_path, monkeypatch):
    owner = build_fixture(tmp_path)
    monkeypatch.setattr(owner.journal, 'finish', lambda *a, **kw: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.run(lambda c: construction_proposal(owner, c))
    resumed = SceneConstruction.resume(owner.root)
    assert resumed.journal.rows()[0]['status'] == 'RESERVED'
    result = resumed.run(None)
    assert result['status'] == 'ERROR' and 'unresolved' in result['reason']
    resumed.reconcile_call(1)
    assert resumed.run(None)['status'] == 'BUILT'
    assert resumed.calls == 1
    assert (owner.root/'build_summary.json').exists()
    assert (owner.root/'resume_summaries/1.json').exists()


def test_resume_keeps_spent_budget_and_rejected_history(tmp_path):
    owner = build_fixture(tmp_path, calls=1)
    result = owner.run(lambda c: {'type': 'investigation', 'findings': 'synthetic incomplete proposal'})
    assert result['status'] == 'BUDGET_EXHAUSTED'
    resumed = SceneConstruction.resume(owner.root)
    assert resumed.run(None)['status'] == 'BUDGET_EXHAUSTED'
    assert resumed.calls == 1


def test_built_candidate_can_handoff_once_after_restart_without_rebuilding(tmp_path):
    owner = build_fixture(tmp_path)
    first = owner.run(lambda c: construction_proposal(owner, c))
    assert first['status'] == 'BUILT'
    resumed = SceneConstruction.resume(owner.root)
    final = resumed.run(None, run_after_build=True)
    assert final['status'] == 'ACCEPTED'
    assert load(owner.root/'build_summary.json')['status'] == 'BUILT'
    assert final['agent_calls'] == 1
    repeated = SceneConstruction.resume(owner.root).run(None, run_after_build=True)
    assert repeated['status'] == 'ERROR' and 'completed native session' in repeated['reason']
    assert repeated['agent_calls'] == 1


def test_missing_provider_and_changed_authority_do_not_spend_new_calls(tmp_path):
    owner = build_fixture(tmp_path)
    assert owner.run(None)['status'] == 'ERROR'
    assert owner.calls == 0
    path = owner.root/'build_policy.json'
    value = load(path)
    value['max_generated_bytes'] *= 2
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='authority'):
        SceneConstruction.resume(owner.root)


def test_crash_before_reservation_reuses_empty_candidate_and_context(tmp_path, monkeypatch):
    owner = build_fixture(tmp_path)
    monkeypatch.setattr(owner.journal, 'reserve', lambda *a: (_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash):
        owner.run(lambda c: construction_proposal(owner, c))
    assert owner.journal.rows() == []
    resumed = SceneConstruction.resume(owner.root)
    calls = []
    def provider(c):
        calls.append(c)
        return construction_proposal(resumed, c)
    result = resumed.run(provider)
    assert result['status'] == 'BUILT', result
    assert len(calls) == result['agent_calls'] == 1
    assert len(result['contexts']) == 1


def test_unreserved_candidate_with_foreign_file_is_not_reused(tmp_path):
    owner = build_fixture(tmp_path)
    candidate = owner.namespace/'call_1'
    candidate.mkdir()
    (candidate/'foreign.txt').write_text('preserve me')
    result = owner.run(lambda c: pytest.fail('must not call provider'))
    assert result['status'] == 'ERROR' and 'empty owner directory' in result['reason']
    assert (candidate/'foreign.txt').read_text() == 'preserve me'
    assert owner.journal.rows() == []


def test_resume_build_cli_dispatches_and_hands_off_without_new_proposal(tmp_path, capsys):
    from clothbenchagent.cli import main
    owner = build_fixture(tmp_path)
    assert owner.run(lambda c: construction_proposal(owner, c))['status'] == 'BUILT'
    args = ['scene-package', 'resume-build', '--output', str(owner.root)]
    assert main(args) == 0
    assert not (owner.root/'scene_run').exists()
    assert main(args+['--run-after-build']) == 2
    assert not (owner.root/'scene_run').exists()
    assert main(args+['--run-after-build', '--execute']) == 0
    assert load(owner.root/'scene_run/run_card.json')['status'] == 'ACCEPTED'
    assert owner.journal.totals()['calls'] == 1


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real kernel isolation requires opt-in')
def test_isolated_provider_recovers_missing_construction_receipt_without_new_call(tmp_path, monkeypatch):
    import clothbenchagent.scene_construction as module
    from tests.test_managed_workflows import provider_fixture
    owner = build_fixture(tmp_path, calls=1)
    provider, path = provider_fixture(tmp_path)
    original_context, original_write = owner.context, module.immutable_json
    def context(candidate, feedback=None):
        c = original_context(candidate, feedback)
        c['fixture_response'] = construction_proposal(owner, c)
        return c
    def lost_parent(path, value):
        if Path(path).parent.name in ('responses', 'call_receipts'): raise InjectedCrash()
        return original_write(path, value)
    monkeypatch.setattr(owner, 'context', context)
    monkeypatch.setattr(module, 'immutable_json', lost_parent)
    with pytest.raises(InjectedCrash):
        owner.run(provider)
    monkeypatch.setattr(module, 'immutable_json', original_write)
    resumed = SceneConstruction.resume(owner.root)
    with pytest.raises(ValueError, match='bound isolated'):
        resumed.reconcile_call(1)
    resumed.reconcile_call(1, provider)
    result = resumed.run(None, True)
    assert result['status'] == 'ACCEPTED', result
    assert result['agent_calls'] == len(provider.journal.rows()) == 1
    assert result['agent_seconds'] == owner.instance['budgets']['max_agent_seconds']
