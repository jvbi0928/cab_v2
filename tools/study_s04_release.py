"""Fresh S04 assets and native timed-release engineering trials; no model calls.

The package defines pre/post windows independently of candidate configuration.
Fault controls must fail the SAME package, not an adapted expected answer.
"""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.cipc_materials import export_sources
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json, validate_scene_package
from clothbenchagent.contracts.strict_io import load, loads
from clothbenchagent.native_cipc import snapshot_rows, validate_snapshot_clock
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.scene_production import SceneProduction
from tools.run_cipc_gallery_pilot import s01_protocol, material, SOURCE
from tools.check_cipc_corner_regions import fixture_recipe, evaluate_checks
from tools.study_cipc_materials import audit_inputs, metric_setup, shape_metrics


def s04_protocol(request_id, n=80):
    if type(n) is not int or n not in (20,80):
        raise ValueError('S04 engineering resolutions are 20 and 80')
    request, package, intent = s01_protocol(request_id)
    vertices = [[i/n-.5, 1., j/n-.5] for j in range(n+1) for i in range(n+1)]
    faces = []
    for j in range(n):
        for i in range(n):
            a = j*(n+1)+i
            faces.extend([[a,a+n+1,a+1],[a+1,a+n+1,a+n+2]])
    left, right = [j*(n+1) for j in range(n+1)], [j*(n+1)+n for j in range(n+1)]
    text = ('S04 development: freshly generate a 1 m square horizontal cloth at Y=1 m, '
        'center [0,1,0], {n}x{n} cells, {v} vertices and {f} triangles. '
        'Initially fix only the complete X=-0.5 and X=+0.5 edges in position XYZ. '
        'Immediately after recording completed step 15 at t=0.3 s, remove the X=+0.5 constraints '
        'before integrating step 16. Keep X=-0.5 fixed throughout. No hidden support, obstacle, '
        'imported asset, prescribed vertex animation or change to the rest mesh. '
        'Use zero initial velocity, supplied unchanged CIPC material, gravity [0,-9.81,0], '
        'dt=0.02 s and 50 steps to t=1 s. Validate actual native memberships and unchanged '
        'positions/velocities at release, stationary retained edge and a downward released-edge witness. '
        'Use source-audited unprojected material stiffness for Rayleigh damping, without cached support diagonals. '
        'Engineering development only; not an autonomous trial or equilibrium/accuracy certificate.').format(n=n,v=len(vertices),f=len(faces))
    source = 's04_release_protocol_20261009'
    def relabel(value):
        if isinstance(value,dict): return {k:relabel(v) for k,v in value.items()}
        if isinstance(value,list): return [relabel(v) for v in value]
        if isinstance(value,str): return source if value==SOURCE else value.replace('fixed_edge','support_schedule')
        return value
    package, intent = relabel(package), relabel(intent)
    definition = package['sources'].pop(SOURCE)
    definition['description'] = 'Prospective S04 two edge / timed one edge release engineering protocol'
    package['sources'][source] = definition
    package.update(package_id='s04_timed_edge_release_development',package_version='0.2.0',
        notes='Fresh owner-authored engineering fixture, not a model-produced proposal or formal benchmark.')
    for stage,start,end in (('loaded',0.,0.),('probe',0.,.3),('formal',.32,1.)):
        package['phases'][stage].update(start=start,end=end)
    for check in package['checks']:
        if check['predicate_id'] in ('boundary.selection','boundary.stationary'):
            check['parameters']['vertex_ids'] = left if check['stage']=='formal' else sorted(left+right)
        if check['predicate_id']=='geometry.reference_shape':
            check['parameters']['references'][0].update(vertices=vertices,faces=faces)
    request.update(original_text=text,source_refs=[source])
    intent.update(request_digest=digest(request),checks=copy.deepcopy(package['checks']))
    for req in intent['requirements']: req['source_span']=[0,len(text)]
    next(a for a in intent['asset_assertions'] if a['field']=='vertex_count')['value']=len(vertices)
    review=validate_scene_package(package)
    if not review['definition_valid']: raise ValueError(str(review['issues']))
    return request,package,intent


