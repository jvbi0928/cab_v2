"""Synthetic protocol faults only; no claim of model or solver effectiveness."""
import copy
import json
import os
from pathlib import Path

import pytest

from clothbenchagent import codex_proposal as adapter
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.proposal_protocol import ProposalFormatError, verified_format_error
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded
from tests.test_scene_package_pipeline import tmp_path, session_fixture, proposal_fixture
from tests.test_scene_construction import build_fixture, construction_proposal
from tests.test_codex_proposal import adapter_fixture
from tests.test_shared_proposal_budget import shared_fixture, stage_context


def broken_answer(tmp_path, monkeypatch, final=None):
    spec, out, _, _ = adapter_fixture(tmp_path, monkeypatch,
        final=final if final is not None else {'proposal_json': '{"type":"construction",'})
    with pytest.raises(ValueError):
        adapter.run_adapter(spec)
    return out


@pytest.mark.parametrize('final', [{}, {'proposal_json': '{"a":'}, {'proposal_json': '[]'},
    {'proposal_json': '{"a":NaN}'}, {'proposal_json': '{"a":1,"a":2}'}])
def test_completed_invalid_answers_get_hash_bound_diagnostics(tmp_path, monkeypatch, final):
    out = broken_answer(tmp_path, monkeypatch, final)
    error = verified_format_error(out, 'owner-digest', load(out/'usage.json'), 1, 1024**2)
    assert isinstance(error, ProposalFormatError)
    assert len(json.dumps(error.feedback())) < 4096
    assert not (out/'proposal.json').exists()
    assert load(out/'codex_last_message.json') == final


@pytest.mark.parametrize('bad', ['raw', 'embedded', 'context', 'audit', 'usage', 'stop',
                               'returncode', 'valid', 'marker', 'missing_usage'])
def test_marker_never_hides_transport_tampering_or_missing_usage(tmp_path, monkeypatch, bad):
    out = broken_answer(tmp_path, monkeypatch)
    usage, code, context = load(out/'usage.json'), 1, 'owner-digest'
    if bad == 'raw': (out/'codex_last_message.json').write_text('{}')
    elif bad == 'embedded': (out/'embedded_proposal.json').write_text('{}')
    elif bad == 'context': context = 'other'
    elif bad == 'returncode': code = -9
    elif bad == 'usage': usage['output_tokens'] += 1
    elif bad == 'missing_usage': usage = None
    elif bad == 'valid': (out/'proposal.json').write_text('{}')
    elif bad == 'stop': (out/'provider_stop.json').write_text('{}')
    else:
        marker = load(out/'proposal_error.json')
        if bad == 'audit':
            value = load(out/'codex_usage_audit.json')
            value['complete'] = False
            (out/'codex_usage_audit.json').write_text(json.dumps(value))
            marker['artifacts']['codex_usage_audit.json'] = file_digest(out/'codex_usage_audit.json')
        else: marker['message'] = 'fabricated diagnostic'
        (out/'proposal_error.json').write_text(json.dumps(marker))
    with pytest.raises((ValueError, RuntimeError)):
        verified_format_error(out, context, usage, code, 1024**2)


def diagnostic():
    return {'message': 'synthetic parser error', 'context_digest': 'unit-fixture'}


def test_construction_format_recovery_preserves_calls_and_runs_no_solver_before_valid(tmp_path):
    owner = build_fixture(tmp_path, calls=2)
    seen = []
    def provider(c):
        seen.append(copy.deepcopy(c))
        if len(seen) == 1:
            raise ProposalFormatError(diagnostic())
        assert not (owner.root/'scene_run').exists()
        return construction_proposal(owner, c)
    result = owner.run(provider, True)
    assert result['status'] == 'ACCEPTED', result
    assert result['agent_calls'] == 2 and result['repair_attempts'] == 0
    assert result['solver_executions'] == 3
    assert seen[1]['construction_feedback']['status'] == 'PROPOSAL_FORMAT_REJECTED'
    assert [r['status'] for r in owner.journal.rows()] == ['FORMAT_REJECTED', 'COMPLETE']
    assert not (owner.root/'responses/1.json').exists()


