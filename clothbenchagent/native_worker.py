"""Trusted native worker: separate namespace, fixed imports, private observations."""
import json
import os
from pathlib import Path
import socket
import time
from .contracts.strict_io import load
from .contracts.scene_package import immutable_json, file_digest
from .native_rpc import encode, receive, RequestRejected


def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);a=p.parse_args()
    cfg=load(a.config);out=Path(cfg['output'])
    import JGSL
    import Drivers
    if file_digest(JGSL.__file__) != cfg['identity']['binary_sha256']: raise ValueError('wrong native runtime binary')
    os.environ['CIPC_OUTPUT_FOLDER']=str(out/'native')
    port_id=cfg.get('port','cipc-fresh-shell-rpc-v1')
    if port_id=='cipc-fresh-shell-rpc-v1':
        from .cipc_rpc_port import Port
    elif port_id=='cipc-sewn-shell-rpc-v1':
        from .cipc_garment_rpc_port import Port
    else:raise ValueError('unreviewed native port implementation')
    port=Port(JGSL,Drivers,cfg)
    def progress(row,phase,started):
        # Owner-only file, not candidate stdout. No mesh arrays or guessed
        # internal Newton residual. Atomic replacement avoids partial reads.
        payload=dict(identity=cfg['identity'],phase=phase,call_id=row['id'],
            operation=row['op'],method=row.get('name'),completed_steps=port.steps,
            native_time=port.last['time'] if port.last else None,
            updated_monotonic=time.monotonic(),call_started_monotonic=started)
        tmp=out/'progress.tmp'
        with tmp.open('w') as f:json.dump(payload,f,allow_nan=False)
        tmp.replace(out/'progress.json')
    endpoint=Path('/native-channel/rpc.sock')
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    listener.bind(str(endpoint));listener.listen(1)
    immutable_json(out/'worker_ready.json',dict(identity=cfg['identity'],port=port_id))
    result=dict(status='NATIVE_SESSION_FAILED',scene_accepted=False);sequence=0
    try:
        connection,_=listener.accept()
        with connection,connection.makefile('rwb',buffering=0) as stream,(out/'native_calls.jsonl').open('x') as calls:
            while not port.closed:
                row=receive(stream)
                if not isinstance(row,dict) or type(row.get('id')) is not int or row['id']!=sequence+1: raise ValueError('native call sequence mismatch')
                sequence=row['id']
                if sequence > cfg['limits']['max_calls']: raise ValueError('native RPC call limit')
                calls.write(json.dumps(dict(phase='REQUESTED',request=row),allow_nan=False)+'\n');calls.flush()
                call_started=time.monotonic();progress(row,'REQUESTED',call_started)
                try:
                    if cfg.get('short_run') and row['op']=='close' and not getattr(port,'short_admitted',False):
                        raise ValueError('short horizon not reached/verified; cannot close as completed target')
                    value=port.request(row)
                    if cfg.get('short_run'):
                        from .short_run_runtime import worker_barrier
                        worker_barrier(port,cfg,notify=lambda phase:progress(row,phase,call_started))
                except Exception as exc:
                    recoverable=isinstance(exc,RequestRejected)
                    response=dict(id=sequence,ok=False,error=type(exc).__name__+': '+str(exc),recoverable=recoverable)
                    calls.write(json.dumps(dict(phase='REJECTED',response=response))+'\n');calls.flush()
                    progress(row,'REJECTED',call_started)
                    stream.write(encode(response))
                    if recoverable:continue
                    # A native call may have partially mutated state. Do not
                    # continue this process after an error or pretend rollback.
                    raise
                calls.write(json.dumps(dict(phase='RETURNED',id=sequence,op=row['op']))+'\n');calls.flush()
                progress(row,'RETURNED',call_started)
                stream.write(encode(dict(id=sequence,ok=True,value=value)))
            result.update(status='NATIVE_SESSION_COMPLETE',summary=port.status())
    except Exception as exc:
        result['error']=type(exc).__name__+': '+str(exc)
    finally:
        listener.close()
        if endpoint.exists(): endpoint.unlink()
        result.update(identity=cfg['identity'],calls=sequence)
        immutable_json(out/'native_result.json',result)
    if result['status']!='NATIVE_SESSION_COMPLETE': raise RuntimeError(result.get('error','native worker failed'))
