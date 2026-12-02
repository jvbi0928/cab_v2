"""Installation parity checks, NOT internal-Agent or target-scene evidence.

Runs untouched upstream, observer-disabled, and observer-enabled builds on the
same bounded fixtures. Neither old drivers/assets nor these fixture answers
are made available to autonomous workspaces. Never auto-admits a binary.
"""
import argparse
import json
import os
from pathlib import Path
import resource
from decimal import Decimal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load

CASES={
    'pinned':dict(cells=[44,42],steps=100,dt=.04,height=0.,pins=True,solid=False,collision=True),
    'free':dict(cells=[10,8],steps=8,dt=.02,height=.4,pins=False,solid=False,collision=False),
    'contact':dict(cells=[16,16],steps=30,dt=.02,height=.34,pins=False,solid=True,collision=True),
}

COMPARISON_POLICY=dict(schema_version='upstream-observation-comparison-v3',
    enabled_vs_disabled='exact bytes for every native OBJ, residual, stretch and counter export',
    upstream_vs_recompiled='identical topology, counts, time and per-step iteration/contact counters; coordinate errors bounded by one printed unit at the largest exported coordinate magnitude in the compared frame',
    stopping_metric_absolute_tolerance_m_per_s=1e-6,
    reason='Upstream uses %le (seven significant digits). Additive bindings change LTO code layout; byte equality is reported separately, not claimed.',
    limitations='Finite fixtures and quantized upstream positions, not all-input equivalence or full-precision baseline-state comparison. No task acceptance threshold is changed.')


def compare_exports(baseline, candidate):
    """Check geometry at the ACTUAL printer resolution, not a tuned scene tolerance."""
    maximum=0.;count=0;identical=True
    paths=sorted(p.name for p in baseline.iterdir() if p.suffix in ('.obj','.txt'))
    if paths!=sorted(p.name for p in candidate.iterdir() if p.suffix in ('.obj','.txt')):
        raise ValueError('native export inventory differs')
    for name in paths:
        left=(baseline/name).read_text();right=(candidate/name).read_text()
        identical=identical and left==right
        a=left.splitlines();b=right.splitlines()
        if len(a)!=len(b):raise ValueError('native row count differs: '+name)
        if name.endswith('.obj'):
            # Compare in a common physical length scale. A per-coordinate
            # relative criterion becomes arbitrarily strict near a zero plane
            # and can reject sub-nanometre roundoff while allowing larger errors
            # elsewhere. The native frame's worst printer resolution is the
            # explicit absolute bound, not a fitted solver/scene threshold.
            coordinates=[Decimal(v) for line in a+b if line.startswith('v ') for v in line.split()[1:]]
            if not coordinates or any(not v.is_finite() for v in coordinates):raise ValueError('nonfinite/empty native geometry')
            q=max(Decimal(10)**v.as_tuple().exponent for v in coordinates if v!=0) if any(coordinates) else Decimal(0)
            for x,y in zip(a,b):
                xx=x.split();yy=y.split()
                if xx and xx[0]=='v':
                    if len(xx)!=4 or len(yy)!=4 or yy[0]!='v':raise ValueError('invalid native coordinate row')
                    for u,v in zip(xx[1:],yy[1:]):
                        du,dv=Decimal(u),Decimal(v)
                        if not du.is_finite() or not dv.is_finite():raise ValueError('nonfinite native position')
                        error=abs(du-dv);maximum=max(maximum,float(error));count+=1
                        if error>q:raise ValueError('position difference exceeds upstream export precision: '+name)
                elif x!=y:raise ValueError('native topology differs: '+name)
        elif name=='counter.txt' and left!=right:
            raise ValueError('per-step iteration/contact decisions differ')
        elif name=='residual.txt':
            for x,y in zip(a,b):
                xx=list(map(float,x.split()));yy=list(map(float,y.split()))
                if len(xx)!=5 or len(yy)!=5 or xx[0]!=yy[0]:raise ValueError('native residual sequence differs')
                if abs(xx[4]-yy[4])>COMPARISON_POLICY['stopping_metric_absolute_tolerance_m_per_s']:
                    raise ValueError('native stopping metric differs beyond the declared numerical bound')
    return dict(all_exported_bytes_equal=identical,position_components_compared=count,
        maximum_position_error_m=maximum,positions_within_native_print_unit=True,
        per_step_counters_identical=True)


