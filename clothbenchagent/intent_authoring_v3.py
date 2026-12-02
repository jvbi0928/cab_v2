"""Budgeted text authoring with immutable calls and explicit issue recovery.

Replay consumes recorded calls in their original order, not fresh model work.
An interrupted in-flight call without a receipt is blocking, never free to retry.
Completed failures remain terminal in that run; a new grant is a new trial.
"""
import copy
from pathlib import Path
import time

from . import intent_semantics as semantics
from . import intent_resolution as resolution
from . import intent_compiler_v2 as compiler
from .contracts.scene_package import digest, file_digest, immutable_json, number
from .contracts.strict_io import load, validate_data


class Journal:
    def __init__(self, root, authority, resume=False):
        self.root=Path(root).absolute(); self.calls=[]; self.elapsed=0.
        if self.root!=self.root.resolve() or any(p.is_symlink() for p in (self.root,)+tuple(self.root.parents)):
            raise ValueError('canonical nonredirected authoring root required')
        if self.root.exists() and not resume:
            raise ValueError('authoring exists; explicit resume required')
        if resume and not (self.root/'authority.json').is_file():
            raise ValueError('resume requires a retained authority')
        immutable_json(self.root/'authority.json',authority)
        self.authority=authority

    def audit(self):
        if load(self.root/'authority.json')!=self.authority or any(
                file_digest(path)!=sha for path,sha in self.authority['source_files'].items()):
            raise ValueError('authoring authority or implementation changed')

    def call(self, kind, provider, context):
        self.audit()
        limits=self.authority['limits']; index=len(self.calls)
        if index>=limits['max_calls'] or self.elapsed>=limits['max_seconds']:
            raise ValueError('authoring budget exhausted; no hidden reset')
        folder=self.root/'calls'/str(index)
        bound=dict(kind=kind,context=copy.deepcopy(context))
        if folder.exists():
            if load(folder/'bound.json')!=bound:
                raise ValueError('resume dependency or call ordering changed')
            if not (folder/'receipt.json').exists():
                self.calls.append(dict(kind=kind,status='IN_FLIGHT_UNRECONCILED',
                    context_digest=digest(load(folder/'context.json')) if (folder/'context.json').exists() else None,
                    tokens=None,wall_seconds=None))
                raise ValueError('unreconciled in-flight call; refuse automatic reexecution')
            record=load(folder/'receipt.json'); delivered=load(folder/'context.json')
            if record['kind']!=kind or record['context_digest']!=digest(delivered):
                raise ValueError('retained call identity mismatch')
            self.calls.append(record); self.elapsed+=record['wall_seconds']
            if record['status']!='RETURNED':
                raise ValueError('retained failed call cannot be silently retried: '+str(record.get('error')))
            response=load(folder/'response.json')
            if record['response_digest']!=digest(response):
                raise ValueError('retained model response changed')
            return response
        immutable_json(folder/'bound.json',bound)
        delivered=copy.deepcopy(context)
        delivery=self.authority.get('delivery',{})
        task_type=delivery.get('task_type','repository_independent_text_authoring')
        if task_type not in ('repository_independent_text_authoring','initial_scene_construction','diagnostic_scene_repair'):
            raise ValueError('unregistered journal delivery type')
        inventory=delivery.get('source_inventory',{})
        if task_type=='repository_independent_text_authoring' and inventory:
            raise ValueError('text interpretation must not read candidate sources')
        for entry in inventory.values():
            if self.authority['source_files'].get(entry['path'])!=entry['sha256'] or file_digest(entry['path'])!=entry['sha256']:
                raise ValueError('delivery source is not frozen by owner')
        delivered.update(remaining_seconds=limits['max_seconds']-self.elapsed,
            agent_call_timeout_seconds=limits['max_seconds']-self.elapsed,
            skill_mode='off',skill=None,task_type=task_type)
        access=getattr(provider,'spec',{}).get('candidate_access')
        if access is None:
            access=getattr(getattr(provider,'child',None),'spec',{}).get('candidate_access')
        if access is not None:
            delivered.update(repository_root=access['repository_root'],source_inventory=copy.deepcopy(inventory),
                source_access_scope='frozen_registered_binding_sources' if inventory else 'no_candidate_sources_text_authoring_only')
        immutable_json(folder/'context.json',delivered)
        record=dict(kind=kind,context_digest=digest(delivered),status='ERROR',tokens=None)
        started=time.monotonic()
        try:
            response=provider(delivered); validate_data(response)
            immutable_json(folder/'response.json',response)
            record.update(status='RETURNED',response_digest=digest(response))
        except Exception as exc:
            record['error']='{}: {}'.format(type(exc).__name__,exc)
            raise
        finally:
            # A process kill can leave no receipt. Such a call must be reconciled
            # by the owner/shared budget, not replayed as another uncharged call.
            record['wall_seconds']=time.monotonic()-started
            receipt=getattr(provider,'last_receipt',None)
            if isinstance(receipt,dict) and receipt.get('context_digest')==digest(delivered):
                record['provider_receipt']=copy.deepcopy(receipt)
                usage=receipt.get('usage')
                if (receipt.get('token_usage_complete') is True and isinstance(usage,dict) and
                    all(type(usage.get(k)) is int and usage[k]>=0 for k in ('input_tokens','output_tokens'))):
                    record['tokens']=usage['input_tokens']+usage['output_tokens']
            immutable_json(folder/'receipt.json',record)
            self.calls.append(record); self.elapsed+=record['wall_seconds']
        self.audit()
        if self.elapsed>limits['max_seconds']:
            raise ValueError('authoring time exceeded; model response not admitted')
        return response

    def validation(self, value):
        immutable_json(self.root/'calls'/str(len(self.calls)-1)/'validation.json',value)

    def artifacts(self):
        paths=[p for p in self.root.rglob('*.json') if p.name!='terminal_manifest.json']
        if any(p.is_symlink() for p in paths):
            raise ValueError('redirected authoring artifact')
        return {p.relative_to(self.root).as_posix():digest(load(p)) for p in sorted(paths)}

    def finish(self, result):
        artifacts=self.artifacts()
        artifacts['result.json']=digest(result)
        immutable_json(self.root/'terminal_manifest.json',dict(
            authority_digest=digest(self.authority),artifacts=artifacts))
        immutable_json(self.root/'result.json',result)

    def terminal(self):
        manifest=load(self.root/'terminal_manifest.json')
        if (manifest.get('authority_digest')!=digest(self.authority) or
                manifest.get('artifacts')!=self.artifacts()):
            raise ValueError('terminal authoring artifacts changed')
        return load(self.root/'result.json')


