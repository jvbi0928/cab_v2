"""Source-bound engineering gallery: real fresh assets, native physics, checks.

Not autonomous Agent trials; never reuse development-exposed scenes as holdout.
Each invocation creates a new immutable attempt. The original candidate list
and historical experiment records are not rewritten.
"""
import argparse
import copy
import csv
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json,validate_scene_package
from clothbenchagent.contracts.strict_io import load,loads
from clothbenchagent.native_cipc import snapshot_rows,validate_snapshot_clock
from clothbenchagent.scene_verifier.predicates import evaluate_predicate,EvidenceUnavailable,PredicateUnsupported,validate_check
from clothbenchagent.scene_production import SceneProduction
from clothbenchagent.production_planner import assemble_initial_recipe
from tools.run_cipc_gallery_pilot import material
from tools.study_cipc_materials import metric_setup,shape_metrics

REGISTRY=ROOT/'output/experiment_handoff_20261008/source/experiment_execution_20261008/registry/scenario_candidates.csv'
REPO=Path('/home/gts/benchmark/projects/Codim-IPC-main')
BUILD=ROOT/'output/s04_native_release_fix_20261009_001/build'


def candidates():
    with REGISTRY.open(encoding='utf-8-sig',newline='') as stream:
        return {row['candidate_id']:row for row in csv.DictReader(stream)}


def identity(translation=(0,0,0)):
    return [[1,0,0,translation[0]],[0,1,0,translation[1]],[0,0,1,translation[2]],[0,0,0,1]]


def specifications(cid,n=80):
    if type(n) is not int or n not in (20,80): raise ValueError('bounded 20/80 development resolutions required')
    cloth={'object_id':'cloth','kind':'cloth','shape':'rectangle','size':[1.,1.],'segments':[n,n],
        'matrix':identity((0,1.,0)),'mode':'free_dynamics'}
    if cid=='S05':
        bodies=[{'object_id':'sphere','kind':'rigid_surface','shape':'sphere','radius':.25,
            'segments':64,'rings':32,'matrix':identity((0,.5,0)),'mode':'static'}]
    elif cid=='S06':
        # Producer's cylinder axis is local Y; rotate it into world Z.
        bodies=[{'object_id':'cylinder','kind':'rigid_surface','shape':'cylinder','radius':.20,'height':1.20,
            'segments':80,'matrix':[[1,0,0,0],[0,0,-1,.5],[0,1,0,0],[0,0,0,1]],'mode':'static'}]
    elif cid=='S07':
        bodies=[{'object_id':name,'kind':'rigid_surface','shape':'rounded_box','size':[.24,.20,1.20],
            'rounding_radius':.04,'rounding_segments':6,'mesh_profile':'rounded-box-surface-v1',
            'matrix':identity((x,.5,0)),'mode':'static'} for name,x in (('left_support',-.28),('right_support',.28))]
    elif cid=='S08':
        # 17.5 cm rest-plan overhang per side; this is not a guarantee of the
        # final projected silhouette after stretching and draping.
        bodies=[{'object_id':'table','kind':'rigid_surface','shape':'rounded_box',
            'size':[.65,.12,.65],'rounding_radius':.04,'rounding_segments':6,
            'mesh_profile':'rounded-box-surface-v1','matrix':identity((0,.5,0)),'mode':'static'}]
    elif cid=='S17':
        from tools.gallery_volume import msc_specification
        return msc_specification(n,candidates()[cid]['name'])
    elif cid=='S18':
        from tools.gallery_body_motion import indenter_specification
        return indenter_specification(n,candidates()[cid]['name'],material())
    elif cid in ('S21','S22'):
        from tools.gallery_garment_specs import specification
        return specification(cid,n,candidates()[cid]['name'],material())
    elif cid=='S23':
        from tools.gallery_arm_spec import specification
        return specification(n,candidates()[cid]['name'],material())
    else:
        from tools.gallery_extended_specs import specification
        return specification(cid,n,material(),candidates()[cid]['name'])
    mat=material()
    if cid=='S07': mat['mu']=.5
    return {'candidate_id':cid,'name':candidates()[cid]['name'],'segments':n,'dt':.02,'steps':60,'duration':1.2,
        'objects':[cloth]+bodies,'contact_pairs':[['cloth',b['object_id']] for b in bodies],
        'physical_scope':'Static triangulated rigid obstacles, fully Dirichlet constrained; cloth is a free dynamic shell.',
        'limits':{'solver_seconds':1200,'address_space_bytes':8*1024**3,'output_bytes':1024**3},
        'material':mat,'retained_support_window':[1.,1.2] if cid=='S07' else None}


