import numpy as np
import pytest
from clothbenchagent.garment_seam_paths import parallel_translations,planar_pair_rotations,route_initial_seams


def scene():
    a=np.array([[-2.,-.2,-.3],[-2.,.2,-.3],[-2.,.2,.3],[-2.,-.2,.3]])
    b=a+[4,0,0]
    panels=[dict(name='part_a',vertex_start=0,vertex_count=4),dict(name='part_b',vertex_start=4,vertex_count=4)]
    return np.vstack((a,b)),panels,[[0,4,5,0.],[1,5,6,0.]]


class SyntheticObstacle:
    # Deliberately synthetic routing logic, NOT a native collision test.
    def blocked(self,v,c):
        return [i for i,(a,b,d,t) in enumerate(c) if np.linalg.norm(v[a,1:])<1.]


def clear_geometry(v):
    return dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0)


def test_parallel_candidate_metric_and_rotation_equivariance():
    v,_,_=scene();c=parallel_translations(v[:4],v[4:],.1,.3)
    angle=.41;R=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1.]])
    d=parallel_translations(v[:4]@R.T+[1,2,3],v[4:]@R.T+[1,2,3],.1,.3)
    for q in c:
        assert min(np.linalg.norm(q@R.T-r) for r in d)<1e-10
        assert abs(q[0])<1e-12 and np.linalg.norm(q)<=.3+1e-12
        assert np.linalg.norm(v[0]+q-v[1]-q)==pytest.approx(np.linalg.norm(v[0]-v[1]))


def test_path_route_preserves_panels_and_pair_seams():
    v,p,c=scene();q,r=route_initial_seams(v,p,c,SyntheticObstacle(),clear_geometry,.2,1.5)
    assert r['status']=='INITIAL_STRAIGHT_PATHS_CLEAR' and r['initial_blocked']==[0,1]
    assert q[4:]-q[:4]==pytest.approx(v[4:]-v[:4])
    for i in (0,4):assert q[i:i+4]-q[i]==pytest.approx(v[i:i+4]-v[i])
    assert np.linalg.norm(q[0]-v[0])<=1.5


def test_bound_exhaustion_is_not_pass_or_impossibility():
    v,p,c=scene();q,r=route_initial_seams(v,p,c,SyntheticObstacle(),clear_geometry,.1,.2)
    assert r['status']=='UNRESOLVED_PATH_RISK' and r['final_blocked']
    assert q==pytest.approx(v)


def test_colliding_route_candidates_never_accepted():
    v,p,c=scene()
    q,r=route_initial_seams(v,p,c,SyntheticObstacle(),lambda v:dict(body_triangle_intersections=1,nonadjacent_cloth_intersections=0),.2,1.5)
    assert q==pytest.approx(v) and r['status']=='UNRESOLVED_PATH_RISK'
    assert r['geometry_checks']<=24 and all(not e['accepted'] for e in r['events'])


def test_nonparallel_or_nonplanar_panels_not_silently_deformed():
    v,p,c=scene();other=v[4:][:,[1,0,2]]
    assert parallel_translations(v[:4],other,.1,.2)==[]
    v[0,0]+=.1
    with pytest.raises(ValueError,match='planar'):parallel_translations(v[:4],v[4:],.1,.2)


def test_unrelated_panel_names_do_not_change_route():
    v,p,c=scene();q,r=route_initial_seams(v,p,c,SyntheticObstacle(),clear_geometry,.2,1.5)
    p[0]['name']='alpha';p[1]['name']='beta'
    other,report=route_initial_seams(v,p,c,SyntheticObstacle(),clear_geometry,.2,1.5)
    assert other==pytest.approx(q) and report['final_blocked']==r['final_blocked']


def test_short_steps_make_safe_progress_under_same_collision_budget():
    v,p,c=scene()
    class SyntheticProgress:
        def blocked(self,q,rows):
            distance=float(np.linalg.norm(q[0]-v[0]))
            return [0,1] if distance<.15 else ([1] if distance<.75 else [])
    def limited_geometry(q):
        return dict(body_triangle_intersections=int(np.linalg.norm(q[0]-v[0])>.3),nonadjacent_cloth_intersections=0)
    old,first=route_initial_seams(v,p,c,SyntheticProgress(),limited_geometry,.2,1.5,max_geometry_checks=1)
    new,second=route_initial_seams(v,p,c,SyntheticProgress(),limited_geometry,.2,1.5,max_geometry_checks=1,
        strategy='short-step-shells-v2')
    assert old==pytest.approx(v) and first['final_blocked']==[0,1]
    assert second['final_blocked']==[1] and second['geometry_checks']==1
    assert second['termination']=='geometry_budget'
    for i in (0,4):assert new[i:i+4]-new[i]==pytest.approx(v[i:i+4]-v[i])


@pytest.mark.parametrize('fault',['unknown','zero_budget','bool_budget','infinite_bound','empty_seams','bad_owner','nan_weight'])
def test_short_step_inputs_fail_closed(fault):
    v,p,c=scene();kw=dict(strategy='short-step-shells-v2',bound=1.5,max_rounds=4)
    if fault=='unknown':kw['strategy']='unregistered'
    if fault=='zero_budget':kw['max_rounds']=0
    if fault=='bool_budget':kw['max_rounds']=True
    if fault=='infinite_bound':kw['bound']=float('inf')
    if fault=='empty_seams':c=[]
    if fault=='bad_owner':p[1]['vertex_start']=3
    if fault=='nan_weight':c[0][3]=float('nan')
    with pytest.raises(ValueError):route_initial_seams(v,p,c,SyntheticObstacle(),clear_geometry,.2,**kw)


