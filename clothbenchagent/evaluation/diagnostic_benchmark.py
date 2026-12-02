"""Offline diagnostic scores with predeclared denominators and independent labels.

This scores supplied records; it does NOT create truth labels from Checker
results, validate a model's causal story, or promote fixtures to native trials.
The caller owns the labeled manifest and independent final review records.
"""
from ..contracts.scene_package import digest, number
from ..contracts.strict_io import exact_fields, validate_data

ROUTES = ('repair_observation', 'repair_mapping', 'repair_environment', 'retain_execution_error',
          'retain_numerical_result', 'no_repair', 'unresolved')
COSTS = ('agent_calls', 'agent_tokens', 'agent_seconds', 'solver_executions', 'solver_seconds',
         'diagnostic_seconds', 'observation_seconds', 'render_seconds', 'elapsed_seconds')


def _ratio(n, d):
    return {'numerator': n, 'denominator': d, 'value': n/d if d else None}


def validate_manifest(manifest):
    validate_data(manifest)
    exact_fields(manifest, {'schema_version', 'manifest_id', 'label_owner', 'cases'})
    if manifest['schema_version'] != 'diagnostic-benchmark-v1' or not manifest['manifest_id'] or not manifest['label_owner']:
        raise ValueError('independently owned diagnostic manifest required')
    if not isinstance(manifest['cases'], list) or not manifest['cases']:
        raise ValueError('nonempty planned case population required')
    seen, families = set(), {}
    for case in manifest['cases']:
        exact_fields(case, {'case_id', 'fault_family', 'split', 'evidence_basis', 'pre_run_support',
                           'support_basis', 'expected_routes', 'known_causes', 'requires_repair', 'label_refs'})
        if not isinstance(case['case_id'], str) or not case['case_id'] or case['case_id'] in seen:
            raise ValueError('distinct diagnostic case IDs required')
        seen.add(case['case_id'])
        if (case['split'] not in ('development', 'heldout') or
                case['evidence_basis'] not in ('synthetic_fixture', 'historical_replay', 'new_native_run') or
                case['pre_run_support'] not in ('supported', 'unsupported', 'unknown') or
                not isinstance(case['support_basis'], str) or not case['support_basis'] or
                type(case['requires_repair']) is not bool or not case['fault_family']):
            raise ValueError('explicit split, prior support and experiment basis required')
        if (not isinstance(case['expected_routes'], list) or not case['expected_routes'] or
                not set(case['expected_routes']).issubset(ROUTES) or
                not isinstance(case['known_causes'], list) or len(set(case['known_causes'])) != len(case['known_causes']) or
                not all(isinstance(c, str) and c for c in case['known_causes']) or not case['label_refs']):
            raise ValueError('independent routes, causes and label provenance required')
        # A held-out fault FAMILY, not a renamed seed from development.
        old = families.setdefault(case['fault_family'], case['split'])
        if old != case['split']:
            raise ValueError('same fault family leaks across development and heldout splits')
    return digest(manifest)


