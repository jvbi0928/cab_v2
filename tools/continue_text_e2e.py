"""Source-version continuation with bounded scope reread and retained costs.

No original labels or checks are edited. Old model readings, failed compilation
and admission attempts stay charged. A corrected interpretation is independently
reviewed BEFORE another model compiles a recipe. No scene is owner-authored.
"""
import argparse
import copy
import datetime
import json
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.intent_scope import scope_contract,apply_scope_review
from clothbenchagent.intent_compiler_v2 import compilation_gaps,compilation_contract,compile_draft
from clothbenchagent.text_owner_review import review_facts
from clothbenchagent.stage_token_allocation import validate
from tools.retry_text_compilation import settled_costs
from tools.run_text_scene_pipeline import revision_budgets
from tools.run_text_e2e import verify
from tools.run_msc_from_zero import provider


def parent_state(parent):
    plan=verify(parent,False)
    original=load(parent/'authoring_summary.json')
    downstream=parent/'downstream'
    if downstream.exists():
        error=downstream/'pipeline_error.json'
        if not error.is_file() or (downstream/'frozen_instance.json').exists():
            raise ValueError('only failed pre-instance orchestration can restart fresh production here')
        actual=load(error)['execution_budget']
        if actual['totals']['solver_runs'] or actual['totals']['proposal_calls']!=original['execution_budget']['totals']['proposal_calls']:
            raise ValueError('native/model work needs a separate settled continuation audit')
        original=copy.deepcopy(original);original['execution_budget']=actual
    retained_draft=(original['status']=='DRAFT_REQUIRES_OWNER_REVIEW' and
                    original.get('retained_compilation',{}).get('new_model_calls')==0)
    if not retained_draft and (original['status']!='UNRESOLVED' or original['model_authored_compilation']):
        raise ValueError('continuation requires failed pre-compilation authoring')
    records=[(parent,original)]
    records += [(p.parent,load(p)) for p in sorted((parent/'continuations').glob('*/result.json'))]
    cumulative={name:dict(totals={k:0 for k in original[name]['totals']}) for name in ('execution_budget','proposal_budget')}
    for path,result in records:
        settled_costs(path,result)
        for name in cumulative:
            for k,v in result[name]['totals'].items():cumulative[name]['totals'][k]+=v
    if cumulative['execution_budget']['totals']['solver_runs']:
        raise ValueError('native execution needs a separate continuation audit')
    # Freeze all historical artifacts, including usage audits. Ignore mutable
    # lock/WAL sidecars, never omit settled database or original failure files.
    paths=[p for p in parent.rglob('*') if p.is_file() and not p.name.endswith(('.lock','-shm','-wal'))]
    if any(p.is_symlink() for p in parent.rglob('*')):raise ValueError('redirected history')
    history=dict(plan.get('history',{}))
    history.update({str(p):file_digest(p) for p in sorted(paths)})
    return plan,cumulative,history


def verify_parent(record):
    if any(not Path(p).is_file() or file_digest(p)!=sha for p,sha in record['history'].items()):
        raise ValueError('retained parent evidence changed')
    _,costs,_=parent_state(Path(record['parent']))
    if costs!=record['settled_costs']:raise ValueError('parent work changed after continuation enrollment')


