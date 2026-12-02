"""Bounded sewing-initialization test; no successful-drape claim from exit code."""
import argparse
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def run(repository,build,stage,output,steps,timeout,stiffness,seam_reader):
    repository,build,stage,output=map(lambda p:Path(p).absolute(),(repository,build,stage,output))
    if output.exists() or output!=output.resolve():raise ValueError('fresh canonical output required')
    if not 1<=steps<=200 or not 1<=timeout<=7200 or not 1<=stiffness<=1000:raise ValueError('bounded engineering request required')
    garment=read_native_obj(stage,True)
    if not garment['stitches']:raise ValueError('sewn garment required')
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1:raise ValueError('unique configured binary required')
    body=repository/'Projects/FEMShell/input/wm2_15k.obj';read_native_obj(body)
    sources=[stage,body,binaries[0],ROOT/'tools/cipc_sewing_child.py',Path(__file__).resolve(),
        ROOT/'clothbenchagent/cipc_garment_assets.py',ROOT/'clothbenchagent/contracts/scene_package.py',
        repository/'Python/Drivers/SimulationBase.py',repository/'Python/Drivers/FEMDiscreteShellBase.py']
    inputs={str(p):file_digest(p) for p in sources}
    seam_reader=Path(seam_reader).resolve()
    extension=json.loads((seam_reader/'build_result.json').read_text())
    manifest=json.loads((seam_reader/'build_manifest.json').read_text())
    if extension['status']!='BUILT' or file_digest(extension['binary'])!=extension['sha256']:
        raise ValueError('valid native seam reader required')
    for path,sha in manifest['source_hashes'].items():
        if file_digest(path)!=sha:raise ValueError('seam reader source changed')
    inputs.update(manifest['source_hashes'])
    inputs.update({str(p):file_digest(p) for p in [seam_reader/'build_result.json',seam_reader/'build_manifest.json',Path(extension['binary'])]})
    output.mkdir(parents=True)
    request=dict(schema='cipc-sewing-engineering-request-v1',repository=str(repository),build=str(build),stage=str(stage),
        body=str(body),output=str(output),steps=steps,dt=.04,seam_stiffness=stiffness,inputs=inputs,seam_reader=str(seam_reader),
        timeout_s=timeout,memory_address_space_bytes=12*1024**3,
        scope='fresh paper panels, reused native body, zero-gravity sewing initialization only',
        gates=dict(seam_max_m=.002,body_max_error_m=1e-6,maximum_stretch=1.134*1.005,
                   cloth_max_speed_m_s=.05,body_triangle_intersections=0,nonadjacent_cloth_intersections=0),
        autonomous_nl=False,model_calls=0,physics_accepted=False)
    immutable_json(output/'request.json',request)
    env=dict(os.environ,CIPC_OUTPUT_FOLDER=str(output/'native'),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    for k in ('CBA_NATIVE_OBSERVATIONS','CIPC_MAX_FRAMES','LD_PRELOAD'):env.pop(k,None)
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(12*1024**3,12*1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2))
    start=time.monotonic();timed_out=False
    with (output/'native_stdout.txt').open('x') as log:
        try:
            child=subprocess.run(['/home/gts/anaconda3/envs/IPC/bin/python','-B',str(ROOT/'tools/cipc_sewing_child.py'),str(output/'request.json')],
                cwd=str(output),env=env,stdout=log,stderr=subprocess.STDOUT,timeout=timeout,preexec_fn=limits)
            code=child.returncode
        except subprocess.TimeoutExpired: code=None;timed_out=True
    unchanged=all(file_digest(p)==sha for p,sha in inputs.items())
    samples=sorted(output.glob('sample_*.json'))
    execution=dict(returncode=code,timed_out=timed_out,wall_seconds=time.monotonic()-start,inputs_unchanged=unchanged,
        completed_steps=max(len(samples)-1,0),requested_steps=steps,physics_accepted=False,autonomous_nl=False,
        status='EXECUTION_COMPLETE_NOT_ACCEPTED' if code==0 and len(samples)==steps+1 and unchanged else 'INCOMPLETE_NOT_ACCEPTED',
        artifacts={p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*') if p.is_file()})
    immutable_json(output/'execution.json',execution)
    print(json.dumps({k:v for k,v in execution.items() if k!='artifacts'}),flush=True)
    return 0 if execution['status']=='EXECUTION_COMPLETE_NOT_ACCEPTED' else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('repository','build','stage','output'):p.add_argument('--'+name,required=True)
    p.add_argument('--steps',type=int,default=20);p.add_argument('--timeout-seconds',type=int,default=900)
    p.add_argument('--stiffness',type=float,default=100.)
    p.add_argument('--seam-reader',required=True)
    a=p.parse_args();sys.exit(run(a.repository,a.build,a.stage,a.output,a.steps,a.timeout_seconds,a.stiffness,a.seam_reader))
