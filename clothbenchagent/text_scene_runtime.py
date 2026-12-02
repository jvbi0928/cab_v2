"""Native binding policy for declarative plans, selected by capabilities.

No scene names, fixed object counts, reference assets or successful proposals.
Only configured solver builds may be reused. Material choices are explicit
engineering defaults and are not measured material calibration.
"""
import ast
import copy
import datetime
import json
from pathlib import Path
import platform
import subprocess

from .contracts.scene_package import digest, file_digest, immutable_json, instantiate_task
from .contracts.strict_io import load
from .scene_production import register_production
from .scene_construction import SceneConstruction
from .python_runtime import validate_driver
from .capability_graph.operations import MODE_OPERATION
from .native_execution_limits import schedule

ROOT=Path(__file__).resolve().parents[1]


def candidate_namespace(root):
    """Keep only tiny generated config/driver files under the source workspace.

Raw assets, logs, observations and budgets remain at the canonical trial root,
including external disks. This does not relax repository source-anchor rules.
    """
    root=Path(root)
    if not root.is_absolute() or root!=root.resolve():
        raise ValueError('canonical absolute trial root required')
    try:
        relative=root.relative_to(ROOT)
        if relative==Path('.'):
            raise ValueError('trial root must not be the source repository')
        return relative.as_posix()+'/candidates'
    except ValueError:
        if root==ROOT: raise
        return 'output/external_scene_candidates/'+digest(str(root))+'/candidates'


def engineering_policy(repository):
    path=Path(repository)/'Python/Drivers/FEMDiscreteShellBase.py'
    arrays={}
    names={'cloth_density_iso','cloth_thickness_iso','cloth_Ebase_iso','cloth_membEMult_iso','cloth_nubase_iso','cloth_SL_iso'}
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node,ast.Assign) and len(node.targets)==1:
            target=node.targets[0]
            if isinstance(target,ast.Attribute) and isinstance(target.value,ast.Name) and target.value.id=='self' and target.attr in names:
                if target.attr in arrays: raise ValueError('ambiguous native material table')
                arrays[target.attr]=ast.literal_eval(node.value)
    if set(arrays)!=names: raise ValueError('native cotton material table not recognized; no silent fallback')
    first=lambda k:arrays[k][0]
    mult=first('cloth_membEMult_iso')
    return dict(schema_version='text-native-engineering-policy-v1',dt=.02,probe_seconds=.1,
        geometry_tolerance_m=1e-6,stationary_tolerance_m=1e-10,
        native_material_source=dict(path=str(path),sha256=file_digest(path),index=0,name='native isotropic cotton',
            formula='membrane Young=Ebase*membEMult; bending multiplier=1/membEMult'),
        cloth=dict(density=first('cloth_density_iso'),youngs_modulus=first('cloth_Ebase_iso')*mult,
            poisson_ratio=first('cloth_nubase_iso'),thickness=first('cloth_thickness_iso'),
            bending_multiplier=1/mult,strain_limit=first('cloth_SL_iso')),
        volume=dict(density=1000.,youngs_modulus=10000.,poisson_ratio=.4),
        volume_basis='Explicit generic soft elastic solid engineering preset; not CIPC measured material data or a user-specified value.',
        mu=.1,ipc_thickness=.001,ipc_offset=0.,
        numeric_basis='Initial geometry float export allowance; fixed-target roundoff allowance. Not trajectory error tolerances.',
        limitations=['native material engineering defaults are not calibrated physical truth',
            'finite sampled state and sampled contact do not certify continuous collision freedom',
            'no equilibrium or reference-trajectory agreement asserted'])


def select_profile(plan):
    shapes={g['shape'] for g in plan['groups']}
    if shapes <= {'rectangle','solid_sphere'} and 'solid_sphere' in shapes:
        if any(g['mode']=='dynamic_constraint' for g in plan['groups']):
            raise ValueError('mixed shell/volume delegate does not yet expose geometric partial constraints')
        return dict(module='clothbenchagent.cipc_scene_driver',schema='cipc-world-assets-v1',name='mixed_shell_volume')
    if shapes == {'rectangle'}:
        version='v7' if any(g['mode']=='dynamic_constraint' for g in plan['groups']) else 'v2'
        return dict(module='clothbenchagent.cipc_shell_driver',schema='cipc-world-shell-regions-'+version,name='shell')
    if shapes <= {'rectangle','skirt','tshirt','hoodie','rounded_box'}:
        return dict(module='clothbenchagent.cipc_shell_driver',schema='cipc-world-shell-regions-v8',name='shell')
    raise ValueError('no native profile covers the full requested capability set')


