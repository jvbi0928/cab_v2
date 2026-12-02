"""Real native garment smoke test using reused CIPC assets and original driver.

This is neither an autonomous model trial nor new garment generation. Acceptance
here covers process completion and exported geometry/motion, not complete seam,
constitutive or collision certification.
"""
import argparse
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_garment_assets import inspect_bundle
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from tools.audit_cipc_garment_exports import audit as audit_exports


def run(repository, build, python, output, garment='dress_knife', sequence='Kick', steps=12, timeout_s=600):
    repository,build,output=Path(repository).resolve(),Path(build).resolve(),Path(output).absolute()
    if output.exists() or output != output.resolve():
        raise ValueError('fresh canonical run directory required')
    if type(timeout_s) is not int or not 1 <= timeout_s <= 7200:
        raise ValueError('explicit bounded execution timeout required')
    preflight=inspect_bundle(repository,garment,sequence,steps)
    binary=list(build.glob('JGSL*.so'))
    if len(binary)!=1:raise ValueError('unique configured JGSL build required')
    source_paths=[repository/'Projects/FEMShell/5_garments.py',repository/'Python/Drivers/FEMDiscreteShellBase.py',
                  repository/'Python/Drivers/SimulationBase.py',binary[0],ROOT/'tools/cipc_native_garment_child.py',
                  Path(__file__).resolve(), ROOT/'tools/audit_cipc_garment_exports.py', ROOT/'clothbenchagent/cipc_garment_assets.py']
    inputs={str(p):file_digest(p) for p in source_paths}
    inputs.update({r['path']:r['sha256'] for r in preflight['inputs'].values()})
    inputs.update({r['path']:r['sha256'] for r in preflight['frames']})
    output.mkdir(parents=True)
    immutable_json(output/'preflight.json',preflight)
    env=dict(os.environ,PYTHONPATH=str(build),CIPC_OUTPUT_FOLDER=str(output/'native'),
             OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    for key in ('CBA_NATIVE_OBSERVATIONS','CIPC_MAX_FRAMES','LD_PRELOAD'):
        env.pop(key,None)
    command=[str(python),'-B',str(ROOT/'tools/cipc_native_garment_child.py'),str(build),
             str(source_paths[0]),'0','2',garment,'0.01','0.1',sequence,str(steps)]
    immutable_json(output/'request.json',dict(command=command,inputs=inputs,scope=__doc__,timeout_s=timeout_s,
                   memory_address_space_bytes=12*1024**3,model_calls=0,reused_assets=True))
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(12*1024**3,12*1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2))
    started=time.monotonic();timed_out=False
    with (output/'native_stdout.txt').open('x') as log:
        try:
            process=subprocess.run(command,cwd=str(repository/'Projects/FEMShell'),env=env,
                        stdout=log,stderr=subprocess.STDOUT,timeout=timeout_s,preexec_fn=limits)
            returncode=process.returncode
        except subprocess.TimeoutExpired:
            timed_out=True;returncode=None
    unchanged=all(file_digest(p)==digest for p,digest in inputs.items())
    execution=dict(returncode=returncode,timed_out=timed_out,wall_seconds=time.monotonic()-started,
                   inputs_unchanged=unchanged,model_calls=0,reused_assets=True)
    immutable_json(output/'execution.json',execution)
    if not unchanged:raise RuntimeError('native input changed; execution evidence retained')
    result=audit_exports(output)
    result.update(status='EXECUTION_COMPLETE_NOT_PHYSICS_ACCEPTED' if result['execution_complete'] else 'INCOMPLETE_NOT_ACCEPTED',
                  reused_assets=True,new_garment_generation=False,autonomous_nl=False,
                  not_certified=['complete seam/rest-metric observation','intersection/strain acceptance','fresh garment fitting'])
    immutable_json(output/'result.json',result)
    print(json.dumps(dict(status=result['status'],output=str(output),steps=steps,seconds=execution['wall_seconds'],
                         completed_exported_steps=result['completed_exported_steps'],
                         body_max_error_m=result['body_max_coordinate_error_m'])))
    return 0 if result['execution_complete'] else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repository',required=True);p.add_argument('--build',required=True)
    p.add_argument('--python',required=True);p.add_argument('--output',required=True)
    p.add_argument('--garment',choices=['dress_knife','multilayer'],default='dress_knife')
    p.add_argument('--sequence',choices=['Kick','Rumba_Dancing'],default='Kick')
    p.add_argument('--steps',type=int,default=12)
    p.add_argument('--timeout-seconds',type=int,default=600)
    a=p.parse_args();sys.exit(run(a.repository,a.build,a.python,a.output,a.garment,a.sequence,a.steps,a.timeout_seconds))
