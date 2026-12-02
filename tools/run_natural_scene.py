"""Natural-language production and simulation within preintegrated capabilities.

The sole scene input is a text file. No task package, gold labels, retained
responses or asset inputs are accepted. Frozen generic policy and configured
native code are implementation inputs, explicitly reported as such.
"""
import argparse
import datetime
import json
import math
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.intent_authoring_v3 import Journal
from clothbenchagent import text_scene_plan as frontend
from clothbenchagent import natural_workflows as workflows
from clothbenchagent import text_scene_runtime as runtime
from clothbenchagent.scene_production import SceneProduction
from clothbenchagent.execution_budget import ExecutionBudget, validate_budget
from clothbenchagent.stage_token_allocation import development_policy,validate
from clothbenchagent.model_provider_factory import provider


def workflow_provenance():
    """Describe this entry point honestly; adding a new tool does not upgrade it."""
    return dict(workflow_class='preintegrated_capability_workflow',
        native_route_origin='framework_developer_preintegrated',
        task_binding_origin='framework_rules_and_model_proposals_within_registered_contract',
        internal_repository_investigation=False,agent_composed_unregistered_native_driver=False,
        general_cross_repository_autonomy_established=False,
        acceptance_scope='Configured checks only; not an independent guarantee of valid dynamics.')


def installed_garment_runtime(root=ROOT):
    """CLI installation capability, never detected from user-text keywords."""
    path=Path(root)/'config/local/garment_runtime.json'
    if not path.exists():return None
    if path!=path.resolve() or not path.is_file():raise ValueError('redirected installed garment runtime')
    return path


def cli_dependencies(repository,build,garment_runtime):
    """The garment component must not silently select a modified solver."""
    from clothbenchagent.cipc_solver_policy import runtime_installation
    cfg=runtime_installation()
    return (Path(repository or cfg['repository']).resolve(),Path(build or cfg['build']).resolve())


def manifest(repository=None,build=None,text_path=None):
    paths=list((ROOT/'clothbenchagent').rglob('*.py'))+list((ROOT/'clothbenchagent/schemas').glob('*.json'))
    paths += [Path(__file__),ROOT/'tools/run_msc_from_zero.py',ROOT/'tools/launch_cipc_native.py']
    if repository is not None: paths+=list((repository/'Python/Drivers').glob('*.py'))
    if build is not None:
        paths+=list(build.glob('JGSL*.so'))+[build/'build_manifest.json',build/'build_result.json']
    if text_path is not None: paths.append(text_path)
    return {str(p):file_digest(p) for p in sorted(paths)}


def frozen(hashes):
    for path,sha in hashes.items():
        if file_digest(path)!=sha: raise ValueError('implementation changed during autonomous trial: '+path)


def carry_costs(previous,campaign,request,policy):
    """New frozen implementation trial, old settled costs, no answer replay."""
    if previous!=previous.resolve(): raise ValueError('canonical prior trial required')
    old=load(previous/'authority.json'); result=load(previous/'result.json')
    prior_base=Path(old.get('output_base',str(ROOT)))
    if not prior_base.is_absolute() or prior_base!=prior_base.resolve() or not prior_base.is_dir() or previous==prior_base:
        raise ValueError('canonical recorded prior output base required')
    previous.relative_to(prior_base)
    if (result.get('status') not in ('STOPPED','ERROR','REJECTED','BUDGET_EXHAUSTED') or
            old['request']['original_text']!=request['original_text'] or old['policy']!=policy or
            old['native_repository']!=campaign.pop('_native_repository') or
            old['native_build']!=campaign.pop('_native_build')):
        raise ValueError('only settled terminal failure with unchanged input/policy/native environment may carry costs')
    for name,field in (('execution_budget','work'),('proposal_budget','calls')):
        path=previous/name/'budget.sqlite'
        if path.is_symlink() or not path.is_file(): raise ValueError('retained cost journal missing/redirected')
        db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
        try:
            rows=[dict(id=r[0],key=r[1],request=r[2],reserved=json.loads(r[3]),
                charged=json.loads(r[4]) if r[4] else None,status=r[5],receipt=json.loads(r[6]) if r[6] else None)
                for r in db.execute('SELECT * FROM work ORDER BY id')]
        finally: db.close()
        if (rows!=result[name][field] or any(r['status']=='RESERVED' or r['charged'] is None for r in rows) or
                result[name]['totals']!={k:sum(r['charged'][k] for r in rows) for k in result[name]['totals']}):
            raise ValueError('prior cost receipts are not fully reconciled')
    for k in campaign['execution_budget']['limits']:
        campaign['execution_budget']['limits'][k]=old['campaign']['execution_budget']['limits'][k]-math.ceil(result['execution_budget']['totals'][k])
    for k,field in (('max_calls','calls'),('max_seconds','seconds'),('max_tokens','tokens')):
        campaign['limits'][k]=old['campaign']['limits'][k]-math.ceil(result['proposal_budget']['totals'][field])
    if campaign['limits']['max_calls']<4 or campaign['limits']['max_tokens']<100000 or min(campaign['execution_budget']['limits'].values())<0:
        raise ValueError('no remaining cumulative budget for a fresh autonomous trial')
    validate(campaign['token_allocation'],campaign['limits']['max_tokens'])
    return dict(parent=str(previous),parent_result_sha256=file_digest(previous/'result.json'),
        parent_authority_sha256=file_digest(previous/'authority.json'),costs=result['proposal_budget']['totals'],
        reuse='settled costs and unchanged original text only; no model answer, package, recipe or asset replay',
        earlier_history=old.get('prior_failed_trial'))


