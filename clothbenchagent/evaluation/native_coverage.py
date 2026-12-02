"""Task-scoped six-family evidence coverage, not global solver certification."""
from pathlib import Path

from ..contracts.scene_package import file_digest

FAMILIES = ('objects_and_mesh','constraints','effective_parameters','time_and_motion',
            'interactions','execution_provenance')


def family(check):
    predicate = check['predicate_id']
    if predicate.startswith(('object.', 'geometry.', 'spatial.')):
        return 'objects_and_mesh'
    if predicate.startswith('boundary.'):
        return 'constraints'
    if predicate.startswith('physics.'):
        return 'effective_parameters'
    if predicate.startswith('interaction.') or predicate == 'evidence.pair_coverage':
        return 'interactions'
    if predicate.startswith('motion.') or predicate == 'evidence.coverage':
        return 'time_and_motion'
    return 'execution_provenance'


def observation_coverage(instance, report, executions, candidate_digest):
    """Recheck cited bytes; a measured FAIL is observed, not a missing sensor.

    No requirement in a family means NOT_REQUESTED, never VERIFIED. Partial
    geometry evidence cannot grant the missing material/contact categories.
    """
    current = bool(report and report.get('instance_digest') == instance['instance_digest'] and
                   report.get('candidate_digest') == candidate_digest)
    rows = {r['check_id']:r for r in report['checks']} if current else {}
    runs = {e['run_id']:e for e in executions if e.get('candidate_digest') == candidate_digest}
    checked = {}
    def valid_ref(ref):
        run = runs.get(ref.get('run_id'))
        if not run or ref.get('path') not in run.get('artifacts', {}):
            return False
        relative, expected = ref['path'], ref.get('sha256')
        if Path(relative).is_absolute() or '..' in Path(relative).parts:
            return False
        key = (run['run_id'],relative,expected)
        if key not in checked:
            path = Path(run['output_dir'])/relative
            checked[key] = bool(expected and run['artifacts'][relative]['sha256'] == expected and
                                path.is_file() and not path.is_symlink() and file_digest(path) == expected)
        return checked[key]
    result = {}
    for name in FAMILIES:
        checks = [c for c in instance['checks'] if c['mandatory'] and family(c) == name]
        details = []
        for check in checks:
            row = rows.get(check['check_id'], {})
            refs = row.get('evidence_refs', [])
            sufficient = (row.get('status') in ('PASS','FAIL') and row.get('sufficiency') == 'sufficient' and
                          bool(refs) and all(valid_ref(ref) for ref in refs) and not report.get('execution_error'))
            inactive = bool(row.get('status') == 'NOT_APPLICABLE' and row.get('applicability') and
                            row.get('reason') == 'frozen_requirement_outside_registered_predicate_domain')
            details.append({'check_id':check['check_id'],'stage':check['stage'],'subjects':check['subjects'],
                'required_evidence':check['evidence_requirements'],'observed_evidence':row.get('observed_evidence_kinds',[]),
                'verdict':row.get('status','UNAVAILABLE'),'bound_raw_evidence_sufficient':sufficient,
                'frozen_inapplicable':inactive,'reader_ids':sorted({r['adapter_id'] for r in refs if r.get('adapter_id')}),
                'semantic_binding':row.get('native_semantic_binding')})
        active = [d for d in details if not d['frozen_inapplicable']]
        observed = sum(d['bound_raw_evidence_sufficient'] for d in active)
        status = ('NOT_REQUESTED' if not checks else 'NOT_APPLICABLE' if not active else
                  'VERIFIED' if observed == len(active) else 'PARTIAL' if observed else 'UNAVAILABLE')
        result[name] = {'status':status,'required_checks':len(checks),'applicable_checks':len(active),
                        'sufficiently_observed_checks':observed,'checks':details}
    backends = [e.get('backend_receipt') for e in runs.values()]
    # This is an additional execution-provenance obligation, not invented
    # physics acceptance. Legacy runs with no backend proof stay unknown.
    result['execution_provenance']['backend_proof_status'] = (
        'VERIFIED' if backends and all(b and b.get('status') == 'VERIFIED' for b in backends) else 'UNAVAILABLE')
    result['execution_provenance']['actual_backends'] = sorted({b['actual_backend'] for b in backends if b and b.get('actual_backend')})
    identities = [e.get('observer_identity') for e in runs.values() if e.get('observer_identity')]
    return {'schema_version':'native-observation-coverage-v1','instance_digest':instance['instance_digest'],
            'candidate_digest':candidate_digest,'report_identity_valid':current,'families':result,
            'observer_identities':identities,
            'scope':'Only this task, candidate and referenced raw outputs. VERIFIED means sufficient observation, including measured violations, not correct physics or universal repository support.'}