def test_format_recovery_exhausts_original_budget_and_resume_does_not_reset(tmp_path):
    owner = build_fixture(tmp_path, calls=2)
    def provider(c): raise ProposalFormatError(diagnostic())
    result = owner.run(provider, True)
    assert result['status'] == 'BUDGET_EXHAUSTED'
    assert result['agent_calls'] == 2 and result['solver_executions'] == 0
    again = SceneConstruction.resume(owner.root).run(lambda c: pytest.fail('no new call'))
    assert again['status'] == 'BUDGET_EXHAUSTED' and again['agent_calls'] == 2


def test_generic_provider_failure_is_not_retried_even_after_resume(tmp_path):
    owner = build_fixture(tmp_path, calls=3)
    def provider(c): raise RuntimeError('synthetic isolation/authentication failure')
    result = owner.run(provider)
    assert result['status'] == 'ERROR' and result['agent_calls'] == 1
    again = SceneConstruction.resume(owner.root).run(lambda c: pytest.fail('no automatic retry'))
    assert again['status'] == 'ERROR' and again['agent_calls'] == 1


def test_shared_format_failure_charges_real_child_receipt_once(tmp_path, monkeypatch):
    owner, path = shared_fixture(tmp_path)
    def child(c, key):
        owner.child.last_receipt = {'provider_key': key, 'context_digest': digest(c),
            'charged': {'calls': 1, 'seconds': .01, 'tokens': 27}, 'usage_basis': 'synthetic receipt'}
        raise ProposalFormatError(diagnostic())
    monkeypatch.setattr(owner.child, 'invoke', child)
    with pytest.raises(ProposalFormatError): owner.invoke(stage_context(), 'one')
    assert owner.summary()['totals']['tokens'] == 27
    assert owner.summary()['totals']['calls'] == 1
    assert owner.journal.rows()[0]['status'] == 'FORMAT_REJECTED'


def test_shared_overrun_is_not_misclassified_as_recoverable_format(tmp_path, monkeypatch):
    owner, _ = shared_fixture(tmp_path)
    def child(c, key):
        owner.child.last_receipt = {'provider_key': key, 'context_digest': digest(c),
            'charged': {'calls': 1, 'seconds': .01, 'tokens': 101}, 'usage_basis': 'synthetic receipt'}
        raise ProposalFormatError(diagnostic())
    monkeypatch.setattr(owner.child, 'invoke', child)
    with pytest.raises(WorkflowBudgetExceeded): owner.invoke(stage_context(), 'one')
    assert owner.journal.rows()[0]['status'] == 'BUDGET_EXCEEDED'
    assert owner.summary()['totals']['tokens'] == 101


