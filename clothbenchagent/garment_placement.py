"""Conservative rigid placement proposals for arbitrary named planar panels.

Uses the actual obstacle triangle support over a panel's projected footprint.
It is not anthropometry, a garment drape, or a repair of invalid paper geometry.
"""
import math

INITIAL_PLACEMENT_POLICY = dict(schema_version='rigid-paper-initial-clearance-v3',
    allow_initial_body_overlap_resolution=True,maximum_translation_body_diagonal_fraction=.1,
    ambiguous_support_side='reject',garment_overlap='reject',rest_topology_seams='preserve',
    seam_path_policy='bounded-parallel-pair-translations-v1',unresolved_seam_path='stop_direct_pull_capability_not_impossibility',
    scope='zero integration steps only; explicit rigid initial placement, never a physical-state repair')

OUTFIT_INITIAL_PLACEMENT_POLICY = dict(INITIAL_PLACEMENT_POLICY,
    schema_version='rigid-paper-initial-clearance-v4',
    garment_overlap='bounded-coplanar-paper-separation-v1',maximum_separation_operations=32)

INCREMENTAL_INITIAL_PLACEMENT_POLICY = dict(OUTFIT_INITIAL_PLACEMENT_POLICY,
    schema_version='rigid-paper-initial-clearance-v5',seam_path_policy='short-step-shells-v2',
    seam_path_search=dict(max_rounds=16,max_candidates=1024,max_geometry_checks=24,strategy='short-step-shells-v2'))

RIGID_INITIAL_PLACEMENT_POLICY = dict(INCREMENTAL_INITIAL_PLACEMENT_POLICY,
    schema_version='rigid-paper-initial-clearance-v6',seam_path_policy='rigid-pair-shells-v3',
    seam_path_search=dict(max_rounds=16,max_candidates=1024,max_geometry_checks=24,strategy='rigid-pair-shells-v3'))

EXTENDED_RIGID_INITIAL_PLACEMENT_POLICY = dict(RIGID_INITIAL_PLACEMENT_POLICY,
    schema_version='rigid-paper-initial-clearance-v7',
    seam_path_search=dict(max_rounds=32,max_candidates=4096,max_geometry_checks=96,strategy='rigid-pair-shells-v3'))

MULTISCALE_INITIAL_PLACEMENT_POLICY = dict(EXTENDED_RIGID_INITIAL_PLACEMENT_POLICY,
    schema_version='rigid-paper-initial-clearance-v8',seam_path_policy='rigid-pair-multiscale-v4',
    seam_path_search=dict(max_rounds=32,max_candidates=4096,max_geometry_checks=96,strategy='rigid-pair-multiscale-v4'))

REGISTERED_INITIAL_PLACEMENT_POLICIES = (INITIAL_PLACEMENT_POLICY,OUTFIT_INITIAL_PLACEMENT_POLICY,
    INCREMENTAL_INITIAL_PLACEMENT_POLICY,RIGID_INITIAL_PLACEMENT_POLICY,EXTENDED_RIGID_INITIAL_PLACEMENT_POLICY,
    MULTISCALE_INITIAL_PLACEMENT_POLICY)


def separate_coplanar_papers(positions,panels,geometry,clearance,maximum_translation,max_operations=32):
    """Bounded initial packing, not a physical step or a deformed-cloth repair.

    Only parallel, coplanar, intersecting-footprint papers can be proposed.
    Centers choose the separating direction; ambiguous centers are not guessed.
    Accept only strict reductions in global cloth intersections without adding
    body intersections. Every proposal is checked against ALL other panels.
    """
    import numpy as np
    if any(type(x) not in (int,float) or not math.isfinite(x) or x<=0
           for x in (clearance,maximum_translation)) or type(max_operations) is not int or not 1<=max_operations<=32:
        raise ValueError('bounded explicit paper separation required')
    original=np.asarray(positions,float);v=original.copy();covered=set();parts=[]
    if v.ndim!=2 or v.shape[1]!=3 or not np.isfinite(v).all():raise ValueError('finite 3D paper required')
    for p in panels:
        start=p['vertex_start'];end=start+p['vertex_count']
        if not 0<=start<end<=len(v) or covered.intersection(range(start,end)):
            raise ValueError('invalid disjoint panel partition')
        covered.update(range(start,end));points=v[start:end];center=points.mean(0)
        _,s,axes=np.linalg.svd(points-center,full_matrices=False)
        if len(s)<3 or s[1]<1e-10 or np.max(abs((points-center)@axes[2]))>1e-8:
            raise ValueError('only nondegenerate planar paper can be separated')
        parts.append((p['name'],start,end,axes[2]))
    if covered!=set(range(len(v))):raise ValueError('incomplete panel partition')
    initial=geometry(v);current=initial;events=[];checks=1
    for operation in range(max_operations):
        if not current['nonadjacent_cloth_intersections']:break
        best=None
        for i,(name,a,b,normal) in enumerate(parts):
            for other,c,d,second_normal in parts[i+1:]:
                first=v[a:b];second=v[c:d];delta=second.mean(0)-first.mean(0)
                if (abs(normal@second_normal)<1-1e-8 or abs(delta@normal)>1e-8 or
                        np.any(first.max(0)<second.min(0)-1e-8) or np.any(second.max(0)<first.min(0)-1e-8)):
                    continue
                axis=delta-(delta@normal)*normal;length=float(np.linalg.norm(axis))
                if length<1e-10:continue
                axis/=length;overlap=float((first@axis).max()-(second@axis).min())
                if overlap<0:continue
                move=.5*(overlap+clearance)*axis;candidate=v.copy()
                candidate[a:b]-=move;candidate[c:d]+=move
                if float(np.linalg.norm(candidate-original,axis=1).max())>maximum_translation+1e-12:continue
                result=geometry(candidate);checks+=1
                if (result['body_triangle_intersections']>current['body_triangle_intersections'] or
                        result['nonadjacent_cloth_intersections']>=current['nonadjacent_cloth_intersections']):continue
                score=(result['nonadjacent_cloth_intersections'],float(np.linalg.norm(move)))
                if best is None or score<best[0]:
                    best=(score,candidate,result,dict(panels=[name,other],translations_m=[(-move).tolist(),move.tolist()],
                        before_geometry=current,after_geometry=result))
        if best is None:break
        _,v,current,event=best;events.append(event)
    return v,dict(schema='bounded-coplanar-paper-separation-v1',initial_geometry=initial,final_geometry=current,
        events=events,geometry_checks=checks,maximum_translation_m=maximum_translation,
        maximum_applied_translation_m=float(np.linalg.norm(v-original,axis=1).max()),integrated_steps=0,
        status='INITIAL_PAPERS_SEPARATED' if not current['nonadjacent_cloth_intersections'] else 'UNRESOLVED_INITIAL_PAPER_OVERLAP',
        scope='Rigid planar initialization only; no material edits, no seam edits, no collision exclusions or integrated-state repair')


