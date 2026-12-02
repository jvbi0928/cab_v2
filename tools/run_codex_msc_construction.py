"""Bounded real-Codex known-MSC construction experiment (not a blind trial).

Reuses frozen generated assets and a configured native build, NOT prior driver,
config, mapping, model responses or solver outputs. Prepare never calls a model.
Run uses the normal construction/repair owners and their shared/total ledgers.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clothbenchagent.codex_proposal import write_provider
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.shared_proposal_budget import SharedProposalCommand


def token_authority(total_tokens, previous, amendment_file, total_calls=4):
    if any(type(v) is not int or v <= 0 for v in (total_tokens, total_calls)):
        raise ValueError('positive explicit total token/call limits required')
    if total_tokens <= 240000 and total_calls <= 4 and amendment_file is None:
        return None
    if previous is None or amendment_file is None:
        raise ValueError('higher token limit requires a bound owner authorization record')
    amendment = load(amendment_file)
    if amendment.get('schema_version') == 'codex-budget-amendment-v2':
        limits_match = amendment.get('authorized_limits') == {
            'total_tokens': total_tokens, 'total_proposals': total_calls, 'total_proposal_seconds': 1800}
    else:
        limits_match = (amendment.get('schema_version') == 'codex-budget-amendment-v1' and total_calls == 4 and
            amendment.get('authorized_total_tokens') == total_tokens and
            amendment.get('unchanged_limits') == {'total_proposals': 4, 'total_proposal_seconds': 1800})
    if (not limits_match or
            amendment.get('previous_run') != str(previous.resolve()) or
            amendment.get('previous_result_sha256') != file_digest(previous/'result.json') or
            not amendment.get('user_message') or not amendment.get('approval_context')):
        raise ValueError('token amendment differs from owner authorization or prior evidence')
    return {'path': str(amendment_file.resolve()), 'sha256': file_digest(amendment_file), 'record': amendment}


def prepare(root, baseline, cli, auth_file, mode, previous=None, total_tokens=240000, amendment_file=None, total_calls=4):
    amendment = token_authority(total_tokens, previous, amendment_file, total_calls)
    root.mkdir(parents=True, exist_ok=False)
    instance = load(baseline/'frozen_instance.json')
    policy = copy.deepcopy(load(baseline/'construction_policy.linked.json'))
    # The old preparation program contains a complete hand-authored answer.
    # It is neither a runtime dependency nor permitted research material here.
    policy['dependencies'].pop('interactive_preparation', None)
    policy['candidate_namespace'] = root.relative_to(ROOT).as_posix()+'/candidates'
    policy['isolation_review'] = ('Isolated-v3 read-only source snapshots; Codex CLI read-only tools; '
        'exact existing account auth file temporarily mounted; host networking explicitly authorized. '
        'Normal trust in Codex, not adversarial credential isolation or a domain egress firewall. '
        'Proposal subprocesses use 8 GiB RLIMIT_DATA and 2 TiB virtual address allowance for V8. '
        'Native solver retains the baseline execution boundary; no RSS or whole-tree cgroup hard-limit claim.')
    # No baseline checks, thresholds, physical parameters or stage lengths change.
    total = {'schema_version': 'execution-budget-v1', 'root': str(root/'execution_budget'),
        'task_id': 'codex-known-msc-'+instance['instance_digest'], 'limits': {
            'production_runs': 0, 'solver_runs': 6, 'proposal_calls': total_calls,
            'tool_calls': 0, 'tokens': total_tokens, 'active_seconds': 6000}}
    prior = None
    if previous is not None:
        # A code/runtime change starts new immutable files, NOT a fresh budget.
        old = load(previous/'result.json')
        if old['experiment']['instance_digest'] != instance['instance_digest'] or old['experiment']['skill_mode'] != mode:
            raise ValueError('cannot transfer costs from a different task/treatment')
        prior = {'root': str(previous), 'result_sha256': file_digest(previous/'result.json'),
                 'proposal_totals': old['proposal_budget']['totals'],
                 'execution_totals': old['execution_budget']['totals']}
        older = old['experiment'].get('prior_run')
        if older:
            for kind in ('proposal_totals', 'execution_totals'):
                for key, value in older[kind].items():
                    prior[kind][key] += value
        for key, value in prior['execution_totals'].items():
            total['limits'][key] -= value
        if min(total['limits'].values()) < 0:
            raise ValueError('previous runs exhausted the original execution budget')
    policy['plan']['execution_budget'] = total
    # Only object role-mode mapping is repairable in this first adapter case.
    # Protected physical/material fields remain outside the patch allowlist.
    policy['plan']['repair_policy']['allowed_json_fields'] = {
        'config': ['/objects/{}/mode'.format(i) for i in range(7)]}
    for key, entry in policy['dependencies'].items():
        if file_digest(entry['path']) != entry['sha256']:
            raise ValueError('baseline dependency changed: '+key)
    immutable_json(root/'instance.json', instance)
    immutable_json(root/'policy.json', policy)
    # Required physical input is not an accepted candidate or repair answer.
    # Preserve the primary, pre-production material values already authorized.
    from tools.prepare_msc_closed_loop import physics
    materials = immutable_json(root/'material_contract.json', {
        'scope': 'frozen physical inputs only; no object/config/mapping answer',
        'values': physics(), 'basis': 'unchanged pre-production MSC engineering protocol',
        'source_file_sha256': file_digest(ROOT/'tools/prepare_msc_closed_loop.py')})
    # Protocol/source documentation is identical for Skill on/off. Neither the
    # successful driver/config nor the submit() helper is readable by Codex.
    docs = [ROOT/'clothbenchagent/capability_graph/adapter_check.py', materials]
    access = {'repository_root': str(ROOT), 'file_ids': {
        'bridge_cipc_scene_driver.py': 'source', 'bridge_native_cipc.py': 'source',
        'config': 'config', 'driver': 'source'},
        'max_file_bytes': 256*1024, 'max_total_bytes': 768*1024}
    limits = {'max_calls': total_calls, 'max_seconds': 1800, 'seconds_per_call': 900,
              'max_tokens': total_tokens, 'tokens_per_call': 120000,
              'max_output_bytes': 64*1024**2, 'max_memory_bytes': 8*1024**3}
    if prior:
        import math
        for key in ('calls', 'seconds', 'tokens'):
            limits['max_'+key] -= math.ceil(prior['proposal_totals'][key])
        limits['seconds_per_call'] = min(limits['seconds_per_call'], limits['max_seconds'])
        limits['tokens_per_call'] = min(limits['tokens_per_call'], limits['max_tokens'])
        if any(value <= 0 for value in limits.values()):
            raise ValueError('original experiment proposal budget exhausted; no automatic refill')
    campaign = {'root': str(root/'proposal_budget'), 'campaign_id': root.name,
        'skill_mode': mode, 'limits': {key: limits[key] for key in ('max_calls','max_seconds','max_tokens')},
        'execution_budget': total}
    # One explicit proxy per protocol, avoiding conflicting lowercase example
    # placeholders in this host's shell startup environment.
    proxies = {}
    for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY'):
        value = os.environ.get(key) or os.environ.get(key.lower())
        if value:
            proxies[key] = proxies[key.lower()] = value
    for stage in ('construction', 'repair'):
        child = write_provider(root/(stage+'_provider'), root/(stage+'_ledger'), access, limits,
            cli, auth_file, 'gpt-5.6-sol', 'xhigh', docs, proxies)
        immutable_json(root/(stage+'_command.json'), {'schema_version': 'shared-proposal-command-v1',
            'campaign': campaign, 'stage': {'id': stage, 'task_identity': instance['instance_digest']},
            'provider': {'command_file': str(child), 'sha256': file_digest(child)}})
    immutable_json(root/'experiment.json', {'schema_version': 'codex-known-msc-experiment-v1',
        'baseline': str(baseline), 'skill_mode': mode, 'instance_digest': instance['instance_digest'],
        'baseline_instance_sha256': file_digest(baseline/'frozen_instance.json'),
        'checks_unchanged': True, 'new_asset_generation': False, 'known_case': True, 'blind_evaluation': False,
        'reused': ['7 previously generated assets', 'configured native build', 'audited runtime bridge', 'physical protocol'],
        'not_exposed': ['prior candidate/config/mapping', 'prior solver results', 'mailbox answers', 'submit helper'],
        'model': 'gpt-5.6-sol', 'reasoning_effort': 'xhigh', 'proposal_limits': limits,
        'prior_run': prior, 'authorized_total_token_limit': total_tokens,
        'authorized_total_proposal_limit': total_calls, 'budget_amendment': amendment,
        'execution_budget': total, 'proposal_authoring_interventions': 0,
        'resource_scope': 'Codex: 8 GiB RLIMIT_DATA, 2 TiB address reservation; native: unchanged baseline RLIMIT. Owner time/output bounds retained; no required cgroup envelope removed',
        'code': {str(p.relative_to(ROOT)): file_digest(p) for p in [Path(__file__).resolve(),
            ROOT/'clothbenchagent/codex_proposal.py', ROOT/'clothbenchagent/proposal_provider.py']}})
    print(json.dumps({'status': 'PREPARED', 'root': str(root), 'model_calls': 0, 'solver_runs': 0}))


def run(root, resume=False, build_only=False):
    plan = load(root/'experiment.json')
    for name, expected in plan['code'].items():
        if file_digest(ROOT/name) != expected:
            raise ValueError('experiment implementation changed; preserve this run and prepare an explicit new run')
    build = (SceneConstruction.resume(root/'construction') if resume else
        SceneConstruction(root/'construction', load(root/'instance.json'), ROOT, load(root/'policy.json'), plan['skill_mode']))
    providers = {stage: SharedProposalCommand(root/(stage+'_command.json'), root/'unused', ROOT, 1800)
                 for stage in ('construction', 'repair')}
    result = build.run(providers['construction'], not build_only, providers['repair'])
    summary = {key: result.get(key) for key in ('status', 'reason', 'agent_calls', 'agent_seconds',
        'solver_executions', 'solver_seconds', 'repair_attempts', 'scene_run_dir')}
    summary.update(experiment=plan, proposal_budget=providers['construction'].summary(),
                   execution_budget=ExecutionBudget(plan['execution_budget']).summary())
    destination = root/('result_build_only.json' if build_only else 'result.json')
    immutable_json(destination, summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('experiment','proposal_budget','execution_budget')}, ensure_ascii=False))
    return 0 if result['status'] in ('BUILT', 'ACCEPTED') else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'run', 'resume'))
    parser.add_argument('--output', required=True)
    parser.add_argument('--baseline', default='output/msc_all_generated_20260928')
    parser.add_argument('--cli', default='/usr/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex')
    parser.add_argument('--auth-file', default='/home/gts/.codex/auth.json')
    parser.add_argument('--skill', choices=('on','off'), default='on')
    parser.add_argument('--build-only', action='store_true')
    parser.add_argument('--previous-run', help='explicit cost-carrying continuation after an implementation change')
    parser.add_argument('--total-token-limit', type=int, default=240000)
    parser.add_argument('--total-proposal-limit', type=int, default=4)
    parser.add_argument('--budget-amendment', help='owner authorization record required to increase the original token total')
    args = parser.parse_args()
    root = Path(args.output).resolve()
    if args.action == 'prepare':
        prepare(root, Path(args.baseline).resolve(), Path(args.cli), Path(args.auth_file), args.skill,
                Path(args.previous_run).resolve() if args.previous_run else None, args.total_token_limit,
                Path(args.budget_amendment).resolve() if args.budget_amendment else None, args.total_proposal_limit)
        return 0
    return run(root, args.action == 'resume', args.build_only)


if __name__ == '__main__':
    sys.exit(main())
