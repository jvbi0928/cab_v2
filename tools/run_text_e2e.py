"""Fresh bounded engineering authoring for the complete text-to-native trial.

No prior answer, scene package or evaluation labels are delivered to the models.
The new user-requested end-to-end experiment has its own finite budget; old
experiments are linked, not reset and not described as first-attempt success.
The run action chains independent review, fresh production and native execution.
Rendering is separate postprocessing and cannot establish simulation acceptance.
"""
import argparse
import copy
import datetime
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, exact_fields, confined
from clothbenchagent.intent_authoring import author_from_text
from clothbenchagent.execution_budget import ExecutionBudget
from tools.run_msc_from_zero import provider


def budget_authorization(path):
    """Read a prospective owner grant; never infer one from a failed trial."""
    from clothbenchagent.stage_token_allocation import STAGES, validate
    path.relative_to(ROOT)
    if path != path.resolve():
        raise ValueError('canonical budget authorization required')
    value=load(path)
    exact_fields(value, {'schema_version','experiment_root','token_limit','token_allocation','user_message',
                         'approved_scope','history_records'})
    if (value['schema_version']!='text-e2e-budget-authorization-v1' or
            type(value['token_limit']) is not int or value['token_limit']<=0 or
            any(not isinstance(value[k],str) or not value[k].strip() for k in ('user_message','approved_scope')) or
            not isinstance(value['history_records'],list) or
            any(not isinstance(p,str) for p in value['history_records'])):
        raise ValueError('explicit finite owner budget authorization required')
    validate(value['token_allocation'],value['token_limit'])
    grant_root=Path(value['experiment_root'])
    if not grant_root.is_absolute() or grant_root!=grant_root.resolve() or grant_root==ROOT:
        raise ValueError('grant must bind one canonical experiment directory')
    grant_root.relative_to(ROOT)
    if set(value['token_allocation']['stages']) != set(STAGES):
        raise ValueError('all workflow stages need frozen allocations')
    history={str(confined(ROOT,p)):file_digest(confined(ROOT,p)) for p in value['history_records']}
    return value,history