def materials(plan,policy,profile):
    result={k:copy.deepcopy(policy[k]) for k in ('dt','mu','cloth','ipc_thickness','ipc_offset')}
    result['gravity']=plan['gravity']
    if profile['name']=='mixed_shell_volume':
        result.update(initial_velocity=plan['initial_velocity'],sphere_material=policy['volume'])
    return result


class PlanConstruction(SceneConstruction):
    def __init__(self,*args,**kwargs):
        self.delegate=kwargs.pop('delegate'); self.frozen_material=kwargs.pop('material')
        super().__init__(*args,**kwargs)

    def context(self,candidate,feedback=None):
        context=super().context(candidate,feedback)
        context['registered_delegate']=self.delegate
        context['delegate_contract']='Only import and call the registered main once, with no arguments, under __name__ guard. Optional sys.path.insert of the approved module root. Owner supplies immutable CLI arguments.'
        context['physical_parameters']=self.frozen_material
        context['physical_parameter_rule']='Copy these independently frozen engineering parameters exactly; they are policy, not an example candidate. Object loading/mapping is your proposal.'
        context['local_fixed_constraint_api']=('For geometrically fixed rectangle regions use cipc-world-shell-regions-v7: object fields object_id,path,sha256,representation,mode,fixed_selector. fixed_selector has frame={center,basis_u,basis_v,size}, regions=[{minimum:[u,v],maximum:[u,v]}], tolerance_m. Use the task declared reference frame and regions; geometric selection resolves IDs from the fresh mesh. static/free objects use fixed_selector:null. Native DOFs, targets and drift are independently verified; never insert vertex arrays or fixed vertex IDs.')
        if any(c['predicate_id']=='geometry.parametric_surface' for c in self.instance['checks']):
            context['local_fixed_constraint_api']=('Use cipc-world-shell-regions-v8 for garments and static rounded obstacles. Object fields: object_id,path,sha256,representation,mode,fixed_selector. Garments representation=cloth; rounded obstacles representation=rigid_surface and mode=static. For boundary.surface_fixed use fixed_selector={coordinate_space:world_initial_meters,boxes:[{minimum:[x,y,z],maximum:[x,y,z]}],tolerance_m:1e-6}, copied from the frozen world-box declaration. No garment vertex IDs, no planar garment frame. For rectangular_fixed, v8 also accepts the v7 frame/regions selector. Whole-object static/free use fixed_selector:null. Assets are already placed WORLD meshes: do not transform twice. Native material rest is assembled 3D, NOT paper-UV metric or sewing dynamics.')
        return context

    def _admit(self,proposal,candidate,recovering=False):
        validate_driver(proposal.get('files',{}).get('driver',''),self.delegate)
        config=json.loads(proposal['files']['config'])
        if (any(c['predicate_id']=='boundary.rectangular_fixed' for c in self.instance['checks']) and
                config.get('schema') not in ('cipc-world-shell-regions-v7','cipc-world-shell-regions-v8')):
            raise ValueError('geometric partial constraints require the registered v7 native schema')
        if any(c['predicate_id'] in ('boundary.surface_fixed','geometry.parametric_surface') for c in self.instance['checks']) and config.get('schema')!='cipc-world-shell-regions-v8':
            raise ValueError('parameterized surfaces require v8 native schema')
        for k,v in self.frozen_material.items():
            if config.get(k)!=v: raise ValueError('candidate changed frozen physical input: '+k)
        return super()._admit(proposal,candidate,recovering)


