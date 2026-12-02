"""Analytic loaded-shape checks, independent of a tessellation generator.

Checks vertex locations and local extents, NOT continuous Hausdorff distance,
collision quality, or physical accuracy. Mesh validity is a separate obligation.
"""
import math

from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields


def validate_parameters(p):
    exact_fields(p, {'shape', 'center', 'rotation', 'size', 'radius', 'vertex_count', 'tolerance', 'unit'})
    if p['shape'] not in ('sphere', 'rounded_box'):
        raise ValueError('registered analytic surface required')
    for key in ('center', 'size'):
        if not isinstance(p[key], list) or len(p[key]) != 3:
            raise ValueError('analytic center/size must be explicit 3D vectors')
        for v in p[key]: number(v)
    r = p['rotation']
    if not isinstance(r, list) or len(r) != 3 or any(not isinstance(v,list) or len(v)!=3 for v in r):
        raise ValueError('3 by 3 local-to-world rotation required')
    for row in r:
        for v in row: number(v)
    if any(abs(sum(r[k][i]*r[k][j] for k in range(3)) - int(i==j)) > 1e-10 for i in range(3) for j in range(3)):
        raise ValueError('analytic transform must be orthonormal')
    det = sum(r[0][i]*(r[1][(i+1)%3]*r[2][(i+2)%3]-r[1][(i+2)%3]*r[2][(i+1)%3]) for i in range(3))
    if abs(det-1)>1e-10:
        raise ValueError('analytic transform must be a proper rotation')
    radius = number(p['radius'])
    if radius <= 0 or number(p['tolerance']) < 0 or p['unit'] not in ('m', 'cm', 'mm'):
        raise ValueError('positive analytic radius and explicit length units required')
    if type(p['vertex_count']) is not int or p['vertex_count'] < 4:
        raise ValueError('explicit surface vertex count required')
    if p['shape']=='sphere' and any(abs(v-2*radius)>1e-12 for v in p['size']):
        raise ValueError('sphere extents must equal its diameter')
    if p['shape']=='rounded_box' and any(v <= 2*radius for v in p['size']):
        raise ValueError('rounded-box dimensions must exceed twice the corner radius')


def errors(points, p):
    """Return scalar errors only; never deliver mesh arrays to the model."""
    r, center = p['rotation'], p['center']
    local = [[sum(r[k][j]*(v[k]-center[k]) for k in range(3)) for j in range(3)] for v in points]
    if not local:
        raise ValueError('empty analytic surface')
    if p['shape']=='sphere':
        residual = max(abs(math.sqrt(sum(x*x for x in v))-p['radius']) for v in local)
    else:
        inner = [s/2-p['radius'] for s in p['size']]
        residual = max(abs(math.sqrt(sum(max(abs(x)-a,0)**2 for x,a in zip(v,inner)))-p['radius']) for v in local)
    extent = max(abs(actual-target) for j in range(3) for actual,target in (
        (min(v[j] for v in local), -p['size'][j]/2), (max(v[j] for v in local), p['size'][j]/2)))
    return {'maximum_surface_vertex_error': residual, 'maximum_local_extent_error': extent,
            'vertex_count_matches': len(local)==p['vertex_count'], 'unit': p['unit']}


def evaluate(p, groups, samples, phase):
    from .predicates import EvidenceUnavailable, _vector, _error, _distance_limit
    from .geometry_checks import combine
    validate_parameters(p)
    if phase['start'] != phase['end']:
        raise ValueError('analytic surface is an instantaneous loaded-state check')
    statuses, observed = [], []
    for ids in groups:
        for oid in ids:
            row = samples('vertex_positions', [oid])[0]
            if row.get('component_complete') is not True or not row['value']:
                raise EvidenceUnavailable('complete actual component vertices required')
            points = [_vector(dict(row,value=v),p['unit']) for v in row['value'].values()]
            result = errors(points,p)
            value = max(result['maximum_surface_vertex_error'],result['maximum_local_extent_error'])
            statuses.append(_distance_limit(value,p['tolerance'],_error(row,p['unit'])) if result['vertex_count_matches'] else 'FAIL')
            observed.append(dict(result,object_id=oid))
    return combine(statuses), observed
