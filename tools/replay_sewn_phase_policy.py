"""Retrospective policy test on a retained projected prefix, NOT native replay.

No simulation/model calls, geometry recomputation, edits to old evidence or
promotion of its outcome. Raw control artifacts and consumed projection bytes
are hashed; this is deliberately not a whole-trajectory physical revalidation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts import strict_io
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.sewn_stage_checks import PhaseChecks
from clothbenchagent.cipc_sewn_audit import envelope
from clothbenchagent.sewn_control_contract import feedback,stiffness_in_bounds
from clothbenchagent.native_target_observation import MAX_LINE


def replay(root,job,output):
    root=Path(root).resolve();output=Path(output).absolute()
    if output.exists() or output!=output.resolve() or root in output.parents:
        raise ValueError('fresh separate policy review output required')
    folder=strict_io.confined(root/'workspace/owner/jobs',job,False)
    req=strict_io.load(root/'requirements.json');spec=strict_io.load(folder/'spec.json')
    config=spec['adapter_target']['task']['configuration']
    c=PhaseChecks(req['checking_policy'],req['motion_frames']);prefix=hashlib.sha256();size=0;bindings={}
    last=None
    with (folder/'adapter/states.jsonl').open('rb') as stream:
        while True:
            data=stream.readline(MAX_LINE+1)
            if not data:break
            if len(data)>MAX_LINE or not data.endswith(b'\n'):raise ValueError('truncated or oversized projection')
            prefix.update(data);size+=len(data);state=strict_io.loads(data.decode())
            meta=folder/'snapshots'/('%04d.json'%state['sequence']);row=strict_io.load(meta)
            if row['seq']!=state['sequence']:raise ValueError('retained sequence mismatch')
            name=next(iter(row['observations']));raw=envelope(row,folder/'snapshots',name)['after']
            controls=raw['driver_fields'];k=controls['k_stitch']
            stiffness=stiffness_in_bounds(config,k) if feedback(config) else k==config['sewing']['target_stiffness_n_per_m']
            full=bool(stiffness and np.allclose(np.asarray(raw['body_force']).reshape((-1,3)),
                np.asarray(state['masses'])[:,None]*req['gravity'],rtol=1e-9,atol=1e-12))
            c.consume(state,state['garment_measurements'],state['geometry_check'],full)
            bindings[str(meta)]=file_digest(meta)
            item=row['observations'][name];bindings[str(folder/'snapshots'/item['retained_path'])]=item['sha256']
            if state['phase']=='motion':raise ValueError('this review isolates conditional initialization/static scheduling')
            decision=c.stage_outcome(state['phase'],state['phase_step'])
            last=dict(sequence=state['sequence'],time_s=state['time'],outcome=decision,
                measurements=state['garment_measurements'])
            if decision['status'] in ('VERIFIED_FAILURE','EVIDENCE_UNAVAILABLE'):break
    if last is None:raise ValueError('no retained observations')
    result=dict(schema_version='sewn-phase-policy-review-v1',source_root=str(root),job=job,
        requirements_sha256=file_digest(root/'requirements.json'),spec_sha256=file_digest(folder/'spec.json'),
        consumed_projection_prefix=dict(bytes=size,sha256=prefix.hexdigest(),states=c.count),
        raw_control_bindings=bindings,first_terminal=last,
        new_simulation_steps=0,new_model_calls=0,original_result_relabelled=False,scene_accepted=False,
        scope=__doc__.strip())
    immutable_json(output,result)
    return dict(output=str(output),states=c.count,sequence=last['sequence'],time_s=last['time_s'],outcome=last['outcome'])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True);p.add_argument('--job',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();print(json.dumps(replay(a.root,a.job,a.output),ensure_ascii=False))
