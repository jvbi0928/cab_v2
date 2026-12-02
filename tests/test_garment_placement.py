import numpy as np
import pytest
from clothbenchagent.garment_placement import planar_support_translation,seam_objective


def inputs():
    p=np.array([[-1.,-1.,2.],[1.,-1.,2.],[1.,1.,2.],[-1.,1.,2.]])
    b=np.array([[-2.,-2.,0.],[2.,-2.,0.],[2.,2.,0.],[-2.,2.,0.]])
    return p,b,np.array([[0,1,2],[0,2,3]])


def test_rigid_support_respects_clearance_and_metric():
    p,b,f=inputs();r=planar_support_translation(p,b,f,.01);q=p+r['translation_m']
    assert q[:,2]==pytest.approx([.01]*4)
    assert np.linalg.norm(q[1]-q[0])==pytest.approx(np.linalg.norm(p[1]-p[0]))


def test_placement_is_rotation_and_translation_equivariant():
    p,b,f=inputs();r=planar_support_translation(p,b,f,.01)
    a=.73;c=np.cos(a);s=np.sin(a);R=np.array([[c,0,s],[0,1,0],[-s,0,c]])
    moved=planar_support_translation(p@R.T+[3,4,5],b@R.T+[3,4,5],f,.01)
    assert moved['translation_m']==pytest.approx(np.asarray(r['translation_m'])@R.T)


def test_conservative_support_does_not_push_inside_body():
    p,b,f=inputs();b[:,2]=2.
    assert planar_support_translation(p,b,f)['translation_m']==[0.,0.,0.]


def test_far_obstacle_does_not_attract_panel():
    p,b,f=inputs();b[:,0]+=20.
    assert planar_support_translation(p,b,f)['reason']=='no_projected_obstacle'


def test_curved_or_degenerate_panels_require_a_different_placement_method():
    p,b,f=inputs();p[0,2]+=.1
    with pytest.raises(ValueError):planar_support_translation(p,b,f)
    with pytest.raises(ValueError):planar_support_translation(np.zeros((4,3)),b,f)


def test_negative_or_nonfinite_clearance_refused():
    p,b,f=inputs()
    for c in (-.01,0.,float('nan')):
        with pytest.raises(ValueError):planar_support_translation(p,b,f,c)


def test_explicit_seam_objective_uses_native_interpolation():
    r=seam_objective([[0,0,0],[1,0,0],[3,0,0]],[[0,1,2,.5]])
    assert r==dict(maximum_m=2.,rms_m=2.)


def test_initial_overlap_clearance_is_explicit_rigid_and_equivariant():
    p,b,f=inputs();p[:,2]=.75
    b=np.vstack((b,b+[0,0,1.]));f=np.vstack((f,f+4))
    assert planar_support_translation(p,b,f)['translation_m']==[0.,0.,0.]
    delta=planar_support_translation(p,b,f,.01,allow_inside=True)['translation_m']
    assert delta==pytest.approx([0,0,.26])
    a=.71;c=np.cos(a);s=np.sin(a);R=np.array([[c,0,s],[0,1,0],[-s,0,c]])
    moved=planar_support_translation(p@R.T+[3,4,5],b@R.T+[3,4,5],f,.01,allow_inside=True)
    assert moved['translation_m']==pytest.approx(np.asarray(delta)@R.T)
    assert np.linalg.norm((p+delta)[1]-(p+delta)[0])==pytest.approx(np.linalg.norm(p[1]-p[0]))


def test_initial_overlap_center_tie_is_rejected_not_guessed():
    p,b,f=inputs();p[:,2]=.5
    b=np.vstack((b,b+[0,0,1.]));f=np.vstack((f,f+4))
    with pytest.raises(ValueError,match='ambiguous'):
        planar_support_translation(p,b,f,allow_inside=True)
    with pytest.raises(ValueError,match='permission'):
        planar_support_translation(p,b,f,allow_inside=1)


def test_large_placement_evidence_is_not_dumped_into_stdout():
    import json
    from tools.prepare_garment_placement import placement_summary
    result=dict(seam_paths=dict(status='INITIAL_STRAIGHT_PATHS_CLEAR',initial_blocked=list(range(800)),final_blocked=[],
        candidates_evaluated=1024,geometry_checks=96,events=[{'large_geometry_evidence':[1]*1000}]*1000),
        final_geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0),
        inputs_unchanged=True,rest_topology_seams_unchanged=True)
    summary=placement_summary(result,'unused')
    assert len(json.dumps(summary))<1024 and summary['initial_blocked_seams']==800
    assert summary['simulated'] is False and summary['physics_accepted'] is False
    assert len(result['seam_paths']['events'])==1000
