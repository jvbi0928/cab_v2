"""Display an explicit, hash-bound sequence of experimental OBJ/Tet4 exports.

Owner postprocessing only. Does not confer adapter/physics acceptance or synthesize
motion. Input manifests carry actual timestamps, per-object file identities and a
mandatory disclosure. The solver job must already be settled.
"""
import argparse
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.artifact_geometry import read
from tools.render_cipc_gallery import tet_boundary
from tools.deliver_natural_scene import render_frames,verify_playback


def checked_manifest(path):
    path=Path(path).resolve()
    value=json.loads(path.read_text())
    if value['schema_version']!='repository-experiment-frames-v1' or value.get('scene_accepted') is not False:
        raise ValueError('explicit unaccepted experiment manifest required')
    if not isinstance(value['notice'],str) or not value['notice'].strip():
        raise ValueError('visible experiment limitation notice required')
    rows=value['frames']; previous=None;ids=None;bindings={str(path):file_digest(path)}
    if len(rows)<2:raise ValueError('initial and at least one actual completed state required')
    receipt=Path(value['job_receipt']).resolve()
    if file_digest(receipt)!=value['job_receipt_sha256']:raise ValueError('job receipt changed')
    result=json.loads(receipt.read_text())
    if result['status']!='COMPLETE':raise ValueError('full experiment display requires a settled complete job')
    bindings[str(receipt)]=file_digest(receipt)
    for i,row in enumerate(rows):
        clock=row['time_s']
        if row['step']!=i or not isinstance(clock,(float,int)) or not math.isfinite(clock) or (i==0 and clock!=0) or (previous is not None and clock<=previous):
            raise ValueError('complete monotonic actual sample clocks required')
        previous=clock; current=[r['id'] for r in row['objects']]
        if len(current)!=len(set(current)) or not current or (ids is not None and current!=ids):
            raise ValueError('ordered object inventory changed')
        ids=current
        for item in row['objects']:
            raw=Path(item['path'])
            if raw.is_symlink() or raw!=raw.resolve() or file_digest(raw)!=item['sha256']:
                raise ValueError('experimental geometry changed')
            bindings[str(raw)]=item['sha256']
    if set(ids)!=set(value['display_specs']):raise ValueError('display object mapping differs')
    if abs(rows[-1]['time_s']-value['requested_duration_s'])>1e-8:
        raise ValueError('full requested duration not covered; do not fill missing states')
    info=dict(raw_path=str(path),raw_sha256=file_digest(path),bindings=bindings,
        steps=len(rows)-1,dt=rows[-1]['time_s']-rows[-2]['time_s'],
        native_times=[r['time_s'] for r in rows],duration=rows[-1]['time_s'],
        status='COMPLETED_EXPERIMENT_NOT_FORMAL_ACCEPTANCE',scene_accepted=False,
        provenance='Internally authored experimental driver exports with retained job receipt; not an independent native-consumption witness.')
    return value,info


def frames(info):
    data=json.loads(Path(info['raw_path']).read_text())
    for row in data['frames']:
        groups=[]
        for item in row['objects']:
            mesh=read(item['path'],item['profile'])
            faces=tet_boundary(mesh['tets']) if mesh['tets'] else mesh['faces']
            groups.append((item['id'],mesh['vertices'],faces))
        yield row['step'],row['time_s'],groups


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--check-only',action='store_true')
    a=p.parse_args(argv)
    value,info=checked_manifest(a.manifest)
    if a.check_only:
        for _ in frames(info):pass
        print(json.dumps(dict(status='DISPLAY_SOURCE_CHECKED_NOT_PHYSICS',frames=info['steps']+1)))
        return
    render_frames(info,a.output,value['display_specs'],frames,value['title'],value['notice'])
    report=verify_playback(a.output)
    print(json.dumps(dict(status='EXPERIMENT_DELIVERED_NOT_ACCEPTED',frames=report['native_frames'],html=str(a.output/'index.html')),ensure_ascii=False),flush=True)


if __name__=='__main__':
    main(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