def protocol(spec,request_id):
    cid=spec['candidate_id']; source=cid.lower()+'_prospective_gallery_20261009'
    description=candidates()[cid]['natural_language_template']
    text=description+' Engineering parameters frozen before production: '+json.dumps(spec,ensure_ascii=False,sort_keys=True)
    request={'schema_version':'production-request-v1','request_id':request_id,'original_text':text,
        'units':'m-s-kg','up_axis':'y','handedness':'right','source_refs':[source]}
    roles={o['object_id']:{'count':1,'mode':o['mode'],'representations':[o['kind']],'source_refs':[source]} for o in spec['objects']}
    checks=[]
    def check(cid,predicate,stage,subjects,params,evidence,version='1.0'):
        checks.append({'check_id':cid,'requirement_refs':['scene_contract'],'predicate_id':predicate,
            'predicate_version':version,'subjects':subjects,'stage':stage,'phase_ref':stage,'parameters':params,
            'evidence_requirements':evidence,'mandatory':True,'dependencies':[],'source_refs':[source]})
    for stage in ('loaded','probe','formal'):
        check(stage+'_inventory','object.inventory',stage,list(roles),{},['object_state'])
        check(stage+'_finite','numerical.finite_state',stage,list(roles),
            {'fields':['position','velocity','mass','body_force']},['numerical_state'])
        for obj in spec['objects']:
            oid=obj['object_id']
            if obj['mode']=='dynamic_constraint':
                from clothbenchagent.production_blender import cloth as cloth_geometry
                from clothbenchagent.cipc_shell_driver import selected_regions
                points,_=cloth_geometry(obj); matrix=obj['matrix']
                world=[[sum(matrix[k][j]*v[j] for j in range(3))+matrix[k][3] for k in range(3)] for v in points]
                ids=sorted(v for region in selected_regions(world,obj['constraint_boxes']) for v in region)
                check(stage+'_'+oid+'_constraints','boundary.selection',stage,[oid],
                    {'vertex_ids':ids,'constraint_type':'dirichlet'},['constraint'])
            else:
                check(stage+'_'+oid+'_constraints','boundary.component_selection',stage,[oid],
                    {'selection':'all' if obj['mode'] in ('static','prescribed') else 'none','constraint_type':'dirichlet'},['constraint','vertex_positions'])
            if obj['mode']=='static' and stage!='loaded':
                check(stage+'_'+oid+'_stationary','boundary.component_stationary',stage,[oid],
                    {'tolerance':1e-10,'unit':'m'},['vertex_positions'])
    for obj in spec['objects']:
        check('loaded_'+obj['object_id']+'_mesh','geometry.mesh_validity','loaded',[obj['object_id']],
            {'representation':'shell' if obj['kind']=='cloth' else 'tet' if obj['kind']=='deformable' else obj['kind'],'unit':'m'},['vertex_positions','mesh_topology'])
    check('formal_fall','motion.displacement','formal',spec.get('fall_subjects',['cloth']),{'axis':'y','sign':-1,'minimum':.001,'maximum':2.,
        'unit':'m','reduction':'excursion','center_definition':'bbox_center'},['position'])
    for a,b in spec['contact_pairs']+spec.get('observe_only_pairs',[]):
        pairs=[[{'role':a,'index':0},{'role':b,'index':0}]]
        if [a,b] in spec['contact_pairs']:
            check('formal_contact_'+a+'_'+b,'interaction.contact_occurrence','formal',[a,b],
                {'metric':'ipc_final_constraint_count','threshold':0,'scope':'sampled','pairs':pairs},['contact'],'1.1')
        check('formal_pair_coverage_'+a+'_'+b,'evidence.pair_coverage','formal',[a,b],
            {'pairs':pairs,'metric':'ipc_final_constraint_count'},['contact'])
        if spec.get('retained_support_window') and [a,b] in spec['contact_pairs']:
            check('formal_retained_support_'+a+'_'+b,'interaction.contact_fraction','formal',[a,b],
                {'metric':'ipc_final_constraint_count','threshold':0,'scope':'sampled','pairs':pairs,
                    'minimum_fraction':.95,'interpolation':'previous'},['contact'],'1.1')
            checks[-1]['phase_ref']='retained_support'
    package={'schema_version':'1.0','package_id':cid.lower()+'_native_gallery','package_version':'0.1.0','definition_status':'draft',
        'notes':'Owner-authored engineering gallery. Not an autonomous or held-out/confirmatory result.',
        'sources':{source:{'kind':'development_protocol','visibility':'construction','description':description,
            'tolerance_basis':'Geometry export allowance 1e-6 m; static constraint drift 1e-10 m; 1 mm motion witness, not trajectory accuracy.'}},
        'parameters':{},'roles':roles,'requirements':[{'requirement_id':'scene_contract','mandatory':True,'source_refs':[source]}],
        'phases':{stage:{'stage':stage,'start':start,'end':end,'time_unit':'s','max_sample_gap':.020000000001,
            'time_tolerance':1e-12,'dependencies':[],'source_refs':[source]} for stage,start,end in
            (('loaded',0.,0.),('probe',0.,.1),('formal',.02,spec['duration']))},'checks':checks,
        'assets':[],'references':[],'metrics':[],'access':{'cohort':'shared_task','construction_asset_ids':[]},
        'budgets':{'max_repair_attempts':3,'max_solver_executions':1,'max_solver_seconds':spec['limits']['solver_seconds'],
            'max_agent_calls':1,'max_agent_seconds':1}}
    if spec.get('retained_support_window'):
        package['phases']['retained_support']=dict(package['phases']['formal'],
            start=spec['retained_support_window'][0],end=spec['retained_support_window'][1])
    review=validate_scene_package(package)
    if not review['definition_valid']: raise ValueError(str(review['issues']))
    for entry in checks: validate_check(entry)
    intent={'request_digest':digest(request),'reviewer':'engineering owner; not independent human adjudication','approval':'confirmed',
        'requirements':[{'requirement_id':'scene_contract','source_span':[0,len(text)],'kind':'evidence','subjects':list(roles),
            'value':{'checks':[c['check_id'] for c in checks]},'unit':'1','frame':'world','phase':'development_protocol',
            'mandatory':True,'allowed_deviation':'frozen prospective specification','override_allowed':False,'source_refs':[source]}],
        'checks':copy.deepcopy(checks),'asset_assertions':[]}
    return request,package,intent


