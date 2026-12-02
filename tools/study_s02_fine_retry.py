"""Fresh S02 retry with the already registered native moving-DBC L2 contract.

Keep the old strict-threshold ERROR unchanged. Freeze the established native
criterion before a new execution; never relabel the old trajectory as success.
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
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.study_cipc_materials import metric_setup,shape_metrics
from tools.gallery_motion_audit import audit_frame


def contract(case):
    motion=case['motion']; end=motion['steps']; dt=case['dt']
    if case['scene']!='S02' or case['segments']!=80 or end!=50 or case['steps']!=200 or dt!=.01:
        raise ValueError('only the retained fine S02 motion is in scope')
    tracks=[]
    for region,velocity in enumerate(motion['velocities']):
        delta=[v*dt*end for v in velocity]
        tracks.append({'object_id':'cloth','region_index':region,'steps':[0,end,case['steps']],
            'displacements':[[0,0,0],delta,delta]})
    return {'clamp_motion':{'schema':'partial-clamp-linear-keyframes-v1','trajectories':tracks},
        'clamp_acceptance':{'profile':'cipc-moving-dbc-l2-v1','target_tolerance_m':1e-6,
            'relative_position_residual':.01,'absolute_l2_floor_m':1e-6,'absolute_vertex_cap_m':.1/80},
        'stationary_after_step':50,'stationary_position_tolerance_m':1e-6,
        'source_basis':'Same existing gallery_motion_audit contract as S09-S20; native IMPLICIT_EULER.h progress >= 0.99 and DIRICHLET.h unweighted DBC distance.'}


def audit_inputs(plan):
    for path,sha in plan['source_hashes'].items():
        if file_digest(path)!=sha: raise ValueError('retry implementation changed during execution')
    for item in plan['bound_files']:
        if file_digest(item['path'])!=item['sha256']: raise ValueError('original failure, native source or binary changed')
    root=Path(plan['root']); config=load(root/'config.json')
    if digest(config)!=plan['case']['config_sha256'] or file_digest(config['objects'][0]['path'])!=config['objects'][0]['sha256']:
        raise ValueError('retry configuration/mesh changed')


def freeze(root,previous):
    root=Path(root).absolute(); root.relative_to(ROOT); previous=Path(previous).absolute()
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)): raise ValueError('fresh nonredirected retry required')
    prior=load(previous/'plan.json'); old=next(c for c in prior['cases'] if c['id']=='s02_inset_mesh80')
    failure=load(previous/old['id']/'result.json')
    if failure['status']!='ERROR' or 'support_error_m=' not in failure.get('error',''): raise ValueError('retained strict-threshold failure required')
    config=load(previous/old['id']/'config.json')
    if digest(config)!=old['config_sha256'] or file_digest(previous/old['id']/'config.json')!=failure['config_sha256']:
        raise ValueError('original failed case changed')
    original_mesh=Path(config['objects'][0]['path']); mesh=read_mesh(original_mesh,'obj-tri-v1')
    if mesh['sha256']!=config['objects'][0]['sha256']: raise ValueError('original rest mesh changed')
    root.mkdir(parents=True)
    with (root/'cloth.obj').open('xb') as stream: stream.write(original_mesh.read_bytes())
    config['objects'][0]['path']=str(root/'cloth.obj'); immutable_json(root/'config.json',config)
    case=copy.deepcopy(old); case.update(id=root.name,config_sha256=digest(config))
    source=Path(prior['repository'])/'Library/FEM/Shell/IMPLICIT_EULER.h'
    text=source.read_text()
    if 'if(progress < 0.99)' not in text or '1 - std::sqrt(penaltyCur / DBCPenaltyXn)' not in text:
        raise ValueError('source-native moving constraint criterion changed')
    binaries=list(Path(prior['build']).glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('one unchanged predecessor native binary required')
    files=[previous/'plan.json',previous/old['id']/'result.json',previous/old['id']/'config.json',original_mesh,source,
        Path(prior['repository'])/'Library/FEM/Shell/DIRICHLET.h',binaries[0]]
    sources=('tools/study_s02_fine_retry.py','tools/gallery_motion_audit.py','tools/study_cipc_materials.py',
        'clothbenchagent/cipc_target_motion.py','clothbenchagent/cipc_shell_driver.py','clothbenchagent/native_cipc.py')
    plan={'schema':'s02-fine-native-dbc-retry-v1','root':str(root),'repository':prior['repository'],'build':prior['build'],
        'python':prior['python'],'case':case,'acceptance':contract(case),'previous':str(previous/old['id']),
        'revision_scope':'Fresh execution; only checking protocol changes to the pre-existing native DBC rule. Geometry, physics, dt, motion, solver and duration unchanged.',
        'limits':copy.deepcopy(prior['limits']),'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,
        'bound_files':[{'path':str(p),'sha256':file_digest(p)} for p in files],
        'source_hashes':{str(ROOT/p):file_digest(ROOT/p) for p in sources}}
    for path,sha in plan['source_hashes'].items():
        dest=root/'implementation_snapshot'/Path(path).relative_to(ROOT); dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as stream: stream.write(Path(path).read_bytes())
        if file_digest(dest)!=sha: raise ValueError('source changed during freeze')
    immutable_json(root/'plan.json',plan); audit_inputs(plan); return plan


def measure(root,write=False):
    import numpy as np
    root=Path(root); plan=load(root/'plan.json'); case=plan['case']; config=load(root/'config.json'); profile=plan['acceptance']
    if profile!=contract(case) or digest(config)!=case['config_sha256']: raise ValueError('prospective protocol/config changed')
    mesh=read_mesh(config['objects'][0]['path'],'obj-tri-v1'); rest=np.array(mesh['vertices']); setup=metric_setup(rest,mesh['faces'])
    if mesh['sha256']!=config['objects'][0]['sha256']: raise ValueError('rest mesh changed')
    c=config['cloth']; lam=c['youngs_modulus']*c['poisson_ratio']/(1-c['poisson_ratio']**2); mu=c['youngs_modulus']/(2*(1+c['poisson_ratio']))
    history=[]; previous=None; previous_snapshot=None; seq=0
    with (root/'execution/observations/observations.jsonl').open() as stream:
        for i,line in enumerate(stream):
            row=loads(line); snapshot=row['native_snapshot']; nodes=snapshot['nodes']
            if (row['run_id']!=case['id'] or row['coordinate_space']!='world' or row['length_unit']!='m' or
                    abs(row['time']-i*case['dt'])>1e-10 or len(nodes)!=6561 or [n['id'] for n in nodes]!=list(range(6561)) or
                    snapshot['triangles']!=[[j]+face for j,face in enumerate(mesh['faces'])]): raise ValueError('native identity/topology/clock mismatch')
            seq=validate_snapshot_clock(snapshot['step'],row['time'],previous,seq); previous=row['time']
            if i and (abs(snapshot['step']['h']-case['dt'])>1e-12 or not snapshot['step']['converged']): raise ValueError('native timestep/convergence mismatch')
            p=np.array([n['position'] for n in nodes]); mass=np.array([n['mass'] for n in nodes]); force=np.array([n['body_force'] for n in nodes])
            if np.any(mass<=0) or not np.allclose(force/mass[:,None],config['gravity'],rtol=0,atol=1e-9): raise ValueError('mass/gravity mismatch')
            if i==0 and not np.allclose(p,rest,rtol=0,atol=1e-6): raise ValueError('initial state differs')
            materials=snapshot['shell_material']
            if (len(materials)!=12800 or not all(math.isclose(r[2],lam,rel_tol=1e-10) and math.isclose(r[3],mu,rel_tol=1e-10) for r in materials)
                    or row['settings']['shell_thickness']!=c['thickness'] or row['settings']['shell_bending_multiplier']!=c['bending_multiplier']):
                raise ValueError('native material mismatch')
            valid,findings=audit_frame(config,profile,{'cloth':mesh},snapshot,row['components'],i,previous_snapshot=previous_snapshot)
            if not valid: raise ValueError('native clamp membership/target/position/L2 check failed at step '+str(i))
            if i>profile['stationary_after_step'] and any(f.get('max_actual_position_error_m',0)>profile['stationary_position_tolerance_m'] for f in findings):
                raise ValueError('held pins violate unchanged stationary tolerance')
            metrics=shape_metrics(p,[n['velocity'] for n in nodes],mass,setup)
            metrics.update(step=i,time_s=row['time'],clamp_checks=findings); history.append(metrics); previous_snapshot=snapshot
    if len(history)!=201 or not math.isclose(history[0]['mass_kg'],float(setup[3].sum()*c['density']*c['thickness']),rel_tol=1e-8):
        raise ValueError('incomplete trajectory or total mass mismatch')
    measured={'status':'PASS','frames':history,'native_frame_count':201,'acceptance':profile,
        'scope':'Source-native engineering criteria; not a material calibration or continuous collision certificate.'}
    if write: immutable_json(root/'metrics.json',measured)
    elif load(root/'metrics.json')!=measured: raise ValueError('remeasurement differs from retained metrics')
    return measured


def child(root):
    from clothbenchagent.cipc_shell_driver import run
    root=Path(root); plan=load(root/'plan.json'); audit_inputs(plan); limits=plan['limits']; case=plan['case']
    resource.setrlimit(resource.RLIMIT_AS,(limits['address_space_bytes'],)*2); resource.setrlimit(resource.RLIMIT_FSIZE,(limits['output_bytes'],)*2)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    run(load(root/'config.json'),plan['repository'],plan['build'],root/'execution',case['steps'],development_motion=case['motion'],development_output_bytes=limits['output_bytes'])


def execute(plan):
    root=Path(plan['root']); audit_inputs(plan); stats=os.statvfs(str(ROOT)); limits=plan['limits']
    if stats.f_bavail*stats.f_frsize<limits['disk_reserve_bytes']+limits['output_bytes']: raise ValueError('insufficient fresh-run disk reserve')
    start=time.monotonic(); result={'status':'ERROR','candidate_id':'S02','model_calls':0,'formal_ready':False,'agent_closed_loop_success':False,'plan_sha256':file_digest(root/'plan.json')}
    env=dict(os.environ,CBA_RUN_ID=plan['case']['id'],CBA_STAGE='material_study',PYTHONPATH=str(ROOT),OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    with (root/'stdout.txt').open('xb') as out,(root/'stderr.txt').open('xb') as err:
        try:
            proc=subprocess.run([plan['python'],'-B',str(Path(__file__).resolve()),'--root',str(root),'--child'],cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=limits['seconds_per_case'])
            result['returncode']=proc.returncode
            if proc.returncode==0: result['status']=measure(root,True)['status']
        except (ValueError,KeyError,OSError,subprocess.TimeoutExpired) as exc: result['error']=type(exc).__name__+': '+str(exc)
    audit_inputs(plan); result['wall_seconds_including_measurement']=time.monotonic()-start
    result['artifacts']={p.relative_to(root).as_posix():file_digest(p) for p in sorted(root.rglob('*')) if p.is_file()}
    immutable_json(root/'result.json',result); print(json.dumps({k:v for k,v in result.items() if k!='artifacts'}),flush=True); return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--previous'); p.add_argument('--execute',action='store_true'); p.add_argument('--child',action='store_true'); p.add_argument('--audit',action='store_true'); a=p.parse_args()
    if a.child: child(a.root)
    elif a.audit:
        result=measure(a.root); print(json.dumps({'status':result['status'],'frames':result['native_frame_count']}))
    elif a.execute and a.previous: sys.exit(0 if execute(freeze(a.root,a.previous))['status']=='PASS' else 1)
    else: p.error('explicit operation required')
