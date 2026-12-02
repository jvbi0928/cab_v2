"""Bounded production revisions around the existing real Blender producer.

Task/intent/approval are owner inputs. Only whitelisted recipe leaves may be
corrected. Every attempt rematerializes fresh files; no cross-candidate cache or
solver permit reuse. Downstream three-attempt repair ledgers are never reset.
"""
import copy
import math
from pathlib import Path
import time

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import exact_fields, load, confined
from .scene_production import SceneProduction, validate_proposal, audit_intent, production_code_digest, BUDGETS
from .scene_verifier.skill_handoff import _changed_json_fields
from .workflow_budget import WorkflowJournal, WorkflowBudgetExceeded, reconcile_stopped


def recipe_invalidation(before, after):
    old = {v['operation_id']: v for v in before['recipe']}
    new = {v['operation_id']: v for v in after['recipe']}
    changed = {k for k in set(old) | set(new) if old.get(k) != new.get(k)}
    affected = set(changed)
    while True:
        more = {k for ops in (old, new) for k, op in ops.items() if set(op['depends_on']).intersection(affected)}
        if more.issubset(affected):
            break
        affected.update(more)
    return {'changed_operations': sorted(changed), 'affected_operations': sorted(affected),
            'execution_strategy': 'full fresh materialization; no cached asset, region, check or permit reuse',
            'downstream_evidence_reuse': False}


