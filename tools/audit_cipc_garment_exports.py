"""Measure completed native exports, including incomplete/failed run prefixes.

No PASS verdict is derived from this diagnostic. In particular, native moving
DBC residuals are measured, not silently judged using another driver's limits.
Run only after execution.json exists (the child has exited or timed out).
"""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.cipc_garment_assets import read_native_obj,max_error


def audit(root):
    root=Path(root).resolve();execution=load(root/'execution.json');request=load(root/'request.json')
    preflight=load(root/'preflight.json');n=preflight['garment_vertices'];steps=preflight['requested_steps']
    if any(file_digest(p)!=d for p,d in request['inputs'].items()):raise ValueError('native run input changed')
    drape=read_native_obj(preflight['inputs']['drape']['path']);frames=[];invalid=[]
    for i in range(steps+1):
        path=root/'native'/('shell'+str(i)+'.obj')
        if not path.exists():break
        try:
            mesh=read_native_obj(path)
            if mesh['faces']!=drape['faces'] or len(mesh['vertices'])!=len(drape['vertices']):
                raise ValueError('incomplete or changed topology')
            targets=(drape['vertices'][n:] if i==0 else
                     [[x,y-.75,z] for x,y,z in read_native_obj(preflight['frames'][i-1]['path'])['vertices']])
            frames.append(dict(step=i,time_s=i*preflight['native_dt_s'],path=str(path),sha256=file_digest(path),
                               body_max_coordinate_error_m=max_error(mesh['vertices'][n:],targets),
                               garment_max_coordinate_change_m=max_error(mesh['vertices'][:n],drape['vertices'][:n])))
        except (ValueError,IndexError) as e:
            invalid.append(dict(path=str(path),error=str(e)));break
    complete=(execution['returncode']==0 and not execution['timed_out'] and len(frames)==steps+1 and not invalid)
    return dict(schema='cipc-garment-export-diagnostic-v1',scope=__doc__,
                execution_complete=complete,physics_accepted=False,
                requested_steps=steps,completed_exported_steps=max(0,len(frames)-1),
                execution=execution,frames=frames,invalid_exports=invalid,
                body_max_coordinate_error_m=max(f['body_max_coordinate_error_m'] for f in frames) if frames else None,
                native_seconds_available=frames[-1]['time_s'] if frames else None,
                request_sha256=file_digest(root/'request.json'),execution_sha256=file_digest(root/'execution.json'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();report=audit(a.run);immutable_json(a.output,report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('frames','scope')}))
