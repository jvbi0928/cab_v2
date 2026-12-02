"""Bounded initial seam-path risk inspection and rigid panel proposals.

A blocked straight segment is NOT proof that a garment is impossible to sew.
This adapter only certifies initial clearance for its direct-pull initializer.
It never changes an integrated state, paper metric, seam or obstacle.
"""
import math
import numpy as np
from itertools import groupby


class SeamPathQuery:
    def __init__(self, vertices, faces):
        from CGAL.CGAL_Kernel import Point_3, Triangle_3
        from CGAL.CGAL_AABB_tree import AABB_tree_Triangle_3_soup
        self.vertices=np.asarray(vertices,float);f=np.asarray(faces)
        if (self.vertices.ndim!=2 or self.vertices.shape[1]!=3 or not np.isfinite(self.vertices).all()
                or f.ndim!=2 or f.shape[1]!=3 or not len(f) or f.dtype.kind not in 'iu'
                or f.min()<0 or f.max()>=len(self.vertices)):
            raise ValueError('finite indexed obstacle surface required')
        self.soup=[Triangle_3(*(Point_3(*self.vertices[i]) for i in face)) for face in f]
        self.tree=AABB_tree_Triangle_3_soup(self.soup)

    def blocked(self, positions, constraints):
        from CGAL.CGAL_Kernel import Point_3, Segment_3
        p=np.asarray(positions,float)
        if p.ndim!=2 or p.shape[1]!=3 or not np.isfinite(p).all():raise ValueError('finite seam positions required')
        result=[]
        for index,row in enumerate(constraints):
            if len(row)!=4:raise ValueError('explicit indexed seam required')
            a,b,c,t=row
            if (any(type(i) is not int or not 0<=i<len(p) for i in (a,b,c))
                    or type(t) not in (int,float) or not math.isfinite(t) or not 0<=t<=1):
                raise ValueError('invalid seam path')
            end=(1-t)*p[b]+t*p[c]
            # Exactly coincident targets have no straight travel segment.
            if np.array_equal(p[a],end):continue
            if self.tree.do_intersect(Segment_3(Point_3(*p[a]),Point_3(*end))):result.append(index)
        return result


def parallel_translations(first,second,step,bound):
    """Symmetric in-plane candidate set, with no body/garment names or world axes."""
    if not 0<step<=bound or not math.isfinite(bound):raise ValueError('bounded positive search step required')
    frames=[]
    for pts in (first,second):
        p=np.asarray(pts,float)
        if p.ndim!=2 or p.shape[1]!=3 or len(p)<3 or not np.isfinite(p).all():raise ValueError('finite planar panels required')
        _,s,axes=np.linalg.svd(p-p.mean(0),full_matrices=False)
        if s[1]<1e-10 or np.max(abs((p-p.mean(0))@axes[2]))>1e-8:raise ValueError('rigid planar panels required')
        frames.append(axes)
    if abs(frames[0][2]@frames[1][2])<1-1e-8:return []
    axes=frames[0][:2]
    distances=[min((i+1)*step,bound) for i in range(int(math.ceil(bound/step)))]
    return [d*(math.cos(i*math.pi/4)*axes[0]+math.sin(i*math.pi/4)*axes[1])
            for d in distances for i in range(8)]


def planar_pair_rotations(first,second,angles_degrees=(.5,1.,2.,4.,8.)):
    """Rigid in-plane rotations around center/extreme support pivots.

    Pivots come only from the pair's planar geometry, not anatomy or panel
    names. Common rigid transforms preserve both panels and their mutual seams.
    """
    frames=[];points=[]
    if not angles_degrees or any(type(a) not in (int,float) or not math.isfinite(a) or not 0<a<=8 for a in angles_degrees):
        raise ValueError('explicit rotation angles in (0,8] degrees required')
    for vertices in (first,second):
        p=np.asarray(vertices,float)
        if p.ndim!=2 or p.shape[1]!=3 or len(p)<3 or not np.isfinite(p).all():raise ValueError('finite planar panels required')
        _,s,axes=np.linalg.svd(p-p.mean(0),full_matrices=False)
        if s[1]<1e-10 or np.max(abs((p-p.mean(0))@axes[2]))>1e-8:raise ValueError('rigid planar panels required')
        frames.append(axes);points.append(p)
    if abs(frames[0][2]@frames[1][2])<1-1e-8:return []
    p=np.vstack(points);center=p.mean(0);normal=frames[0][2];pivots=[center]
    for axis in frames[0][:2]:
        extent=(p-center)@axis
        pivots.extend([center+extent.min()*axis,center+extent.max()*axis])
    x,y,z=normal;skew=np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    result=[]
    for pivot in pivots:
        for degrees in angles_degrees:
            for sign in (-1,1):
                angle=math.radians(sign*degrees);c=math.cos(angle);s=math.sin(angle)
                rotation=c*np.eye(3)+(1-c)*np.outer(normal,normal)+s*skew
                offset=pivot-rotation@pivot
                result.append((rotation,offset,dict(kind='rotation',angle_degrees=sign*degrees,pivot_m=pivot.tolist())))
    return result


