"""Geometric lower-body proxies inside explicitly supplied anatomical brackets.

Not automatic anatomy registration: the caller must bind landmarks to a body.
"""
import math
import numpy as np
from .garment_geometry import plane_loops, section_summary


def lower_body_sections(vertices,faces,hip_level,bracket,thigh_offset=.01,tolerance=.0001):
    lo,hi=bracket
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (lo,hi,hip_level,thigh_offset,tolerance)) or not (
            0<lo<hi<hip_level and 0<tolerance<thigh_offset<hi-lo):
        raise ValueError('explicit valid crotch bracket and hip landmark required')
    initial=plane_loops(vertices,faces,1,lo)
    if len(initial)!=2:raise ValueError('lower bracket requires exactly two leg sections')
    anchors=sorted((l[:,[0,2]].mean(0) for l in initial),key=lambda p:p[0])
    if not anchors[0][0]<0<anchors[1][0]:raise ValueError('leg sections do not straddle declared sagittal plane')
    def contains(loop,point):
        # Test stable leg probes, NOT the number of loops: a crotch surface may
        # create a small third section before the two leg sections merge.
        poly=loop[:,[0,2]];inside=False;x,y=point
        for a,b in zip(poly,np.roll(poly,-1,axis=0)):
            ab=b-a;t=np.dot(point-a,ab)/np.dot(ab,ab)
            if np.linalg.norm(point-(a+min(1,max(0,t))*ab))<1e-9:
                raise ValueError('leg probe lies on section boundary')
            if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:inside=not inside
        return inside
    observations=[]
    def count(y):
        loops=plane_loops(vertices,faces,1,y)
        hits=[[i for i,l in enumerate(loops) if contains(l,p)] for p in anchors]
        if any(len(h)!=1 for h in hits):raise ValueError('ambiguous leg-probe section membership')
        connected=hits[0][0]==hits[1][0]
        observations.append(dict(level_m=float(y),loops=len(loops),leg_probe_loops=[h[0] for h in hits],
            legs_connected=connected))
        return 1 if connected else 2
    samples=[count(float(y)) for y in np.linspace(lo,hi,9)]
    if samples[0]!=2 or samples[-1]!=1 or samples!=sorted(samples,reverse=True):
        raise ValueError('bracket lacks a unique two-leg to torso transition')
    while hi-lo>tolerance:
        middle=(lo+hi)/2
        if count(middle)==2:lo=middle
        else:hi=middle
    crotch=(lo+hi)/2;level=lo-thigh_offset
    loops=plane_loops(vertices,faces,1,level)
    if len(loops)!=2:raise ValueError('thigh measurement requires two closed leg sections')
    summaries=[section_summary(l) for l in loops]
    return dict(schema='registered-lower-body-sections-v1',hip_landmark_m=hip_level,
        crotch_bracket_m=list(bracket),crotch_transition_interval_m=[lo,hi],
        leg_probe_xz_m=[p.tolist() for p in anchors],
        crotch_level_estimate_m=crotch,thigh_level_m=level,thigh_sections=summaries,
        leg_circ_cm=100*max(s['perimeter_m'] for s in summaries),
        crotch_hip_diff_cm=100*(hip_level-crotch),observations=observations,
        scope='Leg-connectivity section crotch proxy and conservative bilateral thigh circumference; not anatomical ground truth or tape measurement; extra section loops retained in observations and never removed from body geometry')
