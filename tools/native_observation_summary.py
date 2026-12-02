"""Read one complete CIPC native observation and emit bounded scalar diagnostics.

Never print nodes, triangles, contact stencils or exception payloads containing
raw geometry. This reports a recorded sample, not process liveness or trial PASS.
"""
import argparse
import json
import math
from pathlib import Path


def last_complete_record(path,byte_limit=64*1024**2):
    path=Path(path)
    with path.open('rb') as stream:
        stream.seek(0,2); size=stream.tell(); offset=max(0,size-byte_limit)
        stream.seek(offset); data=stream.read(byte_limit)
    end=data.rfind(b'\n')
    if end<0: raise ValueError('no complete bounded observation record available')
    start=data.rfind(b'\n',0,end)+1
    if start==0 and offset>0: raise ValueError('complete record exceeds diagnostic byte allowance')
    return json.loads(data[start:end].decode('utf-8'))


def scalar_summary(record):
    snapshot=record['native_snapshot']; step=snapshot['step']
    result={'scope':'Last complete recorded sample only; not liveness or trial acceptance.'}
    for output_key,value in [('time_s',record['time']),('step',step['sequence']),
            ('dt',step['h']),('residual',step['residual']),('tolerance',step['tolerance']),
            ('iterations',step['iterations']),('converged',step['converged'])]:
        if type(value) not in (int,float,bool) or (type(value) is float and not math.isfinite(value)):
            raise ValueError('expected finite scalar diagnostic field: '+output_key)
        result[output_key]=value
    for output_key,values in [('node_count',snapshot['nodes']),('triangle_count',snapshot.get('triangles',[])),
            ('tet_count',snapshot.get('tetrahedra',[])),('contact_stencil_count',step['stencils']),
            ('constraint_count',snapshot['constraints'])]:
        if not isinstance(values,list): raise ValueError('expected list for count-only diagnostic: '+output_key)
        result[output_key]=len(values)
    encoded=json.dumps(result,sort_keys=True)
    if len(encoded.encode('utf-8'))>2048: raise ValueError('diagnostic output exceeds strict scalar allowance')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--study',required=True); a=p.parse_args()
    try:
        result=scalar_summary(last_complete_record(Path(a.study)/'execution/observations/observations.jsonl'))
    except (ValueError,KeyError,TypeError,OSError,UnicodeError):
        # Do not echo exception arguments: malformed nested values may contain
        # megabytes of geometry, or incomplete writes may not be valid JSON yet.
        print('{"status":"SUMMARY_UNAVAILABLE","scope":"No completed bounded diagnostic; no failure or success inferred."}')
        return 1
    print(json.dumps(result,sort_keys=True)); return 0


if __name__=='__main__': raise SystemExit(main())