def authorize(root,text_path,repository,build,previous=None,experiment=None,garment_runtime=None,output_base=None):
    if root!=root.resolve() or root.exists(): raise ValueError('new canonical run directory required; no overwrites/restarts')
    base=ROOT if output_base is None else Path(output_base)
    if not base.is_absolute() or base!=base.resolve() or not base.is_dir() or root==base:
        raise ValueError('existing canonical output base and fresh child required')
    root.relative_to(base)
    if shutil.disk_usage(base).free<5*1024**3: raise ValueError('insufficient disk reserve')
    text=text_path.read_text().strip()
    if not text or len(text)>10000: raise ValueError('bounded nonempty natural-language input required')
    request=dict(schema_version='production-request-v1',request_id=root.name,original_text=text,
        units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
    policy=runtime.engineering_policy(repository)
    total=dict(schema_version='execution-budget-v1',root=str(root/'execution_budget'),task_id=root.name,
        limits=dict(tokens=600000,production_runs=2,solver_runs=12,proposal_calls=12,tool_calls=68,active_seconds=14000))
    allocation=development_policy(600000)
    for stage in ('author_extract','author_review'):
        allocation['stages'][stage]=dict(max_tokens_per_call=70000,minimum_tokens_per_call=10000,reserve_after_tokens=300000)
    campaign=dict(root=str(root/'proposal_budget'),campaign_id=root.name,skill_mode='off',
        limits=dict(max_calls=12,max_seconds=5000,max_tokens=600000),execution_budget=total,
        token_allocation=validate(allocation,600000))
    if experiment is not None:
        # Trusted experiment owner only. No expected answers enter the scene
        # request, model context, generated checks, or construction policy.
        if previous is not None:
            raise ValueError('batch grants cannot also carry an earlier standalone grant')
        from clothbenchagent.contracts.strict_io import exact_fields
        exact_fields(experiment, {'execution_budget','token_allocation','source_files','scope'})
        total=validate_budget(experiment['execution_budget'])
        campaign.update(execution_budget=total,
            token_allocation=validate(experiment['token_allocation'],total['limits']['tokens']))
        campaign['limits']['max_tokens']=total['limits']['tokens']
    history=None
    if previous is not None:
        campaign.update(_native_repository=str(repository),_native_build=str(build))
        history=carry_costs(previous,campaign,request,policy)
    authority=dict(schema_version='natural-scene-authority-v1',request=request,policy=policy,campaign=campaign,
        native_repository=str(repository),native_build=str(build),source_files=manifest(repository,build,text_path),
        input_text_sha256=file_digest(text_path),created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        user_direction='Autonomous from-zero scene test, natural language only; no old task book or manual candidate takeover',
        human_takeover_allowed=False,external_scene_packages=[],external_assets=[],retained_model_responses=[],prior_failed_trial=history,
        scope='engineering autonomous test, not independent semantic truth or scientific benchmark certification',
        authorship=dict(interpretation='two isolated model readings',recipe_and_checks='deterministic capability compiler',
            construction_and_repairs='actual model proposals',simulation='native CIPC',defaults='frozen disclosed engineering policy'),
        workflow_provenance=workflow_provenance(),
        approval_rule='Independent normalized readings must agree; mismatches can be re-read from original text within frozen bounds. Model agreement is fallible, not ground truth.')
    if garment_runtime is not None:
        from clothbenchagent.sewn_garment_runtime import configure
        configured,files=configure(garment_runtime,repository,build)
        if previous is not None and load(previous/'authority.json').get('garment_runtime')!=configured:
            raise ValueError('cost continuation must preserve the configured garment runtime')
        authority['garment_runtime']=configured
        authority['source_files'].update(files)
        if configured['schema_version'] in ('paper-garment-runtime-v2','paper-garment-runtime-v3') and experiment is None:
            # The extended catalog is a larger typed schema. Reserve for an
            # initial response plus bounded clarification tool round trips;
            # preserve the total cap and construction reserve. This is a grant,
            # never reported as observed consumption. Live enforcement stays on.
            for stage in ('author_extract','author_review'):
                campaign['token_allocation']['stages'][stage]['max_tokens_per_call']=150000
            validate(campaign['token_allocation'],campaign['limits']['max_tokens'])
            authority['authoring_allocation_basis']='catalog-v3 typed schema and conservative unsettled-response reserves; unchanged declared total, live enforcement enabled'
        if configured['schema_version']=='paper-garment-runtime-v3':
            from clothbenchagent.garment_public_entry import policy as public_policy
            authority['garment_installation_policy']=public_policy()
            authority['resource_policy']='Registered default human assets are installation resources, not user-authored geometry. Explicit conflicts cannot be replaced by defaults; garment paper is always freshly produced.'
        else:
            authority['resource_policy']='Only an explicitly requested registered native body/motion may be reused; garment paper is always freshly produced.'
    elif previous is not None and load(previous/'authority.json').get('garment_runtime') is not None:
        raise ValueError('cannot silently remove a registered workflow on continuation')
    if experiment is not None:
        frozen(experiment['source_files'])
        authority['source_files'].update(experiment['source_files'])
        authority['experiment_scope']=experiment['scope']
    if output_base is not None:authority['output_base']=str(base)
    immutable_json(root/'authority.json',authority); immutable_json(root/'request.json',request)
    immutable_json(root/'engineering_policy.json',policy)
    return authority


def author(root,authority,extractor,reader):
    request=authority['request']; hashes=authority['source_files']
    enabled='garment_runtime' in authority
    public_defaults='garment_installation_policy' in authority
    journal=Journal(root/'authoring',dict(schema_version='natural-scene-journal-v1',source_files=hashes,
        request_digest=digest(request),limits=dict(max_calls=min(6,authority['campaign']['limits']['max_calls']-1),max_seconds=3000)))
    readings=[]; proposals=[]; provenances=[]
    for kind,p in (('extract',extractor),('independent_reading',reader)):
        context=workflows.contract(request,enabled,public_defaults,authority['policy'])
        for attempt in range(2):
            raw=journal.call(kind if not attempt else kind+'_format_or_capability_correction',p,context)
            try:
                normalized,provenance=workflows.normalize(request,raw,enabled,public_defaults)
                proposal=workflows.compile_plan(request,normalized,authority['policy'])
                journal.validation(dict(status='VALID',normalized_digest=digest(normalized)))
                break
            except (ValueError,KeyError,TypeError,IndexError) as exc:
                journal.validation(dict(status='INVALID',error=str(exc)))
                if attempt: raise
                context=dict(workflows.contract(request,enabled,public_defaults,authority['policy']),feedback=dict(error=str(exc),previous_response=raw,
                    rule='Correct the representation only. Do not invent or omit user conditions to satisfy a tool.'))
        readings.append(normalized); proposals.append(proposal); provenances.append(provenance)
    if readings[0]!=readings[1]:
        # No majority vote or preferred answer. Both readers re-read the source
        # independently with the conflict visible; original raw calls retained.
        conflicts=dict(first=readings[0],second=readings[1],
            rule='Resolve differences strictly from original text. Neither earlier response is authoritative; do not relax conditions.')
        for i,p in enumerate((extractor,reader)):
            raw=journal.call('source_reconciliation_'+str(i),p,dict(workflows.contract(request,enabled,public_defaults,authority['policy']),feedback=conflicts))
            readings[i],provenances[i]=workflows.normalize(request,raw,enabled,public_defaults)
            proposals[i]=workflows.compile_plan(request,readings[i],authority['policy'])
            journal.validation(dict(status='VALID',normalized_digest=digest(readings[i])))
        if readings[0]!=readings[1]: raise ValueError('independent semantic readings still disagree; no owner answer substitution')
    frozen(hashes)
    audit=workflows.independent_audit(request,proposals[1],
        'Independent model reading compiled by registered mechanisms; NOT independent human ground truth')
    for name,value in (('normalized_plan.json',readings[0]),('primary_provenance.json',provenances[0]),
        ('independent_provenance.json',provenances[1]),('compiled_proposal.json',proposals[0]),('independent_intent.json',audit)):
        immutable_json(root/name,value)
    journal.finish(dict(status='MODEL_READINGS_AGREE',calls=journal.calls,normalized_digest=digest(readings[0]),
        semantic_truth_certified=False,compiler='deterministic_registered_capabilities',human_ground_truth=False))
    return readings[0],proposals[0],audit


def run(root,text_path,repository,build,previous=None,experiment=None,construction_class=None,interpretation_only=False,garment_runtime=None,output_base=None):
    from clothbenchagent.cipc_solver_policy import require_runtime
    require_runtime(repository,build,'full_state')
    if construction_class is not None and experiment is None:
        raise ValueError('alternate construction owner requires explicit frozen experiment authority')
    options={} if output_base is None else dict(output_base=output_base)
    a=authorize(root,text_path,repository,build,previous,experiment,garment_runtime,**options); campaign=a['campaign']; total=campaign['execution_budget']
    before=ExecutionBudget(total).summary()['totals']
    # The provider requires an allowlist, but the authoring journal supplies
    # an EMPTY inventory: no candidate file, old scene or source answer exists.
    access=dict(repository_root=str(ROOT),file_ids={'driver':'source'},max_file_bytes=4096,max_total_bytes=4096)
    readers={s:provider(root,s,digest(a['request']),campaign,access,[]) for s in ('author_extract','author_review')}
    stage='interpretation'; production=None; summary=None
    try:
        plan,proposal,audit=author(root,a,readers['author_extract'],readers['author_review'])
        if interpretation_only:
            # An evaluation-only boundary probe. Not production or acceptance.
            frozen(a['source_files'])
            summary=dict(status='INTERPRETED_ONLY',stage=stage,
                reason='owner requested interpretation-only boundary probe',
                natural_language_only_scene_input=True,formal_scientific_acceptance=False)
            summary.update(proposal_budget=readers['author_extract'].summary(),execution_budget=ExecutionBudget(total).summary())
            summary['workflow_provenance']=workflow_provenance()
            summary['trial_execution_delta']={k:summary['execution_budget']['totals'][k]-before[k] for k in before}
            immutable_json(root/'result.json',summary)
            return 1
        if plan.get('workflow')=='paper_garment_cipc_v1':
            from clothbenchagent.sewn_garment_runtime import execute
            stage='registered_paper_garment_workflow'
            summary=execute(root,a,plan,proposal,audit,provider)
            frozen(a['source_files'])
            summary.update(proposal_budget=readers['author_extract'].summary(),execution_budget=ExecutionBudget(total).summary())
            summary['trial_execution_delta']={k:summary['execution_budget']['totals'][k]-before[k] for k in before}
            summary['shared_execution_campaign']=experiment is not None
            summary['workflow_provenance']=workflow_provenance()
            immutable_json(root/'result.json',summary)
            print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')},ensure_ascii=False),flush=True)
            return 0 if summary['status']=='ACCEPTED' else 1
        profile=runtime.select_profile(plan)
        runtime.schedule(plan['duration'],a['policy']['dt'],a['policy']['probe_seconds'])
        print(json.dumps(dict(stage=stage,status='MODEL_READINGS_AGREE',objects=len(frontend.objects(plan)))),flush=True)
        frozen(a['source_files']); stage='production'; production=root/'production'
        production_policy=dict(blender='/usr/local/bin/blender',blender_version='Blender 4.5.4 LTS',preview_fps=50,
            allowed_asset_ids=[],execution_budget=total,budgets=dict(max_tool_calls=34,max_wall_seconds=240,
                max_memory_bytes=8*1024**3,max_disk_bytes=256*1024**2,max_outputs=200,
                max_asset_repairs=0,max_retries=0,max_agent_calls=0,max_agent_tokens=0))
        result=SceneProduction(production,a['request'],production_policy,{},root).run(proposal,audit)
        print(json.dumps(dict(stage=stage,status=result['status'])),flush=True)
        if result['status']!='PRODUCED': raise ValueError('fresh asset production did not pass: '+str(result.get('error',result.get('errors'))))
        frozen(a['source_files']); stage='native_construction'
        instance,policy,delegate,material=runtime.bind(root,production,plan,a['policy'],repository,build,total)
        file_ids={'framework_'+delegate['entry_module'].split('.')[-1]+'.py':'source',
            'framework_native_cipc.py':'source','config':'config','driver':'source'}
        access=dict(repository_root=str(ROOT),file_ids=file_ids,max_file_bytes=256*1024,max_total_bytes=768*1024)
        docs=[ROOT/'clothbenchagent/capability_graph/adapter_check.py',ROOT/'clothbenchagent/capability_graph/operations.py']
        providers={s:provider(root,s,instance['instance_digest'],campaign,access,docs) for s in ('construction','repair')}
        owner_type=construction_class or runtime.PlanConstruction
        owner=owner_type(root/'construction',instance,ROOT,policy,'off',delegate=delegate,material=material)
        result=owner.run(providers['construction'],True,providers['repair'])
        frozen(a['source_files'])
        summary={k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds','solver_executions','solver_seconds','repair_attempts','scene_run_dir')}
        summary.update(fresh_assets=len(frontend.objects(plan)),production_root=str(production),
            natural_language_only_scene_input=True,candidate_takeover=False,old_taskbook_used=False,
            interpretation_status='MODEL_READINGS_AGREE_NOT_GROUND_TRUTH',recipe_authorship='deterministic_compiler',
            native_horizon_seconds=plan['duration'],formal_scientific_acceptance=False)
    except Exception as exc:
        summary=dict(status='STOPPED',stage=stage,error='{}: {}'.format(type(exc).__name__,exc),
            production_root=str(production) if production else None,candidate_takeover=False,
            old_taskbook_used=False,natural_language_only_scene_input=True,formal_scientific_acceptance=False)
    summary.update(proposal_budget=readers['author_extract'].summary(),execution_budget=ExecutionBudget(total).summary())
    summary['trial_execution_delta']={k:summary['execution_budget']['totals'][k]-before[k] for k in before}
    summary['shared_execution_campaign']=experiment is not None
    summary['workflow_provenance']=workflow_provenance()
    immutable_json(root/'result.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')},ensure_ascii=False),flush=True)
    return 0 if summary['status']=='ACCEPTED' else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--text',required=True);p.add_argument('--output',required=True)
    p.add_argument('--prior-failed-trial',help='Carry settled costs only from an unchanged-input terminal failed trial; no artifact reuse')
    p.add_argument('--repository',help='Override installed/default native repository')
    p.add_argument('--build-directory',help='Override installed/default verified native build')
    p.add_argument('--garment-runtime',help='Override installed garment component configuration; default config/local/garment_runtime.json')
    p.add_argument('--output-base',help='Explicit existing canonical external output directory; fresh output must be its child')
    p.add_argument('--interpretation-only',action='store_true',help='Real model interpretation probe only; never simulation acceptance')
    args=p.parse_args()
    garment_runtime=Path(args.garment_runtime).absolute() if args.garment_runtime else installed_garment_runtime()
    repository,build=cli_dependencies(args.repository,args.build_directory,garment_runtime)
    return run(Path(args.output).absolute(),Path(args.text).resolve(),repository,build,
        Path(args.prior_failed_trial).absolute() if args.prior_failed_trial else None,
        garment_runtime=garment_runtime,interpretation_only=args.interpretation_only,
        output_base=Path(args.output_base).absolute() if args.output_base else None)


if __name__=='__main__': sys.exit(main())
