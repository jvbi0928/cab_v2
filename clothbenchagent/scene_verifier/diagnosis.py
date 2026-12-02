"""Typed symptoms and bounded read-only hypothesis tests, not root-cause oracles.

The model proposes a discriminating query and its predictions. The harness
executes only these data/source queries against the CURRENT candidate. It never
executes model code or accepts a model-supplied test result/status as evidence.
"""
from ..contracts.scene_package import file_digest
from ..contracts.strict_io import exact_fields, validate_data


def classify_issue(result, family):
    status, reason = result['status'], result.get('reason', '')
    labels = []
    if status == 'ERROR':
        labels.append('observation_tool_error')
    elif status == 'UNSUPPORTED':
        labels.append('capability_gap')
    elif status == 'UNAVAILABLE':
        labels.append('observation_gap')
    elif status == 'FAIL':
        labels.append('numerical_requirement_violation' if family == 'measurement'
                      else 'observed_task_mismatch')
    if reason == 'dependency_not_established':
        labels.append('unresolved_dependency')
    if reason == 'unresolved_visual_evidence_conflict':
        labels.append('visual_evidence_conflict')
    if reason.startswith('stale_or_cross_'):
        labels.append('evidence_identity_mismatch')
    return {'schema_version': 'divergence-classification-v1', 'categories': labels,
            'scope': 'observed_symptoms_not_unique_root_cause',
            'check_id': result['check_id'], 'evidence_refs': result.get('evidence_refs', []),
            'uncertainty': 'Source support, symptom correlation and a successful diagnostic query do not prove causation.'}


def classify_execution(execution):
    """Use structured owner facts, never guess CUDA failure types from prose."""
    labels = []
    if not execution:
        return labels
    if execution.get('timed_out'):
        labels.append('execution_timeout')
    if execution.get('inputs_unchanged') is False:
        labels.append('build_or_input_identity_changed')
    if execution.get('returncode') not in (None, 0):
        labels.append('solver_process_failure')
    if execution.get('error'):
        labels.append('execution_owner_error')
    for diagnostic in execution.get('native_execution_diagnostics',[]):
        if diagnostic.get('raw_ref') and diagnostic.get('source_ref') and diagnostic.get('formatter_source_ref'):
            category = diagnostic.get('category')
            if category in ('gpu_out_of_memory','gpu_driver_incompatible','gpu_device_unavailable',
                            'gpu_illegal_memory_access','gpu_launch_failure','gpu_runtime_error_unclassified'):
                labels.append(category)
    if execution.get('backend_receipt',{}).get('status') == 'ERROR':
        labels.append('execution_backend_proof_error')
    return labels or ['execution_failure_unresolved']


def _query(test, files, observations):
    kind = test.get('kind')
    if kind == 'source_line_contains':
        exact_fields(test, {'test_id', 'kind', 'file_id', 'sha256', 'line', 'needle', 'supports_when'})
        from pathlib import Path
        entry = files.get(test['file_id'])
        if not entry or entry['category'] != 'source':
            raise ValueError('diagnostic query requires an inventoried source file')
        path = Path(entry['path'])
        if path.is_symlink() or not path.is_file() or file_digest(path) != test['sha256']:
            raise ValueError('source evidence missing, redirected or stale')
        if path.stat().st_size > 8*1024**2:
            raise ValueError('source diagnostic exceeds bounded read size')
        if (type(test['line']) is not int or test['line'] < 1 or
                not isinstance(test['needle'], str) or not 0 < len(test['needle']) <= 512):
            raise ValueError('explicit bounded source line query required')
        lines = path.read_text(encoding='utf-8').splitlines()
        if file_digest(path) != test['sha256']:
            raise ValueError('source evidence changed while reading diagnostic line')
        if test['line'] > len(lines):
            raise ValueError('diagnostic source line does not exist')
        value = test['needle'] in lines[test['line']-1]
        ref = {'kind': 'source', 'file_id': test['file_id'], 'sha256': test['sha256'], 'line': test['line']}
    elif kind == 'observation_equals':
        exact_fields(test, {'test_id', 'kind', 'observation_id', 'unit', 'expected', 'supports_when'})
        rows = [row for row in observations if row.get('observation_id') == test['observation_id']]
        if len(rows) != 1:
            raise ValueError('diagnostic observation is absent or ambiguous in the current candidate')
        row = rows[0]
        if row['unit'] != test['unit'] or not row.get('raw_refs'):
            raise ValueError('diagnostic observation unit/provenance mismatch')
        validate_data(test['expected'])
        value = type(row['value']) is type(test['expected']) and row['value'] == test['expected']
        ref = {'kind': 'observation', 'observation_id': row['observation_id'], 'raw_refs': row['raw_refs']}
    else:
        raise ValueError('unregistered diagnostic query; no shell/import/model-written result is allowed')
    if type(test['supports_when']) is not bool:
        raise ValueError('diagnostic query requires explicit positive and negative prediction')
    return {'test_id': test['test_id'], 'execution': 'completed', 'observed': value,
            'relation': 'supports' if value == test['supports_when'] else 'refutes', 'evidence': ref}