def configurations(path, sha):
    def box(x):
        return {'minimum':[x,0,0],'maximum':[x,1,1],'coordinate_space':'native_normalized_component_bounds'}
    value=material()
    value.update(schema='cipc-world-shell-regions-v3',objects=[{'object_id':'cloth','path':str(path),
        'sha256':sha,'representation':'cloth','mode':'dynamic_constraint','constraint_boxes':[box(0),box(1)]}],
        constraint_release={'after_step':15,'object_id':'cloth','region_index':1})
    configs={'normal':value}
    for fault in ('no_release','early_release','wrong_side'):
        config=copy.deepcopy(value)
        if fault=='no_release':
            config['schema']='cipc-world-shell-regions-v2'; config.pop('constraint_release')
        if fault=='early_release': config['constraint_release']['after_step']=10
        if fault=='wrong_side': config['objects'][0]['constraint_boxes'].reverse()
        configs[fault]=config
    return configs


def freeze(root, repository, build, n=80, controls=False):
    root=Path(root).absolute(); root.relative_to(ROOT)
    request,package,intent=s04_protocol(root.name,n)
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected S04 experiment directory required')
    root.mkdir(parents=True)
    for name,value in (('request.json',request),('owner_package.json',package),('owner_intent.json',intent)):
        immutable_json(root/name,value)
    recipe=fixture_recipe(request,intent,'S03')
    recipe['recipe'][0]['parameters']['segments']=[n,n]
    immutable_json(root/'owner_recipe.json',recipe)
    policy={'blender':'/usr/local/bin/blender','blender_version':'Blender 4.5.4 LTS','preview_fps':50,'allowed_asset_ids':[],
        'budgets':{'max_tool_calls':6,'max_wall_seconds':120,'max_memory_bytes':8*1024**3,'max_disk_bytes':64*1024**2,
            'max_outputs':30,'max_asset_repairs':0,'max_retries':0,'max_agent_calls':0,'max_agent_tokens':0}}
    produced=SceneProduction(root/'production',request,policy,{},root).run(
        assemble_initial_recipe(request,package,intent,recipe),intent)
    if produced['status']!='PRODUCED': raise ValueError('fresh S04 asset production failed')
    asset=produced['assets']['cloth']; path=root/'production'/asset['path']
    configs=configurations(path,asset['sha256']); cases=[]
    for name,config in configs.items():
        if name!='normal' and not controls: continue
        folder=root/name; folder.mkdir(); immutable_json(folder/'config.json',config)
        cases.append({'id':name,'run_id':root.name+'_'+name,'expected':'PASS' if name=='normal' else 'FAIL',
            'segments':n,'steps':50,'dt':.02,'duration':1.,'release_after_step':15,
            'unprojected_rayleigh_k0':True,
            'config_sha256':digest(config)})
    report,_=export_sources(repository,root/'native_material_sources')
    # Include the actual native release implementation, not just material files.
    boundary=Path(repository)/'Library/FEM/BOUNDARY_CONDITION.h'
    copied=root/'native_material_sources/native_boundary_condition.h'
    copied.write_bytes(boundary.read_bytes())
    report['sources']['native_boundary_condition.h']={'path':str(boundary),'sha256':file_digest(boundary)}
    build_manifest=load(Path(build)/'build_manifest.json')
    overlay=build_manifest.get('include_overlay')
    if not overlay: raise ValueError('S04 requires an isolated source-bound unprojected Rayleigh build')
    for name in ('IMPLICIT_EULER.h','DISCRETE_SHELL.h'):
        path=Path(overlay)/'FEM/Shell'/name
        if file_digest(path)!=build_manifest['source_hashes'][str(path)]:
            raise ValueError('release solver overlay differs from compiled source')
        (root/'native_material_sources'/('release_'+name)).write_bytes(path.read_bytes())
        report['sources']['release_'+name]={'path':str(path),'sha256':file_digest(path)}
    binaries=list(Path(build).glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('one configured native binary required')
    sources=('tools/study_s04_release.py','tools/run_cipc_gallery_pilot.py','tools/check_cipc_corner_regions.py',
        'tools/study_cipc_materials.py','clothbenchagent/cipc_shell_driver.py','clothbenchagent/native_cipc.py',
        'clothbenchagent/scene_verifier/predicates.py','clothbenchagent/scene_production.py',
        'native_patches/cipc_unprojected_rayleigh_k0.patch')
    plan={'schema_version':'s04-native-release-study-v1','root':str(root),'candidate_id':'S04','segments':n,
        'evidence_level':'owner_authored_native_release_development','model_calls':0,'agent_closed_loop_success':False,
        'formal_ready':False,'fresh_assets':True,'asset_production':'framework SceneProduction / Blender, owner recipe',
        'repository':str(Path(repository).absolute()),'build':str(Path(build).absolute()),
        'python':'/home/gts/anaconda3/envs/IPC/bin/python3.10',
        'binary':{'path':str(binaries[0].absolute()),'sha256':file_digest(binaries[0])},
        'native_build_manifest_sha256':file_digest(Path(build)/'build_manifest.json'),
        'native_build_result_sha256':file_digest(Path(build)/'build_result.json'),
        'native_sources':report['sources'],'source_hashes':{str(ROOT/p):file_digest(ROOT/p) for p in sources},
        'predecessors':{},'cases':cases,'package_sha256':file_digest(root/'owner_package.json'),
        'release_semantics':'frame 15 is the left limit at 0.3 s; instantaneous event follows it; frame 16 is first integrated post-release state',
        'limits':{'per_case_seconds':900,'address_space_bytes':8*1024**3,'disk_bytes':2*1024**3},
        'predeclared_extra_checks':{'event_time_tolerance_s':1e-12,'retained_drift_m':1e-10,
            'native_rayleigh_cache_unprojected':True,
            'released_edge_downward_mean_min_m':.001,'tolerance_basis':'exact support; 1 mm motion witness, not a realism threshold'},
        'authorization':'User accepted 80x80 S03 and requested fourth scene with comparable detail.'}
    immutable_json(root/'plan.json',plan)
    for path,sha in plan['source_hashes'].items():
        target=root/'implementation_snapshot'/Path(path).relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(Path(path).read_bytes())
        if file_digest(target)!=sha: raise ValueError('source changed during snapshot')
    audit_inputs(plan)
    return plan


def measure(root, case, write=True):
    """Read actual native snapshots; check independent package + event seam."""
    import numpy as np
    root=Path(root); folder=root/case['id']; plan=load(root/'plan.json')
    package=load(root/'owner_package.json'); config=load(folder/'config.json')
    if (file_digest(root/'owner_package.json')!=plan['package_sha256'] or digest(config)!=case['config_sha256']):
        raise ValueError('frozen package/config changed')
    obj=config['objects'][0]; mesh=read_mesh(obj['path'],'obj-tri-v1')
    if mesh['sha256']!=obj['sha256']: raise ValueError('rest mesh changed')
    n=case['segments']; left=[j*(n+1) for j in range(n+1)]; right=[i+n for i in left]
    rest=np.array(mesh['vertices']); setup=metric_setup(rest,mesh['faces'])
    obs=[]; history=[]; previous=None; sequence=0; seam=None; first_after=None
    material_ok=True; converged=True; retained_drift=0.; maximum_right_drop=0.; damping_ok=True
    mat=config['cloth']; lam=mat['youngs_modulus']*mat['poisson_ratio']/(1-mat['poisson_ratio']**2)
    mu=mat['youngs_modulus']/(2*(1+mat['poisson_ratio']))
    raw=folder/'execution/observations/observations.jsonl'
    with raw.open() as stream:
        for i,line in enumerate(stream):
            row=loads(line); snap=row['native_snapshot']; nodes=snap['nodes']
            damping_ok=damping_ok and snap.get('rayleigh_k0_unprojected') is True
            if (row['run_id']!=case['run_id'] or row['coordinate_space']!='world' or row['length_unit']!='m' or
                    abs(row['time']-i*case['dt'])>1e-12 or len(nodes)!=(n+1)**2 or
                    [v['id'] for v in nodes]!=list(range((n+1)**2)) or
                    snap['triangles']!=[[k]+face for k,face in enumerate(mesh['faces'])] or
                    len(row['components'])!=1 or row['components'][0]['asset_sha256']!=obj['sha256']):
                raise ValueError('native identity, clock, topology or asset mismatch')
            sequence=validate_snapshot_clock(snap['step'],row['time'],previous,sequence); previous=row['time']
            if i and (snap['step']['h']!=case['dt'] or not snap['step']['collision_enabled'] or snap['step']['mu']!=config['mu']):
                raise ValueError('effective integration parameters differ')
            if i: converged=converged and snap['step']['converged'] is True
            obs.extend(snapshot_rows(snap,row['components'],row['time'],row['settings'],row['center_definition']))
            p=np.array([v['position'] for v in nodes]); v=np.array([v['velocity'] for v in nodes])
            mass=np.array([v['mass'] for v in nodes]); force=np.array([v['body_force'] for v in nodes])
            if np.any(mass<=0) or not np.allclose(force/mass[:,None],config['gravity'],rtol=0,atol=1e-9):
                raise ValueError('effective mass/gravity mismatch')
            if i==0 and (not np.allclose(p,rest,rtol=0,atol=1e-6) or np.any(v!=0)):
                raise ValueError('loaded geometry/velocity differs')
            material_ok=material_ok and len(snap['shell_material'])==len(mesh['faces']) and all(
                math.isclose(r[2],lam,rel_tol=1e-10) and math.isclose(r[3],mu,rel_tol=1e-10) for r in snap['shell_material'])
            material_ok=material_ok and row['settings']['shell_thickness']==mat['thickness'] and row['settings']['shell_bending_multiplier']==mat['bending_multiplier']
            retained_drift=max(retained_drift,float(np.linalg.norm(p[left]-rest[left],axis=1).max()))
            drop=float(np.mean(rest[right,1]-p[right,1])); maximum_right_drop=max(maximum_right_drop,drop)
            entry=shape_metrics(p,v,mass,setup)
            entry.update(step=i,time_s=row['time'],constraint_count=len(snap['constraints']),right_edge_mean_drop_m=drop)
            history.append(entry)
            if i==case['release_after_step']: seam=snap
            if i==case['release_after_step']+1: first_after=snap
    if len(history)!=case['steps']+1 or abs(previous-case['duration'])>1e-12:
        raise ValueError('incomplete native trajectory')
    if not math.isclose(history[0]['mass_kg'],mat['density']*mat['thickness'],rel_tol=1e-8):
        raise ValueError('native total mass differs')
    checks=evaluate_checks(package,obs,['loaded','probe','formal'])
    def check(name,passed): checks.append({'check_id':name,'status':'PASS' if passed else 'FAIL','error':None})
    eventpath=folder/'execution/constraint_release.json'
    if not eventpath.exists():
        checks.append({'check_id':'native_release_event','status':'UNAVAILABLE','error':'missing native release seam inventory'})
    else:
        event=load(eventpath)
        check('native_release_event',event['run_id']==case['run_id'] and event['api']=='FEM.Pop_Back_Dirichlet' and
            event['after_step']==15 and abs(event['time_s']-.3)<=1e-12 and
            event['before']['constraints']==seam['constraints'] and
            event['before']['constraint_motions']==seam['constraint_motions'] and
            event['after']['constraints']==first_after['constraints'] and
            event['after']['constraint_motions']==first_after['constraint_motions'] and
            event['unchanged_nodes_sha256']==digest(seam['nodes']) and
            sorted(event['removed_vertex_ids'])==right)
    check('native_constitutive_profile',material_ok)
    check('native_rayleigh_cache_unprojected',damping_ok)
    check('native_step_convergence',converged)
    check('retained_edge_holds_across_release',retained_drift<=1e-10)
    check('released_edge_moves_down',maximum_right_drop>=.001)
    missing=evaluate_checks(package,[o for o in obs if o['kind']!='constraint'],['formal'])
    missing_status=next(c['status'] for c in missing if c['check_id']=='formal_support_schedule')
    result={'status':'PASS' if all(c['status']=='PASS' for c in checks) else 'FAIL','checks':checks,
        'frames':history,'max_retained_edge_drift_m':retained_drift,'max_released_edge_mean_drop_m':maximum_right_drop,
        'missing_constraint_control':{'kind':'posthoc evidence omission, not a native execution','status':missing_status},
        'scope':'Runtime contract and motion witness, not continuous contact/accuracy/equilibrium certification'}
    if missing_status!='UNAVAILABLE': raise ValueError('missing observations must not pass')
    if write: immutable_json(folder/'metrics.json',result)
    return result


def child(root, case_id):
    from clothbenchagent.cipc_shell_driver import run
    root=Path(root); plan=load(root/'plan.json'); audit_inputs(plan)
    case=next(c for c in plan['cases'] if c['id']==case_id); config=load(root/case_id/'config.json')
    if digest(config)!=case['config_sha256']: raise ValueError('configuration changed')
    for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'): os.environ[name]='1'
    resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE,(256*1024**2,256*1024**2)); resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    run(config,plan['repository'],plan['build'],root/case_id/'execution',case['steps'],
        development_unprojected_rayleigh=case['unprojected_rayleigh_k0'])


