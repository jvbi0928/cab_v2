"""Opt-in real account canary: prove in-flight cancellation, not a solver run."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.codex_proposal import write_provider
from clothbenchagent.contracts.scene_package import immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.proposal_provider import IsolatedProposalCommand

CLI = '/usr/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--allowance', type=int, default=30000)
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    proxies = {}
    for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'):
        value = os.environ.get(key) or os.environ.get(key.lower())
        if value:
            proxies[key] = proxies[key.lower()] = value
    limits = {'max_calls': 1, 'max_seconds': 180, 'seconds_per_call': 180,
        'max_tokens': args.allowance, 'tokens_per_call': args.allowance,
        'max_output_bytes': 8*1024**2, 'max_memory_bytes': 8*1024**3}
    provider_file = write_provider(root/'provider', root/'ledger', {
        'repository_root': str(ROOT), 'file_ids': {'unused': 'source'},
        'max_file_bytes': 1000, 'max_total_bytes': 1000}, limits, CLI,
        '/home/gts/.codex/auth.json', 'gpt-5.6-sol', 'xhigh', proxy_environment=proxies)
    provider = IsolatedProposalCommand(provider_file, root/'unused', ROOT, 180)
    context = {'task_type': 'live_budget_canary', 'owner_task_identity': root.name,
        'repository_root': str(ROOT), 'source_inventory': {}, 'skill_mode': 'off', 'skill': None,
        'agent_token_allowance': args.allowance, 'agent_call_timeout_seconds': 180,
        'proposal_contract': {'type': 'investigation', 'instructions':
            'This is a bounded real-model cancellation test, NOT a construction task. '
            'First read /probe, then /probe2, then /probe3, then /probe4, then /probe5. '
            'These five reads MUST be separate sequential tool calls (this is a replay/cancellation test). '
            'Only after all five, return an investigation proposal quoting their markers. '
            'Never run a solver. No source files are needed.'},
        'probe': {'marker': 'CBA_LIVE_BUDGET_CANARY', 'raw_vertices': [[i, 0, 0] for i in range(10000)]}}
    for index in range(2,6):
        context['probe'+str(index)]={'marker':'CBA_LIVE_BUDGET_CANARY_'+str(index)}
    immutable_json(root/'test_definition.json', context)
    error = None
    try:
        provider.invoke(context, 'real-live-budget-canary')
    except Exception as exc:
        error = str(exc)
    out = root/'ledger/call_1/output'
    report = {'error': error, 'receipt': provider.last_receipt, 'solver_runs': 0,
        'real_model_canary': True, 'audit': load(out/'codex_usage_audit.json') if (out/'codex_usage_audit.json').exists() else None,
        'interrupt': load(out/'codex_interrupt.json') if (out/'codex_interrupt.json').exists() else None}
    immutable_json(root/'report.json', report)
    print(json.dumps({k: report[k] for k in ('error', 'audit', 'interrupt')}, ensure_ascii=False))
    return 0 if report['interrupt'] and report['audit'] and report['audit']['usage_updates'] else 1


if __name__ == '__main__':
    sys.exit(main())
