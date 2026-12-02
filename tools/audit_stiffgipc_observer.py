"""Independent native GPU port checks and descriptive repeated-run differences.

Does not use the new native row normalizer as its expected-value oracle. Byte
noninterference is reported separately; no post-hoc tolerance grants acceptance.
"""
import argparse
import itertools
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,loads


def obj(path):
    vertices,faces=[],[]
    for line in path.read_text().splitlines():
        fields=line.split()
        if fields and fields[0]=='v': vertices.append([float(x) for x in fields[1:4]])
        if fields and fields[0]=='f': faces.append([int(x.split('/')[0])-1 for x in fields[1:4]])
    return vertices,faces


def oriented_faces(vertices,faces):
    result=[]
    for face in faces:
        points=tuple(tuple(float(format(x,'.6g')) for x in vertices[i]) for i in face)
        result.append(min(points[i:]+points[:i] for i in range(3)))
    return sorted(result)


def audit(pair,source):
    on=pair/'on'
    record=load(on/'execution.json')
    if record['returncode']!=0 or record['timed_out'] or not record['inputs_unchanged']:
        raise ValueError('completed unchanged native GPU run required')
    raw=on/'device_snapshots.jsonl'
    if file_digest(raw)!=record['artifacts']['device_snapshots.jsonl']:
        raise ValueError('device snapshot changed')
    with raw.open() as stream: rows=[loads(line) for line in stream]
    original,faces=obj(source/'Assets/triMesh/cloth_high.obj')
    angle=3.1415926/2  # exact authored native scene-3 transform, not inferred fit
    expected=sorted([[.6*x,1+.6*(math.cos(angle)*y-math.sin(angle)*z),
                      .6*(math.sin(angle)*y+math.cos(angle)*z)] for x,y,z in original])
    actual=sorted(rows[0]['nodes'])
    max_error=max(abs(x-y) for a,b in zip(expected,actual) for x,y in zip(a,b)) if len(actual)==len(expected) else None
    initial=rows[0]
    corners=[i for i,(x,y,z) in enumerate(initial['nodes']) if
             abs(abs(x)-.6)<1e-12 and abs(y-(1+.6*math.sin(angle)))<1e-12]
    checks={'known_vertex_and_triangle_counts':len(actual)==4225 and len(faces)==8192 and len(initial['triangles'])==8192,
        'independent_initial_world_transform':max_error is not None and max_error <= 1e-12,
        'actual_only_two_top_corners_fixed':len(corners)==2 and [i for i,b in enumerate(initial['boundary_types']) if b]!=[] and
                                          [i for i,b in enumerate(initial['boundary_types']) if b]==corners,
        'initial_velocities_zero':all(v==[0,0,0] for v in initial['velocities']),
        'native_steps_and_time':[(r['native_completed_step'],r['time']) for r in rows]==[(i,i*.01) for i in range(record['frames']+1)],
        'fixed_corners_do_not_drift':all(r['nodes'][i]==initial['nodes'][i] for r in rows for i in corners)}
    for i,row in enumerate(rows):
        relative='saveSurface/surface_initial_00000.obj' if i==0 else 'saveSurface/surface_{:05d}.obj'.format(i)
        export=on/relative
        if file_digest(export)!=record['artifacts'][relative]: raise ValueError('native surface output changed')
        positions,triangles=obj(export)
        # Native exporter writes default six significant digits and reorders
        # surface vertices. Compare oriented geometry, NOT nearest-node IDs.
        checks['device_to_independent_native_surface_'+str(i)] = (sorted(map(tuple,positions))==
            sorted(tuple(float(format(x,'.6g')) for x in v) for v in row['nodes']) and
            oriented_faces(positions,triangles)==oriented_faces(row['nodes'],row['triangles']))
    return {'status':'PASS' if all(checks.values()) else 'FAIL','checks':checks,'max_initial_transform_error':max_error,
        'source_asset_sha256':file_digest(source/'Assets/triMesh/cloth_high.obj'),'native_raw_sha256':file_digest(raw),
        'audit_code_sha256':file_digest(__file__),
        'scope':'scene 3 initial transform/counts/two hard corners/clock and same-run device-to-native-export geometry; '
                'NOT a source-to-METIS material-ID permutation proof, general scene support or on/off equivalence'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pairs',nargs='+',required=True)
    parser.add_argument('--source',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    pairs=[Path(p).resolve() for p in args.pairs]
    if len(set(pairs))!=len(pairs): raise ValueError('duplicate pair cannot inflate repeat count')
    audits={str(p):audit(p,Path(args.source).resolve()) for p in pairs}
    comparisons=[]
    runs=[p/mode for p in pairs for mode in ('off','on')]
    for a,b in itertools.combinations(runs,2):
        record=load(a/'execution.json'); other=load(b/'execution.json')
        names=[n for n in record['artifacts'] if n.startswith('saveSurface/') and n.endswith('.obj')]
        errors=[]
        for name in names:
            av,af=obj(a/name);bv,bf=obj(b/name)
            if af!=bf or len(av)!=len(bv): raise ValueError('repeat has different native output topology/ordering')
            errors.append(max(abs(x-y) for u,v in zip(av,bv) for x,y in zip(u,v)))
        comparisons.append({'left':str(a),'right':str(b),'arms':[a.name,b.name],
                            'max_export_coordinate_difference':max(errors),
                            'same_surface_bytes':all(record['artifacts'][n]==other['artifacts'][n] for n in names)})
    report={'schema_version':'stiffgipc-independent-observer-audit-v1','port_audits':audits,'comparisons':comparisons,
        'noninterference_status':'UNRESOLVED' if any(not r['same_surface_bytes'] for r in comparisons) else 'EXACT_IN_TESTED_EXPORTS',
        'tolerance_posthoc_approved':False,'scope':'descriptive repeated-run differences, not a statistical equivalence test or paper accuracy result'}
    immutable_json(args.output,report)
    print(json.dumps(report))
    return 0 if all(a['status']=='PASS' for a in audits.values()) else 2


if __name__=='__main__': sys.exit(main())
