"""Bounded, fresh-process garment initialization with frozen-source provenance."""
import argparse
import json
import math
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_initialization import policy,validate_policy
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.garment_dynamics import DEFAULT_MOTION_ACCURACY,MOTION_ACCURACY_POLICIES
from clothbenchagent.garment_seam_quality import (DEFAULT_SEAM_QUALITY,SEAM_QUALITY_POLICIES,
    seam_quality_policy,validate_seam_quality,seam_groups)


class InterruptedRun(Exception):
    def __init__(self,signum):
        self.signum=signum


def stop_group(child):
    try:os.killpg(child.pid,signal.SIGTERM)
    except ProcessLookupError:pass
    try:child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:os.killpg(child.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        child.wait()


def checked_body_bundle(base, bundle, observer_build):
    """A derived body cannot silently lose or substitute its motion binding."""
    record=base.get('body_variant_bundle')
    if bundle and not observer_build:
        raise ValueError('body motion bundle requires the native observer build')
    if bool(record)!=bool(bundle):
        raise ValueError('reference and explicit body motion bundle must be bound together')
    if not bundle:return None
    from clothbenchagent.cipc_body_variant import checked_file
    path=checked_file(record)
    if path!=Path(bundle).resolve():
        raise ValueError('body motion bundle differs from the bound reference')
    return path


def run(a):
    bundle_arg=getattr(a,'body_motion_bundle',None)
    observer_build=getattr(a,'observer_build',None)
    if bundle_arg and not observer_build:
        raise ValueError('body motion bundle requires the native observer build')
    if not observer_build and (getattr(a,'seam_quality_policy',DEFAULT_SEAM_QUALITY)!=DEFAULT_SEAM_QUALITY or
                               getattr(a,'seam_panel_mesh',None)):
        raise ValueError('dynamic seam quality and panel diagnostics require continuous observer mode')
    base=json.loads(Path(a.reference_request).read_text())
    body_bundle=checked_body_bundle(base,bundle_arg,observer_build)
    output=Path(a.output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh canonical output required')
    if not 1<=a.max_steps<=200 or not 1<=a.timeout_seconds<=7200:raise ValueError('bounded experiment required')
    config=policy(a.mode,a.target)
    if a.policy:
        config=json.loads(Path(a.policy).read_text());validate_policy(config)
    repo=Path(base['repository']);build=Path(base['build']);stage=Path(base['stage']);body=Path(base['body'])
    if not read_native_obj(stage,True)['stitches']:raise ValueError('explicitly sewn garment required')
    read_native_obj(body)
    # Reuse only configured solver/body and the previously generated *flat paper*
    # fixture. Never load a draped cloth export or a native clothing asset.
    for p in (stage,body,*build.glob('JGSL*.so')):
        if base['inputs'].get(str(p))!=file_digest(p):raise ValueError('reference native/fixture identity changed')
    if len(list(build.glob('JGSL*.so')))!=1:raise ValueError('unique native binary required')
    dynamics=None;extra_inputs={}
    if getattr(a,'observer_build',None):
        from clothbenchagent.garment_dynamics import motion_manifest
        from tools.prepare_cipc_garment_overlay import transform
        if config['target']!='gravity':raise ValueError('dynamics requires full-gravity initialization')
        build=Path(a.observer_build).resolve()
        bm=json.loads((build/'build_manifest.json').read_text());br=json.loads((build/'build_result.json').read_text())
        if br['status']!='BUILT' or not br['sources_unchanged_during_build'] or file_digest(br['binary'])!=br['sha256']:
            raise ValueError('unverified native observer build')
        if Path(br['binary']).parent!=build or len(list(build.glob('JGSL*.so')))!=1:raise ValueError('wrong observer binary')
        for p,sha in bm['source_hashes'].items():
            if file_digest(p)!=sha:raise ValueError('observer source changed: '+p)
        originals=repo/'Library/FEM/Shell'
        implicit,shell=transform((originals/'IMPLICIT_EULER.h').read_text(),(originals/'DISCRETE_SHELL.h').read_text())
        for name,content in [('IMPLICIT_EULER.h',implicit),('DISCRETE_SHELL.h',shell),
                ('CBA_SHELL_STATE.h',(ROOT/'native_patches/CBA_SHELL_STATE.h').read_text()),
                ('CBA_GARMENT_TRACE.h',(ROOT/'native_patches/CBA_GARMENT_TRACE.h').read_text()),
                ('CBA_STITCH_COLLISION.h',(ROOT/'native_patches/CBA_STITCH_COLLISION.h').read_text())]:
            found=[Path(p) for p in bm['source_hashes'] if Path(p).name==name and not str(p).startswith(str(repo)+'/')]
            if len(found)!=1 or found[0].read_text()!=content:raise ValueError('observer overlay does not match reviewed instrumentation')
        if not math.isfinite(a.static_seconds) or not .2<=a.static_seconds<=10:raise ValueError('bounded static window required')
        motion=motion_manifest(repo,body,a.sequence,a.motion_frames,body_bundle,
            accuracy_policy=getattr(a,'motion_accuracy_policy',DEFAULT_MOTION_ACCURACY))
        if abs(a.static_seconds/motion['dt']-round(a.static_seconds/motion['dt']))>1e-9:
            raise ValueError('static duration must contain whole native steps')
        if body_bundle and file_digest(body_bundle)!=base['body_variant_bundle']['sha256']:
            raise ValueError('bound body motion bundle changed during verification')
        if 'body_variant' in motion:
            extra_inputs.update(motion['body_variant']['inputs'])
            for name in ('cipc_body_variant.py','body_mesh_projection.py'):
                path=ROOT/'clothbenchagent'/name;extra_inputs[str(path)]=file_digest(path)
        dynamics=dict(static_steps=int(math.ceil(a.static_seconds/motion['dt']-1e-12)),
            requested_static_seconds=a.static_seconds,motion=motion)
        quality=seam_quality_policy(getattr(a,'seam_quality_policy',DEFAULT_SEAM_QUALITY))
        validate_seam_quality(quality,config)
        dynamics['seam_quality_policy']=quality
        if getattr(a,'seam_panel_mesh',None):
            mesh_path=Path(a.seam_panel_mesh).resolve()
            panel_mesh=json.loads(mesh_path.read_text())
            dynamics['seam_groups']=seam_groups(panel_mesh,read_native_obj(stage,True)['stitches'])
            dynamics['seam_panel_mesh']=dict(path=str(mesh_path),sha256=file_digest(mesh_path))
            extra_inputs[str(mesh_path)]=file_digest(mesh_path)
        if quality['name']=='dynamic-3mm-v1':
            if not getattr(a,'seam_panel_mesh',None) or panel_mesh.get('target_spacing_m')!=.01:
                raise ValueError('dynamic-3mm-v1 requires a bound nominal 10 mm panel mesh')
        if getattr(a,'stability_policy','bounded-v1')=='bounded-v1':
            from clothbenchagent.stability_window import window_policy
            dynamics['stability_window']=window_policy(motion['dt'],dynamics['static_steps'],
                qualification_seconds=config['free_window_s'],extra_seconds=getattr(a,'settling_seconds',10.))
        extra_inputs.update(bm['source_hashes'])
        extra_inputs.update({str(build/k):file_digest(build/k) for k in ('build_manifest.json','build_result.json')})
        extra_inputs.update({f['path']:f['sha256'] for f in motion['frames']})
        extra_inputs.update({str(ROOT/p):file_digest(ROOT/p) for p in
            ('clothbenchagent/garment_dynamics.py','clothbenchagent/stability_window.py',
             'tools/audit_garment_dynamics.py','tools/prepare_cipc_garment_overlay.py','tools/prepare_cipc_state_overlay.py')})
    reader=Path(base['seam_reader']);extension=json.loads((reader/'build_result.json').read_text())
    manifest=json.loads((reader/'build_manifest.json').read_text())
    if extension['status']!='BUILT' or file_digest(extension['binary'])!=extension['sha256']:raise ValueError('invalid seam reader')
    for p,sha in manifest['source_hashes'].items():
        if file_digest(p)!=sha:raise ValueError('native seam bridge changed')
    paths=[stage,body,*build.glob('JGSL*.so'),Path(__file__).resolve(),
        reader/'build_manifest.json',reader/'build_result.json',Path(extension['binary']),
        ROOT/'tools/garment_initialization_child.py',ROOT/'tools/measure_garment_initialization.py',
        ROOT/'tools/audit_cipc_sewing.py',ROOT/'clothbenchagent/garment_initialization.py',
        ROOT/'clothbenchagent/garment_dynamics.py',
        ROOT/'clothbenchagent/garment_seam_quality.py',
        ROOT/'clothbenchagent/cipc_garment_initialization.py',ROOT/'clothbenchagent/garment_geometry.py',
        ROOT/'clothbenchagent/garment_sewing_checks.py',ROOT/'clothbenchagent/cipc_garment_assets.py',
        ROOT/'clothbenchagent/contracts/scene_package.py',repo/'Python/Drivers/SimulationBase.py',
        repo/'Python/Drivers/FEMDiscreteShellBase.py']
    inputs=dict(manifest['source_hashes']);inputs.update(extra_inputs);inputs.update({str(p):file_digest(p) for p in paths})
    inputs[str(Path(a.reference_request).resolve())]=file_digest(a.reference_request)
    production=None
    if base.get('production_receipt'):
        from clothbenchagent.garment_production_contract import validate_parent_production
        production,bound_inputs=validate_parent_production(base)
        inputs.update(bound_inputs)
        for name in ('garment_production_contract.py','sewn_catalog_production.py','sewn_catalog_plan.py',
                'sewn_garment_plan.py','garment_library.py','garment_outfit.py'):
            source=ROOT/'clothbenchagent'/name;inputs[str(source)]=file_digest(source)
    output.mkdir(parents=True)
    request=dict(schema='garment-initialization-engineering-v1',repository=str(repo),build=str(build),
        stage=str(stage),body=str(body),seam_reader=str(reader),output=str(output),policy=config,
        geometry_seam_tolerance_m=config['seam_max_m'],
        max_steps=a.max_steps,timeout_s=a.timeout_seconds,geometry_python='/home/gts/garmentcode_env/bin/python',
        inputs=inputs,reference_request_sha256=file_digest(a.reference_request),
        scope='same freshly generated flat-paper fixture for controlled ablation; reused native static body/solver',
        newly_generated_in_this_run=False,reused_draped_garment=False,autonomous_nl=False,model_calls=0,physics_accepted=False)
    if dynamics:request['dynamics']=dynamics
    if production:
        request['input_production_provenance']=production
        request['scope']='Flat paper freshly generated by the parent workflow, initialized here from scratch; native body/solver reused. This child alone makes no autonomous-NL claim.'
    immutable_json(output/'request.json',request)
    # Archive exactly the reviewed Python/C++ sources; no credential/environment dump.
    import zipfile
    with zipfile.ZipFile(str(output/'implementation_sources.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(inputs):
            p=Path(path)
            if p.suffix in ('.py','.cpp','.h'):
                archive.write(str(p),str(p).lstrip('/'))
    env=dict(os.environ,CIPC_OUTPUT_FOLDER=str(output/'native'),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    for k in ('CBA_NATIVE_OBSERVATIONS','CIPC_MAX_FRAMES','LD_PRELOAD'):env.pop(k,None)
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(12*1024**3,12*1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2))
    started=time.monotonic();timed_out=False;interrupted_signal=None
    with (output/'native_stdout.txt').open('x') as log:
        child=subprocess.Popen(['/home/gts/anaconda3/envs/IPC/bin/python','-B',str(ROOT/'tools/garment_initialization_child.py'),str(output/'request.json')],
            cwd=str(output),env=env,stdout=log,stderr=subprocess.STDOUT,preexec_fn=limits,start_new_session=True)
        def interrupted(signum,frame):raise InterruptedRun(signum)
        previous={s:signal.signal(s,interrupted) for s in (signal.SIGTERM,signal.SIGINT)}
        try:code=child.wait(timeout=a.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out=True;stop_group(child)
            code=child.returncode
        except InterruptedRun as stop:
            interrupted_signal=stop.signum;stop_group(child);code=child.returncode
        finally:
            for s,handler in previous.items():signal.signal(s,handler)
    unchanged=all(Path(p).exists() and file_digest(p)==sha for p,sha in inputs.items())
    result_path=output/'controller_result.json'
    controller=json.loads(result_path.read_text()) if result_path.exists() else None
    samples=sorted(output.glob('sample_*.json'))
    ready=bool(not timed_out and interrupted_signal is None and code==0 and unchanged and controller and controller['initialization_ready'])
    post_path=output/'dynamics_result.json'
    post=json.loads(post_path.read_text()) if post_path.exists() else None
    if dynamics:ready=bool(ready and post and post['completed'])
    result=dict(returncode=code,timed_out=timed_out,wall_seconds=time.monotonic()-started,
        interrupted_signal=interrupted_signal,
        inputs_unchanged=unchanged,completed_steps=max(0,len(samples)-1),controller=controller,
        status='INITIALIZATION_READY_PENDING_AUDIT' if ready else ('INTERRUPTED_NOT_ACCEPTED' if interrupted_signal else 'NOT_ACCEPTED'),
        physics_accepted=False,autonomous_nl=False,body_motion_started=bool(post and post['motion_steps_completed']),
        artifacts={p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*') if p.is_file()})
    if dynamics:
        result['dynamics']=post
        if ready:result['status']='DYNAMICS_COMPLETE_PENDING_AUDIT'
    immutable_json(output/'execution.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='artifacts'}),flush=True)
    return 0 if ready else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-request',required=True);p.add_argument('--output',required=True)
    p.add_argument('--mode',choices=['fixed','ramp'],default='ramp');p.add_argument('--target',choices=['sewn','gravity'],default='gravity')
    p.add_argument('--policy');p.add_argument('--max-steps',type=int,default=80);p.add_argument('--timeout-seconds',type=int,default=1800)
    p.add_argument('--observer-build',help='Reviewed separate sewn-shell witness build; enables continuous follow-up')
    p.add_argument('--body-motion-bundle',help='Explicit whole-component body variant with independently verified native pose projection')
    p.add_argument('--static-seconds',type=float,default=5.);p.add_argument('--motion-frames',type=int,default=20)
    p.add_argument('--stability-policy',choices=['bounded-v1','strict-v1'],default='bounded-v1',
        help='Bounded qualification and retryable continuous static window; strict-v1 preserves legacy immediate-stop semantics')
    p.add_argument('--settling-seconds',type=float,default=10.,help='Additional total settling/requalification allowance, never reset per attempt')
    p.add_argument('--motion-accuracy-policy',choices=MOTION_ACCURACY_POLICIES,default=DEFAULT_MOTION_ACCURACY,
        help='Default absolute-5mm-v3 accepts maximum coordinate-component error up to 5 mm independently of mesh resolution; strict-v1 and balanced-v2 retain their historical mesh-relative limits. All retain the 1%% aggregate error limit')
    p.add_argument('--sequence',choices=['Kick','Rumba_Dancing'],default='Kick')
    p.add_argument('--seam-quality-policy',choices=SEAM_QUALITY_POLICIES,default=DEFAULT_SEAM_QUALITY,
        help='Explicit engineering seam acceptance; dynamic-3mm-v1 changes motion acceptance only, not collision or springs')
    p.add_argument('--seam-panel-mesh',help='Matching generated panel mesh for per-seam location statistics')
    sys.exit(run(p.parse_args()))
