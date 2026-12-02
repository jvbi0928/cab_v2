import copy
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.scene_verifier.diagnosis import assess_hypotheses, classify_issue, classify_execution
from tests.test_scene_package_pipeline import tmp_path, session_fixture, proposal_fixture


def hypothesis(session, feedback):
    path = Path(session.files['driver']['path'])
    lines = path.read_text().splitlines()
    needle = 'make_observations'
    return {'hypothesis_id': 'offset_consumer', 'candidate_digest': session.candidate_digest,
        'check_report_digest': feedback['check_report_digest'],
        'claim': 'The source contains the fixture observation entrypoint.',
        'remaining_uncertainty': 'This source query alone does not prove the physical cause.',
        'tests': [{'test_id': 'entry', 'kind': 'source_line_contains', 'file_id': 'driver',
                   'sha256': file_digest(path), 'line': next(i for i, line in enumerate(lines, 1) if needle in line),
                   'needle': needle, 'supports_when': True}]}


def prepared(tmp_path):
    from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback
    session = session_fixture(tmp_path, offset=1)
    report = session.evaluate_stage('loaded')
    feedback = build_diagnostic_feedback(report)
    return session, feedback, hypothesis(session, feedback)


@pytest.mark.parametrize('case,expected', [('supported', 'supported'), ('refuted', 'refuted'),
    ('proposed', 'proposed'), ('bad_query', 'unresolved'), ('bad_source', 'unresolved'),
    ('missing_line', 'unresolved'), ('conflicting', 'unresolved')])
def test_hypothesis_lifecycle_does_not_turn_tool_errors_into_refutation(tmp_path, case, expected):
    session, feedback, item = prepared(tmp_path)
    if case == 'refuted': item['tests'][0]['needle'] = 'def NOT_PRESENT'
    elif case == 'proposed': item['tests'] = []
    elif case == 'bad_query': item['tests'][0]['kind'] = 'shell'
    elif case == 'bad_source': item['tests'][0]['sha256'] = '0'*64
    elif case == 'missing_line': item['tests'][0]['line'] = 999999
    elif case == 'conflicting': item['tests'].append(dict(item['tests'][0], test_id='contra', supports_when=False))
    result = assess_hypotheses([item], session.candidate_digest, feedback['check_report_digest'], session.files, [])
    assert result['hypotheses'][0]['status'] == expected
    assert result['hypotheses'][0]['causal_claim'] == 'not_proven'
    assert result['solver_executions_added'] == result['repair_attempts_added'] == 0


def test_current_observation_required_and_unit_mismatch_is_unknown(tmp_path):
    session, feedback, item = prepared(tmp_path)
    rows = session._combined_bundle()['observations']
    row = rows[0]
    item['tests'] = [{'test_id': 'value', 'kind': 'observation_equals', 'observation_id': row['observation_id'],
                      'unit': row['unit'], 'expected': row['value'], 'supports_when': True}]
    def assess():
        return assess_hypotheses([item], session.candidate_digest, feedback['check_report_digest'], session.files, rows)['hypotheses'][0]
    assert assess()['status'] == 'supported'
    item['tests'][0]['unit'] = 'wrong'
    assert assess()['status'] == 'unresolved'
    item['tests'][0]['observation_id'] = 'other-run'
    assert assess()['status'] == 'unresolved'
    item['candidate_digest'] = 'stale'
    with pytest.raises(ValueError, match='stale'):
        assess()


@pytest.mark.parametrize('bad', [False, True])
def test_actual_repair_path_tests_hypotheses_and_counts_rejections(tmp_path, bad):
    session = session_fixture(tmp_path, offset=1)
    session.plan['repair_policy']['require_hypotheses'] = True
    def provider(context):
        proposal = proposal_fixture(session, context)
        item = hypothesis(session, context['feedback'])
        if bad: item['tests'][0]['line'] = 999999
        proposal.update(hypotheses=[item], selected_hypothesis_id=item['hypothesis_id'])
        return proposal
    result = session.run(provider)
    assert result['status'] == ('BUDGET_EXHAUSTED' if bad else 'ACCEPTED'), result
    assert result['repair_attempts'] == (3 if bad else 1)
    assert result['solver_executions'] == (1 if bad else 4)
    assert result['diagnosis_records'] == result['repair_attempts']


def test_numeric_failure_is_not_reclassified_as_mapping_repair():
    result = {'check_id': 'quality', 'status': 'FAIL', 'reason': 'observed_requirement_violation', 'evidence_refs': []}
    assert classify_issue(result, 'measurement')['categories'] == ['numerical_requirement_violation']
    assert classify_issue(dict(result, status='UNAVAILABLE', reason='dependency_not_established'), 'physics')['categories'] == [
        'observation_gap', 'unresolved_dependency']
    assert classify_execution({'returncode': 1, 'timed_out': True, 'inputs_unchanged': False}) == [
        'execution_timeout', 'build_or_input_identity_changed', 'solver_process_failure']
