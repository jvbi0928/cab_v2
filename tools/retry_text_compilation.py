"""One explicit delivery-only continuation; never reset the original campaign.

The original four-call authoring trial remains failed. This separately recorded
engineering continuation consumes the SAME campaign and downstream reserve.
It does not revise canonical facts, annotation labels, checks or token limits.
"""
import argparse
import copy
import json
from pathlib import Path
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.intent_compiler_v2 import compilation_contract,compile_draft
from clothbenchagent.execution_budget import ExecutionBudget
from tools.run_msc_from_zero import provider
from tools.run_text_e2e import verify


def settled_costs(root, previous):
    """Read actual settled journals; an old side summary alone is insufficient."""
    for name,key in (('execution_budget','work'),('proposal_budget','calls')):
        path=root/name/'budget.sqlite'
        db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
        try:
            rows=[dict(id=r[0],key=r[1],request=r[2],reserved=json.loads(r[3]),
                charged=json.loads(r[4]) if r[4] else None,status=r[5],receipt=json.loads(r[6]) if r[6] else None)
                for r in db.execute('SELECT * FROM work ORDER BY id')]
        finally:db.close()
        if (rows!=previous[name][key] or any(r['status']=='RESERVED' or r['charged'] is None for r in rows)
                or previous[name]['totals']!={k:sum(r['charged'][k] for r in rows) for k in previous[name]['totals']}):
            raise ValueError('parent costs are not settled or differ from retained report')


def continuation_campaign(plan, previous, target):
    """An escrow-sized child ceiling, not a renewed global grant."""
    rule=plan['campaign']['token_allocation']['stages']['author_compile']
    remaining=min(plan['campaign']['limits']['max_tokens']-previous['proposal_budget']['totals']['tokens'],
        plan['campaign']['execution_budget']['limits']['tokens']-previous['execution_budget']['totals']['tokens'])
    grant=min(rule['max_tokens_per_call'],remaining-rule['reserve_after_tokens'])
    if grant<rule['minimum_tokens_per_call'] or previous['proposal_budget']['totals']['calls']>=plan['campaign']['limits']['max_calls']:
        raise ValueError('no remaining original allowance for this continuation')
    seconds=min(900,int(plan['campaign']['limits']['max_seconds']-previous['proposal_budget']['totals']['seconds']),
        int(plan['campaign']['execution_budget']['limits']['active_seconds']-previous['execution_budget']['totals']['active_seconds']))
    if seconds<=0:raise ValueError('original time budget exhausted')
    total=dict(schema_version='execution-budget-v1',root=str(target/'execution_budget'),task_id=target.name,
        limits=dict(tokens=grant,proposal_calls=1,active_seconds=seconds,production_runs=0,solver_runs=0,tool_calls=0))
    return dict(root=str(target/'proposal_budget'),campaign_id=target.name,skill_mode='off',
        limits=dict(max_calls=1,max_seconds=seconds,max_tokens=grant),execution_budget=total,
        token_allocation=dict(schema_version='stage-token-allocation-v1',stages={
            'author_compile':dict(max_tokens_per_call=grant,minimum_tokens_per_call=rule['minimum_tokens_per_call'],reserve_after_tokens=0)}))


