"""Actual-state surface queries, independent of scene names and candidate paths."""
import math
from pathlib import Path

from .contracts.scene_package import digest,immutable_json,file_digest
from .contracts.strict_io import load


def payload(snapshot,components,seams,seam_tolerance_m):
    if type(seam_tolerance_m) not in (int,float) or not math.isfinite(seam_tolerance_m) or not 0<=seam_tolerance_m<=.05:
        raise ValueError('bounded geometric seam classification tolerance required')
    points=[n['position'] for n in snapshot['nodes']]
    triangles=snapshot['triangles']
    if not points or len(points)!=snapshot['node_count'] or len(points)>200000 or len(triangles)>400000:
        raise ValueError('bounded actual geometry inventory required')
    if any(len(p)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in p) for p in points):
        raise ValueError('finite native coordinates required')
    covered=set();faces=set();surface_ids=[];obstacle_ids=[];surface_faces=[];obstacle_faces=[]
    for component in components:
        role=component['kind']
        if role not in ('garment','shell','body','fixed_surface'):
            raise ValueError('unsupported native surface role; do not guess ownership')
        bounds=component['range']
        if len(bounds)!=4 or any(type(i) is not int for i in bounds):raise ValueError('integer native ranges required')
        a,es,b,ee=bounds
        if not 0<=a<b<=len(points) or not 0<=es<ee<=len(triangles):raise ValueError('invalid native component range')
        vertices=set(range(a,b));indices=set(range(es,ee))
        if covered & vertices or faces & indices:raise ValueError('overlapping native component ownership')
        covered.update(vertices);faces.update(indices)
        cloth=role in ('garment','shell')
        (surface_ids if cloth else obstacle_ids).extend(range(a,b))
        for i in range(es,ee):
            row=triangles[i]
            if len(row)!=4 or type(row[0]) is not int or row[0]!=i or any(type(v) is not int or v not in vertices for v in row[1:]) or len(set(row[1:]))!=3:
                raise ValueError('triangle does not belong to its native component')
            p,q,r=[points[v] for v in row[1:]];u=[x-y for x,y in zip(q,p)];v=[x-y for x,y in zip(r,p)]
            cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
            if sum(x*x for x in cross)<=1e-30:raise ValueError('degenerate triangle cannot be classified')
            (surface_faces if cloth else obstacle_faces).append(row[1:])
    if covered!=set(range(len(points))) or faces!=set(range(len(triangles))) or not surface_ids:
        raise ValueError('incomplete native geometry ownership')
    cloth_map={v:i for i,v in enumerate(surface_ids)};body_map={v:i for i,v in enumerate(obstacle_ids)}
    stitches=[]
    for row in seams:
        if len(row)!=4 or any(type(i) is not int or i not in cloth_map for i in row[:3]) or type(row[3]) not in (int,float) or not math.isfinite(row[3]) or not 0<=row[3]<=1:
            raise ValueError('seam references noncloth vertices or has invalid interpolation')
        stitches.append([[cloth_map[i] for i in row[:3]],row[3]])
    return dict(surface=dict(vertices=[points[i] for i in surface_ids],triangles=[[cloth_map[i] for i in f] for f in surface_faces]),
        obstacles=dict(vertices=[points[i] for i in obstacle_ids],triangles=[[body_map[i] for i in f] for f in obstacle_faces]),
        seams=stitches,seam_tolerance_m=seam_tolerance_m)


def observe(config,query,folder,identity,position,seconds):
    from .process_receipt import run_process
    if type(seconds) is not int or not 1<=seconds<=min(120,config['maximum_seconds']):
        raise ValueError('bounded geometry query time required')
    folder=Path(folder)
    if folder.exists() or folder!=folder.resolve():raise ValueError('fresh native geometry query directory required')
    folder.mkdir(parents=True);process=folder/'process';process.mkdir()
    input_sha=digest(query)
    request=immutable_json(folder/'request.json',dict(query=query,identity=identity,position=position,
        input_sha256=input_sha,seconds=seconds,memory_bytes=2*1024**3))
    worker=Path(__file__).resolve().parents[1]/'tools/native_geometry_worker.py'
    command=[config['python'],'-B',str(worker),str(request),str(folder/'result.json')]
    receipt=run_process(command,folder,dict(PATH='/usr/bin:/bin',LANG='C.UTF-8',
        PYTHONNOUSERSITE='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1'),seconds,process)
    if receipt['returncode']!=0 or receipt['timed_out'] or receipt.get('monitor_error'):
        result=dict(status='UNAVAILABLE',reason='geometry worker did not complete',process=receipt,
            scene_accepted=False,coordinates_modified=False,input_sha256=input_sha)
    else:
        result=load(folder/'result.json',max_bytes=64*1024)
        if result['input_sha256']!=input_sha or result['identity']!=identity or result['position']!=position:
            raise ValueError('geometry query result identity mismatch')
    immutable_json(folder/'receipt.json',dict(result,worker_sha256=file_digest(worker),elapsed=receipt.get('elapsed_seconds'),process=receipt))
    return result


def observe_cached(config,query,folder,identity,position,seconds):
    """Reuse only an exact private OWNER query, not a candidate geometry file.

    Semantic replay hashes the full native snapshot again. Matching inputs and
    worker bytes avoid launching hundreds of identical CGAL subprocesses.
    Incomplete/mismatched receipts fail explicitly, never become a cache hit.
    """
    from .process_receipt import read_process_receipt
    folder=Path(folder)
    if not folder.exists():return observe(config,query,folder,identity,position,seconds)
    if folder!=folder.resolve():raise ValueError('redirected owner geometry evidence')
    request=load(folder/'request.json',max_bytes=64*1024**2)
    wanted=dict(query=query,identity=identity,position=position,input_sha256=digest(query),seconds=seconds,memory_bytes=2*1024**3)
    receipt=load(folder/'receipt.json',max_bytes=128*1024)
    worker=Path(__file__).resolve().parents[1]/'tools/native_geometry_worker.py'
    if request!=wanted or receipt.get('worker_sha256')!=file_digest(worker):
        raise ValueError('owner geometry cache inputs or implementation changed')
    inv=load(folder/'process/process_invocation.json')
    argv=[config['python'],'-B',str(worker),str(folder/'request.json'),str(folder/'result.json')]
    if inv['argv']!=argv or inv['cwd']!=str(folder):raise ValueError('owner geometry process differs')
    process=read_process_receipt(folder/'process',argv,folder,inv['environment_digest'])
    if receipt['process']!=process:raise ValueError('owner geometry process receipt changed')
    if receipt['status']=='UNAVAILABLE':
        return {k:v for k,v in receipt.items() if k not in ('worker_sha256','elapsed')}
    result=load(folder/'result.json',max_bytes=64*1024)
    if any(receipt.get(k)!=v for k,v in result.items()) or any(result.get(k)!=wanted[k] for k in ('identity','position','input_sha256')):
        raise ValueError('owner geometry result differs from original receipt')
    return result