def prepare(root, input_text=None, review_labels=None, profile_root=None, protocol_version='v2', previous=None,
            replay_frontend=False, budget_file=None):
    if protocol_version not in ('v2','v3'):
        raise ValueError('explicit supported authoring protocol required')
    if replay_frontend and previous is None:
        raise ValueError('frontend replay requires a settled source-version parent')
    if budget_file is not None and previous is not None:
        raise ValueError('a source-version continuation cannot receive a new grant; prepare a fresh trial')
    if root.exists() or root != root.resolve():
        raise ValueError('fresh canonical experiment directory required')
    root.relative_to(ROOT)
    if shutil.disk_usage(ROOT).free < 5*1024**3:
        raise ValueError('insufficient disk reserve')
    base = input_text or ROOT/'docs/development_texts/two_pins_complete_zh.txt'
    labels = review_labels or ROOT/'docs/development_texts/two_pins_review_v1.json'
    for path in (base, labels):
        if path != path.resolve() or not path.is_file():
            raise ValueError('canonical existing text/review file required')
        path.relative_to(ROOT)
    input_files = [base, labels]
    text = base.read_text()
    if input_text is None:
        amendment = ROOT/'docs/development_texts/two_pins_self_collision_amendment_v1.json'
        text += '\n\n'+load(amendment)['append_text']+'\n'
        input_files.append(amendment)
    if profile_root is not None:
        if profile_root != profile_root.resolve():
            raise ValueError('canonical native profile root required')
        profile_root.relative_to(ROOT)
        input_files.append(profile_root/'profile.json')
    request = dict(schema_version='production-request-v1', request_id=root.name, original_text=text,
                   units='m-s-kg', up_axis='y', handedness='right', source_refs=['original_text'])
    total = dict(schema_version='execution-budget-v1', root=str(root/'execution_budget'), task_id=root.name,
        limits=dict(tokens=600000, production_runs=2, solver_runs=9, proposal_calls=12, tool_calls=24, active_seconds=12000))
    def rule(maximum, reserve):
        return dict(max_tokens_per_call=maximum, minimum_tokens_per_call=12000, reserve_after_tokens=reserve)
    campaign = dict(root=str(root/'proposal_budget'), campaign_id=root.name, skill_mode='off',
        limits=dict(max_calls=12, max_seconds=4500, max_tokens=600000), execution_budget=total,
        token_allocation=dict(schema_version='stage-token-allocation-v1', stages={
            'author_extract':rule(80000 if protocol_version=='v3' else 60000,300000),
            'author_review':rule(80000 if protocol_version=='v3' else 60000,300000),
            'author_compile':rule(200000,240000), 'production':rule(120000,180000),
            'construction':rule(480000,60000), 'repair':rule(200000,0)}))
    authorization, authorized_history = None, {}
    if budget_file is not None:
        authorization,authorized_history=budget_authorization(budget_file)
        if authorization['experiment_root']!=str(root):
            raise ValueError('budget grant belongs to another experiment directory')
        total['limits']['tokens']=authorization['token_limit']
        campaign['limits']['max_tokens']=authorization['token_limit']
        campaign['token_allocation']=copy.deepcopy(authorization['token_allocation'])
        input_files.append(budget_file)
    paths = list((ROOT/'clothbenchagent').rglob('*.py')) + list((ROOT/'clothbenchagent/schemas').glob('*.json'))
    # Freeze both frontend and downstream orchestration before ANY model call.
    # No resumed-source exception or accepted candidate is supplied to the run.
    paths += list((ROOT/'tools').glob('*.py')) + input_files
    paths += [ROOT/'docs'/name for name in ('production_recipe_api.md','construction_proposal_api.md',
               'cipc_shell_bridge_api.md','text_native_execution_api.md')]
    manifest = {p.relative_to(ROOT).as_posix():file_digest(p) for p in sorted(set(paths))}
    historical_results = [ROOT/'output/text_scene_pipeline_20261104_r03/authoring_summary.json',
        ROOT/'output/initialization_repair_validation_20261105/schema_contract_reaudit/summary.json',
        ROOT/'output/text_native_resume_20261105_r01/result.json']
    history = {str(p):file_digest(p) for p in historical_results}
    history.update(authorized_history)
    if protocol_version=='v3':
        prior=ROOT/'output/text_e2e_clear_20261105_r01/workflow_result.json'
        history[str(prior)]=file_digest(prior)
    continuation=None
    if previous is not None:
        if protocol_version!='v3' or previous!=previous.resolve() or previous==root:
            raise ValueError('explicit canonical v3 source-version parent required')
        from tools.continue_text_e2e import parent_state
        from tools.run_text_scene_pipeline import revision_budgets
        old,costs,history=parent_state(previous)
        if (old.get('protocol_version')!='v3' or old['request']['original_text']!=text or
                old['review_labels']!=labels.relative_to(ROOT).as_posix() or
                old['native_profile_root']!=(str(profile_root) if profile_root else None)):
            raise ValueError('source-version continuation cannot change input, independent labels or native profile')
        for path in input_files:
            name=path.relative_to(ROOT).as_posix()
            if old['source_files'].get(name)!=manifest[name]:
                raise ValueError('frozen input changed across source-version continuation: '+name)
        cumulative=copy.deepcopy(costs)
        earlier=old.get('continuation',{}).get('cumulative_costs')
        if earlier:
            for name in cumulative:
                for k,v in earlier[name]['totals'].items():cumulative[name]['totals'][k]+=v
        allocation_parent=copy.deepcopy(old)
        if replay_frontend:
            # Completed frontend stages are not enrolled again. Keep every
            # downstream reserve unchanged; do not create a new global grant.
            for stage in ('author_extract','author_review','author_compile'):
                allocation_parent['campaign']['token_allocation']['stages'].pop(stage,None)
        campaign=revision_budgets(root,allocation_parent,costs)
        request=copy.deepcopy(old['request'])
        continuation=dict(parent=str(previous),settled_costs=costs,cumulative_costs=cumulative,history=history,
            original_result_remains='UNRESOLVED',reuse='no prior model answer, asset, recipe or candidate; original input only')
        if replay_frontend:
            candidates=[p for p in (previous/'authoring/calls').glob('*/receipt.json')
                if load(p).get('status')=='RETURNED' and load(p)['kind'].startswith('compile_registered_outlets')]
            if len(candidates)!=1 or not (previous/'authoring/canonical_intent.json').is_file():
                raise ValueError('replay requires exactly one retained real compilation and unchanged canonical input')
            receipt=load(candidates[0]); response=candidates[0].parent/'response.json'
            if digest(load(response))!=receipt['response_digest']:
                raise ValueError('retained compilation changed')
            continuation['reuse']='exact retained model compilation only; host compiler re-elaboration; no prior assets/config/native execution'
    plan = dict(schema_version='text-e2e-engineering-v1', root=str(root), request=request, campaign=campaign,
        user_message='可以，做吧' if protocol_version=='v3' else '那就测试这个，自然语言可以相对写清楚点',
        approved_context='Fresh explicit-text end-to-end engineering test; unchanged old failures; no mid-run code edits or candidate takeover.',
        budget_scope='New bounded end-to-end experiment; not a reset of old trials or reuse of the two remaining repair calls.',
        history=history, source_files=manifest, skill_mode='off', protocol_version=protocol_version,
        frontend_mode='retained_compilation_replay' if replay_frontend else 'fresh_model_authoring',
        max_authoring_calls=6 if protocol_version=='v3' else 4,
        authoring_seconds=3000 if protocol_version=='v3' else 1800,
        model='gpt-5.6-sol', reasoning_effort='xhigh', created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        stages=['text_authoring','independent_owner_review','fresh_production','native_construction','native_checks'],
        render_policy='separate postprocessing after accepted native evidence',
        review_labels=labels.relative_to(ROOT).as_posix(), labels_visible_to_models=False,
        input_text_path=base.relative_to(ROOT).as_posix(),
        native_profile_root=str(profile_root) if profile_root is not None else None,
        scientific_signoff=False, candidate_takeover=False, token_mode='enforce')
    if authorization is not None:
        plan.update(user_message=authorization['user_message'],
            approved_context=authorization['approved_scope'],
            budget_authorization=dict(path=budget_file.relative_to(ROOT).as_posix(),
                sha256=file_digest(budget_file), token_limit=authorization['token_limit']),
            budget_scope='Explicit new owner grant for a fresh trial; linked historical costs are retained, not refunded or reset.')
    if continuation:
        plan.update(continuation=continuation,
            budget_scope='Remaining original cumulative allowance after settled parent costs; no new grant or hidden reset.',
            max_authoring_calls=min(6,campaign['limits']['max_calls']-1),
            authoring_seconds=min(3000,campaign['limits']['max_seconds']))
    immutable_json(root/'plan.json',plan)
    immutable_json(root/'request.json',request)
    for name,sha in manifest.items():
        target=root/'source_snapshot'/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(str(ROOT/name),str(target))
        if file_digest(target)!=sha:raise ValueError('source changed while freezing')
    verify(root,True)
    return plan