def planar_support_translation(panel_points, body_points, body_faces, clearance_m=.008, allow_inside=False):
    import numpy as np
    if type(clearance_m) not in (float,int) or not math.isfinite(clearance_m) or clearance_m<=0:
        raise ValueError('positive finite clearance required')
    if type(allow_inside) is not bool:raise ValueError('explicit initial-overlap permission required')
    p=np.asarray(panel_points,float);b=np.asarray(body_points,float);f=np.asarray(body_faces)
    if p.ndim!=2 or p.shape[1]!=3 or len(p)<3 or b.ndim!=2 or b.shape[1]!=3 or not len(b):
        raise ValueError('nonempty 3D panel and obstacle required')
    if f.ndim!=2 or f.shape[1]!=3 or not len(f) or not np.issubdtype(f.dtype,np.integer) or f.min()<0 or f.max()>=len(b):
        raise ValueError('valid obstacle triangles required')
    if not np.isfinite(p).all() or not np.isfinite(b).all():raise ValueError('finite positions required')
    center=p.mean(axis=0);_,s,axes=np.linalg.svd(p-center,full_matrices=False)
    if s[1]<1e-10 or np.max(abs((p-center)@axes[2]))>1e-8:
        raise ValueError('nondegenerate planar paper required; curved drape is not a placement input')
    uv=p@axes[:2].T;bt=b[f]@axes[:2].T
    selected=np.all(bt.max(axis=1)>=uv.min(axis=0)-clearance_m,axis=1)&np.all(bt.min(axis=1)<=uv.max(axis=0)+clearance_m,axis=1)
    if not selected.any():return dict(translation_m=[0.,0.,0.],reason='no_projected_obstacle',support_triangles=0)
    normal=axes[2];heights=b[f[selected]]@normal;low=float(heights.min());high=float(heights.max());plane=float(center@normal)
    reason='move_to_obstacle_support_plus_clearance'
    if plane>=high+clearance_m:
        amount=high+clearance_m-plane
    elif plane<=low-clearance_m:
        amount=low-clearance_m-plane
    else:
        if not allow_inside:
            return dict(translation_m=[0.,0.,0.],reason='not_outside_conservative_support_slab',support_triangles=int(selected.sum()))
        candidates=[low-clearance_m-plane,high+clearance_m-plane]
        if abs(abs(candidates[0])-abs(candidates[1]))<=1e-10:
            raise ValueError('ambiguous nearest support side; explicit placement intent needed')
        amount=min(candidates,key=abs);reason='clear_initial_body_overlap_to_nearest_support_side'
    return dict(translation_m=(amount*normal).tolist(),reason=reason,
        support_triangles=int(selected.sum()),clearance_m=clearance_m,normal=normal.tolist(),
        initial_plane=plane,obstacle_support=[low,high],final_plane=plane+amount,
        scope='rigid initial placement, not physical simulation or full garment fit')


def seam_objective(positions,constraints):
    import numpy as np
    p=np.asarray(positions,float)
    if not constraints:raise ValueError('explicit seam constraints required')
    d=[float(np.linalg.norm(p[a]-(1-t)*p[b]-t*p[c])) for a,b,c,t in constraints]
    return dict(maximum_m=max(d),rms_m=math.sqrt(sum(x*x for x in d)/len(d)))