def recipe_for(spec,request):
    operations=[]; created=[]
    def op(oid,tool,params,parents,version='1.0'):
        operations.append({'operation_id':oid,'tool_id':tool,'tool_version':version,'requirement_refs':['scene_contract'],
            'depends_on':parents,'parameters':params})
    for obj in spec['objects']:
        oid=obj['object_id']; common={'object_id':oid,'task_role':oid,
            'representation':'shell' if obj['kind']=='cloth' else 'tet' if obj['kind']=='deformable' else obj['kind'],
            'mechanical_role':'cloth' if obj['kind']=='cloth' else 'elastic_loading_body' if obj['kind']=='deformable' else 'static_contact_obstacle',
            'motion_mode':obj['mode'],'regions':{}}
        common.update({k:v for k,v in obj.items() if k in ('shape','size','segments','rings','radius','height','rounding_radius','rounding_segments','mesh_profile','subdivisions',
            'primitives','grid_bounds','grid_spacing','length','axial_segments','circumferential_segments')})
        if obj['shape']=='garment':
            del common['shape']; common.update(asset_ref=obj['asset_ref'],initialized=True,refinement_levels=obj['refinement_levels'])
        tool='instantiate_garment' if obj['shape']=='garment' else 'create_cloth_patch' if obj['kind']=='cloth' else 'create_contact_body'
        version={'garment':'1.1','open_tube':'1.1','closed_tube':'1.5','analytic_union':'1.4','rounded_box':'1.3'}.get(obj['shape'],'1.2' if obj['kind']=='deformable' else '1.0')
        name='make_'+oid; op(name,tool,common,[],version); created.append(name)
    op('place','compose_scene',{'objects':[{'object_id':o['object_id'],'matrix':o['matrix']} for o in spec['objects']]},created)
    parents=['place']
    if spec.get('body_motion') or spec.get('deforming_motion'):
        op('animate','create_prescribed_motion' if spec.get('body_motion') else 'create_deforming_motion',
            spec.get('body_motion') or spec['deforming_motion'],['place']); parents=['animate']
    op('export','validate_and_export',{'object_ids':[o['object_id'] for o in spec['objects']],'profile':'canonical-mesh-v1'},parents)
    return {'type':'production_recipe','request_digest':digest(request),'recipe':operations}