def verify(root,executing=False):
    plan=load(root/'plan.json')
    if plan['schema_version']!='text-e2e-engineering-v1' or plan['root']!=str(root):
        raise ValueError('wrong end-to-end experiment identity')
    for name,sha in plan['source_files'].items():
        if file_digest(root/'source_snapshot'/name)!=sha or executing and file_digest(ROOT/name)!=sha:
            raise ValueError('frozen authoring implementation/input changed: '+name)
    if any(file_digest(p)!=sha for p,sha in plan['history'].items()):
        raise ValueError('historical experiment result changed')
    if load(root/'request.json')!=plan['request']:
        raise ValueError('frozen request changed')
    if plan.get('budget_authorization'):
        bound=plan['budget_authorization']
        frozen=confined(root/'source_snapshot',bound['path'])
        value=load(frozen)
        if (file_digest(frozen)!=bound['sha256'] or value['token_limit']!=bound['token_limit'] or
                value['experiment_root']!=str(root) or
                plan['campaign']['limits']['max_tokens']!=bound['token_limit'] or
                plan['campaign']['execution_budget']['limits']['tokens']!=bound['token_limit'] or
                plan['campaign']['token_allocation']!=value['token_allocation']):
            raise ValueError('frozen budget grant differs from enforced campaign')
    if plan.get('continuation'):
        from tools.continue_text_e2e import verify_parent
        verify_parent(plan['continuation'])
    return plan