def prepare(root,parent):
    if root.exists() or root!=root.resolve() or parent==root:
        raise ValueError('fresh canonical continuation root required')
    root.relative_to(ROOT)
    if shutil.disk_usage(ROOT).free<5*1024**3:raise ValueError('insufficient disk reserve')
    old,costs,history=parent_state(parent)
    prior_intent=parent/'authoring/canonical_intent.json'
    if not prior_intent.exists():
        prior_intent=parent/'authoring/canonical_intent.before_scope_review.json'
    if not prior_intent.is_file():raise ValueError('retained model interpretation required')
    cumulative=copy.deepcopy(costs)
    earlier=old.get('continuation',{}).get('cumulative_costs')
    if earlier is None:earlier=old.get('continuation',{}).get('settled_costs')
    if earlier:
        for name in cumulative:
            for k,v in earlier[name]['totals'].items():cumulative[name]['totals'][k]+=v
    campaign=revision_budgets(root,old,costs,'remaining-cap-v2')
    remaining=campaign['limits']['max_tokens']
    def rule(maximum,reserve):
        return dict(max_tokens_per_call=min(maximum,remaining),minimum_tokens_per_call=12000,
                    reserve_after_tokens=min(reserve,remaining-12000))
    campaign['token_allocation']=validate(dict(schema_version='stage-token-allocation-v1',stages={
        'author_extract':rule(40000,200000),'author_review':rule(40000,200000),
        'author_compile':rule(150000,120000),'production':rule(60000,120000),
        'construction':rule(200000,50000),'repair':rule(200000,0)}),remaining)
    paths=list((ROOT/'clothbenchagent').rglob('*.py'))+list((ROOT/'clothbenchagent/schemas').glob('*.json'))
    paths += [ROOT/name for name in ('tools/continue_text_e2e.py','tools/run_text_e2e.py',
        'tools/run_text_native_pipeline.py','tools/run_msc_from_zero.py','tools/retry_text_compilation.py',
        'tools/run_text_scene_pipeline.py','tools/launch_cipc_native.py','docs/text_native_execution_api.md',
        'docs/production_recipe_api.md','docs/development_texts/two_pins_complete_zh.txt',
        'docs/development_texts/two_pins_self_collision_amendment_v1.json',old['review_labels'])]
    manifest={p.relative_to(ROOT).as_posix():file_digest(p) for p in sorted(set(paths))}
    # Original scientific input and prospective annotation identity stay frozen.
    for name in ('docs/development_texts/two_pins_complete_zh.txt',old['review_labels']):
        if manifest[name]!=old['source_files'][name]:raise ValueError('original text or independent annotations changed')
    plan=copy.deepcopy(old)
    plan.update(root=str(root),campaign=campaign,source_files=manifest,history=history,
        created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),user_message='可以',
        max_authoring_calls=2,authoring_seconds=1800,
        budget_scope='Unspent original allowance only; explicit new stage allocation, not a same-policy retry or fresh grant.',
        continuation=dict(parent=str(parent),settled_costs=costs,cumulative_costs=cumulative,history=history,
            prior_canonical_sha256=file_digest(prior_intent),
            original_result_remains='UNRESOLVED',reuse='original interpretations only; no recipe, asset, config or native result'),
        allocation_revision='scope-review-and-compile-v1',labels_visible_to_models=False)
    immutable_json(root/'plan.json',plan)
    immutable_json(root/'request.json',plan['request'])
    for name,sha in manifest.items():
        target=root/'source_snapshot'/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(str(ROOT/name),str(target))
        if file_digest(target)!=sha:raise ValueError('source changed during freezing')
    immutable_json(root/'authoring/canonical_intent.before_scope_review.json',load(prior_intent))
    verify(root,True)
    print(json.dumps(dict(status='PREPARED',root=str(root),remaining=campaign['limits'],
        prior_accounted_tokens=cumulative['execution_budget']['totals']['tokens']),ensure_ascii=False),flush=True)
    return plan


