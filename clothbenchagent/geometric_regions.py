"""Geometric material-plane regions, independent of solver and vertex numbering.

Coordinates u,v are normalized over a declared orthonormal frame, from 0 to 1.
Degenerate boxes denote points/edges; nondegenerate boxes denote patches.
The tolerance is a disclosed geometry/export allowance, never a pin width.
"""
import math

from .contracts.scene_package import number
from .contracts.strict_io import exact_fields


def regions(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 64:
        raise ValueError('one to 64 explicit local UV regions required')
    result=[]
    for box in value:
        exact_fields(box, {'minimum','maximum'})
        for key in box:
            if not isinstance(box[key],list) or len(box[key])!=2:
                raise ValueError('two normalized material coordinates required')
            if any(type(v) not in (int,float) or not 0 <= number(v) <= 1 for v in box[key]):
                raise ValueError('UV coordinates must be finite numbers in [0,1]')
        if any(a>b for a,b in zip(box['minimum'],box['maximum'])):
            raise ValueError('ordered region bounds required')
        result.append({k:[float(v) for v in box[k]] for k in box})
    result.sort(key=lambda b:tuple(b['minimum']+b['maximum']))
    for i,a in enumerate(result):
        for b in result[:i]:
            if all(max(a['minimum'][k],b['minimum'][k]) <= min(a['maximum'][k],b['maximum'][k]) for k in range(2)):
                raise ValueError('local fixed regions must be disjoint, including their boundaries')
    return result


def validate_frame(frame):
    exact_fields(frame, {'center','basis_u','basis_v','size'})
    for key in ('center','basis_u','basis_v','size'):
        if not isinstance(frame[key],list) or len(frame[key])!=(2 if key=='size' else 3):
            raise ValueError('explicit plane frame dimensions required')
        if any(type(v) not in (int,float) for v in frame[key]): raise ValueError('real frame coordinates required')
        for v in frame[key]: number(v)
    if min(frame['size'])<=0: raise ValueError('positive plane size required')
    u,v=frame['basis_u'],frame['basis_v']
    if (abs(sum(x*x for x in u)-1)>1e-10 or abs(sum(x*x for x in v)-1)>1e-10 or
            abs(sum(x*y for x,y in zip(u,v)))>1e-10):
        raise ValueError('orthonormal material frame required')


def validate_selector(selector):
    exact_fields(selector, {'frame','regions','tolerance_m'})
    validate_frame(selector['frame']); regions(selector['regions'])
    t=selector['tolerance_m']
    if type(t) not in (int,float) or not 0 < number(t) < min(selector['frame']['size'])/100:
        raise ValueError('small positive geometric selection tolerance required')


def select_vertices(vertices, selector):
    """Select actual initial mesh points; IDs are outputs, never scene inputs."""
    validate_selector(selector)
    f=selector['frame']; tolerance=selector['tolerance_m']; boxes=regions(selector['regions'])
    selected=[[] for _ in boxes]
    for i,p in enumerate(vertices):
        if len(p)!=3: raise ValueError('three coordinates per vertex required')
        d=[number(x)-c for x,c in zip(p,f['center'])]
        a=[sum(x*y for x,y in zip(d,f[k])) for k in ('basis_u','basis_v')]
        residual=[d[k]-a[0]*f['basis_u'][k]-a[1]*f['basis_v'][k] for k in range(3)]
        if math.sqrt(sum(x*x for x in residual))>tolerance:
            raise ValueError('initial mesh is outside the declared selection plane')
        uv=[a[k]/f['size'][k]+.5 for k in range(2)]
        if any(q < -tolerance/f['size'][k] or q > 1+tolerance/f['size'][k] for k,q in enumerate(uv)):
            raise ValueError('initial mesh is outside declared material dimensions')
        for j,b in enumerate(boxes):
            if all(b['minimum'][k]-tolerance/f['size'][k] <= uv[k] <= b['maximum'][k]+tolerance/f['size'][k] for k in range(2)):
                selected[j].append(i)
    flat=[i for part in selected for i in part]
    if any(not part for part in selected) or len(set(flat))!=len(flat):
        raise ValueError('regions must select nonempty disjoint actual vertices')
    if len(flat)==len(vertices): raise ValueError('partial constraints cannot silently fix the full object')
    return sorted(flat)
