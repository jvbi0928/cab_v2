"""Compact full rectangular-grid check, independent of asset-generation code.

The frozen dimensions/basis/numbering determine every material vertex. Cells
must each contain two triangles. Accepting either diagonal is an explicit
protocol choice, not an after-failure relaxation. This is an instantaneous
loaded-state check, not a deformation or continuous-surface accuracy claim.
"""
import math

from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields
from .geometry_checks import combine, selector_ids


def validate_parameters(p, subjects=None):
    exact_fields(p, {'references', 'tolerance', 'unit'})
    if p['unit'] not in ('m', 'cm', 'mm') or number(p['tolerance']) < 0:
        raise ValueError('explicit length unit and nonnegative grid tolerance required')
    if not isinstance(p['references'], list) or not 1 <= len(p['references']) <= 128:
        raise ValueError('bounded nonempty rectangular grid references required')
    total, selectors = 0, set()
    for ref in p['references']:
        exact_fields(ref, {'selector', 'size', 'segments', 'center', 'basis_u', 'basis_v', 'triangulation'})
        s = ref['selector']
        exact_fields(s, {'role', 'index'})
        if (not isinstance(s['role'], str) or not s['role'] or type(s['index']) is not int or s['index'] < 0 or
                subjects is not None and s['role'] not in subjects):
            raise ValueError('grid selector must name a declared role/index')
        key = (s['role'], s['index'])
        if key in selectors: raise ValueError('duplicate grid reference selector')
        selectors.add(key)
        if (not isinstance(ref['segments'], list) or len(ref['segments']) != 2 or
                any(type(n) is not int or not 1 <= n <= 4096 for n in ref['segments'])):
            raise ValueError('grid resolution must be two positive bounded cell counts')
        total += (ref['segments'][0]+1)*(ref['segments'][1]+1)
        if total > 1000000: raise ValueError('grid check exceeds bounded vertex inventory')
        if not isinstance(ref['size'], list) or len(ref['size']) != 2 or any(number(v) <= 0 for v in ref['size']):
            raise ValueError('two positive grid lengths required')
        for name in ('center', 'basis_u', 'basis_v'):
            if not isinstance(ref[name], list) or len(ref[name]) != 3:
                raise ValueError('grid center and basis must be 3D vectors')
            for v in ref[name]: number(v)
        u, v = ref['basis_u'], ref['basis_v']
        if (abs(sum(x*x for x in u)-1) > 1e-10 or abs(sum(x*x for x in v)-1) > 1e-10 or
                abs(sum(x*y for x,y in zip(u,v))) > 1e-10):
            raise ValueError('grid basis must be orthonormal')
        if ref['triangulation'] not in ('forward', 'backward', 'either_per_cell'):
            raise ValueError('explicit registered grid triangulation policy required')


def topology_matches(topology, ref):
    """Check cells locally without producing or trusting a reference mesh file."""
    nu, nv = ref['segments']; stride = nu+1
    faces = topology['faces']
    if topology['tets'] or len(faces) != 2*nu*nv: return False
    cells = {}
    for face in faces:
        if (len(face) != 3 or any(type(k) is not int or not 0 <= k < stride*(nv+1) for k in face) or
                len(set(face)) != 3):
            return False
        coords = [divmod(k, stride) for k in face]
        r, c = min(x[0] for x in coords), min(x[1] for x in coords)
        if (r >= nv or c >= nu or max(x[0] for x in coords) != r+1 or max(x[1] for x in coords) != c+1):
            return False
        bucket = cells.setdefault((r,c), [])
        bucket.append(tuple(sorted(face)))
        if len(bucket) > 2: return False
    if len(cells) != nu*nv: return False
    for (r,c), triangles in cells.items():
        a = r*stride+c; b = a+1; d = a+stride; e = d+1
        forward = {tuple(sorted(t)) for t in ((a,b,e),(a,e,d))}
        backward = {tuple(sorted(t)) for t in ((a,b,d),(b,e,d))}
        allowed = ([forward,backward] if ref['triangulation']=='either_per_cell' else
                   [forward] if ref['triangulation']=='forward' else [backward])
        if len(triangles) != 2 or set(triangles) not in allowed: return False
    return True


def evaluate(p, groups, bindings, samples, phase):
    from .predicates import EvidenceUnavailable, _vector, _error, _distance_limit
    validate_parameters(p)
    if phase['start'] != phase['end']: raise ValueError('grid check is instantaneous')
    expected = [oid for group in groups for oid in group]
    ids = [selector_ids(r['selector'], bindings)[0] for r in p['references']]
    if len(set(ids)) != len(ids) or set(ids) != set(expected):
        raise ValueError('grid references must cover all subjects exactly once')
    statuses, observed = [], []
    for oid, ref in zip(ids, p['references']):
        row = samples('vertex_positions', [oid])[0]
        top = samples('mesh_topology', [oid])[0]
        if (row.get('component_complete') is not True or top['value'].get('complete') is not True or
                row.get('vertex_identity') != 'stable_material_vertex_ids' or not row.get('identity_source_ref')):
            raise EvidenceUnavailable('complete stable grid geometry and topology required')
        if row['time'] != top['time']: raise EvidenceUnavailable('grid geometry/topology must be synchronized')
        nu, nv = ref['segments']; stride = nu+1
        count_ok = set(row['value']) == {str(i) for i in range(stride*(nv+1))}
        topology_ok = topology_matches(top['value'], ref)
        error = None; status = 'FAIL'
        if count_ok:
            error = 0.
            for i in range(stride*(nv+1)):
                r, c = divmod(i, stride)
                u, v = (c/nu-.5)*ref['size'][0], (r/nv-.5)*ref['size'][1]
                target = [ref['center'][j]+u*ref['basis_u'][j]+v*ref['basis_v'][j] for j in range(3)]
                point = _vector(dict(row, value=row['value'][str(i)]), p['unit'])
                error = max(error, math.sqrt(sum((a-b)**2 for a,b in zip(point,target))))
            if topology_ok: status = _distance_limit(error,p['tolerance'],_error(row,p['unit']))
        statuses.append(status)
        observed.append({'object_id':oid,'vertex_count_matches':count_ok,'topology_matches':topology_ok,
            'maximum_material_vertex_error':error,'unit':p['unit'], 'triangulation':ref['triangulation']})
    return combine(statuses), observed
