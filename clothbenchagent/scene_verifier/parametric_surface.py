"""Compact registered surface references, never inferred from native output.

The template implementation is shared with asset generation: this is template
conformance plus native loading fidelity, NOT independent proof that a template
is an anatomically correct garment. Production rereads paper topology, seams,
openings and dimensions; adversarial and owner audits remain separate.
No geometry arrays are sent to model contexts.
"""
import math
from ..contracts.strict_io import exact_fields
from ..contracts.scene_package import number
from .geometry_checks import evaluate_reference_shape,selector_ids
from .rectangular_fixed import evaluate_fixed


def reference_mesh(ref):
    exact_fields(ref,{'selector','shape','geometry','matrix'})
    exact_fields(ref['selector'],{'role','index'})
    if not isinstance(ref['selector']['role'],str) or type(ref['selector']['index']) is not int or ref['selector']['index']<0:
        raise ValueError('explicit role and nonnegative instance index required')
    m=ref['matrix']
    if not isinstance(m,list) or len(m)!=4 or any(not isinstance(r,list) or len(r)!=4 for r in m) or m[3]!=[0,0,0,1]:
        raise ValueError('rigid homogeneous transform required')
    for r in m:
        for x in r: number(x)
    if any(abs(sum(m[k][i]*m[k][j] for k in range(3))-(1 if i==j else 0))>1e-10 for i in range(3) for j in range(3)):
        raise ValueError('orthonormal transform required')
    det=sum(m[0][i]*(m[1][(i+1)%3]*m[2][(i+2)%3]-m[1][(i+2)%3]*m[2][(i+1)%3]) for i in range(3))
    if abs(det-1)>1e-10: raise ValueError('right-handed transform required')
    g=ref['geometry']
    if ref['shape'] in ('skirt','tshirt','hoodie'):
        exact_fields(g,{'dimensions','resolution'})
        from ..garment_patterns import generate_garment,audit_garment
        mesh=generate_garment(ref['shape'],g['dimensions'],g['resolution'])
        audit_garment(mesh,mesh['garment_pattern'])
    elif ref['shape']=='rounded_box':
        exact_fields(g,{'size','rounding_radius','rounding_segments'})
        from ..rounded_box import generate_rounded_box
        v,f=generate_rounded_box(g['size'],g['rounding_radius'],g['rounding_segments'])
        mesh=dict(vertices=v,faces=f)
    else: raise ValueError('unregistered compact surface reference')
    return dict(selector=ref['selector'],vertices=[[sum(m[i][j]*v[j] for j in range(3))+m[i][3] for i in range(3)] for v in mesh['vertices']],
                faces=mesh['faces'],tets=[])


def expected_fixed(ref,regions):
    # Independent membership implementation: reference coordinates, not native
    # mesh selection outputs, IDs, boxes, bounds or candidate configuration.
    mesh=reference_mesh(ref); result={}; counts=[0]*len(regions)
    for i,v in enumerate(mesh['vertices']):
        for j,b in enumerate(regions):
            if all(b['minimum'][k]-1e-12<=v[k]<=b['maximum'][k]+1e-12 for k in range(3)):
                if i in result: raise ValueError('overlapping declared support')
                result[i]=v; counts[j]+=1
    if not all(counts) or len(result)==len(mesh['vertices']): raise ValueError('nonempty partial supports required')
    return result,len(mesh['vertices'])


def validate_parameters(p,subjects=None,fixed=False):
    exact_fields(p,{'references','boxes','geometry_tolerance','stationary_tolerance','unit'} if fixed else {'references','tolerance','unit'})
    if p['unit']!='m' or not isinstance(p['references'],list) or not p['references']:
        raise ValueError('explicit SI surface references required')
    if not 0<number(p['geometry_tolerance'] if fixed else p['tolerance'])<=1e-5:
        raise ValueError('bounded geometric allowance required')
    if fixed:
        from ..surface_regions import boxes
        boxes(p['boxes'])
        if number(p['stationary_tolerance'])<0: raise ValueError('nonnegative drift tolerance required')
    for ref in p['references']:
        reference_mesh(ref)
        if subjects is not None and ref['selector']['role'] not in subjects: raise ValueError('reference role outside subjects')
        if fixed: expected_fixed(ref,p['boxes'])


def evaluate(p,groups,bindings,samples,phase,fixed=False):
    validate_parameters(p,fixed=fixed)
    if not fixed:
        return evaluate_reference_shape(dict(references=[reference_mesh(r) for r in p['references']],tolerance=p['tolerance'],unit=p['unit']),groups,bindings,samples,phase)
    ids=[selector_ids(r['selector'],bindings)[0] for r in p['references']]
    if len(set(ids))!=len(ids) or set(ids)!={oid for g in groups for oid in g}:
        raise ValueError('support references must cover all subjects exactly once')
    specs=[]
    for oid,ref in zip(ids,p['references']):
        expected,count=expected_fixed(ref,p['boxes']); specs.append((oid,expected,count))
    return evaluate_fixed(specs,samples,phase,p)