def audit_asset_geometry(mesh,obj):
    """Independent predeclared geometry, not producer-authored evidence flags."""
    import numpy as np
    world=np.array(mesh['vertices']); matrix=np.array(obj['matrix']); local=(world-matrix[:3,3])@matrix[:3,:3]
    if obj['shape']=='garment':
        from tools.gallery_garment_specs import ARCSIM
        from clothbenchagent.mesh_refinement import refine_shell
        source=refine_shell(read_mesh(ARCSIM/'meshes/tshirt.obj','obj-tri-v1'),obj['refinement_levels'])
        if (not np.allclose(local,source['vertices'],rtol=0,atol=1e-6) or mesh['faces']!=source['faces'] or
                mesh['texcoords']!=source['texcoords'] or mesh['face_uv']!=source['face_uv']):
            raise ValueError('licensed refined garment lost rest shape, physical seams, or UV topology')
    elif obj['shape'] in ('open_tube','closed_tube'):
        from clothbenchagent.articulated_arm import tube
        points,faces=tube(obj['length'],obj['radius'],obj['axial_segments'],obj['circumferential_segments'],obj['shape']=='closed_tube')
        if not np.allclose(local,points,rtol=0,atol=1e-6) or mesh['faces']!=faces:
            raise ValueError('tube geometry differs from frozen procedural mesh')
    elif obj['shape']=='analytic_union':
        from clothbenchagent.implicit_surface import field
        from clothbenchagent.asset_formats import inspect_mesh
        if inspect_mesh(mesh,'rigid_surface')['components']!=1 or abs(field(local,obj['primitives'])).max()>obj['grid_spacing']:
            raise ValueError('generated support is not a connected closed approximation of its analytic union')
    elif obj['kind']=='cloth':
        nx,nz=obj['segments']; expected=np.array([[(i/nx-.5)*obj['size'][0],0,(j/nz-.5)*obj['size'][1]] for j in range(nz+1) for i in range(nx+1)])
        faces=[]
        for j in range(nz):
            for i in range(nx):
                a=j*(nx+1)+i; faces.extend([[a,a+nx+1,a+1],[a+1,a+nx+1,a+nx+2]])
        if local.shape!=expected.shape or not np.allclose(local,expected,rtol=0,atol=1e-6) or mesh['faces']!=faces:
            raise ValueError('generated cloth does not match prospective shape/topology')
    elif obj['kind']=='deformable':
        from tools.prepare_msc_closed_loop import reference_generated_sphere
        expected=reference_generated_sphere(obj['radius'],obj['subdivisions'])
        if (local.shape!=np.array(expected['vertices']).shape or
                not np.allclose(local,expected['vertices'],rtol=0,atol=1e-6) or mesh['tets']!=expected['tets']):
            raise ValueError('generated world volume differs from independent MSC sphere oracle')
    elif obj['shape']=='sphere':
        if not np.allclose(np.linalg.norm(local,axis=1),obj['radius'],rtol=0,atol=1e-6):
            raise ValueError('generated sphere radius/center differs')
        if len(world)!=obj['segments']*(obj['rings']-1)+2: raise ValueError('unexpected sphere discretization')
    elif obj['shape']=='cylinder':
        radial=np.linalg.norm(local[:,[0,2]],axis=1)
        if (not np.allclose(radial,obj['radius'],rtol=0,atol=1e-6) or
                not np.allclose(abs(local[:,1]),obj['height']/2,rtol=0,atol=1e-6)):
            raise ValueError('generated cylinder axis/radius/length differs')
    elif obj['shape']=='rounded_box':
        from collections import Counter
        inner=np.array(obj['size'])/2-obj['rounding_radius']
        distances=np.linalg.norm(np.maximum(abs(local)-inner,0),axis=1)
        if (not np.allclose(distances,obj['rounding_radius'],rtol=0,atol=1e-6) or
                not np.allclose(local.max(axis=0),np.array(obj['size'])/2,rtol=0,atol=1e-6) or
                not np.allclose(local.min(axis=0),-np.array(obj['size'])/2,rtol=0,atol=1e-6)):
            raise ValueError('rounded-box dimensions or radius differ')
        faces=mesh['faces']; edges=Counter((a,b) for face in faces for a,b in zip(face,face[1:]+face[:1]))
        if any(count!=1 or edges[(b,a)]!=1 for (a,b),count in edges.items()):
            raise ValueError('rounded-box collision surface is not closed and consistently oriented')
        p=local[np.array(faces)]
        if not np.all(np.sum(np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0])*p.mean(axis=1),axis=1)>0):
            raise ValueError('rounded-box face is inward or degenerate')
    else: raise ValueError('independent geometry audit not implemented')


def prospective_wall_budget(spec,solver_seconds=None,budget_reason=None):
    """Owner wall-clock extension only, frozen before any new production.

    Never edit a running/finished plan, relax a check, or change the physical
    duration to make a bounded run appear complete. Resource time is separate
    from simulation time. Existing callers retain their original defaults.
    """
    value=copy.deepcopy(spec)
    if solver_seconds is None:
        if budget_reason is not None: raise ValueError('budget reason requires an explicit solver-seconds override')
        return value
    baseline=value['limits']['solver_seconds']
    if type(solver_seconds) is not int or not baseline<solver_seconds<=86400:
        raise ValueError('wall budget must explicitly extend the default, at most 86400 seconds')
    if not isinstance(budget_reason,str) or not budget_reason.strip() or len(budget_reason)>2000:
        raise ValueError('explicit bounded nonempty owner budget reason required')
    value['limits']['solver_seconds']=solver_seconds
    value['resource_budget_override']={'baseline_solver_seconds':baseline,'solver_seconds':solver_seconds,
        'reason':budget_reason.strip(),'scope':'Prospective wall-clock allowance only; physics, discretization, simulation duration, memory/disk caps and checks unchanged.'}
    return value


