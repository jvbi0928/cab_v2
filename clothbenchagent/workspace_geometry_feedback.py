"""Summarize existing owner geometry queries; never rerun geometry or a solver.

Called after the diagnostic stream's provenance gate, on settled jobs only.
Counts describe sampled native states, not unqueried states or a unique cause.
"""
import re

from .contracts.strict_io import load
from .contracts.scene_package import file_digest


def retained(workspace,job):
    folder=workspace.owner/'jobs'/job;native=folder/'native'
    cfg=folder/'native_config.json';manifest=native/'process_result.json'
    unavailable=dict(status='UNAVAILABLE',scope='No retained, completed owner geometry queries; absence is not zero intersections.')
    if not cfg.exists() or not manifest.exists():return unavailable
    config=load(cfg);process=load(manifest)
    if type(process.get('result',{}).get('returncode')) is not int:
        raise ValueError('geometry feedback requires a settled native writer')
    records=[]
    for name,binding in sorted(process.get('artifacts',{}).items()):
        if not re.fullmatch(r'geometry_[0-9]+/receipt.json',name):continue
        path=native/name
        if path.is_symlink() or path.parent.is_symlink() or file_digest(path)!=binding['sha256']:
            raise ValueError('retained geometry receipt changed')
        row=load(path,max_bytes=128*1024)
        if row.get('status')!='MEASURED':continue
        if row.get('identity')!=config['identity']:
            raise ValueError('retained geometry identity mismatch')
        geometry=row['geometry'];pos=row['position']
        counts={k:geometry.get(k) for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')}
        if any(type(v) is not int or v<0 for v in counts.values()):
            raise ValueError('retained geometry counts unavailable or invalid')
        # IDs use the worker's surface/obstacle face order, not guessed panel
        # names. Panel association must use this job's actual mesh metadata.
        examples=[]
        for e in geometry.get('examples',[])[:10]:
            if isinstance(e,list) and len(e)==3 and isinstance(e[0],str) and all(type(x) is int for x in e[1:]):
                examples.append(dict(kind=e[0][:80],surface_face=e[1],other_face=e[2]))
        records.append(dict(position=pos,geometry=counts,examples=examples,
            receipt=name,receipt_sha256=binding['sha256'],input_sha256=row['input_sha256']))
    if not records:return unavailable
    records.sort(key=lambda r:(r['position']['step'],r['receipt']))
    bad=[r for r in records if any(r['geometry'].values())]
    first=bad[0] if bad else None
    previous=[r for r in records if first and r['position']['step']<first['position']['step'] and not any(r['geometry'].values())]
    return dict(status='RETAINED_QUERY_SUMMARY',query_count=len(records),bad_query_count=len(bad),
        first_bad_query=first,previous_clean_query=previous[-1] if previous else None,last_query=records[-1],
        process_receipt_sha256=file_digest(manifest),
        scope='Only retained native geometry query samples. First bad QUERY is not necessarily first bad trajectory state; native convergence does not imply geometry validity. Face IDs are surface-local; body examples use obstacle-local other_face. No unique physical cause or task acceptance inferred.')
