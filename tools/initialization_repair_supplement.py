"""Explicit bounded supplement; old ledgers and failures remain read-only.

The authorization records the user's conversational approval, not a signature.
Only proposal-call count is increased. Token and model-time allowances are
carried from settled old work, never refunded or reset.
"""
import copy
import json
import math
from pathlib import Path
import sqlite3

from clothbenchagent.contracts.scene_package import digest, file_digest, number
from clothbenchagent.contracts.strict_io import exact_fields, load
from clothbenchagent.stage_token_allocation import validate


def settled_journal(root, dimensions):
    root = Path(root)
    path = root / 'budget.sqlite'
    if root != root.resolve() or path.is_symlink() or not path.is_file():
        raise ValueError('retained canonical journal required')
    connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        rows = [dict(id=r[0], key=r[1], request=r[2], reserved=json.loads(r[3]),
                     charged=json.loads(r[4]) if r[4] else None, status=r[5],
                     receipt=json.loads(r[6]) if r[6] else None)
                for r in connection.execute('SELECT * FROM work ORDER BY id')]
    finally:
        connection.close()
    totals = {k: 0 for k in dimensions}
    for row in rows:
        if row['status'] == 'RESERVED' or row['charged'] is None or set(row['charged']) != set(totals):
            raise ValueError('unsettled or malformed old work cannot receive a supplement')
        for key, value in row['charged'].items():
            if number(value) < 0 or key not in ('seconds', 'active_seconds') and type(value) is not int:
                raise ValueError('invalid historical cost')
            totals[key] += value
    hashes = {}
    for item in sorted(root.rglob('*')):
        if item.is_symlink():
            raise ValueError('redirected retained budget evidence')
        if item.is_file() and not item.name.endswith(('.lock', '-shm', '-wal')):
            hashes[str(item)] = file_digest(item)
    return dict(totals=totals, rows=rows, files=hashes)


def supplement_campaign(root, old, proposal_totals, execution_totals, added_calls):
    if type(added_calls) is not int or not 1 <= added_calls <= 3:
        raise ValueError('supplement permits at most three new proposal entries')
    # Calls were exhausted; do not combine an unspent call grant with this one.
    if proposal_totals['calls'] != old['limits']['max_calls']:
        raise ValueError('supplement requires the retained exhausted call allowance')
    for totals in (proposal_totals, execution_totals):
        for key, value in totals.items():
            if number(value) < 0 or key not in ('seconds', 'active_seconds') and type(value) is not int:
                raise ValueError('invalid retained budget total')
    tokens = min(old['limits']['max_tokens'] - proposal_totals['tokens'],
                 old['execution_budget']['limits']['tokens'] - execution_totals['tokens'])
    seconds = min(math.floor(old['limits']['max_seconds'] - proposal_totals['seconds']),
                  math.floor(old['execution_budget']['limits']['active_seconds'] - execution_totals['active_seconds']))
    rule = copy.deepcopy(old['token_allocation']['stages']['repair'])
    rule['max_tokens_per_call'] = min(rule['max_tokens_per_call'], tokens)
    if seconds <= 0:
        raise ValueError('no remaining model time')
    allocation = validate(dict(schema_version='stage-token-allocation-v1', stages={'repair': rule}), tokens)
    total = dict(schema_version='execution-budget-v1', root=str(root / 'model_execution_budget'), task_id=root.name,
                 limits=dict(tokens=tokens, proposal_calls=added_calls, production_runs=0,
                             solver_runs=0, tool_calls=0, active_seconds=seconds))
    return dict(root=str(root / 'proposal_budget'), campaign_id=root.name, skill_mode=old['skill_mode'],
                limits=dict(max_calls=added_calls, max_tokens=tokens, max_seconds=seconds),
                execution_budget=total, token_allocation=allocation)


def prepare_supplement(root, study, model_campaign, authorization):
    exact_fields(authorization, {'schema_version', 'output_root', 'previous_result', 'previous_result_sha256',
        'previous_campaign_sha256', 'additional_model_calls', 'retain_history', 'user_message', 'scope'})
    previous = study / 'context_budget_r03/result.json'
    if (authorization['schema_version'] != 'initialization-model-supplement-v1' or
            authorization['output_root'] != str(root) or authorization['previous_result'] != str(previous) or
            authorization['previous_result_sha256'] != file_digest(previous) or
            authorization['retain_history'] is not True or authorization['user_message'] != '可以' or
            authorization['scope'] != 'schema_contract_retest_same_combined_initialization_task'):
        raise ValueError('explicit supplement must bind this output and retained failed result')
    old = load(model_campaign / 'pipeline_plan.json')['campaign']
    campaign_path = Path(old['root']) / 'campaign.json'
    if (authorization['previous_campaign_sha256'] != file_digest(campaign_path) or
            load(campaign_path) != old or old.get('token_mode', 'enforce') != 'enforce'):
        raise ValueError('unchanged enforced prior campaign required')
    result = load(previous)
    if result['status'] != 'BUDGET_EXHAUSTED' or result['reason'] != 'shared proposal budget exhausted before total reservation':
        raise ValueError('unexpected prior outcome')
    proposals = settled_journal(Path(old['root']), ('calls', 'seconds', 'tokens'))
    executions = settled_journal(Path(old['execution_budget']['root']), old['execution_budget']['limits'])
    if (result['proposal_budget']['campaign'] != old or result['proposal_budget']['calls'] != proposals['rows'] or
            result['proposal_budget']['totals'] != proposals['totals']):
        raise ValueError('prior summary differs from durable receipts')
    campaign = supplement_campaign(root, old, proposals['totals'], executions['totals'], authorization['additional_model_calls'])
    files = dict(proposals['files'], **executions['files'])
    paths = [model_campaign / 'pipeline_plan.json']
    paths += [study / suffix / 'result.json' for suffix in ('', 'routing_fix_r02', 'context_budget_r03')]
    paths += list((study / 'repair_ledger').glob('call_*/output/codex_usage_audit.json'))
    paths += list((study / 'repair_ledger').glob('call_*/output/proposal.json'))
    for path in paths:
        files[str(path)] = file_digest(path)
    history = dict(schema_version='initialization-supplement-history-v1', files=files,
        old_proposal_totals=proposals['totals'], old_execution_totals=executions['totals'],
        old_repair_model_starts=sum(load(p).get('model_started') is True for p in paths if p.name == 'codex_usage_audit.json'),
        old_repair_input_tokens=sum(load(p)['input_tokens'] for p in paths if p.name == 'codex_usage_audit.json'),
        old_repair_output_tokens=sum(load(p)['output_tokens'] for p in paths if p.name == 'codex_usage_audit.json'),
        old_combined_solver_starts=sum(load(study / s / 'result.json')['solver_executions'] for s in ('', 'routing_fix_r02', 'context_budget_r03')),
        carried_campaign=campaign, authorization_digest=digest(authorization),
        scope='append-only engineering supplement; not an original-budget success')
    return campaign, history


def verify_history(history):
    if any(file_digest(path) != expected for path, expected in history['files'].items()):
        raise ValueError('retained historical evidence changed during supplement')