def child(config):
    cfg=load(config);out=Path(cfg['output']);case=cfg['case']
    resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    resource.setrlimit(resource.RLIMIT_FSIZE,(2*1024**3,2*1024**3))
    resource.setrlimit(resource.RLIMIT_CPU,(600,600))
    sys.path.insert(0,cfg['build'])
    import JGSL
    if file_digest(JGSL.__file__)!=cfg['binary_sha256']:raise ValueError('wrong parity binary')
    sys.path.insert(0,str(Path(cfg['repository'])/'Python'))
    import Drivers
    sys.argv=['parity']
    (out/'output').mkdir(exist_ok=True)
    sim=Drivers.FEMDiscreteShellBase('double',3)
    sim.output_folder=str(out/'output/parity')+'/'
    V=JGSL.Vector3d
    sim.gravity=V(0,-9.81,0);sim.dt=sim.frame_dt=case['dt'];sim.frame_num=case['steps']
    sim.PNTol=.001;sim.mu=.2 if case['solid'] else 0
    sim.withCollision=case['collision']
    sim.bendingStiffMult=100
    sim.s=JGSL.Vector2d(1.01,0);sim.kappa_s=JGSL.Vector2d(1000,0)
    sim.add_shell_3D(cfg['cloth'],V(0,case['height'],0),V(0,0,0),V(0,1,0),0)
    nx,nz=case['cells'];n=(nx+1)*(nz+1);e=2*nx*nz
    if case['pins']:
        pin_boxes=[((-.1,-.1,-.1),(.001,1.1,.001)),((.999,-.1,-.1),(1.1,1.1,.001))]
        if case.get('four_corners'):
            pin_boxes += [((-.1,-.1,.999),(.001,1.1,1.1)),((.999,-.1,.999),(1.1,1.1,1.1))]
        for lo,hi in pin_boxes:
            sim.set_DBC(V(*lo),V(*hi),V(0,0,0),V(0,0,0),V(0,1,0),0)
    if case['solid']:
        sim.add_object_3D(cfg['solid'],V(*case.get('solid_center',[0,0,0])),V(0,0,0),V(0,1,0),0,V(1,1,1))
        if case.get('fixed_solid',True):
            sim.set_DBC_with_range(V(-.1,-.1,-.1),V(1.1,1.1,1.1),V(0,0,0),V(0,0,0),V(0,1,0),0,
                JGSL.Vector4i(n,e,n+125,384))
    sim.initialize(472.641509,8210.,.243,.000318,0)
    if case['solid']:sim.initialize_added_objects(V(0,0,0),1000.,1e6,.3)
    sim.initialize_OIPC(.001,0)
    observed=cfg['mode']=='observed'
    if cfg['mode']!='pristine':
        JGSL.Set_Parameter('CBA.observe',observed)
        JGSL.Set_Parameter('CBA.observe_fixed_volumes',case['solid'])
        JGSL.FEM.DiscreteShell.CBA_Reset_Observation()
    initial=None;records=[]
    passive=None
    if cfg.get('passive_reader'):
        if cfg['mode']!='pristine':raise ValueError('passive controls must use pristine solver')
        import importlib.util
        path=cfg['passive_reader']['binary']
        if file_digest(path)!=cfg['passive_reader']['sha256']:raise ValueError('passive reader changed')
        module_spec=importlib.util.spec_from_file_location('CBAReadOnly',path)
        passive=importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(passive)
        (out/'readback').mkdir()
    def capture(i):
        nonlocal initial
        if passive is not None and cfg['passive_reader']['enabled']:
            snapshot=passive.snapshot(sim)
            # Two reads without a solve must not change native state.
            if snapshot!=passive.snapshot(sim):raise ValueError('passive reader is not repeatable')
            immutable_json(out/'readback'/('%04d.json'%i),snapshot)
        if observed:
            from clothbenchagent.cipc_interface_probe import _normalize
            # Single shell + fixed volume: preserve loader ranges independently
            # of Vector4i's new read-only Python accessors.
            parts=None
            if case['solid']:
                parts=[dict(object_id='cloth',kind='shell',range=[0,0,n,e]),
                    dict(object_id='obstacle',kind='fixed_volume',range=[n,0,n+125,384])]
            row,raw,entry=_normalize(sim,JGSL.FEM.DiscreteShell,True,initial,i,components=parts)
            if i==0:initial=entry
            if row['sequence']!=i or row['process_integrator_calls']!=i:raise ValueError('bad entry/completion witness')
            step=raw['snapshot']['step']
            if row['collision']!=case['collision']:raise ValueError('native collision switch differs from control')
            if i and (not step['converged'] or step['iterations']<=0):raise ValueError('bad native convergence witness')
            records.append(dict(index=i,time=sim.t,step=step,positions_sha256=__import__('hashlib').sha256(
                json.dumps(row['positions'],allow_nan=False).encode()).hexdigest()))
    capture(0);sim.write(0)
    for i in range(1,case['steps']+1):
        sim.advance_one_time_step(sim.dt)
        capture(i);sim.write(i)
    immutable_json(out/'terminal.json',dict(steps=case['steps'],time=sim.t,iterations=sim.PNIterCount,
        terminate=JGSL.Get_Parameter('Terminate',False)))
    if observed:
        if case['solid'] and not any(r['step'].get('stencils') for r in records):
            raise ValueError('contact fixture never exercised a native contact; no contact coverage claim')
        immutable_json(out/'observations.json',records)