def execute(plan):
    root=Path(plan['root']); results=[]
    for case in plan['cases']:
        audit_inputs(plan); folder=root/case['id']
        if sum(p.stat().st_size for p in root.rglob('*') if p.is_file())>plan['limits']['disk_bytes']:
            raise ValueError('S04 study disk budget exhausted')
        argv=[plan['python'],'-B',str(Path(__file__).resolve()),'--root',str(root),'--child',case['id']]
        env=dict(os.environ,CBA_RUN_ID=case['run_id'],CBA_STAGE='material_study',PYTHONPATH=str(ROOT),
            OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
        started=time.monotonic(); result={'id':case['id'],'status':'ERROR','expected':case['expected'],'control_passed':False,'argv':argv}
        with (folder/'stdout.txt').open('xb') as out,(folder/'stderr.txt').open('xb') as err:
            try:
                proc=subprocess.run(argv,cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=plan['limits']['per_case_seconds'])
                result['returncode']=proc.returncode
                if proc.returncode==0:
                    measurement=measure(root,case)
                    result['status']=measurement['status']
                    result['control_passed']=result['status']==case['expected']
                    result['frames']=len(measurement['frames'])
                    result['checks']=[{'check_id':c['check_id'],'status':c['status']} for c in measurement['checks']]
            except (subprocess.TimeoutExpired,ValueError,KeyError,OSError) as exc:
                result['error']=type(exc).__name__+': '+str(exc)
        result['wall_seconds']=time.monotonic()-started
        result['artifacts']={p.relative_to(folder).as_posix():file_digest(p) for p in sorted(folder.rglob('*')) if p.is_file()}
        immutable_json(folder/'result.json',result)
        results.append(dict(result,result_sha256=file_digest(folder/'result.json')))
        print(json.dumps({k:v for k,v in result.items() if k not in ('artifacts','checks','argv')}),flush=True)
    audit_inputs(plan)
    summary={'status':'PASS' if all(r['control_passed'] for r in results) else 'INCOMPLETE',
        'plan_sha256':file_digest(root/'plan.json'),'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,'results':results}
    immutable_json(root/'summary.json',summary)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--child')
    p.add_argument('--audit',action='store_true',help='Remeasure normal native evidence without modifying artifacts')
    p.add_argument('--resolution',type=int,choices=(20,80),default=80); p.add_argument('--controls',action='store_true')
    p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build',default=str(ROOT/'output/s04_native_release_fix_20261009_001/build'))
    p.add_argument('--execute',action='store_true'); args=p.parse_args()
    if args.child: child(args.root,args.child); return 0
    if args.audit:
        plan=load(Path(args.root)/'plan.json'); case=next(c for c in plan['cases'] if c['id']=='normal')
        measured=measure(args.root,case,write=False)
        print(json.dumps({'status':measured['status'],'frames':len(measured['frames']),
            'checks':measured['checks']}),flush=True)
        return 0 if measured['status']=='PASS' else 1
    if not args.execute: p.error('--execute required for owner-authored S04 native development')
    result=execute(freeze(args.root,args.repository,args.build,args.resolution,args.controls))
    return 0 if result['status']=='PASS' else 1


if __name__=='__main__': sys.exit(main())
