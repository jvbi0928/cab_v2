"""One durable proposal budget across production, construction and repair.

This is a budget/receipt boundary, not a model adapter or an asset/solver budget.
Stage enrollment is an explicit owner configuration. Children remain isolated;
no credentials, network permissions or task approvals are added here.
"""
import copy
from pathlib import Path
import time
import uuid

from .contracts.scene_package import digest, file_digest, immutable_json, number
from .contracts.strict_io import exact_fields, load
from .proposal_provider import IsolatedProposalCommand
from .proposal_protocol import ProposalFormatError
from .provider_service import ProviderServiceError,verified_service_error,validate_service_retry,retry_scope
from .workflow_budget import WorkflowJournal, WorkflowBudgetExceeded
from .stage_token_allocation import STAGES, rule_for, allowance


def _absolute(value):
    path = Path(value)
    if not path.is_absolute() or path != path.resolve() or any(p.is_symlink() for p in (path,) + tuple(path.parents)):
        raise ValueError('canonical absolute non-symlink budget/provider path required')
    return path


class SharedProposalCommand:
    def __init__(self, command_file, output_root, cwd, total_seconds):
        self.spec = load(command_file)
        s = self.spec
        exact_fields(s, {'schema_version', 'campaign', 'stage', 'provider'})
        if s['schema_version'] != 'shared-proposal-command-v1':
            raise ValueError('unsupported shared proposal protocol')
        c, stage, child = s['campaign'], s['stage'], s['provider']
        exact_fields(c, {'root', 'campaign_id', 'skill_mode', 'limits'}, {'execution_budget', 'resource_envelope','token_mode','service_retry','token_allocation'})
        if 'service_retry' in c: validate_service_retry(c['service_retry'])
        if c.get('token_mode','enforce') not in ('enforce','observe_only'):
            raise ValueError('unknown token accounting mode')
        self.observe_tokens = c.get('token_mode') == 'observe_only'
        if c.get('execution_budget') and c['execution_budget'].get('token_mode','enforce') != c.get('token_mode','enforce'):
            raise ValueError('shared and execution token policies disagree')
        if 'execution_budget' in c:
            from .execution_budget import validate_budget
            validate_budget(c['execution_budget'])
        if 'resource_envelope' in c:
            from .resource_envelope import validate_envelope
            validate_envelope(c['resource_envelope'])
        exact_fields(stage, {'id', 'task_identity'})
        exact_fields(child, {'command_file', 'sha256'})
        exact_fields(c['limits'], {'max_calls', 'max_seconds', 'max_tokens'})
        if (c['skill_mode'] not in ('on', 'off') or stage['id'] not in STAGES or
                any(not isinstance(v, str) or not v or len(v) > 256 for v in (c['campaign_id'], stage['task_identity'])) or
                any(type(v) is not int or v <= 0 for v in c['limits'].values()) or number(total_seconds) <= 0):
            raise ValueError('explicit task/treatment and positive finite shared limits required')
        self.token_rule = rule_for(c, stage['id'])
        self.root = _absolute(c['root'])
        self.child_file = _absolute(child['command_file'])
        if file_digest(self.child_file) != child['sha256']:
            raise ValueError('bound child provider specification changed')
        if load(self.child_file).get('token_mode','enforce') != c.get('token_mode','enforce'):
            raise ValueError('shared and child token policies disagree')
        if load(self.child_file).get('schema_version') not in ('isolated-proposal-command-v1', 'isolated-proposal-command-v2', 'isolated-proposal-command-v3', 'isolated-proposal-command-v4'):
            raise ValueError('shared budgets require an isolated child, not legacy or nested wrappers')
        self.implementation_digest = self._implementation_digest()
        self.journal = WorkflowJournal(self.root, {'campaign': c, 'implementation': self.implementation_digest},
            {k: c['limits']['max_'+k] for k in ('calls', 'seconds', 'tokens')},
            ('tokens',) if self.observe_tokens else ())
        immutable_json(self.root/'campaign.json', c)
        # New stages may enroll after produced assets have a frozen instance.
        # Neither enrollment nor changing a child ledger resets the total.
        self.member_file = self.root/'members'/(stage['id']+'.json')
        immutable_json(self.member_file, s)
        self.child = IsolatedProposalCommand(self.child_file, output_root, cwd, total_seconds)
        if self.child.root == self.root or self.child.root in self.root.parents or self.root in self.child.root.parents:
            raise ValueError('shared and child budget roots must be separate')
        marker = self.child.root/'shared_budget_owner.json'
        if not marker.exists() and self.child.journal.rows():
            raise ValueError('cannot enroll an already used child; historical costs need explicit migration')
        immutable_json(marker, {'campaign_root': str(self.root), 'member_digest': digest(s)})
        self.child._shared_owner = self
        self.caller_seconds, self.last_receipt = total_seconds, None
        self._validate()

    @staticmethod
    def _implementation_digest():
        return digest({'shared': file_digest(__file__), 'child': IsolatedProposalCommand._implementation_digest(),
                       'allocation': file_digest(Path(__file__).with_name('stage_token_allocation.py'))})

    def _validate(self):
        if (self._implementation_digest() != self.implementation_digest or load(self.member_file) != self.spec or
                load(self.root/'campaign.json') != self.spec['campaign'] or
                file_digest(self.child_file) != self.spec['provider']['sha256']):
            raise ValueError('shared provider authority or implementation changed')
        self.child._validate_access()
        forbidden = [self.root]
        if self.spec['campaign'].get('execution_budget'):
            forbidden.append(Path(self.spec['campaign']['execution_budget']['root']))
        for entry in self.child.spec['read_files']:
            if any(root == Path(entry['path']) or root in Path(entry['path']).parents for root in forbidden):
                raise ValueError('shared budget authority cannot be exposed to child')

    def _context(self, context):
        task = context.get('frozen_instance_digest') or (digest(context['request']) if context.get('request') else context.get('owner_task_identity'))
        stage = self.spec['stage']
        expected = {'production': ('production_recipe_repair', 'initial_production_recipe'),
                    'repository_investigation': ('repository_interface_investigation',),
                    'repository_probe': ('repository_interface_probe',),
                    'native_composition': ('native_target_composition',),
                    'construction': ('initial_scene_construction',),
                    'repair': ('diagnostic_scene_repair', 'execution_input_repair'),
                    **{name:('repository_independent_text_authoring',) for name in ('author_extract','author_review','author_compile')}}
        kind = context.get('task_type')
        if task != stage['task_identity'] or context.get('skill_mode', 'off') != self.spec['campaign']['skill_mode']:
            raise ValueError('shared provider task or Skill treatment mismatch')
        if kind not in expected[stage['id']]:
            raise ValueError('proposal routed to the wrong shared budget stage')
        access = self.child.spec.get('candidate_access', {})
        forbidden = [self.root]
        if self.spec['campaign'].get('execution_budget'):
            forbidden.append(Path(self.spec['campaign']['execution_budget']['root']))
        for key in access.get('file_ids', {}):
            entry = context.get('source_inventory', {}).get(key)
            if entry and any(root == Path(entry['path']).resolve() or root in Path(entry['path']).resolve().parents for root in forbidden):
                raise ValueError('shared budget authority cannot be exposed as candidate source')

    def __call__(self, context):
        return self.invoke(context, self.spec['stage']['id']+'_'+uuid.uuid4().hex)

    def _row(self, ident):
        row = next((r for r in self.journal.rows() if r['id'] == ident), None)
        if row is None:
            raise ValueError('unknown shared budget reservation')
        return row

    def authorize_child(self, context, key, marker):
        """Prevent an enrolled child being invoked via the old standalone CLI."""
        if marker != {'campaign_root': str(self.root), 'member_digest': digest(self.spec)}:
            raise ValueError('child enrollment changed')
        for row in self.journal.rows():
            if key == 'shared_'+digest({'root': str(self.root), 'call': row['id']}):
                binding = self._binding(row)
                if row['status'] not in ('RESERVED', 'COMPLETE') or digest(context) != digest(binding['child_context']):
                    raise ValueError('child invocation lacks an active matching shared reservation')
                return
        raise ValueError('child invocation has no shared reservation')

    def _binding(self, row):
        binding = load(self.root/('call_'+str(row['id']))/'binding.json')
        if (binding['member_digest'] != digest(self.spec) or digest(binding['owner_context']) != row['request'] or
                binding['provider_key'] != row['key']):
            raise ValueError('shared call binding/context/member changed')
        if row['receipt'] is not None and (self.spec['campaign'].get('service_retry') or 'binding_digest' in row['receipt']):
            if row['receipt'].get('binding_digest')!=digest(binding):
                raise ValueError('shared call retry/binding metadata changed')
        return binding

    def _replay(self, row):
        binding = self._binding(row)
        if row['status'] == 'SERVICE_UNAVAILABLE':
            error=self._service_failure(row)
            self.last_receipt=dict(row['receipt'],status=row['status'],charged=row['charged'])
            raise error
        if row['status'] == 'FORMAT_REJECTED':
            from .proposal_protocol import verified_format_error
            child = next(r for r in self.child.journal.rows() if r['key'] == binding['child_key'])
            if child['status'] != 'FORMAT_REJECTED' or child['request'] != digest(binding['child_context']):
                raise ValueError('retained shared format rejection lacks matching child')
            error = verified_format_error(self.child.root/('call_'+str(child['id']))/'output',
                child['receipt']['delivered_context_digest'], child['receipt']['usage'],
                child['receipt']['returncode'], self.child.spec['limits']['max_output_bytes'])
            if error.diagnostic != row['receipt']['format_error'] or error.diagnostic != child['receipt']['format_error']:
                raise ValueError('retained shared format rejection changed')
            self.last_receipt = dict(row['receipt'], status=row['status'], charged=row['charged'])
            raise error
        if row['status'] != 'COMPLETE':
            raise RuntimeError('prior shared call is not reusable: '+row['status'])
        response = load(self.root/('call_'+str(row['id']))/'response.json')
        if digest(response) != row['receipt']['response_digest']:
            raise ValueError('retained shared response changed')
        self.last_receipt = dict(row['receipt'], status=row['status'], charged=row['charged'])
        return response

    def _service_failure(self,row):
        """Recheck settled original child and parent receipts, not exception text."""
        binding=self._binding(row)
        saved=load(self.root/('call_'+str(row['id']))/'receipt.json')
        if saved!=dict(row['receipt'],status=row['status'],charged=row['charged']):
            raise ValueError('shared service receipt changed')
        child=next((r for r in self.child.journal.rows() if r['key']==binding['child_key']),None)
        if (row['status']!='SERVICE_UNAVAILABLE' or child is None or child['status']!='SERVICE_UNAVAILABLE' or
                child['request']!=digest(binding['child_context'])):
            raise ValueError('service retry requires matching settled child')
        folder=self.child.root/('call_'+str(child['id']))
        saved_child=load(folder/'receipt.json')
        if (saved_child!=dict(child['receipt'],status=child['status'],charged=child['charged']) or
                digest(saved_child)!=row['receipt'].get('child_receipt_digest')):
            raise ValueError('bound child service receipt changed')
        error=verified_service_error(folder/'output',child['receipt']['delivered_context_digest'],
            child['receipt']['returncode'],self.child.spec['limits']['max_output_bytes'])
        if (error is None or error.diagnostic!=child['receipt'].get('service_error') or
                error.diagnostic!=row['receipt'].get('service_error')):
            raise ValueError('service failure evidence changed')
        return error

    def next_service_retry(self,key):
        """Read-only admission. This does not execute or reserve a retry."""
        self._validate()
        policy=self.spec['campaign'].get('service_retry')
        if policy is None: return {'allowed':False,'reason':'service retry not authorized'}
        row=next((r for r in self.journal.rows() if r['key']==key),None)
        if row is None or row['status']!='SERVICE_UNAVAILABLE':
            return {'allowed':False,'reason':'no settled verified service failure'}
        failure=self._service_failure(row)
        binding=self._binding(row)
        prior=binding.get('service_retry',{})
        attempt=prior.get('attempt',1)
        base=prior.get('base_key',key)
        if attempt>=policy['max_attempts']:
            return {'allowed':False,'reason':'service retry attempt limit reached'}
        if not self.observe_tokens and (row['receipt'].get('token_usage_complete') is not True or
                failure.diagnostic.get('usage_complete') is not True):
            return {'allowed':False,'reason':'unknown usage blocks retries under token enforcement'}
        spec=self.spec['campaign'].get('execution_budget')
        if spec:
            from .execution_budget import ExecutionBudget
            budget=ExecutionBudget(spec)
            stable='proposal_'+digest({'owner':str(self.root),'key':key})
            leaf=next((r for r in budget.journal.rows() if r['key']==stable),None)
            if leaf is None or leaf['status']!='ERROR':
                raise RuntimeError('service failure leaf is unresolved or over budget; no retry')
            value=budget._receipt(leaf)
            request=load(budget.root/('work_'+str(leaf['id']))/'request.json')
            if (request['request']['member']!=digest(self.spec) or
                    request['request']['context']!=binding['owner_context'] or
                    request['request'].get('service_retry')!=binding.get('service_retry') or
                    value['charged']['proposal_calls']!=1):
                raise ValueError('service failure does not match original leaf request')
        return {'allowed':True,'key':base+':service_retry_'+str(attempt+1),
            'previous_key':key,'base_key':base,'attempt':attempt+1,
            'delay_seconds':policy['backoff_seconds'][attempt-1],
            'previous_receipt_digest':digest(dict(row['receipt'],status=row['status'],charged=row['charged'])),
            'context_scope_digest':retry_scope(binding['owner_context'])}

    def invoke(self, context, key, retry_of=None):
        # A retained explicit service failure can be re-read, but cannot become
        # a new physical call with its old key. The next attempt has a new key.
        old=next((r for r in self.journal.rows() if r['key']==key),None)
        if old and old['status']=='SERVICE_UNAVAILABLE':
            self._validate()
            if old['request']!=digest(context): raise ValueError('service key reused for different context')
            return self._replay(old)
        retry=None
        if retry_of is not None:
            retry=self.next_service_retry(retry_of)
            if not retry['allowed'] or key!=retry['key'] or retry_scope(context)!=retry['context_scope_digest']:
                raise ValueError('service retry not authorized for this key/context')
        if self.spec['campaign'].get('resource_envelope'):
            from .resource_envelope import require_envelope
            require_envelope(self.spec['campaign']['resource_envelope'])
        spec = self.spec['campaign'].get('execution_budget')
        if not spec:
            return self._invoke_local(context, key, service_retry=retry)
        # Reject known local exhaustion before reserving global work. Otherwise
        # a below-minimum stage can be charged a full unknown-use reservation
        # even though no child was launched. Recheck inside _invoke_local too;
        # this is not permission to bypass its serialized reservation.
        with self.journal.writer():
            self._validate()
            self._context(context)
            if not any(r['key']==key for r in self.journal.rows()):
                spent=self.journal.totals()
                if any(r['status']=='RESERVED' for r in self.journal.rows()):
                    raise RuntimeError('unreconciled shared work exists; no automatic retry')
                if spent['calls']>=self.journal.limits['calls'] or spent['seconds']>=self.journal.limits['seconds']:
                    raise WorkflowBudgetExceeded('shared proposal budget exhausted before total reservation')
                requested=context.get('agent_token_allowance',self.child.spec['limits']['tokens_per_call'])
                if type(requested) is not int or requested<(0 if self.observe_tokens else 1):
                    raise ValueError('positive caller token allowance required')
                if not self.observe_tokens:
                    allowance(self.token_rule,self.journal.limits['tokens']-spent['tokens'],
                              min(requested,self.child.spec['limits']['tokens_per_call']))
        from .execution_budget import ExecutionBudget
        budget = ExecutionBudget(spec)
        self.last_receipt = None
        def costs(result):
            value = self.last_receipt
            if value and value['provider_key'] == key and value['context_digest'] == digest(context):
                return {'tokens': value['charged']['tokens'],
                    'token_usage_complete':value.get('token_usage_complete',False)}
            return {}
        def launch(allocation):
            try:
                return self._invoke_local(context,key,allocation,retry)
            except Exception:
                # Another stage can settle between preflight and admission.
                # No local reservation proves this invocation did not reach
                # child execution. A reserved/interrupted child is NEVER
                # refunded here, even when its response/receipt is missing.
                if not any(r['key']==key for r in self.journal.rows()):
                    self.last_receipt={'provider_key':key,'context_digest':digest(context),
                        'stage':self.spec['stage']['id'],'status':'ADMISSION_REJECTED',
                        'charged':{'calls':0,'seconds':0,'tokens':0},'token_usage_complete':True,
                        'usage_basis':'owner verified no shared reservation and no child launch',
                        'usage':{'input_tokens':0,'output_tokens':0,'source':'owner pre-child admission'}}
                raise
        request={'member':digest(self.spec),'context':context}
        if retry is not None: request['service_retry']=retry
        result = budget.run('proposal', self.root, key, request,
            context['agent_call_timeout_seconds'], launch,
            tokens=min(context.get('agent_token_allowance', self.child.spec['limits']['tokens_per_call']),
                       self.token_rule['max_tokens_per_call'] if self.token_rule else self.child.spec['limits']['tokens_per_call']),
            costs=costs, token_reserve=self.token_rule['reserve_after_tokens'] if self.token_rule else 0,
            minimum_tokens=self.token_rule['minimum_tokens_per_call'] if self.token_rule else 0)
        row = next(r for r in self.journal.rows() if r['key'] == key)
        self._replay(row)  # Restore the parent-facing receipt also on global replay.
        return result

    def _invoke_local(self, context, key, total_allocation=None, service_retry=None):
        if self.spec['campaign'].get('execution_budget') and total_allocation is None:
            raise ValueError('enrolled proposal requires total execution reservation')
        with self.journal.writer():
            self.last_receipt = None
            self._validate()
            self._context(context)
            old = next((r for r in self.journal.rows() if r['key'] == key), None)
            if old:
                if old['request'] != digest(context):
                    raise ValueError('shared idempotency key reused for different work')
                return self._replay(old)
            spent = self.journal.totals()
            limits = self.child.spec['limits']
            token_cap = context.get('agent_token_allowance', limits['tokens_per_call'])
            if type(token_cap) is not int or token_cap < (0 if self.observe_tokens else 1) or number(context['agent_call_timeout_seconds']) <= 0:
                raise ValueError('positive caller time/token allowances required')
            allocation = {'calls': 1,
                'seconds': min(self.journal.limits['seconds']-spent['seconds'], self.caller_seconds,
                               limits['seconds_per_call'], context['agent_call_timeout_seconds']),
                'tokens': 0 if self.observe_tokens else allowance(self.token_rule,
                    self.journal.limits['tokens']-spent['tokens'], min(limits['tokens_per_call'], token_cap))}
            if total_allocation is not None:
                allocation['seconds'] = min(allocation['seconds'], total_allocation['active_seconds'])
                allocation['tokens'] = min(allocation['tokens'], total_allocation['tokens'])
            if allocation['seconds'] <= 0 or (not self.observe_tokens and allocation['tokens'] <= 0):
                raise WorkflowBudgetExceeded('shared proposal budget exhausted before child invocation')
            if not self.observe_tokens and self.token_rule and allocation['tokens'] < self.token_rule['minimum_tokens_per_call']:
                raise WorkflowBudgetExceeded('total allocation is below the frozen minimum model call')
            delay=service_retry['delay_seconds'] if service_retry is not None else 0
            if delay>=allocation['seconds']:
                raise WorkflowBudgetExceeded('remaining call time cannot cover service backoff')
            ident, _ = self.journal.reserve(key, context, allocation)
            folder = self.root/('call_'+str(ident))
            delivered = dict(copy.deepcopy(context), agent_call_timeout_seconds=allocation['seconds']-delay,
                             agent_token_allowance=allocation['tokens'])
            child_key = 'shared_'+digest({'root': str(self.root), 'call': ident})
            binding = {'member_digest': digest(self.spec), 'provider_key': key, 'child_key': child_key,
                       'owner_context': context, 'child_context': delivered}
            if service_retry is not None: binding['service_retry']=service_retry
            # If killed before this record commits, keep the reservation blocked.
            immutable_json(folder/'binding.json', binding)
            started, status, charged = time.monotonic(), 'ERROR', dict(allocation)
            format_error = service_error = None
            receipt = {'provider_key': key, 'context_digest': digest(context), 'stage': self.spec['stage']['id'],
                       'usage_basis': 'unknown; full token reservation charged', 'allocation': allocation,
                       'binding_digest':digest(binding)}
            try:
                if service_retry is not None:
                    immutable_json(folder/'service_backoff.json',service_retry)
                    until=time.monotonic()+delay
                    while time.monotonic()<until:
                        time.sleep(max(0,min(1,until-time.monotonic())))
                    immutable_json(folder/'service_backoff_elapsed.json',{'seconds':time.monotonic()-started})
                result = self.child.invoke(delivered, child_key)
                immutable_json(folder/'response.json', result)
                receipt['response_digest'] = digest(result)
                status = 'COMPLETE'
            except ProposalFormatError as exc:
                format_error = exc
                status = 'FORMAT_REJECTED'
                receipt.update(format_error=exc.diagnostic, error=str(exc))
            except ProviderServiceError as exc:
                service_error=exc
                status='SERVICE_UNAVAILABLE'
                receipt.update(service_error=exc.diagnostic,error=str(exc))
            except Exception as exc:
                receipt['error'] = '{}: {}'.format(type(exc).__name__, exc)
                raise
            finally:
                charged['seconds'] = time.monotonic()-started
                measured = self.child.last_receipt
                if measured and measured.get('provider_key') == child_key and measured.get('context_digest') == digest(delivered):
                    charged['tokens'] = measured['charged']['tokens']
                    charged['seconds'] = max(charged['seconds'], measured['charged']['seconds'])
                    receipt['usage_basis'] = measured['usage_basis']
                    receipt['child_receipt_digest'] = digest(measured)
                    receipt['token_usage_complete'] = measured.get('token_usage_complete',False)
                    if isinstance(measured.get('usage'),dict): receipt['usage'] = copy.deepcopy(measured['usage'])
                if any(charged[k] > allocation[k] for k in charged if not (self.observe_tokens and k=='tokens')):
                    status = 'BUDGET_EXCEEDED'
                self.caller_seconds -= charged['seconds']
                self.last_receipt = dict(receipt, status=status, charged=charged)
                immutable_json(folder/'receipt.json', self.last_receipt)
                self.journal.finish(ident, status, charged, receipt)
            if status == 'BUDGET_EXCEEDED':
                raise WorkflowBudgetExceeded('actual shared proposal usage exceeded reservation')
            if format_error:
                raise format_error
            if service_error:
                raise service_error
            return result

    def reconcile(self, ident):
        """Explicit recovery; never call an unreserved child or refund unknown time."""
        with self.journal.writer():
            self._validate()
            row = self._row(ident)
            binding = self._binding(row)
            folder = self.root/('call_'+str(ident))
            saved = folder/'receipt.json'
            if not saved.exists():
                child_row = next((r for r in self.child.journal.rows() if r['key'] == binding['child_key']), None)
                if child_row is None:
                    raise ValueError('child launch state unknown; no automatic retry or refund')
                if child_row['request'] != digest(binding['child_context']):
                    raise ValueError('bound child context changed')
                if child_row['status'] == 'RESERVED':
                    self.child.reconcile(child_row['id'])
                    child_row = next(r for r in self.child.journal.rows() if r['id'] == child_row['id'])
                charged = dict(row['reserved'], tokens=child_row['charged']['tokens'])
                charged['seconds'] = max(charged['seconds'], child_row['charged']['seconds'])
                status = 'INTERRUPTED'
                receipt = {'provider_key': row['key'], 'context_digest': row['request'], 'stage': self.spec['stage']['id'],
                    'binding_digest':digest(binding),
                    'usage_basis': child_row['receipt'].get('usage_basis', 'unknown; full token reservation charged'),
                    'allocation': row['reserved'], 'child_receipt_digest': digest(child_row),
                    'recovery': 'settled child reused; unknown parent time fully charged'}
                if child_row['status'] == 'COMPLETE':
                    result = self.child.invoke(binding['child_context'], binding['child_key'])  # replay only
                    immutable_json(folder/'response.json', result)
                    receipt['response_digest'] = digest(result)
                    status = 'COMPLETE'
                if any(charged[k] > row['reserved'][k] for k in charged if not (self.observe_tokens and k=='tokens')):
                    status = 'BUDGET_EXCEEDED'
                immutable_json(saved, dict(receipt, status=status, charged=charged))
            value = load(saved)
            status, charged = value.pop('status'), value.pop('charged')
            if value['context_digest'] != row['request'] or value['provider_key'] != row['key'] or value['stage'] != self.spec['stage']['id']:
                raise ValueError('shared receipt does not match reservation')
            if status == 'COMPLETE' and digest(load(folder/'response.json')) != value['response_digest']:
                raise ValueError('retained shared response changed')
            self.journal.finish(ident, status, charged, value)

    def summary(self):
        rows=self.journal.rows(); totals=self.journal.totals()
        complete=all(r['status']!='RESERVED' and r['receipt'].get('token_usage_complete') is True for r in rows)
        return {'schema_version': 'shared-proposal-budget-report-v1', 'campaign': self.spec['campaign'],
                'limits': self.journal.limits, 'totals': totals, 'calls': rows,
                'token_accounting':{'complete':complete,'confirmed_total_tokens':totals['tokens'] if complete else None,
                    'accounted_tokens':totals['tokens']},
                'scope': 'proposal calls only; Blender/solver budgets remain separate',
                'usage_basis': 'adapter reports or conservative reservations; not model billing proof'}
