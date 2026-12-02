"""Pure diagnostic of declared weighted seams versus supplied collision pairs.

No solver name, collision-rule inference, mesh rewrites or acceptance verdict.
The caller must obtain exclusions from current source/native observations.
"""
import math


def audit(stitches,ratios,excluded_pairs,node_count):
    if type(node_count) is not int or node_count<1:raise ValueError('positive node count required')
    if len(stitches)!=len(ratios):raise ValueError('seam/weight lengths differ')
    def vertex(v):
        if type(v) is not int or not 0<=v<node_count:raise ValueError('invalid vertex index')
    excluded=set()
    for pair in excluded_pairs:
        if len(pair)!=2:raise ValueError('pair must have two vertices')
        for v in pair:vertex(v)
        if pair[0]==pair[1]:raise ValueError('collision pair must be distinct')
        excluded.add(tuple(sorted(pair)))
    active=set();inactive=set();kinds=dict(endpoint_zero=0,endpoint_one=0,interior=0)
    for ids,t in zip(stitches,ratios):
        if len(ids)!=3:raise ValueError('point-edge seam must have three indices')
        for v in ids:vertex(v)
        if len(set(ids))!=3:raise ValueError('degenerate seam representation requires separate native validation')
        if type(t) not in (int,float) or not math.isfinite(t) or not 0<=t<=1:raise ValueError('weight must be in [0,1]')
        kinds['endpoint_zero' if t==0 else 'endpoint_one' if t==1 else 'interior']+=1
        for v,weight in ((ids[1],1-t),(ids[2],t)):
            (active if weight!=0 else inactive).add(tuple(sorted((ids[0],v))))
    extra=(inactive-active)&excluded
    missing=active-excluded
    return dict(status='DIAGNOSTIC_ONLY',seam_count=len(stitches),weight_cases=kinds,
        inactive_endpoint_exclusion_count=len(extra),inactive_endpoint_exclusion_examples=[list(p) for p in sorted(extra)[:16]],
        active_pair_not_excluded_count=len(missing),active_pair_not_excluded_examples=[list(p) for p in sorted(missing)[:16]],
        physics_accepted=False,
        scope='Supplied semantic correspondence only. Extra exclusions are a contact-risk clue, not proof of penetration or permission to edit seams/kernel. Missing exclusions can be intentional in a different solver.')