def author(root):
    plan=verify(root,True)
    if (root/'authoring').exists():raise ValueError('authoring already attempted; no implicit retry')
    if plan.get('frontend_mode')=='retained_compilation_replay':
        from tools.continue_text_e2e import recompile
        parent=Path(plan['continuation']['parent'])
        immutable_json(root/'authoring/canonical_intent.before_scope_review.json',
            load(parent/'authoring/canonical_intent.json'))
        return recompile(root)
    access=dict(repository_root=str(ROOT),file_ids={'unused':'source'},max_file_bytes=1024,max_total_bytes=1024)
    providers={}
    for stage in ('author_extract','author_review','author_compile'):
        docs=([ROOT/'docs/production_recipe_api.md',ROOT/'clothbenchagent/schemas/scene_package.schema.json']
              if stage=='author_compile' else [])
        providers[stage]=provider(root,stage,digest(plan['request']),plan['campaign'],access,docs)
    result=author_from_text(plan['request']['original_text'],plan['request']['request_id'],providers['author_extract'],
        providers['author_compile'],providers['author_review'],root/'authoring',
        max_calls=plan['max_authoring_calls'],max_seconds=plan['authoring_seconds'],
        protocol_version=plan.get('protocol_version','v2'))
    verify(root,True)
    summary={k:result[k] for k in ('status','agent_calls','agent_seconds','agent_tokens','issues','canonical_intent_ready')}
    summary.update(proposal_budget=providers['author_extract'].summary(),execution_budget=ExecutionBudget(plan['campaign']['execution_budget']).summary(),
        model_authored_compilation=(root/'authoring/production_proposal.draft.json').is_file(),approval_generated=False,
        asset_generation_calls=0,solver_executions=0,history_retained=True)
    immutable_json(root/'authoring_summary.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')},ensure_ascii=False),flush=True)
    return result['status']=='DRAFT_REQUIRES_OWNER_REVIEW'


def run_all(root):
    """One frozen invocation: stop on failure, never substitute a prior answer."""
    plan = verify(root, True)
    if not plan.get('native_profile_root'):
        raise ValueError('freeze a native profile before an end-to-end run')
    if (root/'workflow_result.json').exists() or (root/'authoring').exists():
        raise ValueError('fresh end-to-end invocation required; no implicit restart')
    from clothbenchagent.contracts.repository_profile import register_repository_profile
    from tools.run_text_native_pipeline import NATIVE, run as native_run
    stage = 'native_environment_preflight'
    summary = dict(status='ERROR', last_stage=stage, candidate_takeover=False,
        scientific_signoff=False, history_reclassified=False,
        frontend_mode=plan.get('frontend_mode','fresh_model_authoring'))
    try:
        profile_root = Path(plan['native_profile_root'])
        register_repository_profile(load(profile_root/'profile.json'), root/'preflight_registry',
            dict(repository=str(NATIVE), framework=str(ROOT)))
        stage = 'text_authoring'
        if not author(root):
            summary.update(status='UNRESOLVED', reason='frontend_did_not_produce_admissible_draft')
        else:
            stage = 'review_production_construction_native_checks'
            result = native_run(root, profile_root)
            summary.update(status=result['status'], reason=result['reason'],
                downstream_result=str(root/'downstream/result.json'))
        verify(root, True)
    except Exception as exc:
        summary.update(status='ERROR', reason=str(exc), error_type=type(exc).__name__)
    summary['last_stage'] = stage
    summary['execution_budget'] = ExecutionBudget(plan['campaign']['execution_budget']).summary()
    prior=plan.get('continuation',{}).get('cumulative_costs',{}).get('execution_budget',{}).get('totals',{})
    summary['cumulative_execution_totals']={k:v+prior.get(k,0) for k,v in summary['execution_budget']['totals'].items()}
    immutable_json(root/'workflow_result.json', summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary['status'] == 'ACCEPTED'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','author','run'));p.add_argument('--root',required=True);p.add_argument('--execute',action='store_true')
    p.add_argument('--input-text');p.add_argument('--review-labels');p.add_argument('--profile-root')
    p.add_argument('--protocol-version',choices=('v2','v3'))
    p.add_argument('--previous',help='Settled failed v3 frontend; deduct all prior costs and preserve its evidence.')
    p.add_argument('--replay-frontend',action='store_true',help='Re-elaborate the exact retained model compilation under the new frozen host code; not a fresh model run.')
    p.add_argument('--budget-authorization',help='Explicit prospective owner grant with finite total, stage reserves and retained history; prepare only.')
    a=p.parse_args();root=Path(a.root).absolute()
    if a.action=='prepare':
        prepare(root, Path(a.input_text).absolute() if a.input_text else None,
                Path(a.review_labels).absolute() if a.review_labels else None,
                Path(a.profile_root).absolute() if a.profile_root else None,a.protocol_version or 'v2',
                Path(a.previous).absolute() if a.previous else None,a.replay_frontend,
                Path(a.budget_authorization).absolute() if a.budget_authorization else None)
        return 0
    if any((a.input_text,a.review_labels,a.profile_root,a.protocol_version,a.previous,a.replay_frontend,a.budget_authorization)):
        p.error('input/review/profile selections belong to prepare, not a running frozen trial')
    if not a.execute:p.error('--execute required for model calls')
    return 0 if (run_all(root) if a.action=='run' else author(root)) else 2


if __name__=='__main__':sys.exit(main())
