"""Fresh MSC: real Codex recipe -> new meshes -> real Codex construction -> native checks.

Reuses configured solver/runtime code only. No input mesh, retained proposal,
old simulation or authored construction template is delivered to either agent.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.model_provider_factory import provider, CLI
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.proposal_access import source_inventory
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.scene_production import SceneProduction
from clothbenchagent.skill_runtime import build_skill_context
from clothbenchagent.proposal_protocol import ProposalFormatError
from clothbenchagent.provider_service import DEFAULT_SERVICE_RETRY,invoke_service_resilient
from clothbenchagent.capability_graph.operations import MODE_OPERATION
from tools.prepare_msc_closed_loop import prepare as prepare_protocol, bind, lock_libraries, physics

def validate_observation_authorization(amendment, root, prior_run, skill_mode):
    if not isinstance(amendment,dict) or amendment.get('token_mode')!='observe_only' or not amendment.get('user_message'):
        raise ValueError('observation-only execution requires explicit bound user authorization')
    if amendment.get('schema_version') == 'fresh-token-observation-authorization-v1':
        if (prior_run is not None or amendment.get('output_root') != str(root) or
                amendment.get('skill_mode') != skill_mode or
                amendment.get('scope') != 'fresh_assets_autonomous_construction_native_checks' or
                amendment.get('allow_candidate_takeover') is not False or
                amendment.get('preserve_non_token_limits') is not True):
            raise ValueError('fresh observation authorization does not bind this autonomous run')
        return
    if amendment.get('schema_version')=='fresh-replication-authorization-v1':
        if prior_run is not None or str(root) not in amendment.get('output_roots',[]) or amendment.get('skill_mode')!=skill_mode:
            raise ValueError('replication authorization does not bind this independent run')
        baseline=Path(amendment['baseline_root'])
        if (file_digest(baseline/'result.json')!=amendment['baseline_result_sha256'] or
                load(baseline/'result.json').get('status')!='ACCEPTED'):
            raise ValueError('replication baseline result changed or not accepted')
        return
    if (amendment.get('schema_version')!='token-observation-run-authorization-v1' or
            prior_run is None or amendment.get('previous_run')!=str(prior_run)):
        raise ValueError('observation-only execution requires explicit bound user authorization')
    previous_path=prior_run/'pipeline_error.json' if (prior_run/'pipeline_error.json').exists() else prior_run/'result.json'
    if amendment.get('previous_result_sha256')!=file_digest(previous_path):
        raise ValueError('observation-only authorization does not bind prior result')


def run(root, repository, build, skill_mode, prior_run=None, total_tokens=600000, budget_amendment=None, token_mode='enforce'):
    if type(total_tokens) is not int or total_tokens <= 0:
        raise ValueError('explicit positive total token limit required')
    amendment = load(budget_amendment) if budget_amendment else None
    if token_mode not in ('enforce','observe_only'):
        raise ValueError('unknown token accounting mode')
    if token_mode == 'observe_only':
        validate_observation_authorization(amendment,root,prior_run,skill_mode)
    if total_tokens > 600000 and token_mode == 'enforce':
        if (prior_run is None or amendment is None or
                amendment.get('schema_version') != 'from-zero-budget-amendment-v1' or
                amendment.get('previous_run') != str(prior_run) or
                amendment.get('total_tokens') != total_tokens or not amendment.get('user_message')):
            raise ValueError('raising the experiment limit requires a bound explicit user authorization')
        previous_path = prior_run/'pipeline_error.json' if (prior_run/'pipeline_error.json').exists() else prior_run/'result.json'
        if amendment.get('previous_result_sha256') != file_digest(previous_path):
            raise ValueError('budget authorization does not bind the prior result')
    prepare_protocol(root, repository, build, 'generated', author_recipe=False)
    request, package, intent = [load(root/name) for name in ('request.json','owner_package.json','owner_intent.json')]
    total = {'schema_version':'execution-budget-v1','root':str(root/'execution_budget'),
        'task_id':root.name, 'limits':{'production_runs':2,'solver_runs':9,'proposal_calls':8,
            'tool_calls':18,'tokens':total_tokens,'active_seconds':12000}}
    campaign = {'root':str(root/'proposal_budget'),'campaign_id':root.name,'skill_mode':skill_mode,
        'limits':{'max_calls':8,'max_seconds':3600,'max_tokens':total_tokens},'execution_budget':total,
        'service_retry':copy.deepcopy(DEFAULT_SERVICE_RETRY)}
    if token_mode == 'observe_only':
        total['token_mode'] = campaign['token_mode'] = token_mode
    history = None
    if prior_run is not None:
        # A fresh restart changes the request identity, not the experiment's
        # total allowance. Carry all failed work, never old responses/assets.
        prior_result = prior_run/'pipeline_error.json' if (prior_run/'pipeline_error.json').exists() else prior_run/'result.json'
        previous = load(prior_result)
        if previous.get('status') == 'ACCEPTED':
            raise ValueError('this continuation only carries failed work, not accepted results')
        old_authority = load(prior_run/'from_zero_authority.json')
        if old_authority['skill_mode'] != skill_mode:
            raise ValueError('cannot carry costs from a different Skill treatment')
        history = {'root':str(prior_run),'result_path':str(prior_result),'error_sha256':file_digest(prior_result),
            'proposal_totals':dict(previous['proposal_budget']['totals']),
            'execution_totals':dict(previous['execution_budget']['totals']),
            'artifact_reuse':False}
        if old_authority.get('prior_failed_work'):
            for kind in ('proposal_totals','execution_totals'):
                for key,value in old_authority['prior_failed_work'][kind].items():
                    history[kind][key] += value
        import math
        # The newly authorized end-to-end trial retains a separate historical
        # ledger. Its non-token safety bounds apply to this trial, never erased
        # history. Enforcement-mode continuations retain the original ceilings.
        if token_mode == 'enforce':
            for key,value in history['execution_totals'].items():
                total['limits'][key] -= math.ceil(value) if key=='active_seconds' else value
            for key,value in history['proposal_totals'].items():
                campaign['limits']['max_'+key] -= math.ceil(value)
        if min(total['limits'].values()) < 0 or min(campaign['limits'].values()) <= 0:
            raise ValueError('prior failed work exhausted this experiment budget')
    from clothbenchagent.stage_token_allocation import development_policy
    remaining_tokens = min(total['limits']['tokens'],campaign['limits']['max_tokens'])
    if remaining_tokens >= 100000:
        campaign['token_allocation'] = development_policy(remaining_tokens)
    immutable_json(root/'from_zero_authority.json', {'request_digest':digest(request),
        'scope':'fresh engineering MSC, not blind evaluation or scientific benchmark certification',
        'user_direction':'Fix context/live budget control, then build from generated assets through final simulation; configured repository reuse permitted.',
        'external_mesh_inputs':[], 'retained_model_proposals':[], 'retained_solver_outputs':[],
        'reused':['configured native solver and environment','audited generic runtime bridge','unchanged engineering physical/check protocol'],
        'model':'gpt-5.6-sol','reasoning_effort':'xhigh','skill_mode':skill_mode,
        'campaign':campaign,'execution_budget':total,
        'prior_failed_work':history,
        'budget_amendment':amendment,
        'token_mode':token_mode,
        'accounting_scope':'current trial plus separately retained prior_failed_work; no token cutoff in observe_only mode',
        'authorship':'model authors recipe and candidate driver/config/mapping; owner attaches immutable semantic requirements/checks',
        'runtime_control':('bounded read-only tools, live token accounting only, unchanged time/resource isolation'
            if token_mode=='observe_only' else 'bounded read-only tools and live cancellation; not an upstream exact token hard cap'),
        'code':{str(p.relative_to(ROOT)):file_digest(p) for p in (
            Path(__file__).resolve(),ROOT/'clothbenchagent/codex_monitor.py',ROOT/'clothbenchagent/production_planner.py')}})
    files = {'production_api': {'path':str(ROOT/'docs/production_recipe_api.md'),'category':'source'}}
    access = {'repository_root':str(ROOT),'file_ids':{'production_api':'source'},
        'max_file_bytes':128*1024,'max_total_bytes':128*1024}
    planner = provider(root,'production',digest(request),campaign,access,[],120000)
    context = {'task_type':'initial_production_recipe','request':request,'repository_root':str(ROOT),
        'source_inventory':source_inventory(files),'skill_mode':skill_mode,
        'skill':build_skill_context('initial_scene_mapping') if skill_mode == 'on' else None,
        'procedures':None,'agent_call_timeout_seconds':900,'agent_token_allowance':120000,
        'proposal_contract':{'type':'production_recipe','required_fields':['type','request_digest','recipe'],
            'request_digest':digest(request),'instructions':
                'Author a new recipe list of registered production tool calls. The approved production_api '
                'document gives the exact calling conventions. No input assets permitted. '
                'Only return recipe, not requirements or checks: owner attaches its frozen semantics and actual operation outlets. '
                'Every operation needs operation_id,tool_id,tool_version,requirement_refs,depends_on,parameters. '
                'Use the requirement IDs below; whole recipe must produce exactly seven objects. '
                'Use rigid transforms in compose_scene and the registered tetrahedral sphere generator. '
                'The ball and five layers are free_dynamics, the whole base is static. No prescribed animation.'},
        'requirements':[{'id':r['requirement_id'],'mandatory':r['mandatory'],'subjects':r['subjects']} for r in intent['requirements']],
        'geometry_specification':{'units':'m','up_axis':'y','handedness':'right',
            'base':{'object_id':'base','task_role':'base_support','size':[1,1], 'segments':[20,20],
                'height':0,'rotation_degrees_y':0,'mechanical_role':'cloth','motion_mode':'static'},
            'layers':{'object_ids':['layer_'+str(i) for i in range(1,6)],'task_role':'free_layers',
                'size':[1,1],'segments':[28,28],'heights':[.1,.2,.3,.4,.5],
                'rotations_degrees_y':[15,30,45,60,75],'mechanical_role':'cloth','motion_mode':'free_dynamics'},
            'ball':{'object_id':'ball','task_role':'loading_body','radius':.15,'subdivisions':10,
                'mesh_profile':'spherified-cube-tet4-v1','center':[0,1.75,0],
                'mechanical_role':'elastic_loading_body','motion_mode':'free_dynamics'},
            'patch_regions':'provide named all region with kind all for whole-mesh constraints',
            'rotation_convention':'right-handed +Y; x prime = cos(a)*x + sin(a)*z; z prime = -sin(a)*x + cos(a)*z'},
        'feedback':None}
    production_root = None
    try:
        for attempt in range(1, 4):
            try:
                response = invoke_service_resilient(planner,context,'fresh_recipe_'+str(attempt))
            except ProposalFormatError as exc:
                context['feedback'] = exc.feedback()
                immutable_json(root/('recipe_format_rejection_'+str(attempt)+'.json'), context['feedback'])
                continue
            immutable_json(root/('model_recipe_'+str(attempt)+'.json'), response)
            try:
                proposal = assemble_initial_recipe(request,package,intent,response)
            except (ValueError, KeyError, TypeError) as exc:
                context['feedback'] = {'stage':'recipe_validation','error':str(exc),'previous_recipe':response}
                immutable_json(root/('recipe_validation_'+str(attempt)+'.json'), context['feedback'])
                continue
            policy = dict(load(root/'production_policy.json'), execution_budget=total)
            attempt_root = root/('asset_attempt_'+str(attempt))
            materializer = SceneProduction(attempt_root,request,policy,{},root)
            result = materializer.run(proposal,intent)
            immutable_json(root/('recipe_binding_'+str(attempt)+'.json'),{
                'model_response_sha256':file_digest(root/('model_recipe_'+str(attempt)+'.json')),
                'recipe_unchanged':response['recipe']==proposal['recipe'], 'owner_package_digest':digest(package),
                'assembly':'attach frozen owner semantics and link declared consuming operations; recipe bytes/values unchanged'})
            print(json.dumps({'stage':'assets','attempt':attempt,'status':result['status']},ensure_ascii=False),flush=True)
            if result['status'] == 'PRODUCED':
                production_root = attempt_root
                break
            context['feedback'] = {'stage':'actual_asset_generation','result':result,'previous_recipe':response}
        if production_root is None:
            raise RuntimeError('model recipe did not produce accepted fresh assets within bounded attempts')
        bind(root,production_root,mailbox=False)
        lock_libraries(root)
        instance = load(root/'frozen_instance.json')
        policy = copy.deepcopy(load(root/'construction_policy.linked.json'))
        policy['dependencies'].pop('interactive_preparation',None)
        policy['required_operations'] = {role: [MODE_OPERATION] for role in instance['roles']}
        policy['plan']['execution_budget'] = total
        policy['plan']['repair_policy']['allowed_json_fields'] = {'config':['/objects/{}/mode'.format(i) for i in range(7)]}
        policy['isolation_review'] = ('Isolated-v4 model-only compact context; bounded read-only dynamic tools; '
            'no shell or historical answers; saved account in ephemeral home. '
            + ('Live usage accounting only; no token cutoff. ' if token_mode=='observe_only' else
               'Live usage interrupt and response reserve. ') +
            '8 GiB data/2 TiB V8 virtual allowance, not RSS/tree hard cap. Native execution unchanged.')
        immutable_json(root/'autonomous_construction_policy.json',policy)
        materials = immutable_json(root/'material_contract.json',{'values':physics(),
            'scope':'unchanged pre-production engineering physical inputs; no candidate config/mapping answer'})
        access = {'repository_root':str(ROOT),'file_ids':{
            'bridge_cipc_scene_driver.py':'source','bridge_native_cipc.py':'source','config':'config','driver':'source'},
            'max_file_bytes':256*1024,'max_total_bytes':768*1024}
        docs = [ROOT/'clothbenchagent/capability_graph/adapter_check.py',
                ROOT/'clothbenchagent/capability_graph/operations.py', materials]
        providers = {stage:provider(root,stage,instance['instance_digest'],campaign,access,docs)
                     for stage in ('construction','repair')}
        construction = SceneConstruction(root/'construction',instance,ROOT,policy,skill_mode)
        result = construction.run(providers['construction'],True,providers['repair'])
        summary = {key:result.get(key) for key in ('status','reason','agent_calls','agent_seconds',
            'solver_executions','solver_seconds','repair_attempts','scene_run_dir')}
        summary.update(production_root=str(production_root), fresh_assets=7,
            instance_digest=instance['instance_digest'],proposal_budget=planner.summary(),
            execution_budget=ExecutionBudget(total).summary(),
            authoring='autonomous_model_proposals', candidate_takeover=False,
            skill_mode=skill_mode, token_mode=token_mode)
        immutable_json(root/'result.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')},ensure_ascii=False),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(root/'pipeline_error.json',{'type':type(exc).__name__,'error':str(exc),
            'production_root':str(production_root) if production_root else None,
            'proposal_budget':planner.summary(),'execution_budget':ExecutionBudget(total).summary()})
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True)
    p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build-directory',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    p.add_argument('--skill',choices=('on','off'),default='on')
    p.add_argument('--prior-failed-run',help='Carry failed work costs only; no asset/proposal/output reuse')
    p.add_argument('--total-token-limit',type=int,default=600000)
    p.add_argument('--budget-amendment',help='Explicit user authorization required above the original 600000 total')
    p.add_argument('--token-mode',choices=('enforce','observe_only'),default='enforce')
    args=p.parse_args()
    return run(Path(args.output).resolve(),Path(args.repository).resolve(),Path(args.build_directory).resolve(),args.skill,
        Path(args.prior_failed_run).resolve() if args.prior_failed_run else None,args.total_token_limit,
        Path(args.budget_amendment).resolve() if args.budget_amendment else None,args.token_mode)


if __name__=='__main__':
    sys.exit(main())
