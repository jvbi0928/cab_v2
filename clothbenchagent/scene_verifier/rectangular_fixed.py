"""Compact frozen-grid boundary oracle, independent of the native selector.

Expected IDs are derived from declared grid coordinates, not from candidate
selections or meshes. Actual DOFs/targets and trajectories are measured.
"""
import math

from ..contracts.scene_package import convert, number
from ..contracts.strict_io import exact_fields
from .rectangular_grid import validate_parameters as validate_grid
from .geometry_checks import combine, selector_ids


def expected_vertices(ref, boxes):
    # Intentionally does not call the runtime geometric projection selector.
    nu,nv=ref['segments']; selected={}; counts=[0]*len(boxes)
    for r in range(nv+1):
        for c in range(nu+1):
            uv=[c/nu,r/nv]
            hits=[j for j,b in enumerate(boxes) if all(b['minimum'][k]-1e-12 <= uv[k] <= b['maximum'][k]+1e-12 for k in range(2))]
            if len(hits)>1: raise ValueError('overlapping fixed grid selections')
            if hits:
                counts[hits[0]]+=1
                selected[r*(nu+1)+c]=[ref['center'][k]+(uv[0]-.5)*ref['size'][0]*ref['basis_u'][k]+(uv[1]-.5)*ref['size'][1]*ref['basis_v'][k] for k in range(3)]
    if not all(counts) or len(selected)==(nu+1)*(nv+1):
        raise ValueError('nonempty partial grid selections required')
    return selected


def validate_parameters(p, subjects=None):
    exact_fields(p, {'references','regions','geometry_tolerance','stationary_tolerance','unit'})
    validate_grid(dict(references=p['references'],tolerance=p['geometry_tolerance'],unit=p['unit']),subjects)
    from ..geometric_regions import regions
    regions(p['regions'])
    if number(p['geometry_tolerance'])<=0 or number(p['stationary_tolerance'])<0:
        raise ValueError('positive geometry and nonnegative drift tolerance required')
    for ref in p['references']:
        if p['geometry_tolerance']>=min(s/n for s,n in zip(ref['size'],ref['segments']))/4:
            raise ValueError('selection allowance must resolve neighboring grid nodes')
        expected_vertices(ref,p['regions'])


def evaluate(p, groups, bindings, samples, phase):
    from .predicates import EvidenceUnavailable, _vector, _error, _distance_limit
    validate_parameters(p)
    if phase['start']!=0: raise ValueError('fixed-region checks require the initial state, not a moving selection')
    ids=[selector_ids(r['selector'],bindings)[0] for r in p['references']]
    if len(set(ids))!=len(ids) or set(ids)!={oid for g in groups for oid in g}:
        raise ValueError('fixed references must cover all subjects exactly once')
    specs=[(oid,expected_vertices(ref,p['regions']),(ref['segments'][0]+1)*(ref['segments'][1]+1)) for oid,ref in zip(ids,p['references'])]
    return evaluate_fixed(specs,samples,phase,p)


def evaluate_fixed(specs,samples,phase,p):
    """Shared actual-DOF/target/drift comparison, independent of shape selection."""
    from .predicates import EvidenceUnavailable, _vector, _error, _distance_limit
    if phase['start']!=0: raise ValueError('stationary support requires initial-state coverage')
    results=[]; statuses=[]
    for oid,expected,count in specs:
        vertices=samples('vertex_positions',[oid]); dofs=samples('constraint_dofs',[oid])
        if [r['time'] for r in vertices]!=[r['time'] for r in dofs]:
            raise EvidenceUnavailable('synchronized geometry and complete DOF inventory required')
        first=vertices[0]
        if abs(first['time'])>phase['time_tolerance']: raise EvidenceUnavailable('initial geometry missing')
        for row,dof in zip(vertices,dofs):
            if (row.get('component_complete') is not True or row.get('vertex_identity')!='stable_material_vertex_ids' or
                    not row.get('identity_source_ref') or dof['value'].get('complete') is not True):
                raise EvidenceUnavailable('complete stable vertices and effective DOFs required')
            if set(row['value'])!={str(i) for i in range(count)}:
                raise EvidenceUnavailable('stable grid membership changed')
            actual={}
            for d in dof['value']['dofs']:
                exact_fields(d,{'vertex_id','axis','kind','target'})
                if type(d['vertex_id']) is not int or d['vertex_id']<0 or d['axis'] not in ('x','y','z') or d['kind'] not in ('position','velocity'):
                    raise ValueError('invalid actual DOF')
                key=(d['vertex_id'],d['axis'],d['kind'])
                if key in actual: raise ValueError('duplicate actual DOF')
                actual[key]=convert(number(d['target']),dof['unit'],p['unit'])
            required={(i,axis,'position') for i in expected for axis in 'xyz'}
            missing=sorted(required-set(actual)); extra=sorted(set(actual)-required)
            target_error=drift=0.
            for i,target in expected.items():
                initial=_vector(dict(first,value=first['value'][str(i)]),p['unit'])
                current=_vector(dict(row,value=row['value'][str(i)]),p['unit'])
                drift=max(drift,math.sqrt(sum((a-b)**2 for a,b in zip(current,initial))))
                for k,axis in enumerate('xyz'):
                    key=(i,axis,'position')
                    if key in actual: target_error=max(target_error,abs(actual[key]-target[k]))
            status=combine(['FAIL' if missing or extra else 'PASS',
                _distance_limit(target_error,p['geometry_tolerance'],_error(dof,p['unit'])),
                _distance_limit(drift,p['stationary_tolerance'],_error(first,p['unit'])+_error(row,p['unit']))])
            statuses.append(status)
            results.append(dict(object_id=oid,time=row['time'],expected_vertices=sorted(expected),
                missing=[list(k) for k in missing],extra=[list(k) for k in extra],
                maximum_target_error=target_error,maximum_drift=drift,status=status))
    return combine(statuses),results
