"""World-space initial material selections for arbitrary triangulated shells.

Boxes describe geometry, never solver IDs. Membership is resolved once from
the fresh initial mesh; subsequent deformation must not reselect the region.
"""
import math
from .contracts.strict_io import exact_fields
from .contracts.scene_package import number


def boxes(value):
    if not isinstance(value,list) or not 1<=len(value)<=64:
        raise ValueError('one through 64 world boxes required')
    result=[]
    for b in value:
        exact_fields(b,{'minimum','maximum'})
        for k in b:
            if not isinstance(b[k],list) or len(b[k])!=3 or any(type(x) not in (int,float) for x in b[k]):
                raise ValueError('three real world-meter bounds required')
            for x in b[k]: number(x)
        if any(lo>hi for lo,hi in zip(b['minimum'],b['maximum'])):
            raise ValueError('ordered box bounds required')
        result.append({k:[float(x) for x in v] for k,v in b.items()})
    result.sort(key=lambda b:tuple(b['minimum']+b['maximum']))
    for i,b in enumerate(result):
        for a in result[:i]:
            if all(max(a['minimum'][k],b['minimum'][k])<=min(a['maximum'][k],b['maximum'][k]) for k in range(3)):
                raise ValueError('world boxes must be disjoint including boundaries')
    return result


def validate_selector(selector):
    exact_fields(selector,{'coordinate_space','boxes','tolerance_m'})
    if selector['coordinate_space']!='world_initial_meters': raise ValueError('initial world meters required')
    boxes(selector['boxes'])
    t=selector['tolerance_m']
    if type(t) not in (int,float) or not 0<number(t)<=1e-5:
        raise ValueError('small positive geometric selection allowance required')


def select_vertices(vertices,selector):
    validate_selector(selector); bs=boxes(selector['boxes']); t=selector['tolerance_m']; selected=[]; counts=[0]*len(bs)
    for i,v in enumerate(vertices):
        if len(v)!=3 or any(not math.isfinite(number(x)) for x in v): raise ValueError('finite mesh coordinates required')
        hit=[j for j,b in enumerate(bs) if all(lo-t<=x<=hi+t for lo,x,hi in zip(b['minimum'],v,b['maximum']))]
        if len(hit)>1: raise ValueError('selection tolerance makes boxes overlap on actual mesh')
        if hit: selected.append(i); counts[hit[0]]+=1
    if not all(counts) or len(selected)==len(vertices): raise ValueError('each region must select nonempty partial geometry')
    return selected