def score_diagnostic_trials(manifest, outcomes):
    manifest_digest = validate_manifest(manifest)
    validate_data(outcomes)
    if not isinstance(outcomes, list):
        raise ValueError('diagnostic outcomes must be a list')
    cases = {c['case_id']: c for c in manifest['cases']}
    records = {}
    for record in outcomes:
        exact_fields(record, {'case_id', 'manifest_digest', 'evidence_basis', 'route', 'decision_refs',
                              'hypotheses', 'modified', 'final_status', 'new_candidate_evidence',
                              'independent_review', 'costs'})
        cid = record['case_id']
        if cid not in cases or cid in records or record['manifest_digest'] != manifest_digest:
            raise ValueError('unknown, duplicate or cross-manifest diagnostic outcome')
        if record['evidence_basis'] != cases[cid]['evidence_basis']:
            raise ValueError('fixture/replay/native evidence bases cannot be interchanged')
        if record['route'] not in ROUTES+(None,) or type(record['modified']) is not bool or type(record['new_candidate_evidence']) is not bool:
            raise ValueError('invalid diagnostic outcome route/change identity')
        if record['route'] is not None and not record['decision_refs']:
            raise ValueError('route requires actual decision evidence, not a label copied as prediction')
        if record['final_status'] not in ('ACCEPTED','FAIL','UNAVAILABLE','ERROR','BUDGET_EXHAUSTED','UNSUPPORTED'):
            raise ValueError('unknown final diagnostic outcome')
        review = record['independent_review']
        if review is not None:
            exact_fields(review, {'reviewer', 'truth', 'new_required_violation', 'evidence_refs'})
            if (not review['reviewer'] or not review['evidence_refs'] or review['truth'] not in ('PASS','FAIL','UNRESOLVED') or
                    review['new_required_violation'] is not None and type(review['new_required_violation']) is not bool):
                raise ValueError('independent final labels and provenance required')
        if not isinstance(record['hypotheses'], list):
            raise ValueError('explicit proposed hypothesis population required')
        seen = set()
        for h in record['hypotheses']:
            exact_fields(h, {'hypothesis_id','cause_id','state','support_refs','refutation_refs'})
            if (not isinstance(h['hypothesis_id'], str) or not h['hypothesis_id'] or h['hypothesis_id'] in seen or
                    h['state'] not in ('proposed','supported','refuted','unresolved') or
                    not isinstance(h['cause_id'], str) or not h['cause_id']):
                raise ValueError('distinct typed hypotheses required')
            if h['state'] == 'supported' and (not h['support_refs'] or h['refutation_refs']):
                raise ValueError('unsupported or contradictory hypothesis cannot be scored as supported')
            if h['state'] == 'refuted' and not h['refutation_refs']:
                raise ValueError('refutation requires actual test evidence')
            seen.add(h['hypothesis_id'])
        exact_fields(record['costs'], COSTS)
        for field, value in record['costs'].items():
            if value is not None and (number(value) < 0 or field in ('agent_calls','agent_tokens','solver_executions') and type(value) is not int):
                raise ValueError('nonnegative costs or explicit unknown required')
        records[cid] = record
    groups = {}
    for key in sorted({(c['split'], c['evidence_basis']) for c in cases.values()}):
        planned = [c for c in cases.values() if (c['split'], c['evidence_basis']) == key]
        eligible = [c for c in planned if c['pre_run_support'] == 'supported']
        attempted = [records[c['case_id']] for c in eligible if c['case_id'] in records]
        routes = [r for r in attempted if r['route'] is not None]
        repairs = [c for c in eligible if c['requires_repair']]
        successful = [records[c['case_id']] for c in repairs if c['case_id'] in records and
            records[c['case_id']]['final_status'] == 'ACCEPTED' and records[c['case_id']]['modified'] and
            records[c['case_id']]['new_candidate_evidence'] and records[c['case_id']]['independent_review'] and
            records[c['case_id']]['independent_review']['truth'] == 'PASS' and
            records[c['case_id']]['independent_review']['new_required_violation'] is False]
        modified = [r for r in attempted if r['modified']]
        reviewed_changes = [r for r in modified if r['independent_review'] and r['independent_review']['new_required_violation'] is not None]
        hypotheses = [h for r in attempted for h in r['hypotheses']]
        supported = [h for h in hypotheses if h['state'] == 'supported']
        causes = [(c['case_id'], cause) for c in eligible for cause in c['known_causes']]
        covered = [(cid, cause) for cid, cause in causes if cid in records and any(
            h['state'] == 'supported' and h['cause_id'] == cause for h in records[cid]['hypotheses'])]
        all_observed = [records[c['case_id']] for c in planned if c['case_id'] in records]
        costs = {}
        for field in COSTS:
            known = [r['costs'][field] for r in all_observed if r['costs'][field] is not None]
            costs[field] = {'known_total': sum(known), 'complete_total': sum(known) if len(known) == len(all_observed) else None,
                            'measured_trials': len(known), 'observed_trials': len(all_observed),
                            'unrun_trials': len(planned)-len(all_observed)}
        groups[':'.join(key)] = {'split':key[0], 'evidence_basis':key[1], 'planned':len(planned),
            'pre_supported':len(eligible), 'pre_unsupported':sum(c['pre_run_support']=='unsupported' for c in planned),
            'pre_unknown':sum(c['pre_run_support']=='unknown' for c in planned), 'attempted_supported':len(attempted),
            'unrun_case_ids':[c['case_id'] for c in planned if c['case_id'] not in records],
            'route_accuracy_decided':_ratio(sum(r['route'] in cases[r['case_id']]['expected_routes'] for r in routes), len(routes)),
            'route_decision_coverage':_ratio(len(routes),len(eligible)),
            'hypothesis_support_rate':_ratio(len(supported),len(hypotheses)),
            'known_cause_coverage':_ratio(len(covered),len(causes)),
            'complete_recovery_rate_planned':_ratio(len(successful),len(repairs)),
            'harmful_edit_rate_reviewed':_ratio(sum(r['independent_review']['new_required_violation'] is True for r in reviewed_changes),len(reviewed_changes)),
            'changed_trial_review_coverage':_ratio(len(reviewed_changes),len(modified)), 'costs':costs,
            'status_counts':{s:sum(r['final_status']==s for r in attempted) for s in sorted({r['final_status'] for r in attempted})}}
    return {'schema_version':'diagnostic-scores-v1', 'manifest_digest':manifest_digest, 'groups':groups,
            'boundaries':['No result may retroactively change pre-run support or remove a planned trial.',
                'Supported hypothesis is not proof of unique causation. Cause labels are independently supplied.',
                'Full recovery needs independent final PASS, no new violation, actual modification and fresh candidate evidence.',
                'Missing tokens/timings remain unknown. All observed costs, including unsupported attempts, are retained.',
                'Provenance references are supplied by the evaluator; this arithmetic API does not authenticate their authors.']}
