"""Owner-only isolated audit of immutable native streams (no candidate code)."""
import json
from pathlib import Path
import resource
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.native_target_observation import verified_stream
from clothbenchagent.workspace_garment_checks import audit,geometry_measure


def main():
    q=load('/audit/request.json');out=Path('/audit/output')
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    for kind,value in [(resource.RLIMIT_AS,q['memory_bytes']),
                       (resource.RLIMIT_CPU,q['seconds']+10),(resource.RLIMIT_FSIZE,128*1024**2)]:
        resource.setrlimit(kind,(value,value))
    with (out/'metrics.jsonl').open('x') as stream:
        def emit(value):
            stream.write(json.dumps(value,allow_nan=False,separators=(',',':'))+'\n');stream.flush()
        if q.get('prefix_head') is not None:
            from clothbenchagent.native_state_journal import verified_retained_prefix
            rows=verified_retained_prefix('/audit/native',q['identity'],q['prefix_head'])
        else:rows=verified_stream('/audit/native',q['identity'])
        result=audit(rows,q['assets'],q['poses'],q['policy'],
            geometry=geometry_measure,emit=emit)
    result.update(native_identity=q['identity'],policy_digest=digest(q['policy']),
        available_native_states=q['prefix_head']['state_count'] if q.get('prefix_head') is not None else load('/audit/native/stream_manifest.json')['state_count'],
        input_binding_digest=q['input_binding_digest'],origin='owner_isolated_native_geometry_audit')
    if q.get('prefix_head') is not None:result.update(whole_task_verified=False,scope='Short prefix admission only')
    immutable_json(out/'result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='last'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
