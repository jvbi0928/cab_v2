"""Initial mass versus actual loaded geometry, not an ideal unquantized shape.

Separate geometry predicates enforce the requested shape/resolution. This
predicate verifies the density/thickness actually represented by native mass.
It does not relax shape checks to fit a mass observation.
"""
import math
from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields


def validate_parameters(p):
    exact_fields(p,{'representation','density','thickness','relative_tolerance','absolute_tolerance_kg'})
    if (p['representation'] not in ('shell','tet') or number(p['density'])<=0 or
            number(p['relative_tolerance'])<0 or number(p['absolute_tolerance_kg'])<0 or
            (number(p['thickness'])<=0 if p['representation']=='shell' else p['thickness']!=0)):
        raise ValueError('positive material density and representation-specific thickness required')


def measure(points,cells,representation):
    total=0.
    for cell in cells:
        width=3 if representation=='shell' else 4
        if (len(cell)!=width or len(set(cell))!=width or
                any(type(i) is not int or str(i) not in points for i in cell)):
            raise ValueError('invalid actual component element')
        vs=[points[str(i)] for i in cell]
        if any(len(v)!=3 for v in vs): raise ValueError('three-dimensional native nodes required')
        edges=[[number(v[k])-number(vs[0][k]) for k in range(3)] for v in vs[1:]]
        a,b=edges[:2];cross=[a[(k+1)%3]*b[(k+2)%3]-a[(k+2)%3]*b[(k+1)%3] for k in range(3)]
        value=math.sqrt(sum(v*v for v in cross))/2 if representation=='shell' else sum(x*y for x,y in zip(cross,edges[2]))/6
        if value<=0: raise ValueError('degenerate or inverted actual material element')
        total+=value
    if not cells: raise ValueError('empty material geometry')
    return total


def evaluate(p,groups,samples,phase):
    from .predicates import EvidenceUnavailable
    validate_parameters(p)
    if phase['start']!=0 or phase['end']!=0:
        raise ValueError('rest mass comparison requires the initial loaded state, not deformed current area/volume')
    observed=[];statuses=[]
    for ids in groups:
        for oid in ids:
            position=samples('vertex_positions',[oid])[0];topology=samples('mesh_topology',[oid])[0]
            mass=samples('effective_parameter',[oid],'total_mass')[0]
            if (position.get('component_complete') is not True or topology['value'].get('complete') is not True or
                    position['unit']!='m' or mass['unit']!='kg'):
                raise EvidenceUnavailable('complete world-meter rest geometry and native kilogram mass required')
            cells=topology['value']['faces' if p['representation']=='shell' else 'tets']
            volume=measure(position['value'],cells,p['representation'])*(p['thickness'] if p['representation']=='shell' else 1)
            expected=volume*p['density'];actual=number(mass['value'])
            tolerance=max(p['absolute_tolerance_kg'],p['relative_tolerance']*abs(expected))
            statuses.append(abs(actual-expected)<=tolerance)
            observed.append(dict(object_id=oid,expected_from_native_rest_geometry_kg=expected,
                actual_native_mass_kg=actual,error_kg=abs(actual-expected),tolerance_kg=tolerance,
                scope='material density/thickness consistency; original shape checked independently'))
    return ('PASS' if all(statuses) else 'FAIL'),observed
