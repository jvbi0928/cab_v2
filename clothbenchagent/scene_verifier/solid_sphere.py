"""Loaded tetrahedral sphere audit, independent of generator vertex ordering."""
import math
from collections import Counter

from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields


def validate_parameters(p):
    exact_fields(p, {'radius','subdivisions','centers','tolerance','unit'})
    from ..tet_sphere import validate_parameters as bounds
    bounds(p['radius'],p['subdivisions'])
    if p['unit']!='m' or number(p['tolerance'])<0 or not p['centers']:
        raise ValueError('explicit meter sphere geometry required')
    for c in p['centers']:
        exact_fields(c,{'index','center'})
        if type(c['index']) is not int or c['index']<0 or len(c['center'])!=3:
            raise ValueError('explicit component index and center required')
        for v in c['center']: number(v)
    if len({c['index'] for c in p['centers']})!=len(p['centers']):
        raise ValueError('duplicate sphere component selectors')


def evaluate(p,groups,samples,phase):
    from .predicates import EvidenceUnavailable
    validate_parameters(p)
    if phase['start']!=phase['end'] or len(groups)!=1:
        raise ValueError('sphere geometry requires instantaneous single-role scope')
    ids=groups[0]
    if {c['index'] for c in p['centers']}!=set(range(len(ids))):
        raise ValueError('complete independently declared centers required')
    results=[]; ok=True
    for c in p['centers']:
        oid=ids[c['index']]; row=samples('vertex_positions',[oid])[0]; topo=samples('mesh_topology',[oid])[0]
        if row.get('component_complete') is not True or topo['value'].get('complete') is not True:
            raise EvidenceUnavailable('complete native volume coordinates and topology required')
        points=row['value']; cells=topo['value']['tets']; n=p['subdivisions']; radius=p['radius']
        if set(points)!=set(str(i) for i in range(len(points))):
            raise ValueError('stable contiguous component node IDs required')
        faces=Counter()
        for tet in cells:
            if len(tet)!=4 or len(set(tet))!=4 or any(type(i) is not int or str(i) not in points for i in tet):
                raise ValueError('invalid native tetrahedron')
            for i in range(4): faces[tuple(sorted(tet[:i]+tet[i+1:]))]+=1
        surface={i for f,count in faces.items() if count==1 for i in f}
        if not surface: raise ValueError('no volume boundary')
        local=[[number(v)-center for v,center in zip(points[str(i)],c['center'])] for i in range(len(points))]
        if any(len(v)!=3 for v in points.values()): raise ValueError('3D coordinates required')
        radial=[math.sqrt(sum(x*x for x in v)) for v in local]
        error=max(abs(radial[i]-radius) for i in surface)
        outside=max(0.,max(radial)-radius)
        extent=max(abs(actual-target) for axis in range(3) for actual,target in (
            (min(v[axis] for v in local),-radius),(max(v[axis] for v in local),radius)))
        counts=(len(local)==(n+1)**3 and len(cells)==6*n**3 and len(surface)==(n+1)**3-(n-1)**3)
        valid=counts and max(error,outside,extent)<=p['tolerance'] and max(faces.values())<=2
        ok=ok and valid
        results.append(dict(object_id=oid,vertex_count=len(local),tet_count=len(cells),boundary_nodes=len(surface),
            maximum_boundary_radius_error_m=error,maximum_outside_error_m=outside,maximum_extent_error_m=extent,
            count_matches=counts,scope='loaded shape/count only; element validity is a separate predicate'))
    return ('PASS' if ok else 'FAIL'),results
