"""Join package requirements, reviewed profiles and actual task-scoped coverage.

This is a descriptive catalogue, not a success-rate denominator generator.
Unknown support and unattempted combinations remain visible. Paper denominators
must still come from a separately frozen campaign, never from successful runs.
"""
import copy
from pathlib import Path

from ..contracts.repository_profile import load_registered_repository_profile
from ..contracts.scene_package import digest, validate_scene_package, validate_instance
from ..contracts.strict_io import exact_fields, load
from .scene_packages import summarize_scene_runs


def export_benchmark_catalog(packages, profile_references, run_dirs=()):
    package_rows, profile_rows, combinations = [], [], []
    definitions, profiles = {}, {}
    slots = set()
    for package in packages:
        if isinstance(package,dict) and 'package' in package:
            exact_fields(package, {'package','package_digest','confirmation'})
            if (digest(package['package']) != package['package_digest'] or
                    package['confirmation'].get('package_digest') != package['package_digest']):
                raise ValueError('registered package identity changed')
            package = package['package']
        report = validate_scene_package(package)
        identity = digest(package)
        slot = (package['package_id'], package['package_version'])
        if slot in slots:
            raise ValueError('duplicate/conflicting package version in benchmark catalogue')
        slots.add(slot)
        definitions[identity] = package
        package_rows.append({'package_id':slot[0], 'package_version':slot[1], 'package_digest':identity,
            'scene_family':package['package_id'], 'parameter_domain':copy.deepcopy(package['parameters']),
            'roles':copy.deepcopy(package['roles']), 'definition_status':package['definition_status'],
            'definition_validation':report,
            'required_checks':[copy.deepcopy(c) for c in package['checks'] if c['mandatory']],
            'required_observations':sorted({e for c in package['checks'] if c['mandatory'] for e in c['evidence_requirements']}),
            'declared_repository_claims_not_verified':copy.deepcopy(package.get('validated_repositories', []))})
    seen = set()
    for reference in profile_references:
        exact_fields(reference, {'registry_root','profile_id','profile_version','roots'})
        slot = (reference['profile_id'], reference['profile_version'])
        if slot in seen:
            raise ValueError('duplicate profile version in benchmark catalogue')
        seen.add(slot)
        # Revalidate sources/builds/evidence at export time. Never propagate a
        # previously registered VERIFIED label when its files no longer match.
        profile = load_registered_repository_profile(**reference)
        identity = digest(profile)
        profiles[identity] = profile
        profile_rows.append({'profile_id':slot[0], 'profile_version':slot[1], 'profile_digest':identity,
            'repository':copy.deepcopy(profile['repository']), 'readiness':copy.deepcopy(profile['readiness']),
            'interfaces':copy.deepcopy(profile['interfaces']), 'observers':copy.deepcopy(profile['observers']),
            'metrics':copy.deepcopy(profile['metrics']), 'builds':copy.deepcopy(profile['builds']),
            'gaps':copy.deepcopy(profile['gaps']),
            'scope':'Hash-checked registered evidence; this does not certify an arbitrary task or parameter domain.'})
    if not package_rows or not profile_rows:
        raise ValueError('explicit nonempty package and profile sets required')
    by_key = {}
    for package_row in package_rows:
        package = definitions[package_row['package_digest']]
        for profile_row in profile_rows:
            profile = profiles[profile_row['profile_digest']]
            required = set(package_row['required_observations'])
            available = {k for ob in profile['observers'].values() if ob['status'] == 'verified' for k in ob['observation_kinds']}
            scope_limits = {key:copy.deepcopy(value['scope_constraints']) for key,value in profile['interfaces'].items()
                            if value.get('scope_constraints')}
            row = {'package_digest':package_row['package_digest'], 'profile_digest':profile_row['profile_digest'],
                'package_id':package['package_id'], 'profile_id':profile['profile_id'],
                'support_status':'TASK_SUPPORT_NOT_ESTABLISHED',
                'definition_gaps':copy.deepcopy(package_row['definition_validation']['issues']),
                'declared_missing_observation_kinds':sorted(required-available),
                'interface_scope_limits':scope_limits, 'profile_gaps':copy.deepcopy(profile['gaps']),
                'task_binding_status':'NOT_ASSESSED_BY_CATALOGUE', 'runs':[],
                'scope':'Matching observation kind names is insufficient: metric, reader, role, stage, effect chain and assets require task admission.'}
            by_key[(row['package_digest'],row['profile_digest'])] = row
            combinations.append(row)
    summaries = summarize_scene_runs(run_dirs)['runs'] if run_dirs else []
    unmatched = []
    for summary in summaries:
        root = Path(summary['run_dir'])
        instance = load(root/'frozen_task_instance.json')
        validate_instance(instance)
        if instance['instance_digest'] != summary['instance_digest']:
            raise ValueError('run card and frozen instance identities differ')
        observer = summary.get('observer_identity') or {}
        identity = observer.get('profile_digest')
        record = {'run_dir':str(root), 'instance_digest':instance['instance_digest'],
            'candidate_digest':summary['candidate_digest'], 'package_digest':instance['package_digest'],
            'profile_digest':identity, 'evidence_basis':summary['evidence_basis'], 'status':summary['status'],
            'actual_observation_coverage':summary.get('native_observation_coverage'),
            'backend_receipts':summary.get('backend_receipts'), 'observer_identity':observer,
            'checker_code_digest':summary.get('checker_code_digest'),
            'fully_observed_decisions':summary['complete_final_required_decisions'],
            'costs':{k:summary.get(k) for k in ('solver_executions','solver_seconds','agent_calls','agent_tokens',
                'agent_seconds','observation_seconds','checking_seconds','render_seconds','elapsed_seconds')},
            'accepted_by_historical_run_card_not_recertified':summary['status']=='ACCEPTED'}
        target = by_key.get((instance['package_digest'],identity))
        if target is None:
            record['gap'] = 'Exact package/profile identity absent from catalogue; run retained, never silently reassigned.'
            unmatched.append(record)
            continue
        coverage = record['actual_observation_coverage']
        record['current_raw_coverage'] = bool(coverage and coverage['report_identity_valid'] and
            all(f['status'] in ('VERIFIED','NOT_APPLICABLE','NOT_REQUESTED') for f in coverage['families'].values()))
        # An observed task violation is still sensor coverage, not native
        # support certification. Do not upgrade catalogue support from PASS.
        target['runs'].append(record)
    declaration = {'packages':package_rows, 'profiles':profile_rows}
    return {'schema_version':'benchmark-catalog-v1', 'declaration_digest':digest(declaration),
        **declaration, 'combinations':combinations, 'unmatched_runs':unmatched,
        'counts':{'scene_families':len({p['scene_family'] for p in package_rows}),
                  'package_versions':len(package_rows),'profile_versions':len(profile_rows),
                  'declared_combinations':len(combinations),'reported_runs':len(summaries)},
        'denominator_policy':'No success rate is computed or unsupported combination deleted. Freeze campaign-v1 planned rows before execution; failures must not change eligibility.',
        'cost_policy':'Unknown costs remain null; elapsed_seconds is session scope, not all preprocessing/build cost.',
        'verification_scope':'Definitions, current profile evidence and run raw hashes only. This export neither re-runs Checker nor approves scientific values or promotes solver support.'}
