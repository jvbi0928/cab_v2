"""Explicit owner study: one fresh build, then three real-model fault trials.

Keeps the earlier successful baseline AND the failed study immutable. Fault
trials inherit model-authored operation declarations from the NEW accepted
build, never owner-added capability tags or prewritten correction answers.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.versioning import checker_code_digest
from clothbenchagent.skill_runtime import skill_identity
from tools.test_msc_real_model_reliability import inventory, prepare, CASES
from tools.report_msc_from_zero import audit as audit_fresh
from tools.report_msc_reliability import audit_repair, token_usage


def verify_history(root):
    plan = load(root/'repair_study_plan.json')
    for entry in plan['retained_history']:
        if inventory(Path(entry['root'])) != entry['inventory']:
            raise ValueError('historical evidence changed: '+entry['root'])
    return plan


def setup(root, baseline, previous):
    if root.exists(): raise ValueError('new study directory required')
    root.mkdir(parents=True)
    immutable_json(root/'repair_study_plan.json', {
        'schema_version': 'msc-interface-repair-study-v1',
        'user_approval': '可以：落实格式恢复、通用能力契约，并重新进行真实构建和三项故障修复。',
        'fresh_runs': ['fresh_01'], 'repair_runs': list(CASES),
        'token_mode': 'observe_only', 'skill_mode': 'on',
        'model': 'gpt-5.6-sol', 'reasoning_effort': 'xhigh',
        'checker_digest': checker_code_digest(), 'skill_identity': skill_identity(),
        'retained_history': [{'root': str(p), 'inventory': inventory(p)} for p in (baseline, previous)],
        'boundary': 'small engineering validation; no Skill ablation or population success-rate claim; '
            'fresh build reuses configured code only; fault tests reuse newly built assets and model-authored bindings; '
            'no injected fault labels or correct config delivered to model; all failed calls retained'})
    immutable_json(root/'fresh_authorization.json', {
        'schema_version': 'fresh-replication-authorization-v1', 'token_mode': 'observe_only',
        'user_message': '可以：按已讨论的修复方案做新的完整构建与真实故障修复验收，继续事后统计 token。',
        'skill_mode': 'on', 'baseline_root': str(baseline),
        'baseline_result_sha256': file_digest(baseline/'result.json'),
        'output_roots': [str(root/'fresh_01')]})
    print(json.dumps({'prepared': str(root), 'fresh_trials': 1, 'fault_trials': 3}))


def prepare_faults(root, retry=False):
    verify_history(root)
    proof = audit_fresh(root/'fresh_01')
    if not proof['engineering_full_flow_success']:
        raise ValueError('new autonomous build must finish before fault injection')
    immutable_json(root/'fresh_01/from_zero_audit.json', proof)
    if retry:
        immutable_json(root/'context_repair_amendment.json', {
            'reason': 'actual diagnostic delivery exceeded 128 KiB before model start',
            'change': 'summarize only unobserved dependency-blocked rows; keep all check IDs/statuses and observed failures',
            'model_context_sha256': file_digest(ROOT/'clothbenchagent/model_context.py'),
            'original_limit_unchanged': 128*1024,
            'prior_trials': str(root/'faults'), 'new_trials': str(root/'faults_v2'),
            'budget_policy': 'subtract old calls, solver runs and measured time; record old failures and zero inference separately'})
    prepare(root/('faults_v2' if retry else 'faults'), root/'fresh_01', fresh_runs=[],
            prior_study=root/'faults' if retry else None)


def report(root):
    plan = verify_history(root)
    fresh = root/'fresh_01'
    terminal_path = fresh/'result.json' if (fresh/'result.json').exists() else fresh/'pipeline_error.json'
    terminal = load(terminal_path)
    old = Path(plan['retained_history'][0]['root'])
    if load(fresh/'owner_package.json') != load(old/'owner_package.json'):
        raise ValueError('physical/check protocol changed')
    accepted = terminal.get('status') == 'ACCEPTED'
    fresh_proof = audit_fresh(fresh) if accepted else None
    cases = {'fresh_01': {'status': terminal.get('status', 'ERROR'),
        'full_flow_success': bool(fresh_proof and fresh_proof['engineering_full_flow_success']),
        'tokens': token_usage(fresh), 'proof': fresh_proof}}
    fault_batches = ['faults', 'faults_v2'] if (root/'context_repair_amendment.json').exists() else ['faults']
    for batch in fault_batches:
      for name in CASES:
        key = batch+'/'+name
        folder = root/batch/name
        if (folder/'session/run_card.json').exists() and (folder/'result.json').exists():
            cases[key] = audit_repair(folder, fresh)
        else:
            path = folder/'pipeline_error.json'
            cases[key] = {'status': 'ERROR' if path.exists() else 'NOT_RUN',
                'reason': load(path).get('error') if path.exists() else 'no completed trial',
                'real_model_repair_succeeded': False, 'tokens': token_usage(folder)}
    usages = [case['tokens'] for case in cases.values()]
    result = {'schema_version': 'msc-interface-repair-report-v1', 'history_unchanged': True,
        'cases': cases, 'fresh_success': cases['fresh_01']['full_flow_success'],
        'faults_repaired': sum(cases[fault_batches[-1]+'/'+n]['real_model_repair_succeeded'] for n in CASES),
        'token_accounting': {'complete': all(u['complete'] for u in usages),
            'input_tokens': sum(u['input_tokens'] for u in usages),
            'output_tokens': sum(u['output_tokens'] for u in usages),
            'total_tokens': sum(u['total_tokens'] for u in usages),
            'scope': 'this study only; excludes older trials, synthetic tests, outer assistant conversation'},
        'boundaries': plan['boundary']}
    immutable_json(root/'repair_study_report.json', result)
    print(json.dumps({k: result[k] for k in ('fresh_success', 'faults_repaired', 'token_accounting')}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('setup', 'prepare-faults', 'prepare-faults-retry', 'report'))
    p.add_argument('--root', required=True)
    p.add_argument('--baseline', default=str(ROOT/'output/msc_from_zero_20260929_r04'))
    p.add_argument('--previous-study', default=str(ROOT/'output/msc_reliability_20260929_r01'))
    a = p.parse_args()
    root = Path(a.root).resolve()
    if a.action == 'setup': setup(root, Path(a.baseline).resolve(), Path(a.previous_study).resolve())
    elif a.action == 'prepare-faults': prepare_faults(root)
    elif a.action == 'prepare-faults-retry': prepare_faults(root, retry=True)
    else: report(root)


if __name__ == '__main__': main()