def route_initial_seams(positions,panels,constraints,query,geometry,clearance,bound,max_rounds=4,max_candidates=1024,max_geometry_checks=24,
                        strategy='progress-first-v1'):
    """Propose common translations of obstructed parallel panel pairs.

    Candidate selection cannot add new blocked seams or increase the initial
    maximum gap. Full cloth/body intersections and every rigid material metric
    are checked by the caller as well. Search exhaustion is reported, not hidden.
    """
    if strategy in ('short-step-shells-v2','rigid-pair-shells-v3','rigid-pair-multiscale-v4'):
        return _route_short_steps(positions,panels,constraints,query,geometry,clearance,bound,
            max_rounds,max_candidates,max_geometry_checks,allow_rotations=strategy!='short-step-shells-v2',
            allow_refinement=strategy=='rigid-pair-multiscale-v4')
    if strategy!='progress-first-v1':raise ValueError('unregistered seam routing strategy')
    from .garment_placement import seam_objective
    original=np.asarray(positions,float);v=original.copy();owner={};ranges=[]
    for k,p in enumerate(panels):
        ids=list(range(p['vertex_start'],p['vertex_start']+p['vertex_count']))
        if not ids or min(ids)<0 or max(ids)>=len(v) or set(ids)&set(owner):raise ValueError('invalid panel ownership')
        owner.update({i:k for i in ids});ranges.append(ids)
    if set(owner)!=set(range(len(v))):raise ValueError('incomplete panel ownership')
    if not constraints:raise ValueError('explicit seams required')
    baseline=query.blocked(v,constraints);initial_gap=seam_objective(v,constraints)['maximum_m']
    shifts=np.zeros((len(panels),3));events=[];evaluated=0;geometry_checks=0
    for _ in range(max_rounds):
        blocked=query.blocked(v,constraints)
        if not blocked:break
        groups={}
        for i in blocked:
            a,b,c,t=constraints[i]
            if owner[b]!=owner[c]:raise ValueError('seam target edge spans panels')
            key=tuple(sorted((owner[a],owner[b])))
            if key[0]!=key[1]:groups.setdefault(key,[]).append(i)
        candidates=[]
        for pair,rows in sorted(groups.items(),key=lambda x:(-len(x[1]),x[0])):
            aa,bb=pair
            for delta in parallel_translations(v[ranges[aa]],v[ranges[bb]],clearance,bound):
                if evaluated>=max_candidates:break
                evaluated+=1
                if any(np.linalg.norm(shifts[i]+delta)>bound+1e-12 for i in pair):continue
                trial=v.copy()
                for i in pair:trial[ranges[i]]+=delta
                objective=seam_objective(trial,constraints)
                if objective['maximum_m']>initial_gap+1e-10:continue
                after=query.blocked(trial,constraints)
                if len(after)>=len(blocked) or not set(after).issubset(blocked):continue
                candidates.append(((len(after),float(np.linalg.norm(delta)),objective['rms_m']),pair,delta,after))
        accepted=False
        for score,pair,delta,after in sorted(candidates,key=lambda row:row[0]):
            if geometry_checks>=max_geometry_checks:break
            geometry_checks+=1;trial=v.copy()
            for i in pair:trial[ranges[i]]+=delta
            measured=geometry(trial)
            safe=all(measured[k]==0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections'))
            events.append(dict(panels=[panels[i]['name'] for i in pair],translation_m=delta.tolist(),
                blocked_before=blocked,blocked_after=after,accepted=safe,geometry=measured))
            if safe:
                v=trial
                for i in pair:shifts[i]+=delta
                accepted=True;break
        if not accepted:break
    remaining=query.blocked(v,constraints)
    return v,dict(schema_version='initial-straight-seam-path-v1',initial_blocked=baseline,final_blocked=remaining,
        status='INITIAL_STRAIGHT_PATHS_CLEAR' if not remaining else 'UNRESOLVED_PATH_RISK',
        events=events,candidates_evaluated=evaluated,geometry_checks=geometry_checks,
        translations={p['name']:shifts[i].tolist() for i,p in enumerate(panels)},maximum_total_translation_m=bound,
        integrated_steps=0,scope='Initial direct-pull seam paths only; not a continuous deformation-path or sewing-success guarantee')


def _route_short_steps(positions,panels,constraints,query,geometry,clearance,bound,
                      max_rounds,max_candidates,max_geometry_checks,allow_rotations=False,allow_refinement=False):
    """Explore short radius shells across all obstructed pairs before long moves.

    Every accepted state has strictly fewer blocked seams, no new blocked seam,
    unchanged material shape and no greater maximum seam gap. Searching is lazy:
    larger radius shells are not evaluated after a short safe step is found.
    The same geometry budget applies across all rounds, never reset per repair.
    """
    from .garment_placement import seam_objective
    if (any(type(x) is not int or x<=0 for x in (max_rounds,max_candidates,max_geometry_checks)) or
            max_rounds>64 or max_candidates>16384 or max_geometry_checks>256 or
            not 0<clearance<=bound or not math.isfinite(bound)):
        raise ValueError('finite bounded routing budgets required')
    original=np.asarray(positions,float);v=original.copy();owner={};ranges=[]
    if v.ndim!=2 or v.shape[1]!=3 or not np.isfinite(v).all():raise ValueError('finite 3D paper required')
    for k,p in enumerate(panels):
        start=p['vertex_start'];count=p['vertex_count']
        if type(start) is not int or type(count) is not int:raise ValueError('integer panel ranges required')
        ids=list(range(start,start+count))
        if not ids or min(ids)<0 or max(ids)>=len(v) or set(ids)&set(owner):raise ValueError('invalid panel ownership')
        owner.update({i:k for i in ids});ranges.append(ids)
    if set(owner)!=set(range(len(v))) or not constraints:raise ValueError('complete panels and explicit seams required')
    for a,b,c,t in constraints:
        if any(type(i) is not int or i not in owner for i in (a,b,c)) or owner[b]!=owner[c]:
            raise ValueError('invalid seam ownership')
        if type(t) not in (float,int) or not math.isfinite(t) or not 0<=t<=1:raise ValueError('invalid seam weight')
    baseline=query.blocked(v,constraints);initial_gap=seam_objective(v,constraints)['maximum_m']
    shifts=np.zeros((len(panels),3));rotations=[np.eye(3) for p in panels];events=[];evaluated=0;checks=0;rounds=0
    rejected={k:0 for k in ('outside_bound','gap_increase','no_progress','new_blocked_seams','body_collision','cloth_collision')}
    termination='round_budget';step_scale=1.;refinements=[]
    for round_index in range(max_rounds):
        blocked=query.blocked(v,constraints)
        if not blocked:termination='clear';break
        rounds+=1;groups=set()
        for i in blocked:
            a,b,c,t=constraints[i];pair=tuple(sorted((owner[a],owner[b])))
            if pair[0]!=pair[1]:groups.add(pair)
        pool=[]
        search_step=clearance*step_scale
        for pair in sorted(groups):
            for delta in parallel_translations(v[ranges[pair[0]]],v[ranges[pair[1]]],search_step,bound):
                # All eight directions at one radius share a shell despite SVD
                # and trigonometric roundoff. No world-axis/name heuristic.
                shell=round(float(np.linalg.norm(delta))/search_step,9)
                pool.append((shell,pair,np.eye(3),delta,dict(kind='translation')))
            if allow_rotations:
                for rotation,offset,description in planar_pair_rotations(v[ranges[pair[0]]],v[ranges[pair[1]]],
                        tuple(a*step_scale for a in (.5,1.,2.,4.,8.))):
                    distance=max(float(np.linalg.norm(v[ranges[i]]@rotation.T+offset-v[ranges[i]],axis=1).max()) for i in pair)
                    pool.append((float(max(1,math.ceil(distance/search_step-1e-9))),pair,rotation,offset,description))
        accepted=False;stop=False
        for shell,bucket in groupby(sorted(pool,key=lambda x:(x[0],x[1])),key=lambda x:x[0]):
            candidates=[]
            for _,pair,rotation,delta,description in bucket:
                if evaluated>=max_candidates:termination='candidate_budget';stop=True;break
                evaluated+=1
                trial=v.copy()
                for i in pair:trial[ranges[i]]=v[ranges[i]]@rotation.T+delta
                if any(np.linalg.norm(trial[ranges[i]]-original[ranges[i]],axis=1).max()>bound+1e-12 for i in pair):
                    rejected['outside_bound']+=1;continue
                objective=seam_objective(trial,constraints)
                if objective['maximum_m']>initial_gap+1e-10:rejected['gap_increase']+=1;continue
                after=query.blocked(trial,constraints)
                if not set(after).issubset(blocked):rejected['new_blocked_seams']+=1;continue
                if len(after)>=len(blocked):rejected['no_progress']+=1;continue
                candidates.append(((len(after),objective['rms_m']),pair,rotation,delta,description,after))
            for score,pair,rotation,delta,description,after in sorted(candidates,key=lambda x:x[0]):
                if checks>=max_geometry_checks:termination='geometry_budget';stop=True;break
                trial=v.copy()
                for i in pair:trial[ranges[i]]=v[ranges[i]]@rotation.T+delta
                measured=geometry(trial);checks+=1
                safe=all(measured[k]==0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections'))
                rejected['body_collision']+=int(measured['body_triangle_intersections']!=0)
                rejected['cloth_collision']+=int(measured['nonadjacent_cloth_intersections']!=0)
                events.append(dict(round=round_index,shell=shell,panels=[panels[i]['name'] for i in pair],
                    search_step_scale=step_scale,
                    translation_m=delta.tolist() if description['kind']=='translation' else None,
                    proposal=description,rigid_transform=dict(rotation=rotation.tolist(),translation_m=delta.tolist()),
                    blocked_before=blocked,blocked_after=after,accepted=safe,geometry=measured))
                if safe:
                    v=trial
                    for i in pair:
                        shifts[i]=rotation@shifts[i]+delta;rotations[i]=rotation@rotations[i]
                    accepted=True;break
            if accepted or stop:break
        if stop:break
        if not accepted:
            if allow_refinement and step_scale>.25:
                step_scale*=.5
                refinements.append(dict(after_round=round_index,new_step_scale=step_scale,remaining_blocked=len(blocked),
                    candidates_used=evaluated,geometry_checks_used=checks))
                continue
            termination='no_safe_progress_in_candidates';break
    remaining=query.blocked(v,constraints)
    if not remaining:termination='clear'
    result=dict(schema_version='initial-straight-seam-path-v4' if allow_refinement else ('initial-straight-seam-path-v3' if allow_rotations else 'initial-straight-seam-path-v2'),
        strategy='rigid-pair-multiscale-v4' if allow_refinement else ('rigid-pair-shells-v3' if allow_rotations else 'short-step-shells-v2'),
        refinements=refinements,final_search_step_scale=step_scale,
        initial_blocked=baseline,final_blocked=remaining,
        status='INITIAL_STRAIGHT_PATHS_CLEAR' if not remaining else 'UNRESOLVED_PATH_RISK',termination=termination,
        events=events,candidates_evaluated=evaluated,geometry_checks=checks,rounds=rounds,rejections=rejected,
        budgets=dict(rounds=max_rounds,candidates=max_candidates,geometry_checks=max_geometry_checks),
        rigid_transforms={p['name']:dict(rotation=rotations[i].tolist(),translation_m=shifts[i].tolist()) for i,p in enumerate(panels)},
        maximum_total_point_displacement_m=bound,maximum_applied_point_displacement_m=float(np.linalg.norm(v-original,axis=1).max()),
        integrated_steps=0,scope='Initial direct-pull seam paths only; finite search is not an impossibility certificate or a sewing-success guarantee')
    if not allow_rotations:
        result.update(translations={p['name']:shifts[i].tolist() for i,p in enumerate(panels)},maximum_total_translation_m=bound)
    return v,result
