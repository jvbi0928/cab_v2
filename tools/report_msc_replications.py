"""Audit a predeclared MSC repetition set without running models or solvers.

Only listed trials enter the denominator; failed/missing trials are not dropped.
This report is postprocessing, not an acceptance authority or budget controller.
"""
import argparse
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.versioning import checker_code_digest
from tools.prepare_msc_closed_loop import physics
from tools.report_msc_from_zero import audit as audit_trial


def usage_rows(root):
    rows = []
    for path in sorted(root.glob('*_ledger/call_*/output/codex_usage_audit.json')):
        record = load(path)
        counters = {}
        for key in ('input_tokens', 'output_tokens', 'cached_input_tokens'):
            value = record.get(key, 0) if key == 'cached_input_tokens' else record.get(key)
            if type(value) is not int or value < 0:
                raise ValueError('invalid reported token counter: '+str(path))
            counters[key] = value
        if counters['cached_input_tokens'] > counters['input_tokens']:
            raise ValueError('cached input exceeds total input')
        rows.append(dict(counters, stage=path.parts[-4].replace('_ledger', ''),
            call=path.parts[-3], audit_path=str(path), audit_sha256=file_digest(path),
            complete=record.get('complete') is True,
            model_started=record.get('model_started'),
            unknown_inflight_tail=record.get('unknown_inflight_tail'),
            tool_calls=record.get('tool_calls'), interruption_reason=record.get('interruption_reason'),
            total_tokens=counters['input_tokens']+counters['output_tokens']))
    return rows


def token_summary(rows, budget):
    totals = budget.get('totals', {})
    reported = sum(r['total_tokens'] for r in rows)
    # Missing receipts, interrupted usage or a ledger disagreement cannot be
    # silently labelled an exact total, even if the candidate was accepted.
    complete = bool(rows and len(rows) == totals.get('calls') and
                    all(r['complete'] for r in rows) and
                    reported == totals.get('tokens') and
                    budget.get('token_accounting', {}).get('complete') is True)
    return {'complete': complete, 'reported_tokens_lower_bound': reported,
        'exact_reported_tokens': reported if complete else None,
        'ledger_accounted_tokens': totals.get('tokens'),
        'input_tokens': sum(r['input_tokens'] for r in rows),
        'output_tokens': sum(r['output_tokens'] for r in rows),
        'cached_input_tokens_included': sum(r['cached_input_tokens'] for r in rows),
        'provider_calls': totals.get('calls'), 'usage_receipts': len(rows),
        'note': 'Cached input is a subset of input, not an extra cost. Unknown tails are not zero. '
                'Reported usage is not an independently verified bill; outer conversation excluded.'}


def collect_trial(root, trial_id, plan):
    folder = root/trial_id
    result_path = folder/'result.json'
    if not result_path.exists():
        result_path = folder/'pipeline_error.json'
    if not result_path.exists():
        live_rows = usage_rows(folder)
        return {'trial_id': trial_id, 'root': str(folder), 'finished': False,
            'status': 'RUNNING' if folder.exists() else 'NOT_STARTED', 'audited_success': False,
            'model_calls': live_rows, 'usage': token_summary(live_rows, {})}
    result = load(result_path)
    rows = usage_rows(folder)
    budget = result.get('proposal_budget', {})
    tokens = token_summary(rows, budget)
    issues = []
    authority_path = folder/'from_zero_authority.json'
    authority = load(authority_path) if authority_path.exists() else {}
    for key in ('skill_mode', 'token_mode', 'model', 'reasoning_effort'):
        if authority.get(key) != plan[key]:
            issues.append('authority mismatch: '+key)
    if authority.get('external_mesh_inputs') != [] or authority.get('retained_model_proposals') != [] or authority.get('retained_solver_outputs') != []:
        issues.append('freshness authority missing or external inputs declared')
    if authority.get('prior_failed_work'):
        issues.append('independent repetition unexpectedly carries a prior trial')
    for relative, expected in authority.get('code', {}).items():
        if relative in plan['code'] and expected != plan['code'][relative]:
            issues.append('recorded implementation differs: '+relative)
    material = folder/'material_contract.json'
    if not material.exists():
        issues.append('material contract is missing')
    elif digest(load(material)['values']) != plan['physics_digest']:
        issues.append('material inputs differ from frozen plan')
    baseline = Path(plan['baseline_root'])
    package_equal = (folder/'owner_package.json').exists() and file_digest(folder/'owner_package.json') == file_digest(baseline/'owner_package.json')
    if not package_equal:
        issues.append('pre-production engineering package differs or is missing')
    admitted = [load(p) for p in sorted((folder/'construction/admissions').glob('*.json'))]
    row = {'trial_id': trial_id, 'root': str(folder), 'finished': True,
        'status': result.get('status', 'ERROR'),
        'reason': result.get('reason', result.get('error')),
        'result_sha256': file_digest(result_path), 'usage': tokens, 'model_calls': rows,
        'model_seconds': budget.get('totals', {}).get('seconds'),
        'solver_executions': result.get('solver_executions', result.get('execution_budget', {}).get('totals', {}).get('solver_runs')),
        'solver_seconds': result.get('solver_seconds'),
        'repair_attempts': result.get('repair_attempts'),
        'initial_admission_rejections': sum(a.get('status') == 'REJECTED' for a in admitted),
        'recipe_validation_rejections': len(list(folder.glob('recipe_validation_*.json'))),
        'recipe_format_rejections': len(list(folder.glob('recipe_format_rejection_*.json'))),
        'execution_totals': result.get('execution_budget', {}).get('totals'),
        'preproduction_package_matches_baseline': bool(package_equal),
        'audit_issues': issues, 'audited_success': False}
    if row['status'] == 'ACCEPTED':
        try:
            proof = audit_trial(folder)
            row['full_flow_audit'] = {k: proof[k] for k in (
                'engineering_full_flow_success', 'model_recipe_unchanged',
                'current_candidate_matches_model_files', 'frozen_instance_unchanged', 'new_formal_completed')}
            row['fresh_asset_count'] = len(proof['new_assets'])
            card = load(folder/'construction/scene_run/run_card.json')
            if card['checker_code_digest'] != plan['checker_code_digest']:
                issues.append('recorded checker differs from frozen plan')
            if not proof['engineering_full_flow_success']:
                issues.append('full-flow provenance verification did not establish success')
            if not result.get('repair_attempts') and not proof['current_candidate_matches_model_files']:
                issues.append('zero-repair candidate differs from original model output')
            row['audited_success'] = not issues
        except (ValueError, KeyError, TypeError, OSError) as exc:
            issues.append('full-flow audit error: '+str(exc))
    return row