def assess_hypotheses(records, candidate_digest, report_digest, files, observations):
    """Results are auditable evidence-backed hypotheses, never repair permission."""
    if not isinstance(records, list) or not 1 <= len(records) <= 8:
        raise ValueError('one to eight explicit hypotheses required')
    results, seen = [], set()
    for record in records:
        exact_fields(record, {'hypothesis_id', 'candidate_digest', 'check_report_digest', 'claim',
                              'tests', 'remaining_uncertainty'})
        hid = record['hypothesis_id']
        if not isinstance(hid, str) or not 0 < len(hid) <= 128 or hid in seen:
            raise ValueError('distinct bounded hypothesis IDs required')
        seen.add(hid)
        if record['candidate_digest'] != candidate_digest or record['check_report_digest'] != report_digest:
            raise ValueError('hypothesis is bound to stale candidate or check report')
        for key in ('claim', 'remaining_uncertainty'):
            if not isinstance(record[key], str) or not 0 < len(record[key]) <= 2048:
                raise ValueError('bounded claim and explicit remaining uncertainty required')
        tests = record['tests']
        if not isinstance(tests, list) or len(tests) > 8:
            raise ValueError('at most eight read-only diagnostic tests per hypothesis')
        outcomes, test_ids = [], set()
        for test in tests:
            tid = test.get('test_id') if isinstance(test, dict) else None
            if not isinstance(tid, str) or not 0 < len(tid) <= 128 or tid in test_ids:
                raise ValueError('distinct bounded diagnostic test IDs required')
            test_ids.add(tid)
            try:
                outcomes.append(_query(test, files, observations))
            except (ValueError, KeyError, TypeError, OSError, UnicodeError) as exc:
                outcomes.append({'test_id': tid, 'execution': 'tool_error', 'relation': 'unresolved',
                                 'reason': str(exc), 'evidence': None})
        supported = [item['test_id'] for item in outcomes if item['relation'] == 'supports']
        refuted = [item['test_id'] for item in outcomes if item['relation'] == 'refutes']
        errors = [item['test_id'] for item in outcomes if item['execution'] != 'completed']
        status = ('proposed' if not tests else 'unresolved' if errors or (supported and refuted) else
                  'supported' if supported else 'refuted' if refuted else 'unresolved')
        results.append(dict(record, tests=outcomes, status=status, evidence_for=supported,
                            evidence_against=refuted, invalid_tests=errors,
                            causal_claim='not_proven', grants_patch_permission=False))
    return {'schema_version': 'diagnostic-hypotheses-v1', 'candidate_digest': candidate_digest,
            'check_report_digest': report_digest, 'hypotheses': results,
            'solver_executions_added': 0, 'repair_attempts_added': 0,
            'scope': 'bounded read-only queries; hypotheses do not override numerical verdicts'}


def hypothesis_contract():
    return {'schema_version': 'diagnostic-hypotheses-v1', 'max_hypotheses': 8,
            'fields': ['hypothesis_id', 'candidate_digest', 'check_report_digest', 'claim',
                       'tests', 'remaining_uncertainty'],
            'test_fields': {
                'source_line_contains': ['test_id', 'kind', 'file_id', 'sha256', 'line', 'needle', 'supports_when'],
                'observation_equals': ['test_id', 'kind', 'observation_id', 'unit', 'expected', 'supports_when']},
            'meaning': 'Propose tests and both predictions, not test results or a status. supports_when is boolean. '
                       'The owner tests current inventoried sources/raw-bound observations. Query errors remain unresolved. '
                       'A patch carrying hypotheses must select a supported selected_hypothesis_id. '
                       'Support is not proof of a unique cause or permission to change physics.'}
