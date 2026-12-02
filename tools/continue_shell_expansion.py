"""Explicit, non-refunding continuation after pre-native token interruption.

This is not a generic retry or a new from-zero trial. It retains the original
generated assets and immutable task, changes token enforcement only, and gives
new model calls only the remaining non-token budget. No candidate is supplied.
"""
import argparse
import copy
import datetime
import json
import math
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, confined
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_construction import SceneConstruction
from tools.run_shell_expansion import code_manifest
from tools.archive_shell_expansion_sources import archive, verify_retained_plan
from tools.run_msc_from_zero import provider
from tools.run_cipc_gallery_pilot import construction_access, construction_docs
from tools.test_msc_real_model_reliability import inventory
from tools.report_msc_reliability import token_usage

CASES = ('sphere_drape', 'incline_slide')
SCHEMA = 'shell-expansion-continuation-v1'
COPIED = ('specification.json', 'request.json', 'owner_package.json', 'owner_intent.json',
          'material_contract.json', 'material_review.json', 'asset_registry.json',
          'public_asset_briefing.json', 'frozen_instance.json', 'asset_geometry_audit.json')


def require(value, message):
    if not value:
        raise ValueError(message)


def settled_rows(root):
    """Read old SQLite state without creating a ledger or rewriting its identity."""
    path = root / 'budget.sqlite'
    require(path.is_file() and not path.is_symlink(), 'missing or redirected retained journal')
    db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        rows = [{'id': r[0], 'key': r[1], 'request': r[2], 'reserved': json.loads(r[3]),
                 'charged': json.loads(r[4]) if r[4] else None, 'status': r[5],
                 'receipt': json.loads(r[6]) if r[6] else None}
                for r in db.execute('SELECT * FROM work ORDER BY id')]
    finally:
        db.close()
    require(all(r['status'] != 'RESERVED' and r['charged'] is not None for r in rows),
            'unreconciled prior work cannot be continued')
    return rows


def verify_old_ledgers(root, result):
    for name, key in (('execution_budget', 'work'), ('proposal_budget', 'calls')):
        saved = result[name]
        rows = settled_rows(root / name)
        require(rows == saved[key], 'retained result differs from durable ' + name)
        totals = {k: sum(r['charged'][k] for r in rows) for k in saved['totals']}
        require(totals == saved['totals'], 'retained totals differ from durable work')
    rows = settled_rows(root / 'construction/construction_budget')
    require(sum(r['charged']['calls'] for r in rows) == result['agent_calls'] and
            sum(r['charged']['seconds'] for r in rows) == result['agent_seconds'],
            'retained construction costs differ')


def remaining_budgets(root, authority, result, instance):
    """Intersect package, proposal and total limits; never refund a failed call."""
    require(result['solver_executions'] == result['repair_attempts'] == 0 and not result['scene_run_dir'],
            'only pre-native pre-repair interruptions are supported')
    original = authority['execution_budget']['limits']
    spent = result['execution_budget']['totals']
    require(all(0 <= spent[k] <= original[k] for k in original if k != 'tokens'),
            'prior non-token budget already exceeded')
    limits = {k: original[k] - (math.ceil(spent[k]) if k == 'active_seconds' else spent[k])
              for k in original}
    limits['tokens'] = original['tokens']  # observation metadata, NOT a renewed enforceable grant
    limits['production_runs'] = 0  # reuse the SAME workflow's assets; no asset generation here
    total = {'schema_version': 'execution-budget-v1', 'root': str(root / 'execution_budget'),
             'task_id': root.name, 'token_mode': 'observe_only', 'limits': limits}
    old = authority['campaign']; used = result['proposal_budget']['totals']; budgets = instance['budgets']
    calls = min(old['limits']['max_calls'] - used['calls'],
                budgets['max_agent_calls'] - result['agent_calls'], limits['proposal_calls'])
    seconds = math.floor(min(old['limits']['max_seconds'] - used['seconds'],
                             budgets['max_agent_seconds'] - result['agent_seconds']))
    require(calls > 0 and seconds > 0 and limits['active_seconds'] > 0 and limits['solver_runs'] > 0,
            'no remaining non-token budget')
    campaign = copy.deepcopy(old)
    campaign.update(root=str(root / 'proposal_budget'), campaign_id=root.name + '_continuation',
                    token_mode='observe_only', execution_budget=total,
                    limits={'max_calls': calls, 'max_seconds': seconds, 'max_tokens': old['limits']['max_tokens']})
    return total, campaign


def continuation_manifest():
    result = code_manifest()
    for name in ('continue_shell_expansion.py', 'report_shell_expansion.py',
                 'report_msc_reliability.py', 'test_msc_real_model_reliability.py',
                 'audit_cipc_shell_trial.py', 'render_shell_expansion.py'):
        result['tools/' + name] = file_digest(ROOT / 'tools' / name)
    return result