def summarize(root):
    root = Path(root).resolve()
    plan = load(root/'protocol.json')
    if plan.get('schema_version') != 'msc-autonomous-replication-plan-v1':
        raise ValueError('explicit replication protocol required')
    trials = plan['trial_ids']
    if (not isinstance(trials, list) or not trials or len(set(trials)) != len(trials) or
            any(not isinstance(t, str) or Path(t).name != t or t in ('.', '..') for t in trials) or
            plan['fixed_denominator'] != len(trials) or plan.get('baseline_in_denominator') is not False):
        raise ValueError('fixed distinct trial IDs and baseline exclusion required')
    baseline = Path(plan['baseline_root'])
    if file_digest(baseline/'result.json') != plan['baseline_result_sha256']:
        raise ValueError('baseline result identity changed')
    drift = [p for p, sha in plan['code'].items() if file_digest(ROOT/p) != sha]
    if checker_code_digest() != plan['checker_code_digest']:
        drift.append('checker_code_digest')
    if digest(physics()) != plan['physics_digest']:
        drift.append('physics_digest')
    rows = [collect_trial(root, t, plan) for t in trials]
    success = sum(r['audited_success'] for r in rows)
    finished = all(r['finished'] for r in rows)
    complete = finished and all(r['usage']['complete'] for r in rows)
    costs = [r['usage']['exact_reported_tokens'] for r in rows] if complete else []
    stats = ({'sum': sum(costs), 'mean': statistics.mean(costs), 'median': statistics.median(costs),
              'min': min(costs), 'max': max(costs),
              'sample_stdev': statistics.stdev(costs) if len(costs) > 1 else None} if costs else None)
    return {'schema_version': 'msc-autonomous-replication-report-v1', 'protocol_sha256': file_digest(root/'protocol.json'),
        'scope': plan['purpose'], 'fixed_denominator': len(trials), 'finished': finished,
        'audited_successes': success, 'observed_success_fraction': success/len(trials),
        'implementation_drift': drift, 'same_condition_set_valid': finished and not drift and all(not r.get('audit_issues') for r in rows),
        'all_usage_complete': complete, 'token_statistics_all_trials': stats, 'trials': rows,
        'reported_tokens_lower_bound': sum(r.get('usage', {}).get('reported_tokens_lower_bound', 0) for r in rows),
        'boundaries': ['Three planned repetitions, excluding the development baseline; failures remain in denominator.',
            'Observed frequency is not a general reliability estimate or a Skill treatment-effect estimate.',
            'No hard token limit is inferred from a small zero-repair sample.',
            'Formal window remains the frozen 1.2-second engineering protocol, not the new 2.8-second package.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True)
    p.add_argument('--output', help='New final report path; omitted for read-only progress inspection')
    args = p.parse_args()
    report = summarize(Path(args.root))
    if args.output:
        if not report['finished']:
            raise ValueError('cannot finalize while a planned trial is missing or running')
        immutable_json(Path(args.output), report)
    print(json.dumps({k: v for k, v in report.items() if k != 'trials'}, ensure_ascii=False))
    return 0 if report['finished'] and report['audited_successes'] == report['fixed_denominator'] and report['same_condition_set_valid'] else 1


if __name__ == '__main__':
    sys.exit(main())
