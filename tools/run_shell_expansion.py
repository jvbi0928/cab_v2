"""Bounded real-model shell expansion: fresh recipes, native mapping and checks.

Prepare freezes all three development specifications before any model/solver
work. Run executes each once in serial; terminal failures are never overwritten.
"""
import argparse
import copy
import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json,instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.asset_briefing import mesh_briefing
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_production import SceneProduction,register_production
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.proposal_access import source_inventory
from clothbenchagent.proposal_protocol import ProposalFormatError
from clothbenchagent.provider_service import DEFAULT_SERVICE_RETRY,invoke_service_resilient
from clothbenchagent.capability_graph.operations import MODE_OPERATION
from clothbenchagent.cipc_materials import prepare_material_inputs
from tools.run_msc_from_zero import provider
from tools.run_cipc_gallery_pilot import construction_policy,construction_access,construction_docs
from tools.shell_expansion_protocol import CASES,protocol,analytic_parameters


def code_manifest():
    # Include untracked implementation files as well as committed files.
    paths=list((ROOT/'clothbenchagent').rglob('*.py'))
    paths += [ROOT/'tools'/p for p in ('run_shell_expansion.py','shell_expansion_protocol.py',
        'run_msc_from_zero.py','run_cipc_gallery_pilot.py','gallery_extended_specs.py','archive_shell_expansion_sources.py')]
    paths += [ROOT/'docs'/p for p in ('construction_proposal_api.md','cipc_shell_bridge_api.md','production_recipe_api.md')]
    return {p.relative_to(ROOT).as_posix():file_digest(p) for p in sorted(paths)}


def prepare(root, repository, build):
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected batch root required')
    root.relative_to(ROOT)
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('exactly one configured JGSL binary required')
    if shutil.disk_usage(ROOT).free < 8*1024**3: raise ValueError('at least 8 GiB disk reserve required before batch')
    root.mkdir(parents=True)
    frozen={}
    for case in CASES:
        folder=root/'protocols'/case; folder.mkdir(parents=True)
        spec,request,package,intent=protocol(case,root.name+'_'+case)
        for name,value in (('specification.json',spec),('request.json',request),('owner_package.json',package),('owner_intent.json',intent)):
            path=immutable_json(folder/name,value); frozen[path.relative_to(root).as_posix()]=file_digest(path)
    record={'schema_version':'shell-expansion-batch-v1','root':str(root),'cases':list(CASES),
        'repository':str(repository),'build_directory':str(build),'binary_sha256':file_digest(binaries[0]),
        'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'source_files':code_manifest(),'protocol_files':frozen,'skill_mode':'off','token_mode':'enforce',
        'tokens_per_case':600000,'user_message':'可以',
        'approved_context':'Expand three different-mechanism CIPC development scenes after bounded MSC fault injection.',
        'scientific_signoff':False,'owner_prepared_protocol':True,'natural_language_compiler_test':False,
        'candidate_takeover_allowed':False,'fresh_assets_required':True,
        'scope':'Exposed engineering development, not held-out benchmark or a measured success-rate experiment.'}
    immutable_json(root/'batch_plan.json',record)
    from tools.archive_shell_expansion_sources import archive
    archive(root)
    return record


def verify_plan(root):
    plan=load(root/'batch_plan.json')
    if plan['root']!=str(root) or plan['cases']!=list(CASES): raise ValueError('batch identity changed')
    if plan['source_files']!=code_manifest(): raise ValueError('code changed since batch freeze; retain prior work and version the batch')
    for relative,sha in plan['protocol_files'].items():
        if file_digest(root/relative)!=sha: raise ValueError('frozen protocol changed')
    binaries=list(Path(plan['build_directory']).glob('JGSL*.so'))
    if len(binaries)!=1 or file_digest(binaries[0])!=plan['binary_sha256']: raise ValueError('configured native binary changed')
    return plan


def audit_generated(spec, production, result):
    """Actual asset geometry, not producer declarations or renderer appearance."""
    from clothbenchagent.scene_verifier.analytic_surface import errors
    from tools.shell_expansion_protocol import cloth_reference
    by_id=result['assets']
    if set(by_id)!={o['object_id'] for o in spec['objects']}: raise ValueError('generated object inventory differs')
    audit=[]
    for obj in spec['objects']:
        asset=by_id[obj['object_id']]
        mesh=read_mesh(production/asset['path'],asset['format_profile'])
        if mesh['sha256']!=asset['sha256']: raise ValueError('generated asset changed')
        if obj['kind']=='cloth':
            ref=cloth_reference(obj)
            if len(mesh['vertices'])!=len(ref['vertices']) or mesh['faces']!=ref['faces']:
                raise ValueError('fresh cloth topology differs from independent grid specification')
            residual=max(sum((a-b)**2 for a,b in zip(v,w))**.5 for v,w in zip(mesh['vertices'],ref['vertices']))
            if residual>1e-6: raise ValueError('fresh cloth geometry differs')
            measured={'maximum_material_vertex_error_m':residual}
        else:
            measured=errors(mesh['vertices'],analytic_parameters(obj))
            if not measured['vertex_count_matches'] or max(measured['maximum_surface_vertex_error'],measured['maximum_local_extent_error'])>1e-6:
                raise ValueError('fresh obstacle differs from independent analytic specification')
        audit.append({'object_id':obj['object_id'],'sha256':asset['sha256'],'measured':measured})
    return audit