def verify_origin(batch, case):
    """Bound prior history, unchanged task/physics, and exact remaining limits."""
    plan = load(batch / 'batch_plan.json')
    require(plan.get('schema_version') == SCHEMA and case in plan['cases'], 'wrong continuation identity')
    previous = Path(plan['prior_batch'])
    old_plan = verify_retained_plan(previous)
    require(old_plan['schema_version'] == 'shell-expansion-batch-v1' and
            file_digest(previous / 'batch_plan.json') == plan['prior_plan_sha256'], 'changed original batch')
    old = previous / 'runs' / case; history = plan['history'][case]
    require(inventory(old) == history['inventory'], 'retained attempt or cost evidence changed')
    result = load(old / 'result.json'); verify_old_ledgers(old, result)
    require(result['status'] == 'BUDGET_EXHAUSTED' and
            result['reason'] == 'provider stopped live before more work: insufficient_reserve_for_next_model_response',
            'not the authorized token-reserve interruption')
    require(not (old / 'construction/construction_record.json').exists() and
            not (old / 'construction/scene_run').exists(), 'prior candidate/native work cannot be discarded')
    require(not list(old.glob('construction_ledger/call_*/output/proposal.json')),
            'prior completed model candidate cannot be discarded')
    root = batch / 'runs' / case
    total, campaign = remaining_budgets(root, load(old / 'authority.json'), result, load(old / 'frozen_instance.json'))
    require(history['remaining_execution_budget'] == total and history['remaining_campaign'] == campaign,
            'continuation refunded or changed remaining limits')
    for name in ('specification.json', 'request.json', 'owner_package.json', 'owner_intent.json'):
        require(file_digest(batch / 'protocols' / case / name) == file_digest(old / name), 'frozen scenario changed')
    if root.exists():
        for name in COPIED:
            require(file_digest(root / name) == file_digest(old / name), 'continuation changed task/input: ' + name)
        authority = load(root / 'authority.json')
        require(authority['batch_plan_sha256'] == file_digest(batch / 'batch_plan.json') and
                authority['execution_budget'] == total and authority['campaign'] == campaign and
                authority.get('continuation_origin') == str(old) and authority['candidate_takeover'] is False and
                authority['no_external_mesh_inputs'] is True, 'continuation authority changed')
        expected = relocated_policy(old, root, total)
        require(load(root / 'construction_policy.json') == expected, 'continuation changed physics or execution/check policy')
    return old


def relocated_policy(old, root, total):
    policy = copy.deepcopy(load(old / 'construction_policy.json'))
    policy['candidate_namespace'] = root.relative_to(ROOT).as_posix() + '/candidates'
    policy['plan']['execution_budget'] = total
    return policy


def prepare(root, previous):
    require(not root.exists() and root == root.resolve() and previous == previous.resolve(),
            'new nonredirected continuation root required')
    root.relative_to(ROOT)
    old_plan = verify_retained_plan(previous)
    require(old_plan['schema_version'] == 'shell-expansion-batch-v1', 'only original batch can be continued')
    from tools.report_shell_expansion import audit_case
    history = {}
    for case in CASES:
        old = previous / 'runs' / case; result = load(old / 'result.json')
        verify_old_ledgers(old, result)
        audit = audit_case(previous, case)
        require(audit['fresh_geometry_verified'] and not audit['success'], 'audited fresh workflow assets required')
        total, campaign = remaining_budgets(root / 'runs' / case, load(old / 'authority.json'),
                                           result, load(old / 'frozen_instance.json'))
        history[case] = {'inventory': inventory(old), 'audit': audit,
                         'remaining_execution_budget': total, 'remaining_campaign': campaign}
    require(shutil.disk_usage(ROOT).free >= 8 * 1024**3, 'at least 8 GiB disk reserve required')
    root.mkdir(parents=True)
    frozen = {}
    for case in CASES:
        for name in ('specification.json', 'request.json', 'owner_package.json', 'owner_intent.json'):
            target = root / 'protocols' / case / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(previous / 'runs' / case / name), str(target))
            frozen[target.relative_to(root).as_posix()] = file_digest(target)
    plan = {'schema_version': SCHEMA, 'root': str(root), 'cases': list(CASES),
            'prior_batch': str(previous), 'prior_plan_sha256': file_digest(previous / 'batch_plan.json'),
            'history': history, 'protocol_files': frozen, 'source_files': continuation_manifest(),
            'repository': old_plan['repository'], 'build_directory': old_plan['build_directory'],
            'binary_sha256': old_plan['binary_sha256'], 'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'token_mode': 'observe_only', 'skill_mode': 'off', 'user_message': '可以',
            'approved_context': 'Continue sphere_drape and incline_slide without token cutoff; preserve old failure/cost evidence and all non-token limits.',
            'candidate_takeover_allowed': False, 'scientific_signoff': False,
            'scope': 'Explicit development continuation, not two new first-pass/from-zero replications. Prior unknown usage remains unknown.'}
    immutable_json(root / 'batch_plan.json', plan)
    archive(root)
    verify_batch(root, executing=True)
    return plan