class ProductionWorkflow:
    def __init__(self, root, authority=None):
        self.root = Path(root).absolute()
        if any(p.is_symlink() for p in (self.root,) + tuple(self.root.parents)):
            raise ValueError('redirected production workflow root')
        if authority is not None:
            exact_fields(authority, {'schema_version', 'request', 'initial_proposal', 'intent_audit', 'policy',
                'asset_registry', 'asset_root', 'allowed_recipe_fields', 'max_attempt_seconds', 'skill_mode'})
            if authority['schema_version'] != 'managed-production-v1':
                raise ValueError('unsupported production workflow')
            if type(authority['max_attempt_seconds']) is not int or authority['max_attempt_seconds'] <= 0:
                raise ValueError('positive per-attempt duration required')
            exact_fields(authority['policy'], {'blender', 'blender_version', 'budgets', 'allowed_asset_ids', 'preview_fps'}, {'execution_budget', 'resource_envelope'})
            exact_fields(authority['policy']['budgets'], BUDGETS)
            for name, value in authority['policy']['budgets'].items():
                minimum = 0 if name in ('max_asset_repairs', 'max_retries', 'max_agent_calls', 'max_agent_tokens') else 1
                if type(value) is not int or value < minimum:
                    raise ValueError('finite integer owner production budget required: '+name)
            validate_proposal(authority['request'], authority['initial_proposal'])
            if not isinstance(authority['allowed_recipe_fields'], list) or any(
                    not isinstance(p, str) or not p.startswith('/recipe/') or '/parameters/' not in p
                    for p in authority['allowed_recipe_fields']):
                raise ValueError('only explicit recipe parameter leaves may be repaired')
            from .skill_runtime import skill_treatment
            authority = copy.deepcopy(authority)
            authority['skill_treatment'] = skill_treatment(authority['skill_mode'])
            authority['implementation_digest'] = digest({'production': production_code_digest(),
                'workflow': file_digest(__file__), 'journal': file_digest(Path(__file__).with_name('workflow_budget.py'))})
            self.root.mkdir(parents=True, exist_ok=False)
            immutable_json(self.root/'authority.json', authority)
        self.authority = load(self.root/'authority.json')
        a = self.authority
        current = digest({'production': production_code_digest(), 'workflow': file_digest(__file__),
                          'journal': file_digest(Path(__file__).with_name('workflow_budget.py'))})
        if current != a['implementation_digest']:
            raise ValueError('production implementation changed; explicit migration required')
        from .skill_runtime import skill_treatment
        if skill_treatment(a['skill_mode']) != a['skill_treatment']:
            raise ValueError('Skill treatment changed')
        budget = a['policy']['budgets']
        self.journal = WorkflowJournal(self.root/'journal', a, {
            'attempts': 1+budget['max_asset_repairs']+budget['max_retries'], 'seconds': budget['max_wall_seconds'],
            'tool_calls': budget['max_tool_calls'], 'asset_repairs': budget['max_asset_repairs'], 'retries': budget['max_retries']})
        self.agent_journal = WorkflowJournal(self.root/'agent_budget', a, {
            'calls': budget['max_agent_calls'], 'tokens': budget['max_agent_tokens'], 'seconds': budget['max_wall_seconds']})

    def _audit_authority(self):
        if load(self.root/'authority.json') != self.authority:
            raise ValueError('owner authority changed')

    def _admit(self, proposal):
        a = self.authority
        before = a['initial_proposal']
        delta = ['/'+('/'.join(p)) for p in _changed_json_fields(before, proposal)]
        if not set(delta).issubset(a['allowed_recipe_fields']):
            raise ValueError('proposal changed frozen intent/package or an unapproved recipe field')
        review = validate_proposal(a['request'], proposal)
        audit = dict(a['intent_audit'], asset_assertions=[])
        if audit_intent(a['request'], proposal, {}, audit)['status'] != 'PASS':
            raise ValueError('proposal violates owner-approved original intent')
        return review

    def attempt(self, proposal, key):
        with self.journal.writer():
            return self._attempt(proposal, key)

    def _attempt(self, proposal, key):
        self._audit_authority()
        rows = self.journal.rows()
        prior = load(self.root/('attempt_'+str(rows[-1]['id']))/'proposal.json') if rows else self.authority['initial_proposal']
        changed = digest(prior) != digest(proposal)
        spent = self.journal.totals()
        seconds = min(self.authority['max_attempt_seconds'], math.floor(self.journal.limits['seconds']-spent['seconds']-self.agent_journal.totals()['seconds']))
        recipe = proposal.get('recipe') if isinstance(proposal, dict) else None
        allocation = {'attempts': 1, 'seconds': max(0, seconds), 'tool_calls': len(recipe) if isinstance(recipe, list) else 0,
                      'asset_repairs': int(bool(rows) and changed), 'retries': int(bool(rows) and not changed)}
        ident, replay = self.journal.reserve(key, proposal, allocation)
        folder = self.root/('attempt_'+str(ident))
        if replay:
            return self._receipt(next(r for r in rows if r['id'] == ident))
        started = time.monotonic()
        charged = dict(allocation, tool_calls=0)
        result = {'status': 'REJECTED', 'attempt': ident, 'production_root': None, 'invalidation': None,
                  'proposal_digest': digest(proposal), 'downstream_repair_budget_reset': False}
        try:
            folder.mkdir()
            immutable_json(folder/'proposal.json', proposal)
            if seconds < 1:
                raise WorkflowBudgetExceeded('production time budget exhausted')
            self._admit(proposal)
            # A rejected malformed predecessor has no trusted dependency graph.
            try:
                validate_proposal(self.authority['request'], prior)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                prior = self.authority['initial_proposal']
            invalidation = recipe_invalidation(prior, proposal)
            immutable_json(folder/'invalidation.json', invalidation)
            result['invalidation'] = invalidation
            policy = copy.deepcopy(self.authority['policy'])
            policy['budgets'].update(max_wall_seconds=seconds, max_tool_calls=allocation['tool_calls'],
                max_asset_repairs=0, max_retries=0, max_agent_calls=0, max_agent_tokens=0)
            producer = SceneProduction(folder/'production', self.authority['request'], policy,
                self.authority['asset_registry'], self.authority['asset_root'])
            # If the producer raises after launch, keep the whole reservation.
            charged['tool_calls'] = allocation['tool_calls']
            production = producer.run(proposal, self.authority['intent_audit'])
            charged['tool_calls'] = production['tool_calls']
            result.update(status=production['status'], production_root=str(folder/'production'),
                          production_result_sha256=file_digest(folder/'production/production_result.json'),
                          reason=production.get('reason'), intent_audit=production.get('intent_audit'))
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, RuntimeError) as exc:
            result['reason'] = '{}: {}'.format(type(exc).__name__, exc)
        finally:
            charged['seconds'] = time.monotonic()-started
            self._audit_authority()
            if charged['seconds'] > allocation['seconds']:
                result.update(production_status=result['status'], status='BUDGET_EXCEEDED',
                              reason='actual attempt duration exceeded reservation; actual usage retained')
            result['charged'] = charged
            immutable_json(folder/'receipt.json', result)
            self.journal.finish(ident, result['status'], charged, {'result_digest': digest(result)})
        return result

    def _verify_artifacts(self, result):
        if result.get('production_root'):
            root = self.root/('attempt_'+str(result['attempt']))/'production'
            if str(root) != result['production_root']:
                raise ValueError('production root changed')
            path = confined(root, 'production_result.json')
            if file_digest(path) != result['production_result_sha256']:
                raise ValueError('production result changed')
            for name, entry in load(path)['artifacts'].items():
                artifact = confined(root, name)
                if file_digest(artifact) != entry['sha256'] or artifact.stat().st_size != entry['bytes']:
                    raise ValueError('production artifact changed: '+name)
        return result

    def _receipt(self, row):
        if row['status'] == 'RESERVED':
            raise RuntimeError('interrupted production must be reconciled before retry')
        if row['status'] == 'INTERRUPTED':
            return {'status': 'INTERRUPTED', 'attempt': row['id'], 'charged': row['charged'],
                    'recovery': row['receipt'], 'downstream_repair_budget_reset': False}
        result = load(self.root/('attempt_'+str(row['id']))/'receipt.json')
        if digest(result) != row['receipt']['result_digest']:
            raise ValueError('production receipt changed')
        return self._verify_artifacts(result)

    def reconcile(self, ident):
        with self.journal.writer():
            self._audit_authority()
            folder = self.root/('attempt_'+str(ident))
            receipt = folder/'receipt.json'
            if receipt.exists():
                value = self._verify_artifacts(load(receipt))
                self.journal.finish(ident, value['status'], value['charged'], {'result_digest': digest(value)})
            else:
                reconcile_stopped(self.journal, ident, folder/'production/process.json')

    def run(self, provider=None):
        """Start or continue a campaign; completed attempts are never replayed."""
        with self.journal.writer():
            self._audit_authority()
            return self._run(provider)

    def _run(self, provider):
        rows = self.journal.rows()
        if any(r['status'] == 'RESERVED' for r in rows):
            raise RuntimeError('reconcile unfinished production before continuing')
        if rows and rows[-1]['status'] == 'PRODUCED':
            return self._receipt(rows[-1])
        proposal = self.authority['initial_proposal']
        while True:
            rows = self.journal.rows()
            if len(rows) >= self.journal.limits['attempts']:
                return self.summary('BUDGET_EXHAUSTED')
            if rows:
                if provider is None:
                    return self.summary()
                previous = self.root/('attempt_'+str(rows[-1]['id']))
                from .skill_runtime import build_skill_context
                context = {'task_type': 'production_recipe_repair', 'request': self.authority['request'],
                    'previous_proposal': load(previous/'proposal.json'),
                    'feedback': self._receipt(rows[-1]),
                    'allowed_recipe_fields': self.authority['allowed_recipe_fields'],
                    'agent_call_timeout_seconds': self.authority['max_attempt_seconds'],
                    'skill_mode': self.authority['skill_mode'], 'procedures': [],
                    'skill': build_skill_context('initial_scene_mapping') if self.authority['skill_mode']=='on' else None,
                    'instruction': 'Return a production-proposal-v1 object. Preserve original requirements, package and all non-allowlisted fields. Never self-approve or execute tools.'}
                try:
                    proposal = self._propose(provider, context, len(rows)+1)
                except WorkflowBudgetExceeded:
                    return self.summary('BUDGET_EXHAUSTED')
            try:
                result = self._attempt(proposal, 'attempt_'+str(len(rows)+1))
            except WorkflowBudgetExceeded:
                return self.summary('BUDGET_EXHAUSTED')
            if result['status'] in ('PRODUCED', 'BUDGET_EXCEEDED') or provider is None:
                return result

    def _propose(self, provider, context, target):
        with self.agent_journal.writer():
            rows = self.agent_journal.rows()
            if any(r['status'] == 'RESERVED' for r in rows):
                raise RuntimeError('reconcile unfinished production proposal before continuing')
            # Recovery after response but before materialization: consume the
            # retained response, regardless of newly computed timeout values.
            for row in reversed(rows):
                if row['status'] == 'COMPLETE' and row['receipt']['for_attempt'] == target:
                    proposal = load(self.root/('agent_response_'+str(row['id'])+'.json'))
                    if digest(proposal) != row['receipt']['response_digest']:
                        raise ValueError('production model response changed')
                    return proposal
            remaining = self.journal.limits['seconds']-self.journal.totals()['seconds']-self.agent_journal.totals()['seconds']
            allowance = min(self.agent_journal.limits['tokens']-self.agent_journal.totals()['tokens'],
                            getattr(provider, 'spec', {}).get('limits', {}).get('tokens_per_call', self.agent_journal.limits['tokens']))
            if remaining <= 0 or allowance <= 0:
                raise WorkflowBudgetExceeded('production proposal budget exhausted')
            allocation = {'calls': 1, 'seconds': min(remaining, context['agent_call_timeout_seconds']), 'tokens': allowance}
            context = dict(context, agent_call_timeout_seconds=allocation['seconds'], agent_token_allowance=allowance)
            ident, _ = self.agent_journal.reserve('proposal_'+str(len(rows)+1), context, allocation)
            key = 'production_'+digest({'root': str(self.root), 'call': ident})
            binding = {'for_attempt': target, 'context': context, 'provider_key': key,
                       'provider_root': str(provider.root) if hasattr(provider, 'invoke') else None}
            started, status, charged = time.monotonic(), 'ERROR', dict(allocation)
            receipt = {'for_attempt': target, 'usage_basis': 'unknown; full token reservation charged'}
            measured = None
            try:
                immutable_json(self.root/('agent_context_'+str(ident)+'.json'), binding)
                proposal = provider.invoke(context, key) if hasattr(provider, 'invoke') else provider(context)
                immutable_json(self.root/('agent_response_'+str(ident)+'.json'), proposal)
                receipt['response_digest'] = digest(proposal)
                status = 'COMPLETE'
            except Exception as exc:
                receipt['error'] = '{}: {}'.format(type(exc).__name__, exc)
                raise
            finally:
                charged['seconds'] = time.monotonic()-started
                # Only the isolated runner's current bound call may report cost;
                # arbitrary callable test/legacy providers remain unknown.
                if hasattr(provider, 'invoke'):
                    measured = getattr(provider, 'last_receipt', None)
                if measured and measured.get('provider_key') == key and measured.get('context_digest') == digest(context):
                    charged['tokens'] = measured['charged']['tokens']
                    receipt['usage_basis'] = measured['usage_basis']
                if charged['seconds'] > allocation['seconds'] or charged['tokens'] > allocation['tokens']:
                    status = 'BUDGET_EXCEEDED'
                immutable_json(self.root/('agent_receipt_'+str(ident)+'.json'),
                               {'status': status, 'charged': charged, 'receipt': receipt})
                self.agent_journal.finish(ident, status, charged, receipt)
            if status == 'BUDGET_EXCEEDED':
                raise WorkflowBudgetExceeded('actual proposal usage exceeded reservation')
            return proposal

    def reconcile_agent(self, ident, provider=None):
        with self.journal.writer(), self.agent_journal.writer():
            self._audit_authority()
            saved = self.root/('agent_receipt_'+str(ident)+'.json')
            if saved.exists():
                value = load(saved)
                if value['status'] == 'COMPLETE':
                    proposal = load(self.root/('agent_response_'+str(ident)+'.json'))
                    if digest(proposal) != value['receipt']['response_digest']:
                        raise ValueError('production model response changed')
                self.agent_journal.finish(ident, value['status'], value['charged'], value['receipt'])
                return
            binding = load(self.root/('agent_context_'+str(ident)+'.json'))
            if provider is None or not hasattr(provider, 'invoke') or str(provider.root) != binding['provider_root']:
                raise ValueError('recovery requires the bound isolated provider; unknown process is not free')
            row = next((r for r in provider.journal.rows() if r['key'] == binding['provider_key']), None)
            if row is None:
                raise ValueError('provider launch state unknown; manual investigation required')
            if row['status'] == 'RESERVED':
                provider.reconcile(row['id'])
            row = next(r for r in provider.journal.rows() if r['id'] == row['id'])
            reservation = next(r for r in self.agent_journal.rows() if r['id'] == ident)
            # Child exit is proven by the provider settlement. Unknown parent
            # time is fully charged; a completed response can still be reused.
            charged = dict(reservation['reserved'], tokens=row['charged']['tokens'])
            receipt = {'for_attempt': binding['for_attempt'], 'usage_basis': row['receipt'].get('usage_basis', 'unknown; full reservation charged'),
                       'recovery': 'provider reconciled; full reserved parent time retained'}
            status = 'INTERRUPTED'
            if row['status'] == 'COMPLETE':
                proposal = provider.invoke(binding['context'], binding['provider_key'])
                immutable_json(self.root/('agent_response_'+str(ident)+'.json'), proposal)
                receipt['response_digest'] = digest(proposal)
                status = 'COMPLETE' if charged['tokens'] <= reservation['reserved']['tokens'] else 'BUDGET_EXCEEDED'
            value = {'status': status, 'charged': charged, 'receipt': receipt}
            immutable_json(saved, value)
            self.agent_journal.finish(ident, status, charged, receipt)

    def summary(self, status=None):
        rows = self.journal.rows()
        return {'status': status or (rows[-1]['status'] if rows else 'PREPARED'), 'totals': self.journal.totals(),
                'agent_totals': self.agent_journal.totals(), 'agent_calls': self.agent_journal.rows(),
                'attempts': rows, 'production_root': str(self.root), 'downstream_repair_budget_reset': False}