def run_case(batch, case):
    plan=verify_plan(batch)
    if case not in plan['cases']: raise ValueError('case outside frozen denominator')
    root=batch/'runs'/case
    if root.exists(): raise ValueError('case already attempted; no implicit retry or overwrite')
    spec,request,package,intent=[load(batch/'protocols'/case/name) for name in
        ('specification.json','request.json','owner_package.json','owner_intent.json')]
    if shutil.disk_usage(ROOT).free<spec['minimum_free_disk_bytes']: raise ValueError('insufficient disk reserve; no model launched')
    root.mkdir(parents=True)
    for name,value in (('specification.json',spec),('request.json',request),('owner_package.json',package),('owner_intent.json',intent),
                       ('material_contract.json',spec['material']),('asset_registry.json',{})):
        immutable_json(root/name,value)
    total={'schema_version':'execution-budget-v1','root':str(root/'execution_budget'),'task_id':root.name,
        'limits':{'production_runs':2,'solver_runs':9,'proposal_calls':8,'tool_calls':24,'tokens':plan['tokens_per_case'],'active_seconds':12000}}
    campaign={'root':str(root/'proposal_budget'),'campaign_id':root.name,'skill_mode':'off',
        'limits':{'max_calls':8,'max_seconds':4500,'max_tokens':plan['tokens_per_case']},'execution_budget':total,
        'service_retry':copy.deepcopy(DEFAULT_SERVICE_RETRY)}
    from clothbenchagent.stage_token_allocation import development_policy
    campaign['token_allocation']=development_policy(plan['tokens_per_case'])
    immutable_json(root/'authority.json',{'schema_version':'shell-expansion-case-v1','case_id':case,
        'batch_plan_sha256':file_digest(batch/'batch_plan.json'),'execution_budget':total,'campaign':campaign,
        'no_external_mesh_inputs':True,'owner_frozen_checks':True,'candidate_takeover':False,'skill_mode':'off',
        'model':'gpt-5.6-sol','reasoning_effort':'xhigh','formal_ready':False})
    access={'repository_root':str(ROOT),'file_ids':{'production_api':'source'},'max_file_bytes':128*1024,'max_total_bytes':128*1024}
    planner=provider(root,'production',digest(request),campaign,access,[],200000)
    production=None
    try:
        prepare_material_inputs(Path(plan['repository']),root,spec['material'])
        context={'task_type':'initial_production_recipe','request':request,'repository_root':str(ROOT),
            'source_inventory':source_inventory({'production_api':{'path':str(ROOT/'docs/production_recipe_api.md'),'category':'source'}}),
            'skill_mode':'off','skill':None,'procedures':None,'agent_call_timeout_seconds':900,'agent_token_allowance':200000,
            'proposal_contract':{'type':'production_recipe','required_fields':['type','request_digest','recipe'],
                'request_digest':digest(request),'instructions':
                'Author a NEW registered recipe, with exact operation fields from production_api. No assets may be imported. '
                'Return recipe only; owner attaches frozen checks, not candidate answers. Produce exactly the objects in the supplied '
                'specification; object_id and task_role both equal their declared object_id. Cloth has representation shell, '
                'mechanical_role cloth. Obstacles have representation rigid_surface, mechanical_role static_contact_obstacle. '
                'Preserve each declared motion_mode. Use create_cloth_patch and create_contact_body (rounded_box uses version 1.3), '
                'compose_scene with the supplied local-to-world matrix and validate_and_export. '
                'Every operation needs operation_id/tool_id/tool_version/requirement_refs/depends_on/parameters. '
                'Use the supplied requirement IDs across the consuming creation/layout/export operations. '
                'Regions may be empty: native point constraints are downstream, not extra support geometry. No animation.'},
            'requirements':[{'id':r['requirement_id'],'mandatory':True,'subjects':r['subjects']} for r in intent['requirements']],
            'geometry_specification':spec,'feedback':None}
        for attempt in range(1,4):
            try:
                response=invoke_service_resilient(planner,context,'fresh_recipe_'+str(attempt))
            except ProposalFormatError as exc:
                context['feedback']=exc.feedback()
                immutable_json(root/('recipe_format_rejection_'+str(attempt)+'.json'),context['feedback']); continue
            immutable_json(root/('model_recipe_'+str(attempt)+'.json'),response)
            try:
                proposal=assemble_initial_recipe(request,package,intent,response)
            except (ValueError,KeyError,TypeError) as exc:
                context['feedback']={'stage':'recipe_validation','error':str(exc),'previous_recipe':response}
                immutable_json(root/('recipe_validation_'+str(attempt)+'.json'),context['feedback']); continue
            policy={'blender':'/usr/local/bin/blender','blender_version':'Blender 4.5.4 LTS','preview_fps':50,
                'allowed_asset_ids':[],'execution_budget':total,'budgets':{'max_tool_calls':6,'max_wall_seconds':180,
                    'max_memory_bytes':8*1024**3,'max_disk_bytes':128*1024**2,'max_outputs':40,
                    'max_asset_repairs':0,'max_retries':0,'max_agent_calls':0,'max_agent_tokens':0}}
            path=root/('asset_attempt_'+str(attempt))
            result=SceneProduction(path,request,policy,{},root).run(proposal,intent)
            immutable_json(root/('recipe_binding_'+str(attempt)+'.json'),{'recipe_unchanged':response['recipe']==proposal['recipe'],
                'response_sha256':file_digest(root/('model_recipe_'+str(attempt)+'.json')),'owner_package_digest':digest(package)})
            print(json.dumps({'case':case,'stage':'production','attempt':attempt,'status':result['status']}),flush=True)
            if result['status']=='PRODUCED':
                geometry=audit_generated(spec,path,result)
                immutable_json(root/'asset_geometry_audit.json',geometry)
                production=path; break
            context['feedback']={'stage':'asset_generation','result':result,'previous_recipe':response}
        if production is None: raise RuntimeError('fresh asset generation did not succeed within the shared limits')
        submitted=load(production/'scene_package.draft.json'); submitted['definition_status']='confirmed'
        confirmation={'author':'engineering owner under approved scope, not independent paper sign-off',
            'confirmed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'package_digest':digest(submitted)}
        record=register_production(production,root/'registry',confirmation)
        instance=instantiate_task(record,{},production); immutable_json(root/'frozen_instance.json',instance)
        immutable_json(root/'public_asset_briefing.json',[mesh_briefing(production/a['path'],a['sha256'],a['format_profile'],'m','world')
            for a in instance['assets'] if a['visibility']=='construction'])
        policy=construction_policy(root,production,instance,Path(plan['repository']),Path(plan['build_directory']),total,case,spec['material'])
        policy['required_operations']={role:[MODE_OPERATION] for role in instance['roles']}
        policy['plan']['repair_policy']['allowed_json_fields']={'config':[
            '/objects/{}/{}'.format(i,field) for i in range(len(spec['objects'])) for field in ('mode','constraint_boxes')]}
        policy['plan']['execution_environment'].update(resolution='cloth: 6561 vertices / 12800 triangles; static obstacles separately declared',
            stopping_criteria='loaded=0, probe=5, formal=60; dt=0.02; no outcome-dependent horizon extension')
        for stage,setting in policy['plan']['stages'].items():
            setting['argv']+=['--formal-steps','60','--output-limit-mib','1024']
            setting['timeout_seconds']={'loaded':120,'probe':600,'formal':2400}[stage]
        immutable_json(root/'construction_policy.json',policy)
        providers={stage:provider(root,stage,instance['instance_digest'],campaign,construction_access(),construction_docs(root))
            for stage in ('construction','repair')}
        result=SceneConstruction(root/'construction',instance,ROOT,policy,'off').run(providers['construction'],True,providers['repair'])
        verify_plan(batch)
        summary={k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds','solver_executions','solver_seconds','repair_attempts','scene_run_dir')}
        summary.update(case_id=case,production_root=str(production),fresh_assets=len(instance['assets']),formal_ready=False,
            owner_prepared_protocol=True,natural_language_compiler_test=False,candidate_takeover=False,skill_mode='off',
            proposal_budget=planner.summary(),execution_budget=ExecutionBudget(total).summary())
        immutable_json(root/'result.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')}),flush=True)
        return summary
    except Exception as exc:
        error={'status':'ERROR','type':type(exc).__name__,'error':str(exc),'case_id':case,
            'production_root':str(production) if production else None,'proposal_budget':planner.summary(),'execution_budget':ExecutionBudget(total).summary()}
        immutable_json(root/'pipeline_error.json',error)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','run'))
    parser.add_argument('--root',required=True)
    parser.add_argument('--case',choices=CASES)
    parser.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    parser.add_argument('--build-directory',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args(); root=Path(args.root).absolute()
    if args.action=='prepare':
        prepare(root,Path(args.repository).absolute(),Path(args.build_directory).absolute()); return 0
    if not args.execute: parser.error('--execute required for real model/native work')
    cases=[args.case] if args.case else list(CASES)
    failures=[]
    for case in cases:
        try:
            result=run_case(root,case)
            if result['status']!='ACCEPTED': failures.append(case)
        except Exception as exc:
            print(json.dumps({'case':case,'status':'ERROR','error':type(exc).__name__+': '+str(exc)}),flush=True)
            failures.append(case)
    return 1 if failures else 0


if __name__=='__main__': sys.exit(main())