def freeze(root,cid,n=80,solver_seconds=None,budget_reason=None):
    root=Path(root).absolute(); root.relative_to(ROOT)
    spec=prospective_wall_budget(specifications(cid,n),solver_seconds,budget_reason)
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected experiment root required')
    request,package,intent=protocol(spec,root.name); recipe=recipe_for(spec,request); root.mkdir(parents=True)
    for name,value in (('specification.json',spec),('request.json',request),('owner_package.json',package),
            ('owner_intent.json',intent),('owner_recipe.json',recipe)):
        immutable_json(root/name,value)
    operations=len(recipe['recipe'])
    asset_registry=spec.get('garment_assets',{})
    if asset_registry:
        from tools.gallery_garment_specs import ARCSIM,inspect_initial_fit
        asset_root=ARCSIM; fit=inspect_initial_fit(spec); immutable_json(root/'initial_fit_diagnostic.json',fit)
        if fit['samples_inside_analytic_body']: raise ValueError('initial garment samples intersect analytic support')
    else: asset_root=root
    policy={'blender':'/usr/local/bin/blender','blender_version':'Blender 4.5.4 LTS','preview_fps':50,'allowed_asset_ids':list(asset_registry),
        'budgets':{'max_tool_calls':operations,'max_wall_seconds':180,'max_memory_bytes':8*1024**3,'max_disk_bytes':128*1024**2,
            'max_outputs':100,'max_asset_repairs':0,'max_retries':0,'max_agent_calls':0,'max_agent_tokens':0}}
    produced=SceneProduction(root/'production',request,policy,asset_registry,asset_root).run(assemble_initial_recipe(request,package,intent,recipe),intent)
    if produced['status']!='PRODUCED':
        immutable_json(root/'attempt_failure.json',{'status':'PRODUCTION_FAILED','reason':produced.get('reason'),'model_calls':0})
        raise ValueError('fresh production failed: '+str(produced.get('reason',produced['status'])))
    has_volume=any(o['kind']=='deformable' for o in spec['objects'])
    has_prescribed=any(o['mode']=='prescribed' for o in spec['objects'])
    config=copy.deepcopy(spec['material']); config.update(
        schema='cipc-world-assets-v1' if has_volume else 'cipc-world-shell-regions-v6' if has_prescribed else 'cipc-world-shell-regions-v5' if spec.get('clamp_motion') else 'cipc-world-shell-regions-v4',objects=[])
    for obj in spec['objects']:
        oid=obj['object_id']; asset=produced['assets'][oid]; path=root/'production'/asset['path']
        mesh=read_mesh(path,'vtk-legacy-ascii-tet4-v1' if obj['kind']=='deformable' else 'obj-tri-v1')
        audit_asset_geometry(mesh,obj)
        entry={'object_id':oid,'path':str(path),'sha256':file_digest(path),'representation':obj['kind'],'mode':obj['mode']}
        if not has_volume: entry['constraint_boxes']=obj.get('constraint_boxes',[])
        config['objects'].append(entry)
    immutable_json(root/'config.json',config)
    if has_prescribed:
        from tools.gallery_body_motion import runtime_sequence
        runtime_sequence(root,spec,config)
    build_result=load(BUILD/'build_result.json'); build_manifest=load(BUILD/'build_manifest.json')
    if build_result['status']!='BUILT' or file_digest(build_result['binary'])!=build_result['sha256']:
        raise ValueError('configured isolated native binary provenance differs')
    files=['tools/study_cipc_gallery.py','clothbenchagent/cipc_shell_driver.py','clothbenchagent/native_cipc.py',
        'clothbenchagent/scene_production.py','clothbenchagent/production_blender.py','clothbenchagent/scene_verifier/predicates.py',
        'tools/study_cipc_materials.py','tools/run_cipc_gallery_pilot.py','clothbenchagent/rounded_box.py',
        'clothbenchagent/cipc_target_motion.py','tools/gallery_extended_specs.py','tools/gallery_motion_audit.py',
        'clothbenchagent/mesh_refinement.py','clothbenchagent/cipc_scene_driver.py','tools/gallery_volume.py',
        'clothbenchagent/tet_sphere.py','tools/prepare_msc_closed_loop.py','clothbenchagent/asset_formats.py',
        'clothbenchagent/cipc_body_targets.py','tools/gallery_body_motion.py','tools/gallery_arm_spec.py',
        'tools/gallery_garment_specs.py','clothbenchagent/implicit_surface.py','clothbenchagent/articulated_arm.py']
    plan={'schema_version':'cipc-engineering-gallery-v1','candidate_id':cid,'name':spec['name'],'root':str(root),'spec':spec,
        'run_id':root.name,'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,'fresh_assets':not bool(asset_registry),
        'asset_scope':'fresh procedural assets; registered licensed garment reuse' if asset_registry else 'fresh procedural assets',
        'evidence_level':'owner_authored_native_gallery','split_use':'development_exposed_not_confirmatory_or_holdout',
        'authorization':'User: 开始s05，后续继续把场景做完，不要停止，中间不要询问；空间不足转存308GB卷。',
        'repository':str(REPO),'build':str(BUILD),'python':'/home/gts/anaconda3/envs/IPC/bin/python3.10',
        'binary':{'path':build_result['binary'],'sha256':build_result['sha256']},
        'native_sources':build_manifest['source_hashes'],
        'source_hashes':{str(ROOT/p):file_digest(ROOT/p) for p in files},
        'inputs':{p.name:file_digest(p) for p in root.glob('*.json')},'registry_sha256':file_digest(REGISTRY),
        'extra_checks':['actual geometry and topology matches frozen assets at load','native dt and collision enabled every step',
            'native mass, gravity and constitutive parameters; unprojected Rayleigh stiffness',
            'actual convergence every completed step','all expected component pairs separately observed; no initial invented contact zero'],
        'limitations':['sampled completed-step contact, not continuous penetration certification','no equilibrium/target-fabric accuracy claim']}
    if has_prescribed:
        extension=ROOT/'output/cipc_target_extension_20261009_001'; build=load(extension/'build_result.json'); manifest=load(extension/'build_manifest.json')
        if build['status']!='BUILT': raise ValueError('native target extension build unavailable')
        plan['body_driver']={'path':str(root/'body_sequence.json'),'sha256':file_digest(root/'body_sequence.json'),'extension':str(extension)}
        plan['native_sources'].update(manifest['source_hashes']); plan['native_sources'][build['binary']]=build['sha256']
    if asset_registry:
        plan['native_sources'][str(ARCSIM/'LICENSE')]=file_digest(ARCSIM/'LICENSE')
        for asset in asset_registry.values(): plan['native_sources'][str(ARCSIM/asset['path'])]=asset['sha256']
    immutable_json(root/'plan.json',plan)
    for path,sha in plan['source_hashes'].items():
        target=root/'implementation_snapshot'/Path(path).relative_to(ROOT); target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(Path(path).read_bytes())
        if file_digest(target)!=sha: raise ValueError('source changed during freeze')
    audit_inputs(plan)
    return plan