def author(text, request_id, extractor, compile_provider, reader, output, max_calls=6,
           max_seconds=3000, cited_sources=None, resume=False):
    from .intent_authoring import source_units
    source_units(text)
    if not isinstance(request_id,str) or not request_id.strip():
        raise ValueError('nonempty request identity required')
    if type(max_calls) is not int or not 3<=max_calls<=12 or not 0<number(max_seconds)<=3600:
        raise ValueError('bounded authoring policy required')
    if cited_sources:
        raise ValueError('v3 currently binds original-text units only; external source binding is not implemented')
    request=dict(schema_version='production-request-v1',request_id=request_id,original_text=text,
        units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
    names=('intent_authoring_v3.py','intent_semantics.py','intent_resolution.py','intent_ir.py',
           'intent_compiler_v2.py','intent_authoring.py','text_owner_review.py')
    policy=dict(max_calls=max_calls,max_seconds=max_seconds,max_resolution_rounds=3,
        max_compile_attempts=2,compiler_call_reserve=1,max_no_progress_rounds=2,
        recovery='partial typed decisions; full aggregate/independent checks; unknown provider costs never refunded')
    authority=dict(schema_version='text-authoring-authority-v3',request_digest=digest(request),limits=policy,
        source_files={str(Path(__file__).with_name(n)):file_digest(Path(__file__).with_name(n)) for n in names},
        providers={k:digest(getattr(p,'spec',{})) for k,p in
                   (('extract',extractor),('review',reader),('compile',compile_provider))})
    journal=Journal(output,authority,resume); root=journal.root
    journal.audit()
    if (root/'result.json').exists():
        # Returning a completed result is not permission to retry a failed run.
        result=journal.terminal()
        if result['authority_digest']!=digest(authority):
            raise ValueError('terminal result authority changed')
        for index, record in enumerate(result['calls']):
            folder=root/'calls'/str(index)
            if record['status']=='IN_FLIGHT_UNRECONCILED':
                if (folder/'receipt.json').exists():
                    raise ValueError('unreconciled history changed; explicit owner reconciliation required')
                continue
            if load(folder/'receipt.json')!=record or (record['status']=='RETURNED' and
                digest(load(folder/'response.json'))!=record['response_digest']):
                raise ValueError('terminal call history changed')
        return result
    immutable_json(root/'request.json',request)
    immutable_json(root/'policy.json',policy)
    immutable_json(root/'sources.json',{})
    status='UNRESOLVED'; issues=[]; proposal=None
    try:
        readings=[]
        for kind,p in (('extract',extractor),('independent_original_text_reading',reader)):
            context=semantics.contract(request)
            # One targeted format retry per reader, still sharing the total cap
            # and preserving the other reader plus one compiler call.
            for attempt in range(2):
                response=journal.call(kind if not attempt else kind+'_protocol_correction',p,context)
                try:
                    reading=semantics.normalize(request,response)
                except (ValueError,TypeError,KeyError,IndexError) as exc:
                    journal.validation(dict(status='INVALID',response_digest=digest(response),error=str(exc),
                        field_errors=getattr(exc,'field_errors',[])))
                    reserve=(1 if kind=='extract' else 0)+1
                    if attempt or len(journal.calls)+reserve>=max_calls:
                        raise
                    context=dict(context,protocol_correction=dict(error=str(exc),invalid_response=response,
                        field_errors=getattr(exc,'field_errors',[]),
                        instruction='Correct the structure only; preserve original values and source obligations.'))
                else:
                    journal.validation(dict(status='VALID',response_digest=digest(response)))
                    readings.append(reading); break
        first,blind=readings
        immutable_json(root/'interpretations.json',dict(first=first,blind=blind,agreement_is_ground_truth=False))
        ledger=resolution.inventory(request,first,blind)
        immutable_json(root/'resolution_ledger.json',ledger)
        pending=[i['issue_id'] for i in ledger['items']]; candidate=first; feedback=[]; no_progress=0
        for round_index in range(policy['max_resolution_rounds']):
            if not pending:
                break
            if len(journal.calls)>=max_calls-policy['compiler_call_reserve']:
                break
            context=resolution.contract(request,ledger,pending,candidate,feedback)
            response=journal.call('targeted_issue_resolution_'+str(round_index),extractor,context)
            try:
                candidate,progress=resolution.apply(request,ledger,pending,candidate,response)
            except (ValueError,TypeError,KeyError,IndexError) as exc:
                progress=dict(accepted=[],pending=pending,errors=[dict(code='invalid_resolution_protocol',reason=str(exc))],
                    unresolved=[],candidate_digest=digest(candidate),response_digest=digest(response),approval=False)
            journal.validation(dict(status='VALID' if not progress['errors'] else 'PARTIAL_OR_INVALID',
                response_digest=digest(response),progress=progress))
            immutable_json(root/'checkpoints'/('resolution_'+str(round_index)+'.json'),dict(
                authority_digest=digest(authority),candidate=candidate,progress=progress,
                call_count=len(journal.calls),elapsed_seconds=journal.elapsed))
            feedback=progress['errors']; pending=progress['pending']
            no_progress=0 if progress['accepted'] else no_progress+1
            if progress['unresolved'] or no_progress>=policy['max_no_progress_rounds']:
                issues += [dict(code='explicit_unresolved',**v) for v in progress['unresolved']]
                break
        if pending:
            issues += [dict(code='unresolved_issue',issue_id=i) for i in pending]
        issues += candidate['issues']
        immutable_json(root/'semantic_intent.v3.json',candidate)
        if not issues:
            intent=semantics.lower(request,candidate)
            issues += intent['issues'] + compiler.compilation_gaps(intent)
            immutable_json(root/'compilation_readiness.json',dict(issues=issues,native_execution_claim=False))
            if not issues:
                immutable_json(root/'canonical_intent.json',intent)
                context=compiler.compilation_contract(request,intent)
                for attempt in range(policy['max_compile_attempts']):
                    if len(journal.calls)>=max_calls:
                        issues.append(dict(code='compiler_call_budget_exhausted')); break
                    response=journal.call('compile_registered_outlets'+('' if not attempt else '_protocol_correction'),compile_provider,context)
                    try:
                        proposal,review=compiler.compile_draft(request,intent,response)
                        if review['definition_review']['issues']:
                            raise ValueError('compiler obligation gaps: '+str(review['definition_review']['issues']))
                    except (ValueError,TypeError,KeyError,IndexError) as exc:
                        journal.validation(dict(status='INVALID',response_digest=digest(response),error=str(exc)))
                        if attempt+1==policy['max_compile_attempts'] or len(journal.calls)>=max_calls:
                            raise
                        context=dict(context,protocol_correction=dict(error=str(exc),invalid_response=response,
                            instruction='Repair only the compiler contract failures; do not change any source facts, requirements, phases or thresholds.'))
                    else:
                        journal.validation(dict(status='VALID',response_digest=digest(response)))
                        immutable_json(root/'production_proposal.draft.json',proposal)
                        immutable_json(root/'definition_review.json',review)
                        status='DRAFT_REQUIRES_OWNER_REVIEW'; break
    except Exception as exc:
        issues.append(dict(code='authoring_error',reason='{}: {}'.format(type(exc).__name__,exc)))
    journal.audit()
    result=dict(schema_version='text-authoring-result-v1',protocol_version='v3',authority_digest=digest(authority),
        request_digest=digest(request),status=status,canonical_intent_ready=(root/'canonical_intent.json').is_file(),
        calls=journal.calls,agent_calls=len(journal.calls),
        agent_seconds=journal.elapsed if all(c['wall_seconds'] is not None for c in journal.calls) else None,issues=issues,
        agent_tokens=sum(c['tokens'] for c in journal.calls) if journal.calls and all(c['tokens'] is not None for c in journal.calls) else None,
        token_accounting='context-bound adapter usage; unknown is not zero; replay is not a new grant',
        proposal_digest=digest(proposal) if proposal else None,execution_ready=False,owner_intent_audit_generated=False,
        solver_executions=0,asset_generation_calls=0,scope='Model-authored draft only; independent review still mandatory.')
    journal.finish(result)
    return result
