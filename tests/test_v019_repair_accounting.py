"""Submission accounting tests; these are synthetic, not solver validation."""
import copy

import pytest

from clothbenchagent.proposal_protocol import ProposalFormatError
from clothbenchagent.scene_verifier.session import BudgetExhausted, SceneSession
from tests.test_scene_package_pipeline import tmp_path, session_fixture, proposal_fixture


@pytest.mark.parametrize('answer', [None, [], {}, {'type': 'patch'}, 'not JSON'])
def test_malformed_repair_consumes_shared_three_and_no_extra_execution(tmp_path, answer):
    session = session_fixture(tmp_path, offset=1, skill_mode='off')
    result = session.run(lambda context: copy.deepcopy(answer))
    assert result['status'] == 'BUDGET_EXHAUSTED', result
    assert result['repair_attempts'] == result['agent_calls'] == 3
    assert result['solver_executions'] == 1
    with pytest.raises(BudgetExhausted):
        session.attempt_repair(answer, {}, [])


@pytest.mark.parametrize('mode', ['on', 'off'])
def test_completed_format_errors_exhaust_three_not_agent_budget(tmp_path, mode):
    session = session_fixture(tmp_path, offset=1, skill_mode=mode)
    def provider(context):
        raise ProposalFormatError({'message': 'controlled invalid completed answer'})
    result = session.run(provider)
    assert result['status'] == 'BUDGET_EXHAUSTED'
    assert result['repair_attempts'] == result['agent_calls'] == 3
    assert result['solver_executions'] == 1


def test_malformed_then_noop_then_valid_third_rechecks_all_stages(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    calls = []
    def provider(context):
        calls.append(context)
        if len(calls) == 1:
            raise ProposalFormatError({'message': 'controlled invalid answer'})
        return proposal_fixture(session, context, value=1 if len(calls) == 2 else 0)
    result = session.run(provider)
    assert result['status'] == 'ACCEPTED', result
    assert result['repair_attempts'] == 3 and result['solver_executions'] == 4
    assert [c['remaining_repair_attempts'] for c in calls] == [3, 2, 1]


def test_malformed_reservations_survive_resume_and_idempotent_retry(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    session.evaluate_stage('loaded')
    answer = {'type': 'patch', 'idempotency_key': 'one'}
    assert not session.attempt_repair(answer, {}, [])
    assert not session.attempt_repair(answer, {}, [])
    assert session.ledger.count == 1
    resumed = SceneSession.resume(session.root)
    assert resumed.attempts == 1
    assert not resumed.attempt_repair(None, {}, [])
    assert not resumed.attempt_repair([], {}, [])
    assert resumed.ledger.count == resumed.attempts == 3
    with pytest.raises(BudgetExhausted):
        resumed.attempt_repair({}, {}, [])


def test_invalid_idempotency_key_is_a_rejected_submission_not_free_retry(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    session.evaluate_stage('loaded')
    assert not session.attempt_repair({'idempotency_key': []}, {}, [])
    assert session.attempts == 1
