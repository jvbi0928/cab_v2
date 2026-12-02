"""Owner-frozen cumulative budget for leaf production/proposal/solver work.

Local ledgers still enforce their own limits. Only this ledger's leaf charges
contribute to its total; parent and child summaries must not be added again.
No claim of kernel memory/disk enforcement is made by an accounting ledger.
"""
import copy
from pathlib import Path
import time

from .contracts.scene_package import digest, file_digest, immutable_json, number
from .contracts.strict_io import exact_fields, load
from .workflow_budget import WorkflowJournal, WorkflowBudgetExceeded

FIELDS = ('production_runs', 'solver_runs', 'proposal_calls', 'tool_calls', 'tokens', 'active_seconds')
COUNTER = {'production': 'production_runs', 'solver': 'solver_runs', 'proposal': 'proposal_calls'}


def validate_budget(spec):
    exact_fields(spec, {'schema_version', 'root', 'task_id', 'limits'}, {'token_mode'})
    if spec.get('token_mode','enforce') not in ('enforce','observe_only'):
        raise ValueError('unknown token accounting mode')
    if spec['schema_version'] != 'execution-budget-v1' or not isinstance(spec['task_id'], str) or not spec['task_id']:
        raise ValueError('explicit execution budget identity required')
    path = Path(spec['root'])
    if not path.is_absolute() or path != path.resolve() or any(p.is_symlink() for p in (path,)+tuple(path.parents)):
        raise ValueError('absolute nonredirected execution budget root required')
    exact_fields(spec['limits'], FIELDS)
    for key, value in spec['limits'].items():
        if number(value) < 0 or (key != 'active_seconds' and type(value) is not int):
            raise ValueError('finite nonnegative execution budgets required')
    if spec['limits']['active_seconds'] <= 0:
        raise ValueError('positive active execution time required')
    return copy.deepcopy(spec)


