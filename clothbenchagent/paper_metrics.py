"""Small material-space strain readback; no solver-specific success threshold."""
import math
from .contracts.scene_package import number


def stretch_extrema(positions,triangles,rest_metrics):
    if not triangles or len(triangles)!=len(rest_metrics):raise ValueError('complete material reference required')
    lower=float('inf');upper=0.
    for f,g in zip(triangles,rest_metrics):
        p,q,r=[positions[i] for i in f]
        u=[number(x)-number(y) for x,y in zip(q,p)];v=[number(x)-number(y) for x,y in zip(r,p)]
        a,b,c=g[0],g[1],g[3];det=a*c-b*b
        if g[1]!=g[2] or not det>0:raise ValueError('positive material metric required')
        aa=sum(x*x for x in u);bb=sum(x*y for x,y in zip(u,v));cc=sum(x*x for x in v)
        tr=(c*aa-2*b*bb+a*cc)/det;d=max(0.,aa*cc-bb*bb)/det
        disc=max(0.,tr*tr-4*d)
        hi=(tr+math.sqrt(disc))/2
        # det/high avoids cancellation in the smaller eigenvalue.
        lo=d/hi if hi>0 else 0.
        if not math.isfinite(hi) or not math.isfinite(lo) or hi<0 or lo<0:raise ValueError('invalid finite deformation metric')
        upper=max(upper,math.sqrt(hi));lower=min(lower,math.sqrt(lo))
    return dict(maximum_stretch=upper,minimum_stretch=lower,
        definition='Singular values of current triangle map relative to paper metric; derived from observed geometry, not solver residual')