def audit_inputs(plan):
    for path,sha in list(plan['source_hashes'].items())+list(plan['native_sources'].items())+[(plan['binary']['path'],plan['binary']['sha256'])]:
        if file_digest(path)!=sha: raise ValueError('implementation or native build changed after freeze: '+path)
    for name,sha in plan['inputs'].items():
        if file_digest(Path(plan['root'])/name)!=sha: raise ValueError('frozen input changed: '+name)


def measure(root,write=True):
    import numpy as np
    root=Path(root); plan=load(root/'plan.json'); spec=plan['spec']; package=load(root/'owner_package.json'); config=load(root/'config.json')
    for name,sha in plan['inputs'].items():
        if file_digest(root/name)!=sha: raise ValueError('frozen measurement input changed')
    rest={}; setup={}; volumes={}
    for obj in config['objects']:
        mesh=read_mesh(obj['path'],'vtk-legacy-ascii-tet4-v1' if obj['representation']=='deformable' else 'obj-tri-v1')
        if mesh['sha256']!=obj['sha256']: raise ValueError('asset changed')
        rest[obj['object_id']]=mesh
        if obj['representation']=='cloth': setup[obj['object_id']]=metric_setup(mesh['vertices'],mesh['faces'])
        if obj['representation']=='deformable':
            from tools.gallery_volume import volume_setup
            volumes[obj['object_id']]=volume_setup(mesh)
    observations=[]; history=[]; previous=None; seq=0; checks=[]; components=None; previous_snapshot=None
    native_ok={'native_dt_contact':True,'native_constitutive_profile':True,'native_mass_gravity':True,
        'native_step_convergence':True,'native_rayleigh_cache_unprojected':True}
    if spec.get('clamp_motion'): native_ok['actual_partial_clamp_trajectory']=True
    if volumes: native_ok.update(native_volume_positive=True,native_volume_material=True,native_volume_mass_gravity=True)
    sequence=load(root/'body_sequence.json') if plan.get('body_driver') else None
    if sequence is not None: native_ok['actual_prescribed_body_trajectory']=True
    mat=config['cloth']; lam=mat['youngs_modulus']*mat['poisson_ratio']/(1-mat['poisson_ratio']**2); mu=mat['youngs_modulus']/(2*(1+mat['poisson_ratio']))
    raw=root/'execution/observations/observations.jsonl'
    with raw.open() as stream:
        for i,line in enumerate(stream):
            record=loads(line); snapshot=record['native_snapshot']; clock=record['time']
            if (record['run_id']!=plan['run_id'] or record['coordinate_space']!='world' or record['length_unit']!='m' or
                    abs(clock-i*spec['dt'])>1e-12): raise ValueError('native identity/clock differs')
            seq=validate_snapshot_clock(snapshot['step'],clock,previous,seq); previous=clock
            if components is None: components=record['components']
            if record['components']!=components or {c['object_id'] for c in components}!=set(rest):
                raise ValueError('actual component inventory differs')
            rows=snapshot_rows(snapshot,components,clock,record['settings'],record['center_definition']); observations.extend(rows)
            native_ok['native_rayleigh_cache_unprojected'] &= snapshot.get('rayleigh_k0_unprojected') is True
            if i:
                step=snapshot['step']; native_ok['native_dt_contact'] &= step['h']==spec['dt'] and step['collision_enabled'] is True and step['mu']==config['mu']
                native_ok['native_step_convergence'] &= step['converged'] is True
            metrics={'step':i,'time_s':clock,'objects':{},'contact_counts':{'|'.join(r['subjects']):r['value'] for r in rows if r['kind']=='contact'}}
            if spec.get('clamp_motion'):
                from tools.gallery_motion_audit import audit_frame
                valid,findings=audit_frame(config,spec,rest,snapshot,components,i,previous_snapshot=previous_snapshot)
                native_ok['actual_partial_clamp_trajectory'] &= valid
                metrics['clamp_trajectories']=findings
            if sequence is not None:
                from tools.gallery_body_motion import audit_body_frame
                valid,findings=audit_body_frame(spec,sequence,snapshot,components,i,previous_snapshot)
                native_ok['actual_prescribed_body_trajectory'] &= valid
                metrics['body_trajectories']=findings
            if i:
                from clothbenchagent.native_cipc import stencil_vertices
                owners={v:c['object_id'] for c in components for v in range(c['range'][0],c['range'][2])}
                self_counts={oid:0 for oid in setup}
                for stencil in snapshot['step']['stencils']:
                    group={owners[v] for v in stencil_vertices(stencil)}
                    if len(group)==1:
                        oid=next(iter(group))
                        if oid in self_counts: self_counts[oid]+=1
                metrics['native_self_contact_counts']=self_counts
            for comp in components:
                oid=comp['object_id']; a,b,c,d=comp['range']; mesh=rest[oid]
                volume=oid in volumes; actual=snapshot['tetrahedra' if volume else 'triangles'][b:d]
                if comp['asset_sha256']!=mesh['sha256'] or actual!=[[b+k]+[a+v for v in face] for k,face in enumerate(mesh['tets' if volume else 'faces'])]:
                    raise ValueError('native asset/topology mismatch')
                nodes=snapshot['nodes'][a:c]; p=np.array([v['position'] for v in nodes]); vel=np.array([v['velocity'] for v in nodes]); mass=np.array([v['mass'] for v in nodes])
                if i==0 and (not np.allclose(p,mesh['vertices'],rtol=0,atol=1e-6) or np.any(vel!=0)):
                    raise ValueError('native loaded shape/velocity differs')
                if oid in setup:
                    force=np.array([v['body_force'] for v in nodes])
                    native_ok['native_mass_gravity'] &= bool(np.all(mass>0) and np.allclose(force/mass[:,None],config['gravity'],rtol=0,atol=1e-9) and
                        math.isclose(float(mass.sum()),float(setup[oid][3].sum())*mat['density']*mat['thickness'],rel_tol=1e-8))
                    material_rows=snapshot['shell_material'][b:d]
                    native_ok['native_constitutive_profile'] &= len(material_rows)==d-b and all(
                        math.isclose(r[2],lam,rel_tol=1e-10) and math.isclose(r[3],mu,rel_tol=1e-10) for r in material_rows)
                    native_ok['native_constitutive_profile'] &= record['settings']['shell_thickness']==mat['thickness'] and record['settings']['shell_bending_multiplier']==mat['bending_multiplier']
                    metrics['objects'][oid]=shape_metrics(p,vel,mass,setup[oid])
                elif volume:
                    from tools.gallery_volume import volume_frame
                    valid,metrics['objects'][oid]=volume_frame(p,vel,mass,np.array([v['body_force'] for v in nodes]),
                        snapshot['volume_material'][b:d],volumes[oid],config)
                    for key,value in valid.items(): native_ok[key] &= value
                else:
                    metrics['objects'][oid]={'max_drift_m':float(np.linalg.norm(p-np.array(mesh['vertices']),axis=1).max())}
            history.append(metrics)
            previous_snapshot=snapshot
    if len(history)!=spec['steps']+1 or abs(previous-spec['duration'])>1e-12: raise ValueError('native trajectory incomplete')
    bindings={oid:{'object_ids':[oid]} for oid in rest}
    for check in package['checks']:
        try:
            status,observed,_=evaluate_predicate(check,observations,bindings,package['roles'],package['phases'][check['phase_ref']]); error=None
        except EvidenceUnavailable as exc: status,observed,error='UNAVAILABLE',None,str(exc)
        except PredicateUnsupported as exc: status,observed,error='UNSUPPORTED',None,str(exc)
        except (ValueError,KeyError,TypeError) as exc: status,observed,error='ERROR',None,str(exc)
        checks.append({'check_id':check['check_id'],'status':status,'error':error,'observed':observed})
    checks.extend({'check_id':k,'status':'PASS' if v else 'FAIL','error':None} for k,v in native_ok.items())
    result={'status':'PASS' if all(c['status']=='PASS' for c in checks) else 'FAIL','checks':checks,'frames':history,
        'native_frame_count':len(history),'scope':'Engineering physics contract; sampled native contact, no fabricated penetration or accuracy certificate'}
    if write: immutable_json(root/'metrics.json',result)
    return result