def run(root):
    plan=verify(root,False)
    changes={name:dict(before=sha,after=file_digest(ROOT/name)) for name,sha in plan['source_files'].items()
             if file_digest(ROOT/name)!=sha}
    if set(changes)!={'clothbenchagent/codex_monitor.py'}:
        raise ValueError('only reviewed model-delivery implementation may differ in this continuation')
    previous=load(root/'authoring_summary.json')
    if previous['status']!='UNRESOLVED' or previous['model_authored_compilation']:
        raise ValueError('continuation requires the retained unsuccessful frontend')
    request=load(root/'request.json');intent=load(root/'authoring/canonical_intent.json')
    settled_costs(root,previous)
    failed_setup=root/'continuations/compile_delivery_v2'
    if failed_setup.exists():
        immutable_json(failed_setup/'setup_result.json',dict(status='SETUP_ERROR',model_calls=0,
            error='Existing shared-stage enrollment forbids silently rebinding provider implementation; no model launched.',
            next_action='Separate bounded continuation, original charges deducted and downstream reserve preserved.'))
    target=root/'continuations/compile_delivery_v2_accounted'
    if target.exists():raise ValueError('one explicit continuation only; no implicit retries')
    campaign=continuation_campaign(plan,previous,target)
    immutable_json(target/'continuation_plan.json',dict(schema_version='text-compile-delivery-continuation-v1',
        original_result_sha256=file_digest(root/'authoring_summary.json'),canonical_digest=digest(intent),
        source_changes=changes,tool_sha256=file_digest(Path(__file__)),max_calls=1,
        parent_campaign_digest=digest(plan['campaign']),campaign=campaign,parent_charged=previous['execution_budget']['totals'],
        continuation_accounting='Separate source-version ledger with strict deducted ceiling; aggregate with parent, never claim a reset or original-trial success.',
        user_authorization='Current approved end-to-end engineering work; within unchanged total limits.',
        original_trial_status='UNRESOLVED',candidate_takeover=False,owner_labels_delivered=False,
        total_budget_reset=False,semantic_changes=False,scientific_signoff=False))
    access=dict(repository_root=str(ROOT),file_ids={'unused':'source'},max_file_bytes=1024,max_total_bytes=1024)
    compiler=provider(target,'author_compile',digest(request),campaign,access,
        [ROOT/'docs/production_recipe_api.md',ROOT/'clothbenchagent/schemas/scene_package.schema.json'])
    context=dict(compilation_contract(request,intent),cited_sources={},task_type='repository_independent_text_authoring',
        repository_root=str(ROOT),source_inventory={},source_access_scope='no_candidate_sources_text_authoring_only',
        remaining_seconds=campaign['limits']['max_seconds'],agent_call_timeout_seconds=campaign['limits']['max_seconds'],skill_mode='off',skill=None)
    immutable_json(target/'context.json',context)
    status='ERROR';issues=[]
    try:
        response=compiler(context)
        immutable_json(target/'response.json',response)
        proposal,review=compile_draft(request,intent,response)
        immutable_json(target/'definition_review.json',review)
        issues=review['definition_review']['issues']
        status='UNRESOLVED' if issues else 'DRAFT_REQUIRES_OWNER_REVIEW'
        immutable_json(target/('compilation_candidate.unresolved.json' if issues else 'production_proposal.draft.json'),proposal)
    except Exception as exc:
        issues=[dict(code='compilation_error',type=type(exc).__name__,reason=str(exc))]
    settled_costs(root,previous)
    costs=ExecutionBudget(campaign['execution_budget']).summary()
    result=dict(status=status,issues=issues,original_trial_status='UNRESOLVED',
        original_trial_reclassified=False,semantic_changes=False,approval_generated=False,
        cumulative_accounted_tokens=previous['execution_budget']['totals']['tokens']+costs['totals']['tokens'],
        cumulative_proposal_attempts=previous['execution_budget']['totals']['proposal_calls']+costs['totals']['proposal_calls'],
        cumulative_model_calls=sum(load(p).get('model_started') is True for p in root.rglob('codex_usage_audit.json')),
        cumulative_exact_tokens=None,prior_usage_incomplete=True,
        proposal_budget=compiler.summary(),execution_budget=costs)
    immutable_json(target/'result.json',result)
    print(json.dumps({k:v for k,v in result.items() if not k.endswith('budget')},ensure_ascii=False),flush=True)
    return status=='DRAFT_REQUIRES_OWNER_REVIEW'


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    if not a.execute:p.error('--execute required for the one real compiler call')
    sys.exit(0 if run(Path(a.root).absolute()) else 2)
