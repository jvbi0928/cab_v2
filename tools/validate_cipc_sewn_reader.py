"""Finite sewn/prescribed-surface reader non-interference, NOT target authoring.

Runs an owner fixture program with the exact pristine upstream binary in three
fresh processes: no reader, import only, repeated before/after readback. Uses
retained tiny probe assets as DATA only. No candidate code is imported and no
garment target answer is made available to the internal Agent.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import resource
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json


def preload(name,path,sha):
    if file_digest(path)!=sha:raise ValueError('changed finite-control binary')
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
    return module


def child(path):
    cfg=load(path);out=Path(cfg['output']);task=cfg['task'];c=task['configuration']
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
    resource.setrlimit(resource.RLIMIT_CPU,(300,300));resource.setrlimit(resource.RLIMIT_FSIZE,(256*1024**2,256*1024**2))
    j=preload('JGSL',cfg['binary'],cfg['binary_sha256'])
    sys.path.insert(0,str(Path(cfg['repository'])/'Python'));import Drivers
    reader=None
    if cfg['mode']!='pristine':reader=preload('CBAReadOnly',cfg['reader'],cfg['reader_sha256'])
    sys.argv=['sewn_reader_control'];sim=Drivers.FEMDiscreteShellBase('double',3)
    sim.output_folder=str(out/'native')+'/';Path(sim.output_folder).mkdir()
    v=j.Vector3d;zero=v(0,0,0);axis=v(0,1,0)
    sim.gravity=v(*c['gravity_m_per_s2']);sim.dt=sim.frame_dt=c['nominal_time_step_s']
    sim.withCollision=True;sim.PNTol=c['solver']['newton_residual_tolerance']
    sim.mu=c['contact']['friction_coefficient'];sim.epsv2=c['contact']['friction_velocity_epsilon_squared_m2_per_s2']
    sim.fricIterAmt=c['contact']['friction_iterations'];sim.zeroVel=False
    objs={o['role']:o for o in task['objects']}
    paper=task['assets'][objs['paper_garment']['asset']]['path'];body=task['assets'][objs['prescribed_surface']['asset']]['path']
    from clothbenchagent.cipc_garment_assets import read_native_obj
    n=len(read_native_obj(paper,True)['vertices']);b=len(read_native_obj(body)['vertices'])
    sim.add_garment_3D(paper,zero,v(1,1,1),zero,axis,0.)
    sim.add_shell_3D(body,zero,zero,axis,0.)
    sim.set_DBC_with_range(zero,v(1,1,1),zero,zero,axis,0.,j.Vector4i(n,0,n+b,-1))
    m=c['shell_material'];sim.initialize(m['mass_density_kg_per_m3'],m['young_modulus_pa'],m['poisson_ratio'],m['thickness_m'],0)
    sim.initialize_garment();sim.bendingStiffMult=m['bending_stiffness_multiplier']
    sl=m['strain_limiting'];sim.s=j.Vector2d(*sl['limit']);sim.sHat=j.Vector2d(*sl['threshold']);sim.kappa_s=j.Vector2d(*sl['stiffness_pa'])
    sim.k_stitch=c['sewing']['target_stiffness_n_per_m']
    contact=c['contact'];sim.initialize_OIPC(contact['barrier_activation_distance_m'],contact['surface_offset_m'],contact['barrier_stiffness_multiplier'])
    (out/'readback').mkdir();read_count=0
    def capture(label):
        nonlocal read_count
        if cfg['mode']!='read':return
        value=reader.snapshot(sim)
        if value!=reader.snapshot(sim):raise ValueError('repeated passive read changed storage')
        immutable_json(out/'readback'/(label+'.json'),value);read_count+=1
    capture('0000_after');sim.write(0)
    # A fixed finite installation control, not the adapter's initialization
    # controller and not a sewing-success claim. Exercise a velocity reset,
    # effective-force change, nonzero sewing, and two distinct body targets.
    forces=[float(x) for x in sim.bodyForce]
    poses=c['motion']['pose_assets']
    if len(poses)<2:raise ValueError('two prescribed source poses required')
    for i in range(1,5):
        if i==1:
            j.MeshIO.Zero_Velocity(sim.nodeAttr)
            for k in range(len(forces)):sim.bodyForce[k]=forces[k]*.5
        if i==2:
            for k in range(len(forces)):sim.bodyForce[k]=forces[k]
        if i>=3:j.FEM.Load_Dirichlet(task['assets'][poses[i-3]]['path'],n,zero,sim.DBC)
        capture('%04d_before'%i);sim.advance_one_time_step(sim.dt);capture('%04d_after'%i);sim.write(i)
    immutable_json(out/'terminal.json',dict(steps=4,time_s=sim.t,iterations=sim.PNIterCount,
        terminated=j.Get_Parameter('Terminate',False)))
    immutable_json(out/'read_coverage.json',dict(mode=cfg['mode'],read_boundaries=read_count))


def validate(workspace,job,output):
    from clothbenchagent.adapter_reference_validation import archived_probe
    from clothbenchagent.cipc_solver_policy import verify_installation
    from clothbenchagent.cipc_sewn_audit import inspect_probe
    from clothbenchagent.process_receipt import run_process
    from clothbenchagent.cipc_passive_readback import normalize,native_counters
    base=verify_installation();probe=archived_probe(workspace,job);audit=inspect_probe(probe)
    preloads={r['module']:r['path'] for r in probe['environment']['preloads']}
    if preloads['JGSL']!=base['binary']:raise ValueError('finite controls require exact pristine upstream numerical binary')
    output=Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh explicit control directory required')
    output.mkdir(parents=True);inputs=output/'inputs';inputs.mkdir()
    task=json.loads(json.dumps(probe['task']))
    for aid,item in task['assets'].items():
        src=Path(probe['input_root'])/item['path'][8:];dest=inputs/(aid+src.suffix)
        shutil.copyfile(str(src),str(dest));item['path']=str(dest)
        if file_digest(dest)!=item['sha256']:raise ValueError('control asset copy changed')
    plan=dict(schema_version='cipc-sewn-reader-control-v1',probe_identity=probe['identity'],
        baseline=base,reader=preloads['CBAReadOnly'],reader_sha256=probe['environment']['files'][preloads['CBAReadOnly']],
        worker_sha256=file_digest(__file__),task=task,steps=4,modes=['pristine','import_only','read'],
        policy='Exact exported native bytes and terminal counters/time; no fitted tolerance.',
        role='external finite installation control; no candidate code, no target scene, no model call')
    immutable_json(output/'plan.json',plan);runs={}
    for mode in plan['modes']:
        folder=output/mode;folder.mkdir();(folder/'output').mkdir();(folder/'process').mkdir()
        cfg=dict(task=task,output=str(folder),mode=mode,repository=base['repository'],binary=base['binary'],
            binary_sha256=base['binary_sha256'],reader=plan['reader'],reader_sha256=plan['reader_sha256'])
        path=immutable_json(folder/'config.json',cfg)
        env=dict(PATH='/usr/bin:/bin',LANG='C.UTF-8',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',PYTHONNOUSERSITE='1')
        proc=run_process([base['python'],'-B',str(Path(__file__).resolve()),'--child',str(path)],folder,env,300,folder/'process')
        row=dict(process=proc)
        if proc['returncode']==0 and not proc['timed_out']:
            row.update(files={p.name:file_digest(p) for p in (folder/'native').iterdir() if p.suffix in ('.obj','.txt')},terminal=load(folder/'terminal.json'))
        runs[mode]=row;print(mode+': '+str(proc['returncode']),flush=True)
        immutable_json(folder/'execution.json',row)
        if 'terminal' not in row:break
    equal=len(runs)==3 and all(r.get('files')==runs['pristine'].get('files') and r.get('terminal')==runs['pristine'].get('terminal') for r in runs.values())
    measured={}
    if equal:
        states=[normalize(load(output/'read/readback'/('%04d_after.json'%i))) for i in range(5)]
        initial=load(output/'read/readback/0000_after.json')
        counts=native_counters((output/'read/native/counter.txt').read_text(),True,4)
        if states[-1]['driver_iterations']!=counts['iterations'] or not initial['stitches'] or len(initial['stitch_ratio'])!=len(initial['stitches']):
            raise ValueError('missing sewn storage/counter coverage')
        measured=dict(states=5,read_boundaries=load(output/'read/read_coverage.json')['read_boundaries'],
            stitches=len(initial['stitches']),prescribed_vertices=len(initial['constraints']),
            iterations=counts['iterations'],contact_steps=sum(bool(s['contact_stencil_count']) for s in counts['steps']))
    result=dict(schema_version=plan['schema_version'],status='PASS_NONINTERFERENCE_ONLY' if equal else 'FAILED',
        plan_sha256=file_digest(output/'plan.json'),probe_boundary_audit=audit,runs=runs,coverage=measured,
        model_invocations=0,candidate_code_executed=False,adapter_registered=False,scene_accepted=False,
        limitations=['Finite tiny sewn/prescribed-surface control only, not full garment/contact correctness.',
            'Caller-boundary copying is not a C++ consumed-input witness.'],
        evidence={str(p):file_digest(p) for p in output.rglob('*') if p.is_file()})
    immutable_json(output/'report.json',result);print(result['status'],flush=True)
    return 0 if equal else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--child',type=Path);p.add_argument('--workspace',type=Path);p.add_argument('--job');p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.child:child(a.child)
    else:sys.exit(validate(a.workspace,a.job,a.output))
