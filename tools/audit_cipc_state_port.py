"""Real native on/off equivalence and used-process refusal. Zero model calls."""
import argparse
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load

def child(a):
    from clothbenchagent.cipc_shell_driver import run
    from clothbenchagent.native_cipc import CIPCRecorder
    from clothbenchagent.cipc_state_port import PORT_ID
    root=Path(a.root);root.mkdir()
    config=load(a.config)
    if a.mode=='off':
        original=CIPCRecorder.__init__
        def disabled(self,*args,**kwargs):
            original(self,*args,**kwargs)
            from JGSL import Set_Parameter
            Set_Parameter('CBA.observe',False)
        CIPCRecorder.__init__=disabled
        CIPCRecorder.capture=lambda self,sim:None
    if a.mode=='cache':
        # Populate native static cache, then create a *new* driver/recorder in
        # the SAME process. Resetting observations must not erase this history.
        warm=root/'warmup';warm.mkdir();run(config,a.repository,a.build,warm,1)
        target=root/'restarted';target.mkdir()
        try:run(config,a.repository,a.build,target,0,effective_port=PORT_ID)
        except ValueError as exc:
            reason=str(exc)
            if 'lifetime' not in reason and 'fresh native integrator process' not in reason:raise
            immutable_json(root/'cache_rejection.json',dict(rejected=True,reason=reason))
        else:raise RuntimeError('used process was incorrectly admitted')
    else:
        run(config,a.repository,a.build,root,3,effective_port=PORT_ID if a.mode=='on' else None)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('root','config','repository','build'):p.add_argument('--'+key,required=True)
    p.add_argument('--legacy-build');p.add_argument('--native-python');p.add_argument('--mode',choices=('on','off','legacy','cache'))
    a=p.parse_args()
    if a.mode:return child(a)
    from clothbenchagent.cipc_state_port import verify
    verify(a.repository,a.build)
    root=Path(a.root).absolute();root.mkdir(parents=True,exist_ok=False)
    paths=list((ROOT/'clothbenchagent').rglob('*.py'))+[Path(__file__).resolve()]
    frozen={str(path):file_digest(path) for path in paths}
    immutable_json(root/'plan.json',dict(config_sha256=file_digest(a.config),sources=frozen,model_calls=0,
        native_children=4,criterion='identical exported native OBJ bytes at every frame; used-process rejection'))
    receipts=[]
    for mode in ('legacy','off','on','cache'):
        argv=[a.native_python,'-B',str(Path(__file__).resolve()),'--mode',mode,'--root',str(root/mode),
            '--config',str(Path(a.config).absolute()),'--repository',a.repository,'--build',a.legacy_build if mode=='legacy' else a.build]
        env=dict(os.environ,CBA_RUN_ID=root.name+'_'+mode,CBA_STAGE='formal',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
        def limits():
            resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3));resource.setrlimit(resource.RLIMIT_CORE,(0,0))
        start=time.monotonic()
        with (root/(mode+'.stdout.txt')).open('xb') as out,(root/(mode+'.stderr.txt')).open('xb') as err:
            try:
                proc=subprocess.run(argv,cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=180,preexec_fn=limits)
                result=dict(mode=mode,returncode=proc.returncode,timed_out=False,seconds=time.monotonic()-start)
            except subprocess.TimeoutExpired:
                result=dict(mode=mode,returncode=None,timed_out=True,seconds=time.monotonic()-start)
        immutable_json(root/(mode+'.execution.json'),result);receipts.append(result)
        if result['returncode']!=0:raise RuntimeError('audit child failed: '+mode)
    meshes={mode:{path.relative_to(root/mode/'native').as_posix():file_digest(path)
        for path in sorted((root/mode/'native').rglob('*.obj'))} for mode in ('legacy','off','on')}
    unchanged=all(file_digest(path)==sha for path,sha in frozen.items())
    equality=bool(meshes['legacy']) and meshes['legacy']==meshes['off']==meshes['on']
    result=dict(native_mesh_files=len(meshes['legacy']),all_native_mesh_bytes_identical=equality,
        used_process_rejected=load(root/'cache/cache_rejection.json')['rejected'],source_unchanged=unchanged,
        model_calls=0,native_children=len(receipts),solver_starts=5,meshes=meshes)
    immutable_json(root/'audit_result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='meshes'}),flush=True)
    return 0 if equality and unchanged and result['used_process_rejected'] else 2

if __name__=='__main__':sys.exit(main())
