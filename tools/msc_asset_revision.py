"""Actual MSC asset-domain failure -> new production version -> native rebuild.

Initial bad recipe: explicitly planted variant of a retained recipe, NOT a new
autonomous recipe. All exports, model repairs/builds and native results real.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_revision import AssetRevisionWorkflow,diagnose,tree_hashes
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined
from clothbenchagent.scene_production import SceneProduction
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.shared_proposal_budget import SharedProposalCommand
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.provider_service import DEFAULT_SERVICE_RETRY
from clothbenchagent.capability_graph.operations import MODE_OPERATION
from tools.prepare_msc_closed_loop import prepare,bind,lock_libraries,physics
from tools.run_msc_from_zero import provider
from tools.report_msc_reliability import token_usage

BASELINE=ROOT/'output/msc_interface_repair_20260929_r01/fresh_01'
REPOSITORY=Path('/home/gts/benchmark/projects/Codim-IPC-main')
BUILD=ROOT/'output/cipc_native_20260924_CQ3UqC/build'


def roles():
    return {'base_support':['base'],'free_layers':['layer_'+str(i) for i in range(1,6)],'loading_body':['ball']}


def next_version(version):
    parts=version.split('.')
    if len(parts)!=3 or any(not p.isdigit() for p in parts): raise ValueError('three-number semantic version required')
    parts[2]=str(int(parts[2])+1)
    return '.'.join(parts)


def configure(root,production,total):
    if not (root/'registration_path.json').exists():
        bind(root,production,mailbox=False)
        lock_libraries(root)
    instance=load(root/'frozen_instance.json')
    policy=copy.deepcopy(load(root/'construction_policy.linked.json'))
    policy['dependencies'].pop('interactive_preparation',None)
    policy['required_operations']={role:[MODE_OPERATION] for role in instance['roles']}
    policy['plan']['execution_budget']=total
    policy['plan']['repair_policy']['allowed_json_fields']={'config':['/objects/{}/mode'.format(i) for i in range(7)]}
    policy['isolation_review']='Existing isolated real-model bounded-read adapter; original physical/check protocol unchanged.'
    immutable_json(root/'autonomous_construction_policy.json',policy)
    immutable_json(root/'material_contract.json',{'values':physics(),'scope':'unchanged owner physical inputs; no authored candidate answer'})
    return instance,policy


def model(root,stage,identity,campaign):
    path=root/(stage+'_command.json')
    if path.exists(): return SharedProposalCommand(path,root/'unused',ROOT,campaign['limits']['max_seconds'])
    if stage=='production':
        access={'repository_root':str(ROOT),'file_ids':{'production_api':'source'},'max_file_bytes':128*1024,'max_total_bytes':128*1024}
        docs=[ROOT/'docs/production_recipe_api.md']
    else:
        access={'repository_root':str(ROOT),'file_ids':{'bridge_cipc_scene_driver.py':'source',
            'bridge_native_cipc.py':'source','config':'config','driver':'source'},
            'max_file_bytes':256*1024,'max_total_bytes':768*1024}
        docs=[ROOT/'clothbenchagent/capability_graph/adapter_check.py',
            ROOT/'clothbenchagent/capability_graph/operations.py',root/'material_contract.json']
    return provider(root,stage,identity,campaign,access,docs)


def recovery_admission(predecessor):
    """Read-only precondition, not an asset diagnosis or repair authorization.

    An absent native run is a normal outcome of construction failure. Keep its
    actual terminal reason; never manufacture a geometry failure from it. The
    strict native/source evidence diagnosis still runs after this gate passes.
    """
    predecessor=Path(predecessor).absolute()
    result_path=confined(predecessor,'result.json',must_exist=False)
    admission={'eligible':False,'predecessor_root':str(predecessor)}
    if not result_path.exists():
        return dict(admission,code='MISSING_CONSTRUCTION_RESULT',
            reason='asset revision not started: construction has no terminal result')
    result=load(result_path)
    if not isinstance(result,dict) or not isinstance(result.get('status'),str) or not isinstance(result.get('reason'),str):
        raise ValueError('invalid construction terminal result; asset revision not authorized')
    admission.update(predecessor_status=result['status'],predecessor_reason=result['reason'],
        reported_solver_executions=result.get('solver_executions'),
        result_path=str(result_path),result_sha256=file_digest(result_path))
    if result['status']!='FAIL':
        return dict(admission,code='CONSTRUCTION_NOT_NATIVE_FAILURE',
            reason='asset revision not started: predecessor {}: {}'.format(result['status'],result['reason']))
    scene=predecessor/'construction/scene_run'
    card_path=confined(predecessor,'construction/scene_run/run_card.json',must_exist=False)
    if not card_path.exists():
        return dict(admission,code='MISSING_NATIVE_RESULT',
            reason='asset revision not started: FAIL has no completed native run card; '+result['reason'])
    card=load(card_path)
    if (not isinstance(card,dict) or result.get('scene_run_dir')!=str(scene) or
            result.get('instance_digest')!=card.get('instance_digest') or
            result['status']!=card.get('status') or result['reason']!=card.get('reason') or
            result.get('solver_executions')!=card.get('solver_executions') or
            ('scene_result' in result and result['scene_result']!=card)):
        raise ValueError('construction terminal and native run card disagree; asset revision not authorized')
    admission.update(native_stage=card.get('stage'),run_card_path=str(card_path),run_card_sha256=file_digest(card_path))
    if card.get('stage')!='loaded':
        return dict(admission,code='NOT_LOADED_FAILURE',
            reason='asset revision not started: only a completed loaded-stage FAIL can enter v1 asset diagnosis')
    if type(card.get('solver_executions')) is not int or card['solver_executions']<1:
        raise ValueError('loaded failure without native execution; asset revision not authorized')
    return dict(admission,eligible=True,code='REQUIRES_ASSET_DIAGNOSIS',
        reason='completed loaded-stage failure; strict native/source diagnosis still required')


def blocked_recovery_report(predecessor,admission):
    """Retain original failure and incomplete usage without allowing more work.

    Provider details are diagnostic only, never asset-revision authority. Bad or
    missing diagnostics must not hide the construction failure either.
    """
    predecessor=Path(predecessor).absolute()
    report={'status':'NOT_ELIGIBLE','reason':admission['reason'],
        'admission':admission,'asset_revision_started':False,'provider_failures':[]}
    try:
        usage=token_usage(predecessor)
        if not usage['calls']:
            usage=dict(usage,complete=False,basis='no provider call records available; absence is not a confirmed zero cost')
        report['model_usage']=dict(usage,observed_total_tokens=usage['total_tokens'],
            confirmed_total_tokens=usage['total_tokens'] if usage['complete'] else None)
    except (ValueError,TypeError,KeyError,AttributeError,OSError) as exc:
        report['model_usage']={'complete':False,'confirmed_total_tokens':None,
            'observed_total_tokens':None,'diagnostic_error':str(exc)}
        return report
    for call in usage['calls']:
        try:
            relative='{}_ledger/{}/output/codex_usage_audit.json'.format(call['stage'],call['call'])
            path=confined(predecessor,relative,must_exist=False)
            if not path.exists(): continue
            audit=load(path,max_bytes=1024*1024)
            terminal=audit.get('terminal') or {}
            error=terminal.get('error') or {}
            if terminal.get('status')!='failed': continue
            events=confined(predecessor,str(Path(relative).parent/'codex_events.jsonl'))
            if file_digest(events)!=audit.get('events_sha256'):
                raise ValueError('provider diagnostic event stream changed')
            report['provider_failures'].append({'stage':call['stage'],'call':call['call'],
                'status':terminal['status'],'code':error.get('codexErrorInfo'),
                'message':error.get('message'),'source':str(path),'source_sha256':file_digest(path),
                'events_sha256':audit['events_sha256'],
                'scope':'recorded provider terminal, event stream hash verified; not asset-fault evidence'})
        except (ValueError,TypeError,KeyError,AttributeError,OSError) as exc:
            report.setdefault('diagnostic_errors',[]).append({'stage':call['stage'],'call':call['call'],'error':str(exc)})
    return report


def recover_existing(predecessor,root,approval):
    """Local entry adapter; eligibility check performs no generation/model call."""
    predecessor,root=Path(predecessor).absolute(),Path(root).absolute()
    admission=recovery_admission(predecessor)
    if not admission['eligible']:
        return blocked_recovery_report(predecessor,admission)
    scene=predecessor/'construction/scene_run'
    route=diagnose(scene,roles())
    if not route['eligible']: return {'status':'NOT_ELIGIBLE','reason':route['reason']}
    old=load(predecessor/'frozen_instance.json')
    plan=load(scene/'execution_plan.json')
    campaign=load(predecessor/'construction_command.json')['campaign']
    previous=load(Path(plan['production_binding']['root'])/'proposal.json')
    # All cloth tessellation coordinates are equally eligible, not just the fault.
    allowed=['/recipe/{}/parameters/segments/{}'.format(i,axis)
        for i,op in enumerate(previous['recipe']) if op['tool_id']=='create_cloth_patch' for axis in range(2)]
    constraints=load(predecessor/'asset_generation_plan.json')
    if not root.exists():
        authority={'schema_version':'asset-revision-v1','scene_root':str(scene),'repository_root':str(ROOT),
            'role_assets':roles(),'component_manifest':'loaded_components.json',
            'new_package_version':next_version(old['package_version']),'allowed_recipe_fields':allowed,
            'original_constraints':constraints,'skill_mode':campaign['skill_mode'],
            'parent_campaign':campaign,'execution_budget':plan['execution_budget'],
            'revision_budget_root':str(Path(plan['execution_budget']['root'])/'asset_revision_budget'),
            'approval':approval}
        workflow=AssetRevisionWorkflow(root,authority)
    else:
        workflow=AssetRevisionWorkflow(root)
    def binder(folder,production,remaining):
        immutable_json(folder/'experiment_plan.json',load(predecessor/'experiment_plan.json'))
        return configure(folder,production,plan['execution_budget'])
    return workflow.run(lambda folder,campaign,identity:model(folder,'production',identity,campaign),
        binder,lambda folder,campaign,identity:model(folder,'construction',identity,campaign))


def run(root,skill='on'):
    if root.exists(): raise ValueError('new trial directory required; old failures must not be overwritten')
    root.mkdir(parents=True)
    baseline_result=load(BASELINE/'result.json')
    old_production=Path(baseline_result['production_root'])
    retained=load(old_production/'proposal.json')
    initial=root/'initial'
    prepare(initial,REPOSITORY,BUILD,'generated',author_recipe=False)
    request,package,intent=[load(initial/n) for n in ('request.json','owner_package.json','owner_intent.json')]
    recipe=copy.deepcopy(retained['recipe'])
    base_index=next(i for i,op in enumerate(recipe) if op['parameters'].get('object_id')=='base')
    if recipe[base_index]['parameters']['segments']!=[20,20]: raise ValueError('retained source is not declared 20 by 20 base')
    recipe[base_index]['parameters']['segments']=[8,48]
    response={'type':'production_recipe','request_digest':digest(request),'recipe':recipe}
    proposal=assemble_initial_recipe(request,package,intent,response)
    total={'schema_version':'execution-budget-v1','root':str(root/'execution_budget'),
        'task_id':root.name,'token_mode':'observe_only','limits':{'production_runs':2,'solver_runs':7,
            'proposal_calls':8,'tool_calls':18,'tokens':600000,'active_seconds':12000}}
    campaign={'root':str(root/'proposal_budget'),'campaign_id':root.name,'skill_mode':skill,
        'token_mode':'observe_only','limits':{'max_calls':8,'max_seconds':3600,'max_tokens':600000},'execution_budget':total,
        'service_retry':copy.deepcopy(DEFAULT_SERVICE_RETRY)}
    immutable_json(root/'protocol.json',{'schema_version':'msc-asset-revision-test-v1',
        'scope':'real asset-recovery pilot; owner-planted initial recipe, not blind or fresh autonomous recipe evaluation',
        'user_direction':'Explicit user continuation for a new MSC asset-recovery trial; external preregistration records this trial approval and scope.',
        'token_authority':'prior instruction to complete real workflow and report tokens; observe-only, other bounds remain',
        'baseline_root':str(BASELINE),'retained_recipe_sha256':file_digest(old_production/'proposal.json'),
        'baseline_files':tree_hashes(old_production),'initial_fault':{'object_id':'base','before':[20,20],'after':[8,48],
            'reason':'same 441 vertices, one component and bounds; different real material discretization/topology'},
        'model':'gpt-5.6-sol','reasoning_effort':'xhigh','skill_mode':skill,'execution_budget':total,'campaign':campaign,
        'expected_initial_failure':'loaded_complete_reference_geometry','expected_terminal':'ACCEPTED',
        'formal_steps':60,'mandatory_checks':51,'thresholds_changed':False,
        'controller_sha256':file_digest(ROOT/'clothbenchagent/asset_revision.py'),'harness_sha256':file_digest(__file__)})
    policy=dict(load(initial/'production_policy.json'),execution_budget=total)
    try:
        produced=SceneProduction(initial/'production',request,policy,{},initial).run(proposal,intent)
        immutable_json(root/'initial_production_summary.json',{'status':produced['status'],
            'intent':produced['intent_audit'],'source':'owner-planted variant, all seven meshes newly generated'})
        if produced['status']!='PRODUCED': raise ValueError('initial production did not reach declared coarse-audit condition')
        instance,build_policy=configure(initial,initial/'production',total)
        command=model(initial,'construction',instance['instance_digest'],campaign)
        initial_result=SceneConstruction(initial/'construction',instance,ROOT,build_policy,skill).run(command,True,None)
        immutable_json(initial/'result.json',initial_result)
        print(json.dumps({'phase':'initial_native','status':initial_result['status'],
            'reason':initial_result['reason'],'solver_executions':initial_result['solver_executions']}),flush=True)
        revision=recover_existing(initial,root/'revision_1',{'author':'Codex execution owner under explicit user continuation',
            'scope':'same requirements, new asset version, shared remaining budgets; no scientific author approval claimed'})
        if revision['status']=='NOT_ELIGIBLE':
            revision=dict(revision,execution_budget=ExecutionBudget(total).summary())
        immutable_json(root/'result.json',revision)
        print(json.dumps({'phase':'asset_revision','status':revision['status'],'reason':revision['reason'],
            'provider_failures':[{k:row[k] for k in ('stage','call','code','message')}
                for row in revision.get('provider_failures',[])],
            'model_usage':{k:revision['model_usage'].get(k) for k in ('complete','observed_total_tokens','confirmed_total_tokens')}
                if 'model_usage' in revision else None},ensure_ascii=False),flush=True)
        return 0 if revision['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(root/'pipeline_error.json',{'type':type(exc).__name__,'error':str(exc),
            'execution_budget':ExecutionBudget(total).summary(),
            'initial_model_usage':token_usage(initial),'revision_model_usage':token_usage(root/'revision_1')})
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    parser.add_argument('--skill',choices=('on','off'),default='on')
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute: parser.error('actual model, Blender and native execution requires --execute')
    sys.exit(run(Path(args.output).resolve(),args.skill))