def validate(observer_root, output=None, resume=False):
    from clothbenchagent.cipc_solver_policy import verify_installation
    from clothbenchagent.cipc_upstream_observer import overlay_contents
    from clothbenchagent.production_blender import cloth,write_obj,write_vtk
    from clothbenchagent.tet_sphere import generate_tet_sphere
    base=verify_installation();observer_root=Path(observer_root).resolve()
    build=observer_root/'build';binary=next(build.glob('JGSL*.so'))
    built=load(build/'build_result.json');manifest=load(build/'build_manifest.json')
    if built.get('status')!='BUILT' or built['sha256']!=file_digest(binary):raise ValueError('unbuilt observer')
    overlay=Path(manifest['include_overlay'])
    contents=overlay_contents(base['repository'])
    if set(contents)!={p.relative_to(overlay).as_posix() for p in overlay.rglob('*.h')}:raise ValueError('extra/missing overlay')
    if any((overlay/k).read_text()!=v for k,v in contents.items()):raise ValueError('overlay differs from reviewed additive generator')
    root=Path(output).absolute() if output else observer_root/'parity'
    if root!=root.resolve() or (root.exists() and not resume):raise ValueError('fresh output or explicit resume required')
    root.mkdir(exist_ok=resume)
    policy_path=root/'comparison_policy_v3.json'
    if policy_path.exists():
        if load(policy_path)!=COMPARISON_POLICY:raise ValueError('validation policy changed within the same revision')
    else:immutable_json(policy_path,COMPARISON_POLICY)
    report=dict(schema_version='cipc-upstream-observer-parity-v1',scope='external installation validation; not autonomous or physics certification',
        baseline_sha256=base['binary_sha256'],observer_sha256=file_digest(binary),
        validator_sha256=file_digest(__file__),comparison_policy=COMPARISON_POLICY,
        prior_byte_equality_failure_retained=resume,cases={},status='RUNNING')
    for name,case in CASES.items():
        folder=root/name;folder.mkdir(exist_ok=resume)
        vertices,faces=cloth(dict(shape='rectangle',size=[1.,1.],segments=case['cells']))
        if not (folder/'cloth.obj').exists():write_obj(folder/'cloth.obj',vertices,faces)
        if case['solid']:
            sphere=generate_tet_sphere(.16,4)
            if not (folder/'solid.vtk').exists():write_vtk(folder/'solid.vtk',sphere['vertices'],sphere['tets'])
        runs={}
        for mode in ('pristine','disabled','observed'):
            out=folder/mode
            chosen=Path(base['build']) if mode=='pristine' else build
            cfg=dict(case=case,mode=mode,repository=base['repository'],build=str(chosen),output=str(out),
                binary_sha256=file_digest(next(chosen.glob('JGSL*.so'))),cloth=str(folder/'cloth.obj'),solid=str(folder/'solid.vtk'))
            retained=resume and (out/'terminal.json').is_file()
            if retained:
                if load(out/'config.json')!=cfg:raise ValueError('retained parity configuration differs')
            else:
                out.mkdir()
                immutable_json(out/'config.json',cfg)
            env=dict(os.environ,OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
            started=time.monotonic()
            if not retained:
                with (out/'stdout.txt').open('x') as log:
                    proc=subprocess.run([base['python'],'-B',str(Path(__file__).resolve()),'--child',str(out/'config.json')],cwd=str(out),
                        env=env,stdout=log,stderr=subprocess.STDOUT,timeout=900)
                if proc.returncode:raise RuntimeError(name+'/'+mode+' failed; see '+str(out/'stdout.txt'))
            native=out/'output/parity'
            files={p.name:file_digest(p) for p in native.iterdir() if p.suffix in ('.obj','.txt')}
            if sum(p.startswith('shell') for p in files)!=case['steps']+1:raise ValueError('incomplete parity frame sequence')
            terminal=load(out/'terminal.json')
            if terminal['terminate'] or abs(terminal['time']-case['steps']*case['dt'])>1e-10:raise ValueError('incomplete parity time')
            runs[mode]=dict(files=files,terminal=terminal,validation_seconds=time.monotonic()-started,
                reused_completed_installation_control=retained)
            print(json.dumps(dict(case=name,mode=mode,terminal=terminal)),flush=True)
        switched_equal=runs['disabled']['files']==runs['observed']['files']
        comparison_error=None;comparison=None
        try:
            if not switched_equal:raise ValueError('turning observation on changes the native numerical output')
            if any(runs[m]['terminal']!=runs['pristine']['terminal'] for m in ('disabled','observed')):
                raise ValueError('native final time/iterations differ')
            comparison=compare_exports(folder/'pristine/output/parity',folder/'observed/output/parity')
        except ValueError as exc:
            comparison_error=str(exc)
        observations=load(folder/'observed/observations.json',max_bytes=16*1024**2)
        contact_steps=sum(bool(r['step'].get('stencils')) for r in observations)
        if case['solid'] and not contact_steps:raise ValueError('missing real native contact coverage')
        report['cases'][name]=dict(parameters=case,runs=runs,comparison=comparison,
            parity_verified=comparison_error is None,comparison_error=comparison_error,
            observer_enabled_disabled_bytes_identical=switched_equal,
            native_contact_steps=contact_steps,
            observations_sha256=file_digest(folder/'observed/observations.json'))
    report['shell_parity_verified']=all(report['cases'][k]['parity_verified'] for k in ('pinned','free'))
    report['fixed_volume_parity_verified']=report['cases']['contact']['parity_verified']
    report['status']=('PASSED' if all(c['parity_verified'] for c in report['cases'].values()) else
        'PARTIAL_SHELL_ONLY' if report['shell_parity_verified'] else 'FAILED')
    immutable_json(root/'report.json',report)
    print(json.dumps(dict(status=report['status'],report=str(root/'report.json'))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--observer-root',type=Path);g.add_argument('--child',type=Path)
    p.add_argument('--output',type=Path,help='Fresh validation output; preserves failed attempts')
    p.add_argument('--resume',action='store_true',help='Recheck retained complete controls; do not overwrite their native data')
    a=p.parse_args()
    if a.child:child(a.child)
    else:validate(a.observer_root,a.output,a.resume)