def verify_batch(root, executing=False):
    plan = verify_retained_plan(root)
    require(plan.get('schema_version') == SCHEMA and plan['token_mode'] == 'observe_only' and
            plan['skill_mode'] == 'off' and plan['user_message'] and plan['candidate_takeover_allowed'] is False,
            'explicit bound continuation authority required')
    if executing:
        require(plan['source_files'] == continuation_manifest(), 'continuation code changed; retain this revision')
    for case in plan['cases']:
        verify_origin(root, case)
    return plan


def cumulative_usage(prior, current, prior_accounted, current_accounted):
    complete = prior['complete'] and current['complete']
    observed = prior['total_tokens'] + current['total_tokens']
    return {'prior_calls': len(prior['calls']), 'new_calls': len(current['calls']),
            'observed_total_tokens': observed, 'usage_complete': complete,
            'exact_total_tokens': observed if complete else None,
            'accounted_tokens': prior_accounted + current_accounted,
            'basis': 'Old interrupted usage remains a lower bound; retained reservation charges are not exact billing.'}


def run_case(batch, case):
    plan = verify_batch(batch, executing=True)
    require(case in plan['cases'], 'case outside authorization')
    old = verify_origin(batch, case); root = batch / 'runs' / case
    require(not root.exists(), 'continuation already attempted; no implicit retry or overwrite')
    spec = load(old / 'specification.json')
    require(shutil.disk_usage(ROOT).free >= spec['minimum_free_disk_bytes'], 'insufficient disk reserve')
    root.mkdir(parents=True)
    for name in COPIED:
        shutil.copyfile(str(old / name), str(root / name))
    history = plan['history'][case]
    total, campaign = history['remaining_execution_budget'], history['remaining_campaign']
    authority = copy.deepcopy(load(old / 'authority.json'))
    authority.update(schema_version='shell-expansion-continuation-case-v1', continuation_origin=str(old),
                     batch_plan_sha256=file_digest(batch / 'batch_plan.json'), execution_budget=total, campaign=campaign)
    immutable_json(root / 'authority.json', authority)
    policy = relocated_policy(old, root, total)
    immutable_json(root / 'construction_policy.json', policy)
    verify_origin(batch, case)
    instance = load(root / 'frozen_instance.json'); prior = load(old / 'result.json')
    providers = {stage: provider(root, stage, instance['instance_digest'], campaign,
                                construction_access(), construction_docs(root)) for stage in ('construction', 'repair')}
    try:
        result = SceneConstruction(root / 'construction', instance, ROOT, policy, 'off').run(
            providers['construction'], True, providers['repair'])
        summary = {k: result.get(k) for k in ('status', 'reason', 'agent_calls', 'agent_seconds',
                   'solver_executions', 'solver_seconds', 'repair_attempts', 'scene_run_dir')}
    except Exception as exc:
        summary = {'status': 'ERROR', 'reason': type(exc).__name__ + ': ' + str(exc)}
    summary.update(case_id=case, production_root=prior['production_root'],
                   continuation_origin=str(old), assets_generated_in_prior_attempt=True,
                   new_assets_generated=0, candidate_takeover=False, skill_mode='off', formal_ready=False,
                   proposal_budget=providers['construction'].summary(), execution_budget=ExecutionBudget(total).summary())
    usage = token_usage(root)
    summary['cumulative_usage'] = cumulative_usage(history['audit']['tokens'], usage,
        prior['execution_budget']['totals']['tokens'], summary['execution_budget']['totals']['tokens'])
    immutable_json(root / 'result.json', summary)
    verify_batch(batch, executing=True)
    print(json.dumps({k: v for k, v in summary.items() if k not in ('proposal_budget', 'execution_budget')}), flush=True)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare', 'run'))
    p.add_argument('--root', required=True); p.add_argument('--prior-batch')
    p.add_argument('--case', choices=CASES); p.add_argument('--execute', action='store_true')
    args = p.parse_args(); root = Path(args.root).absolute()
    if args.action == 'prepare':
        if not args.prior_batch: p.error('--prior-batch required')
        prepare(root, Path(args.prior_batch).absolute()); return 0
    if not args.execute: p.error('--execute required for real model/native work')
    failures = []
    for case in (args.case,) if args.case else CASES:
        try:
            if run_case(root, case)['status'] != 'ACCEPTED': failures.append(case)
        except Exception as exc:
            print(json.dumps({'case': case, 'status': 'ERROR', 'error': str(exc)}), flush=True)
            failures.append(case)
    return 1 if failures else 0


if __name__ == '__main__': sys.exit(main())
