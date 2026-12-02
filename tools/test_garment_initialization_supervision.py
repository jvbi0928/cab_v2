"""Exercise SIGTERM cleanup and failure receipt using an actual native pilot."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def check(reference,output):
    out=Path(output).absolute()
    if out.exists() or out!=out.resolve():raise ValueError('fresh test output required')
    out.mkdir(parents=True);run=out/'run'
    args=['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/run_garment_initialization.py'),
          '--reference-request',str(Path(reference).resolve()),'--output',str(run),
          '--mode','ramp','--target','gravity','--max-steps','100','--timeout-seconds','120']
    with (out/'supervisor_stdout.txt').open('x') as log:
        child=subprocess.Popen(args,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT)
        try:
            until=time.monotonic()+30
            while not (run/'command_0001.json').exists() and child.poll() is None and time.monotonic()<until:
                time.sleep(.1)
            if not (run/'command_0001.json').exists():raise RuntimeError('native pilot did not reach first step')
            child.terminate();code=child.wait(timeout=15)
        finally:
            if child.poll() is None:child.terminate();child.wait(timeout=15)
    ex=json.loads((run/'execution.json').read_text())
    live=[]
    for p in Path('/proc').glob('[0-9]*/cmdline'):
        try:args=p.read_bytes().split(b'\0')
        except (OSError,PermissionError):continue
        if str(run/'request.json').encode() in args and any(b'garment_initialization_child.py' in a for a in args):live.append(str(p))
    passed=code==2 and ex.get('interrupted_signal')==15 and ex['status']=='INTERRUPTED_NOT_ACCEPTED' and not live and ex['physics_accepted'] is False
    result=dict(passed=passed,wrapper_returncode=code,interrupted_signal=ex.get('interrupted_signal'),
        execution_status=ex['status'],native_children_remaining=live,
        execution_sha256=file_digest(run/'execution.json'),test_sha256=file_digest(__file__))
    immutable_json(out/'test_result.json',result);print(json.dumps(result))
    return 0 if passed else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--reference-request',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();sys.exit(check(a.reference_request,a.output))