def author(root):
    plan=verify(root,True)
    if (root/'authoring/calls').exists() or (root/'authoring_summary.json').exists():
        raise ValueError('continuation already attempted; no implicit replay')
    request=plan['request'];target=root/'authoring'
    intent=load(target/'canonical_intent.before_scope_review.json')
    access=dict(repository_root=str(ROOT),file_ids={'unused':'source'},max_file_bytes=1024,max_total_bytes=1024)
    providers={};calls=[];status='UNRESOLVED';issues=[];start=time.monotonic()
    def invoke(kind,stage,context,validator):
        docs=[ROOT/'docs/production_recipe_api.md',ROOT/'clothbenchagent/schemas/scene_package.schema.json'] if stage=='author_compile' else []
        command=provider(root,stage,digest(request),plan['campaign'],access,docs);providers[stage]=command
        context=dict(context,task_type='repository_independent_text_authoring',repository_root=str(ROOT),source_inventory={},
            source_access_scope='no_candidate_sources_text_authoring_only',remaining_seconds=900,
            agent_call_timeout_seconds=900,skill_mode='off',skill=None,cited_sources={})
        call_dir=target/'calls'/str(len(calls));record=dict(kind=kind,context_digest=digest(context),status='ERROR')
        calls.append(record);immutable_json(call_dir/'context.json',context)
        try:
            response=command(context);immutable_json(call_dir/'response.json',response)
            record.update(status='RETURNED',response_digest=digest(response))
            try:result=validator(response)
            except Exception as exc:
                immutable_json(call_dir/'validation.json',dict(status='INVALID',error=str(exc)))
                raise
            immutable_json(call_dir/'validation.json',dict(status='VALID',response_digest=digest(response)))
            return result
        except Exception as exc:
            record['error']=type(exc).__name__+': '+str(exc);raise
        finally:
            record['provider_receipt']=copy.deepcopy(getattr(command,'last_receipt',None))
            immutable_json(call_dir/'receipt.json',record)
    try:
        prior=intent
        intent=invoke('targeted_original_scope_review','author_extract',scope_contract(request,prior),
                      lambda v:apply_scope_review(request,prior,v))
        immutable_json(target/('canonical_intent.unresolved.json' if intent['issues'] else 'canonical_intent.json'),intent)
        readiness=compilation_gaps(intent)
        semantic=review_facts(request,intent,load(ROOT/plan['review_labels']))
        immutable_json(target/'compilation_readiness.json',dict(issues=readiness))
        immutable_json(target/'precompile_independent_review.json',semantic)
        issues=intent['issues']+readiness+semantic['issues']
        if not issues:
            proposal,review=invoke('compile_registered_outlets','author_compile',compilation_contract(request,intent),
                                  lambda v:compile_draft(request,intent,v))
            immutable_json(target/'definition_review.json',review)
            issues=review['definition_review']['issues']
            immutable_json(target/('compilation_candidate.unresolved.json' if issues else 'production_proposal.draft.json'),proposal)
            if not issues:status='DRAFT_REQUIRES_OWNER_REVIEW'
    except Exception as exc:
        issues.append(dict(code='continuation_error',type=type(exc).__name__,reason=str(exc)))
    verify(root,True)
    costs=ExecutionBudget(plan['campaign']['execution_budget']).summary()
    summary=dict(status=status,agent_calls=len(calls),agent_seconds=time.monotonic()-start,
        agent_tokens=costs['totals']['tokens'],issues=issues,canonical_intent_ready=(target/'canonical_intent.json').is_file(),
        model_authored_compilation=(target/'production_proposal.draft.json').is_file(),approval_generated=False,
        asset_generation_calls=0,solver_executions=0,execution_budget=costs,
        proposal_budget=next(iter(providers.values())).summary() if providers else None,
        cumulative_accounted_tokens=plan['continuation']['cumulative_costs']['execution_budget']['totals']['tokens']+costs['totals']['tokens'],
        exact_cumulative_tokens=None,original_trial_reclassified=False,history_retained=True)
    immutable_json(root/'authoring_summary.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if not k.endswith('budget')},ensure_ascii=False),flush=True)
    return status=='DRAFT_REQUIRES_OWNER_REVIEW'


def recompile(root):
    """Re-elaborate one unchanged real model response after host compiler fixes.

    This is deliberately not logged as another model call or an old-run success.
    Numeric/source changes would still fail the same independent fact/trace gate.
    """
    plan=verify(root,True);target=root/'authoring';parent=Path(plan['continuation']['parent'])
    if (root/'authoring_summary.json').exists():raise ValueError('continuation already settled')
    candidates=[p for p in (parent/'authoring/calls').glob('*/receipt.json')
        if load(p).get('status')=='RETURNED' and load(p)['kind'].startswith('compile_registered_outlets')]
    inherited=load(parent/'authoring_summary.json').get('retained_compilation')
    if inherited:
        if candidates:raise ValueError('ambiguous fresh and inherited compilation')
        receipt=Path(inherited['receipt_path']);raw=Path(inherited['response_path']);canonical=Path(inherited['canonical_path'])
    else:
        if len(candidates)!=1:raise ValueError('exactly one retained real model compilation required')
        receipt=candidates[0];raw=receipt.parent/'response.json';canonical=parent/'authoring/canonical_intent.json'
    request=plan['request'];intent=load(target/'canonical_intent.before_scope_review.json')
    if load(canonical)!=intent or load(receipt).get('response_digest')!=digest(load(raw)):
        raise ValueError('retained model response or canonical input identity mismatch')
    origin=dict(response_path=str(raw),receipt_path=str(receipt),canonical_path=str(canonical),
        hashes={str(p):file_digest(p) for p in (raw,receipt,canonical)},new_model_calls=0,
        reason='Host compiler source version changed; original model data and failed result remain untouched.')
    if any(plan['history'].get(p)!=sha for p,sha in origin['hashes'].items()):
        raise ValueError('replay must bind the already frozen parent history')
    semantic=review_facts(request,intent,load(ROOT/plan['review_labels']))
    immutable_json(target/'precompile_independent_review.json',semantic)
    if semantic['status']!='PASS' or compilation_gaps(intent):
        raise ValueError('retained facts not independently ready')
    proposal,review=compile_draft(request,intent,load(raw))
    immutable_json(target/'definition_review.json',review)
    if review['definition_review']['issues']:raise ValueError('retained model compilation has unresolved outlets')
    immutable_json(target/'canonical_intent.json',intent)
    immutable_json(target/'production_proposal.draft.json',proposal)
    immutable_json(target/'retained_compilation.json',origin)
    # Initialize the same empty journal identity that later native providers
    # enroll into. No provider is constructed or invoked to manufacture a call.
    from clothbenchagent.shared_proposal_budget import SharedProposalCommand
    from clothbenchagent.workflow_budget import WorkflowJournal
    c=plan['campaign'];limits={k:c['limits']['max_'+k] for k in ('calls','seconds','tokens')}
    journal=WorkflowJournal(c['root'],{'campaign':c,'implementation':SharedProposalCommand._implementation_digest()},limits)
    immutable_json(Path(c['root'])/'campaign.json',c)
    costs=ExecutionBudget(c['execution_budget']).summary()
    summary=dict(status='DRAFT_REQUIRES_OWNER_REVIEW',agent_calls=0,agent_seconds=0,agent_tokens=0,issues=[],
        canonical_intent_ready=True,model_authored_compilation=True,retained_compilation=origin,
        compilation_materialization='host_elaboration_of_retained_model_response',approval_generated=False,
        asset_generation_calls=0,solver_executions=0,execution_budget=costs,
        proposal_budget=dict(totals=journal.totals(),calls=journal.rows(),campaign=c,limits=limits),
        cumulative_accounted_tokens=plan['continuation']['cumulative_costs']['execution_budget']['totals']['tokens'],
        exact_cumulative_tokens=None,original_trial_reclassified=False,history_retained=True)
    verify(root,True);immutable_json(root/'authoring_summary.json',summary)
    print(json.dumps(dict(status=summary['status'],new_model_calls=0,checks=len(proposal['scene_package']['checks']),
        cumulative_accounted_tokens=summary['cumulative_accounted_tokens']),ensure_ascii=False),flush=True)
    return True


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','author','recompile'));p.add_argument('--root',required=True)
    p.add_argument('--parent');p.add_argument('--execute',action='store_true');a=p.parse_args()
    root=Path(a.root).absolute()
    if a.action=='prepare':
        if not a.parent:p.error('--parent required')
        prepare(root,Path(a.parent).absolute())
    elif a.action=='recompile':
        sys.exit(0 if recompile(root) else 2)
    else:
        if not a.execute:p.error('--execute required')
        sys.exit(0 if author(root) else 2)