def test_short_step_cannot_trade_a_blocked_seam_for_another():
    v,p,c=scene()
    class SyntheticSwap:
        def blocked(self,q,rows):return [0] if np.array_equal(v,q) else [1]
    moved,report=route_initial_seams(v,p,c,SyntheticSwap(),clear_geometry,.1,.2,strategy='short-step-shells-v2')
    assert moved==pytest.approx(v) and report['final_blocked']==[0]
    assert report['rejections']['new_blocked_seams']>0
    assert report['termination']=='no_safe_progress_in_candidates'
    assert report['geometry_checks']==0


def test_short_step_reports_candidate_and_round_budget_without_reset():
    v,p,c=scene()
    _,report=route_initial_seams(v,p,c,SyntheticObstacle(),clear_geometry,.1,.2,
        strategy='short-step-shells-v2',max_candidates=1)
    assert report['termination']=='candidate_budget' and report['candidates_evaluated']==1
    class SyntheticProgress:
        def blocked(self,q,rows):return [0,1] if np.linalg.norm(q[0]-v[0])<.15 else [1]
    _,report=route_initial_seams(v,p,c,SyntheticProgress(),clear_geometry,.2,.6,
        strategy='short-step-shells-v2',max_rounds=1)
    assert report['termination']=='round_budget' and report['rounds']==1
    assert report['geometry_checks']==1 and report['final_blocked']==[1]


def test_rotation_operator_preserves_material_and_is_coordinate_equivariant():
    v,p,c=scene();proposals=planar_pair_rotations(v[:4],v[4:])
    a=.37;world=np.array([[np.cos(a),-np.sin(a),0],[np.sin(a),np.cos(a),0],[0,0,1.]])
    translated=v@world.T+[2.,3.,4.]
    equivalent=planar_pair_rotations(translated[:4],translated[4:])
    for rotation,offset,description in proposals:
        moved=v@rotation.T+offset
        assert np.linalg.det(rotation)==pytest.approx(1.)
        assert rotation@rotation.T==pytest.approx(np.eye(3))
        assert np.linalg.norm(moved[0]-moved[1])==pytest.approx(np.linalg.norm(v[0]-v[1]))
        assert np.linalg.norm(moved[0]-moved[4])==pytest.approx(np.linalg.norm(v[0]-v[4]))
        target=moved@world.T+[2.,3.,4.]
        assert min(np.max(abs(translated@r.T+t-target)) for r,t,_ in equivalent)<1e-10
        assert 0<abs(description['angle_degrees'])<=8


def test_rotation_routes_case_not_solvable_by_common_translation():
    v,p,c=scene()
    class SyntheticDirection:
        def blocked(self,q,rows):return [0] if np.linalg.norm((q[1]-q[0])-(v[1]-v[0]))<.001 else []
    old,old_report=route_initial_seams(v,p,c,SyntheticDirection(),clear_geometry,.1,.3,strategy='short-step-shells-v2')
    moved,report=route_initial_seams(v,p,c,SyntheticDirection(),clear_geometry,.1,.3,strategy='rigid-pair-shells-v3')
    assert old_report['final_blocked']==[0] and old==pytest.approx(v)
    assert report['termination']=='clear' and report['events'][0]['proposal']['kind']=='rotation'
    assert report['maximum_applied_point_displacement_m']<=.3
    for panel in p:
        start=panel['vertex_start'];end=start+panel['vertex_count'];t=report['rigid_transforms'][panel['name']]
        assert moved[start:end]==pytest.approx(v[start:end]@np.array(t['rotation']).T+t['translation_m'])
    assert 'translations' not in report  # A rotation must not be mislabeled as a translation.


def test_rotation_candidate_rejects_deformed_or_unbounded_input():
    v,p,c=scene()
    for angles in ((),(0,),(-1,),(9,),(float('nan'),),(True,)):
        with pytest.raises(ValueError):planar_pair_rotations(v[:4],v[4:],angles)
    v[0,0]+=.1
    with pytest.raises(ValueError,match='planar'):planar_pair_rotations(v[:4],v[4:])


def test_refinement_finds_subgrid_translation_without_resetting_budgets():
    v,p,c=scene()
    class SyntheticNarrowPassage:
        def blocked(self,q,rows):
            if np.linalg.norm((q[1]-q[0])-(v[1]-v[0]))>1e-10:return [0]
            return [0] if np.linalg.norm(q[0]-v[0])<1e-10 else []
    def geometry(q):
        return dict(body_triangle_intersections=int(np.max(np.linalg.norm(q-v,axis=1))>.075),nonadjacent_cloth_intersections=0)
    moved,r=route_initial_seams(v,p,c,SyntheticNarrowPassage(),geometry,.2,.2,max_rounds=16,
        max_candidates=4096,max_geometry_checks=96,strategy='rigid-pair-multiscale-v4')
    assert r['termination']=='clear' and r['final_blocked']==[]
    assert [x['new_step_scale'] for x in r['refinements']]==[.5,.25]
    assert r['geometry_checks']>8 and r['geometry_checks']<=96
    assert r['events'][-1]['search_step_scale']==.25
    assert np.max(np.linalg.norm(moved-v,axis=1))<=.075