def child(root):
    root=Path(root); plan=load(root/'plan.json'); audit_inputs(plan); limits=plan['spec']['limits']
    resource.setrlimit(resource.RLIMIT_AS,(limits['address_space_bytes'],limits['address_space_bytes']))
    resource.setrlimit(resource.RLIMIT_FSIZE,(limits['output_bytes'],limits['output_bytes'])); resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    config=load(root/'config.json'); kwargs={'development_unprojected_rayleigh':True,'development_output_bytes':limits['output_bytes']}
    if config['schema']=='cipc-world-assets-v1':
        from clothbenchagent.cipc_scene_driver import run
    else:
        from clothbenchagent.cipc_shell_driver import run
        kwargs['development_target_schedule']=plan['spec'].get('clamp_motion')
        kwargs['development_body_sequence']=plan.get('body_driver')
    run(config,plan['repository'],plan['build'],root/'execution',plan['spec']['steps'],**kwargs)


def execute(plan):
    root=Path(plan['root']); audit_inputs(plan)
    argv=[plan['python'],'-B',str(Path(__file__).resolve()),'--root',str(root),'--child']
    env=dict(os.environ,CBA_RUN_ID=plan['run_id'],CBA_STAGE='material_study',PYTHONPATH=str(ROOT),
        OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    started=time.monotonic(); result={'status':'ERROR','model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,
        'candidate_id':plan['candidate_id'],'plan_sha256':file_digest(root/'plan.json'),'argv':argv}
    with (root/'stdout.txt').open('xb') as out,(root/'stderr.txt').open('xb') as err:
        try:
            proc=subprocess.run(argv,cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=plan['spec']['limits']['solver_seconds'])
            result['returncode']=proc.returncode
            if proc.returncode==0:
                measurement=measure(root); result['status']=measurement['status']
                result['native_frame_count']=measurement['native_frame_count']
                result['checks']=[{'check_id':c['check_id'],'status':c['status']} for c in measurement['checks']]
        except (subprocess.TimeoutExpired,ValueError,KeyError,OSError) as exc: result['error']=type(exc).__name__+': '+str(exc)
    audit_inputs(plan); result['wall_seconds']=time.monotonic()-started
    result['artifacts']={p.relative_to(root).as_posix():file_digest(p) for p in sorted(root.rglob('*')) if p.is_file()}
    immutable_json(root/'result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('artifacts','argv','checks')}),flush=True)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True)
    p.add_argument('--candidate',choices=tuple('S%02d'%i for i in range(5,25)),default='S05'); p.add_argument('--resolution',type=int,choices=(20,80),default=80)
    p.add_argument('--execute',action='store_true'); p.add_argument('--child',action='store_true'); p.add_argument('--audit',action='store_true')
    p.add_argument('--solver-seconds',type=int,help='Prospective owner wall-time extension for a NEW attempt only, not simulation duration.')
    p.add_argument('--budget-reason',help='Required explanation when explicitly extending the new attempt wall-time allowance.')
    args=p.parse_args()
    if (args.child or args.audit) and (args.solver_seconds is not None or args.budget_reason is not None):
        p.error('budget overrides are only valid before freezing a new attempt')
    if args.child: child(args.root); return 0
    if args.audit:
        result=measure(args.root,False); print(json.dumps({'status':result['status'],'frames':result['native_frame_count'],'checks':result['checks']})); return 0 if result['status']=='PASS' else 1
    if not args.execute: p.error('--execute required')
    return 0 if execute(freeze(args.root,args.candidate,args.resolution,args.solver_seconds,args.budget_reason))['status']=='PASS' else 1


if __name__=='__main__': sys.exit(main())