@pytest.mark.parametrize('mode', ['on', 'off'])
def test_repair_format_retry_spends_submission_slot_without_rerunning_solver(tmp_path, mode):
    session = session_fixture(tmp_path, offset=1, skill_mode=mode)
    seen = []
    def provider(c):
        seen.append(c)
        if len(seen) == 1: raise ProposalFormatError(diagnostic())
        assert c['proposal_feedback']['status'] == 'PROPOSAL_FORMAT_REJECTED'
        proposal = proposal_fixture(session, c, 0)
        if mode == 'off':
            proposal.pop('procedure_id')
            proposal.pop('procedure_version')
        return proposal
    result = session.run(provider)
    assert result['status'] == 'ACCEPTED', result
    assert result['agent_calls'] == 2 and result['repair_attempts'] == 2
    assert result['solver_executions'] == 4


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real kernel isolation opt-in; synthetic adapter only')
def test_real_isolated_format_rejection_reaches_construction_through_shared_ledger(tmp_path, monkeypatch):
    from clothbenchagent.shared_proposal_budget import SharedProposalCommand
    # Provider read mounts deliberately cannot be /tmp. Use workspace fixture
    # source files, while all actual outputs remain in the test temp root.
    owner = build_fixture(tmp_path, calls=2)
    source = Path(adapter.__file__).resolve()
    fixture = Path(__file__).parent/'fixtures/format_adapter_fixture.py'
    spec = {'schema_version': 'isolated-proposal-command-v1', 'ledger_root': str(tmp_path/'child'),
        'argv': ['/usr/bin/python3', str(fixture.resolve()), str(source.parent)],
        'executable_sha256': file_digest('/usr/bin/python3'), 'runtime_roots': ['/usr', '/bin', '/lib', '/lib64'],
        'read_files': [{'path': str(p), 'sha256': file_digest(p)} for p in (fixture.resolve(), source)],
        'network': 'disabled', 'environment': {}, 'usage_required': True,
        'limits': {'max_calls': 2, 'max_seconds': 10, 'seconds_per_call': 4, 'max_tokens': 100,
                   'tokens_per_call': 50, 'max_output_bytes': 1024**2, 'max_memory_bytes': 1024**3}}
    command = immutable_json(tmp_path/'child.json', spec)
    wrapper = immutable_json(tmp_path/'shared.json', {'schema_version': 'shared-proposal-command-v1',
        'campaign': {'root': str(tmp_path/'shared'), 'campaign_id': 'synthetic-format-recovery',
            'skill_mode': 'off', 'limits': {'max_calls': 2, 'max_seconds': 10, 'max_tokens': 100}},
        'stage': {'id': 'construction', 'task_identity': owner.instance['instance_digest']},
        'provider': {'command_file': str(command), 'sha256': file_digest(command)}})
    provider = SharedProposalCommand(wrapper, tmp_path/'unused', owner.repository, 10)
    original = owner.context
    def context(candidate, feedback=None):
        value = original(candidate, feedback)
        value['fixture_response'] = construction_proposal(owner, value)
        return value
    monkeypatch.setattr(owner, 'context', context)
    result = owner.run(provider, True)
    assert result['status'] == 'ACCEPTED', result
    assert result['agent_calls'] == 2 and result['repair_attempts'] == 0
    assert result['solver_executions'] == 3
    assert provider.summary()['totals']['tokens'] == 36
    assert [r['status'] for r in provider.child.journal.rows()] == ['FORMAT_REJECTED', 'COMPLETE']
    first = load(provider.child.root/'call_1/owner_context.json')
    marker = load(provider.child.root/'call_1/output/proposal_error.json')
    assert marker['context_digest'] == digest(first)
    assert load(owner.root/'contexts/2.json')['construction_feedback']['diagnostic'] == marker
    # Replaying a rejected request only reproduces the typed diagnostic and
    # revalidates bytes; it cannot invoke another adapter or charge twice.
    binding = load(owner.root/'provider_bindings/1.json')
    before = provider.summary()['totals']
    with pytest.raises(ProposalFormatError):
        provider.invoke(load(owner.root/'contexts/1.json'), binding['provider_key'])
    assert provider.summary()['totals'] == before


@pytest.mark.skipif(not os.environ.get('CBA_RELIABILITY_V1_ROOT'), reason='historical real malformed answer opt-in')
def test_original_real_failed_json_is_classified_without_editing_history(tmp_path, monkeypatch):
    import shutil
    old = Path(os.environ['CBA_RELIABILITY_V1_ROOT'])/'fresh_02/construction_ledger/call_1/output'
    names = ('codex_last_message.json', 'codex_usage_audit.json', 'usage.json')
    hashes = {name: file_digest(old/name) for name in names}
    out = tmp_path/'historical_reparse_only'
    out.mkdir()
    for name in names: shutil.copyfile(str(old/name), str(out/name))
    usage = load(out/'usage.json')
    monkeypatch.setenv('CBA_CONTEXT_DIGEST', usage['context_digest'])
    monkeypatch.setenv('CBA_PROPOSAL_PATH', str(out/'proposal.json'))
    with pytest.raises(ValueError): adapter._capture_proposal(out/'codex_last_message.json', out)
    error = verified_format_error(out, usage['context_digest'], usage, 1, 64*1024**2)
    assert error.diagnostic['stage'] == 'embedded'
    assert error.diagnostic['position'] == 10816
    assert not (out/'proposal.json').exists()
    assert hashes == {name: file_digest(old/name) for name in names}
    # This is a parser regression over retained model bytes, not a new model
    # call, a successful repair, or additional billable token consumption.
