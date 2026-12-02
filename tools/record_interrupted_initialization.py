"""Record an externally interrupted pilot; never fabricate a successful exit.

Use only when the wrapper exited without its execution receipt. The native
child exit and exact runtime remain unknown; the tool refuses live children.
"""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def record(root,wrapper_exit):
    root=Path(root).resolve()
    if (root/'execution.json').exists():raise ValueError('execution already recorded')
    request=root/'request.json';req=json.loads(request.read_text())
    for p in Path('/proc').glob('[0-9]*/cmdline'):
        try:args=p.read_bytes().split(b'\0')
        except (OSError,PermissionError):continue
        if str(request).encode() in args and any(b'garment_initialization_child.py' in a for a in args):
            raise ValueError('native child still running')
    samples=sorted(root.glob('sample_*.json'))
    last=json.loads(samples[-1].read_text()) if samples else None
    unchanged=all(Path(p).is_file() and file_digest(p)==sha for p,sha in req['inputs'].items())
    result=dict(record_kind='posthoc_external_interruption',observed_wrapper_exit=wrapper_exit,
        returncode=None,timed_out=None,wall_seconds=None,last_recorded_wall_seconds=last['wall_seconds'] if last else None,
        inputs_unchanged=unchanged,completed_steps=max(0,len(samples)-1),controller=None,
        status='INTERRUPTED_NOT_ACCEPTED',physics_accepted=False,autonomous_nl=False,body_motion_started=False,
        interruption_cause='wrapper returned supplied signal-style exit; initiator and native exit unknown',
        artifacts={p.relative_to(root).as_posix():file_digest(p) for p in root.rglob('*') if p.is_file()})
    immutable_json(root/'execution.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='artifacts'}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    p.add_argument('--observed-wrapper-exit',type=int,required=True)
    a=p.parse_args();record(a.root,a.observed_wrapper_exit)