class ExecutionBudget:
    def __init__(self, spec):
        self.spec = validate_budget(spec)
        self.root = Path(spec['root'])
        self.observe_tokens = spec.get('token_mode') == 'observe_only'
        self.version = digest({name: file_digest(Path(__file__).with_name(name)) for name in
                               ('execution_budget.py', 'workflow_budget.py')})
        self.journal = WorkflowJournal(self.root, {'spec': spec, 'implementation': self.version}, spec['limits'],
            ('tokens',) if self.observe_tokens else ())
        immutable_json(self.root/'authority.json', spec)

    def _audit(self):
        if load(self.root/'authority.json') != self.spec:
            raise ValueError('execution budget authority changed')

    def _row(self, ident):
        row = next((r for r in self.journal.rows() if r['id'] == ident), None)
        if row is None:
            raise ValueError('unknown execution reservation')
        return row

    def _receipt(self, row):
        if row['status'] == 'RESERVED':
            raise RuntimeError('unreconciled execution reservation; no automatic retry')
        value = load(self.root/('work_'+str(row['id']))/'receipt.json')
        if digest(value) != row['receipt']['sha256'] or value['request_digest'] != row['request']:
            raise ValueError('execution budget receipt changed')
        return value

    def run(self, kind, owner_root, key, request, seconds, operation, tool_calls=0, tokens=0, costs=None,
            token_reserve=0, minimum_tokens=0):
        """Reserve before calling trusted owner code; never execute on replay.

        costs(result) supplies trusted leaf token/tool counts, not self-granted
        model acceptance. Unknown costs retain reservations, including failures.
        BaseException/kill leaves RESERVED, for explicit reconciliation only.
        """
        if kind not in COUNTER or number(seconds) <= 0 or any(type(v) is not int or v < 0 for v in (tool_calls, tokens, token_reserve, minimum_tokens)):
            raise ValueError('valid leaf kind and finite caller limits required')
        if kind != 'proposal' and (token_reserve or minimum_tokens):
            raise ValueError('token allocation reserves apply only to model proposals')
        owner = Path(owner_root).absolute()
        if any(p.is_symlink() for p in (owner,)+tuple(owner.parents)) or owner == self.root or self.root in owner.parents or owner in self.root.parents:
            raise ValueError('execution owner and total ledger must have separate canonical paths')
        bound = {'kind': kind, 'owner_root': str(owner), 'key': key, 'request': request}
        stable_key = kind+'_'+digest({'owner': str(owner), 'key': key})
        with self.journal.writer():
            self._audit()
            old = next((r for r in self.journal.rows() if r['key'] == stable_key), None)
            if old:
                if old['request'] != digest(bound):
                    raise ValueError('execution key reused for different work')
                value = self._receipt(old)
                if value['status'] != 'COMPLETE':
                    raise WorkflowBudgetExceeded('prior execution is not reusable: '+value['status'])
                return value['result']
            spent = self.journal.totals()
            allocation = {k: 0 for k in FIELDS}
            allocation.update({COUNTER[kind]: 1, 'tool_calls': tool_calls,
                'active_seconds': min(seconds, self.spec['limits']['active_seconds']-spent['active_seconds']),
                'tokens': 0 if self.observe_tokens else min(tokens, max(0,self.spec['limits']['tokens']-spent['tokens']-token_reserve))})
            if allocation['active_seconds'] <= 0 or (not self.observe_tokens and tokens and allocation['tokens'] <= 0):
                raise WorkflowBudgetExceeded('total execution budget exhausted before launch')
            if not self.observe_tokens and allocation['tokens'] < minimum_tokens:
                raise WorkflowBudgetExceeded('total execution token allocation cannot cover minimum call while preserving reserve')
            ident, _ = self.journal.reserve(stable_key, bound, allocation)
            folder = self.root/('work_'+str(ident))
            immutable_json(folder/'request.json', bound)
            started, result, error, status = time.monotonic(), None, None, 'COMPLETE'
            try:
                result = operation(dict(allocation))
            except Exception as exc:
                error, status = exc, 'ERROR'
            charged = dict(allocation, active_seconds=time.monotonic()-started)
            usage_complete=None
            if costs:
                observed = costs(result)
                usage_complete=observed.pop('token_usage_complete',None)
                if usage_complete is not None and type(usage_complete) is not bool:
                    raise ValueError('invalid trusted token completeness; reservation remains blocking')
                if set(observed)-{'tokens', 'tool_calls'} or any(type(v) is not int or v < 0 for v in observed.values()):
                    raise ValueError('invalid trusted leaf cost; reservation remains blocking')
                charged.update(observed)
            if any(charged[k] > allocation[k] for k in charged if not (self.observe_tokens and k=='tokens')):
                status = 'BUDGET_EXCEEDED'
            value = {'request_digest': digest(bound), 'status': status, 'charged': charged, 'result': result,
                     'error': '{}: {}'.format(type(error).__name__, error) if error else None,
                     'basis': 'leaf wall time; tokens/tool counts from owner receipt or full reservation'}
            if kind=='proposal': value['token_usage_complete']=usage_complete is True
            self._audit()
            immutable_json(folder/'receipt.json', value)
            self.journal.finish(ident, status, charged, {'sha256': digest(value)})
            if status == 'BUDGET_EXCEEDED':
                raise WorkflowBudgetExceeded('actual leaf usage exceeded total reservation; overrun retained')
            if error:
                raise error
            return result

    def reconcile(self, ident):
        with self.journal.writer():
            self._audit()
            row = self._row(ident)
            folder = self.root/('work_'+str(ident))
            bound = load(folder/'request.json')
            if digest(bound) != row['request']:
                raise ValueError('execution reservation request changed')
            path = folder/'receipt.json'
            if not path.exists():
                # Only the solver's durable process receipt has a registered
                # recovery adapter. Other unknown operations stay blocked.
                if bound['kind'] != 'solver':
                    raise ValueError('missing owner receipt; no generic refund or retry')
                from .process_receipt import read_process_receipt
                request = bound['request']
                output = Path(request['output'])
                if output.parent != Path(bound['owner_root'])/'executions':
                    raise ValueError('solver output outside bound owner')
                result = read_process_receipt(output, request['argv'], request['cwd'], request['environment_digest'])
                charged = dict(row['reserved'])
                charged['active_seconds'] = max(charged['active_seconds'], result['wall_seconds'])
                status = 'BUDGET_EXCEEDED' if charged['active_seconds'] > row['reserved']['active_seconds'] else 'COMPLETE'
                immutable_json(path, {'request_digest': row['request'], 'status': status, 'charged': charged,
                    'result': result, 'error': None, 'basis': 'bound solver exit receipt; unknown parent time fully charged'})
            value = load(path)
            if value['request_digest'] != row['request']:
                raise ValueError('execution receipt belongs to another reservation')
            self.journal.finish(ident, value['status'], value['charged'], {'sha256': digest(value)})

    def summary(self):
        self._audit()
        rows=self.journal.rows()
        complete=all(r['status']!='RESERVED' and self._receipt(r).get('token_usage_complete') is True
            for r in rows if r['reserved']['proposal_calls'])
        totals=self.journal.totals()
        return {'authority': self.spec, 'totals': totals, 'work': rows,
                'token_accounting':{'complete':complete,'confirmed_total_tokens':totals['tokens'] if complete else None,
                    'accounted_tokens':totals['tokens'],'basis':'incomplete charges are reservations or observed lower bounds, not confirmed exact usage'},
                'scope': 'cumulative leaf work, not a kernel memory/disk quota or user-review elapsed-time limit'}