def bind(root,production,plan,policy,repository,build,total):
    package=load(production/'scene_package.draft.json'); package['definition_status']='confirmed'
    confirmation=dict(author='Autonomous text-plan compiler with independent model reading; user-authorized engineering execution, NOT independent human ground truth',
        confirmed_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),package_digest=digest(package))
    immutable_json(root/'development_confirmation.json',confirmation)
    record=register_production(production,root/'registry',confirmation)
    instance=instantiate_task(record,{},production); immutable_json(root/'frozen_instance.json',instance)
    profile=select_profile(plan); delegate=dict(entry_module=profile['module'],entry_function='main',module_roots=[str(ROOT)])
    steps=schedule(plan['duration'],policy['dt'],policy['probe_seconds'])
    deps={}
    def dep(key,path,category):
        p=Path(path).resolve(); deps[key]=dict(path=str(p),sha256=file_digest(p),category=category)
    dep('python','/home/gts/anaconda3/envs/IPC/bin/python','executable')
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('one configured pinned native binary required')
    dep('jgsl',binaries[0],'source')
    dep('launcher',ROOT/'tools/launch_cipc_native.py','source')
    for i,p in enumerate(sorted((repository/'Python/Drivers').glob('*.py'))): dep('native_driver_'+str(i),p,'source')
    for p in sorted((ROOT/'clothbenchagent').rglob('*.py')):
        dep('framework_'+p.relative_to(ROOT/'clothbenchagent').as_posix().replace('/','_'),p,'source')
    for name in ('build_manifest.json','build_result.json'):
        dep('native_'+name,build/name,'provenance')
    for entry in instance['assets']: dep(entry['asset_id'],production/entry['path'],'asset')
    result=load(production/'production_result.json')
    for i,relative in enumerate(sorted(result['artifacts'])): dep('production_'+str(i),production/relative,'provenance')
    for name in ('production_result.json','registration_receipt.json'): dep(name,production/name,'provenance')
    linked={}
    for key in ('python','jgsl'):
        report=subprocess.check_output(['ldd',deps[key]['path']],universal_newlines=True)
        if 'not found' in report: raise ValueError('unresolved native linked library')
        linked[key]=report
        for line in report.splitlines():
            for v in line.split():
                if v.startswith('/'):
                    dep('linked_'+file_digest(Path(v).resolve()),v,'library')
    immutable_json(root/'linked_libraries.json',dict(method='ldd on actual binary/interpreter, not complete OS lock',outputs=linked))
    probe,formal=steps['probe'],steps['formal']
    output_limit_mib=4096 if formal>60 else (256 if profile['name']=='shell' else 512)
    forwarded=['--config','{input:config}','--repository',str(repository),'--build-directory',str(build),
        '--probe-steps',str(probe),'--formal-steps',str(formal),'--output-limit-mib',str(output_limit_mib)]
    argv=['{input:python}','{input:launcher}','--repository',str(ROOT),'--binary','{input:jgsl}',
        '--binary-sha256',deps['jgsl']['sha256'],'--driver','{input:driver}','--config','{input:config}']
    argv+=['--driver-arg='+v for v in forwarded]
    execution=dict(evidence_basis='measured_solver_run',dependency_inventory_confirmed=True,execution_budget=total,
        production_binding=dict(root=str(production),result_sha256=file_digest(production/'production_result.json'),
            receipt_sha256=file_digest(production/'registration_receipt.json')),
        repair_policy={'allowed_json_fields':{'config':[
            '/objects/{}/{}'.format(i,field) for i in range(len(result['assets']))
            for field in (('mode','fixed_selector/boxes','fixed_selector/regions') if profile['schema']=='cipc-world-shell-regions-v8' else ('mode','fixed_selector/regions') if profile['schema']=='cipc-world-shell-regions-v7' else ('mode',))]}},
        execution_environment=dict(cohort='natural_language_autonomous_engineering',os=platform.platform(),
            hardware=platform.machine(),threads=1,gpu='not_applicable_CPU',time_step=policy['dt'],
            resolution='fresh generated assets; exact sizes and counts in production_result',
            stopping_criteria=dict(loaded=0,probe=probe,formal=formal),
            stage_output_limit_bytes=output_limit_mib*1024**2,
            temporal_policy='bounded-native-400-v1; every completed frame retained, no shortened acceptance'),
        stages={s:dict(argv=argv,cwd='{candidate_dir}',timeout_seconds=limit,
            sources=[dict(path='observations/observations.jsonl',origin='runtime_export',adapter_id='cipc-native-jsonl-v1')])
            for s,limit in (('loaded',120),('probe',600),('formal',4000))})
    construction=dict(schema_version='scene-construction-v1',candidate_namespace=candidate_namespace(root),
        dependency_inventory_confirmed=True,agent_isolation_reviewed=True,max_generated_bytes=80000,
        evidence_basis='measured_solver_run',files=dict(config=dict(path='config.json',category='config'),driver=dict(path='driver.py',category='source')),
        dependencies=deps,plan=execution,required_operations={r:[MODE_OPERATION] for r in instance['roles']},
        isolation_review='Model isolated read-only proposal tools; exact pinned native delegate and inventoried launch. Not an OS sandbox for arbitrary native code.')
    immutable_json(root/'native_profile.json',dict(profile=profile,delegate=delegate,material=materials(plan,policy,profile)))
    immutable_json(root/'construction_policy.json',construction)
    return instance,construction,delegate,materials(plan,policy,profile)
