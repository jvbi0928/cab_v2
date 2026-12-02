"""Read-only geometry interface fixtures; no clothing success attribution."""
import copy
import os

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_garments import fake
from clothbenchagent.contracts.scene_package import digest


def sample_geometry():
    # Two independent intersecting triangles and a distant obstacle.
    points=[[-1.,-1.,0.],[1.,-1.,0.],[0.,1.,0.],
            [0.,0.,-1.],[0.,0.,1.],[0.,.5,0.],
            [5.,0.,0.],[5.,1.,0.],[5.,0.,1.]]
    snapshot=dict(node_count=9,nodes=[dict(position=p) for p in points],
        triangles=[[i]+f for i,f in enumerate([[0,1,2],[3,4,5],[6,7,8]])])
    parts=[dict(kind='garment',range=[0,0,6,2]),dict(kind='body',range=[6,2,9,3])]
    return snapshot,parts


def test_geometry_payload_uses_actual_native_surface_roles_without_editing_snapshot():
    from clothbenchagent.native_geometry import payload
    snap,parts=sample_geometry();before=copy.deepcopy((snap,parts))
    q=payload(snap,parts,[],.002)
    assert (snap,parts)==before
    assert q['surface']['vertices']==[n['position'] for n in snap['nodes'][:6]]
    assert q['surface']['triangles']==[[0,1,2],[3,4,5]]
    assert q['obstacles']['triangles']==[[0,1,2]]
    assert q['seams']==[] and q['seam_tolerance_m']==.002


@pytest.mark.parametrize('fault',['unknown_role','overlap','missing_vertex','wrong_triangle','foreign_seam','nan','negative_tolerance'])
def test_geometry_payload_rejects_uncovered_or_ambiguous_inventory(fault):
    from clothbenchagent.native_geometry import payload
    snap,parts=sample_geometry();seams=[];tolerance=.002
    if fault=='unknown_role':parts[0]['kind']='guess'
    elif fault=='overlap':parts[1]['range'][0]=5
    elif fault=='missing_vertex':parts[1]['range'][2]=8
    elif fault=='wrong_triangle':snap['triangles'][0]=[0,0,1,8]
    elif fault=='foreign_seam':seams=[[0,6,8,0.]]
    elif fault=='nan':snap['nodes'][0]['position'][0]=float('nan')
    else:tolerance=-.1
    with pytest.raises(ValueError):payload(snap,parts,seams,tolerance)


def test_live_geometry_missing_installation_is_not_reported_as_zero_intersections():
    p,calls=fake()
    value=p.request(dict(id=2,op='geometry',seam_tolerance_m=.002,seconds=60))
    assert value['status']=='UNAVAILABLE' and not value['scene_accepted']
    assert 'geometry' not in value and not calls and p.steps==0


@pytest.mark.parametrize('args',[dict(seam_tolerance_m=True,seconds=60),
    dict(seam_tolerance_m=.002,seconds=121),dict(seam_tolerance_m=.002,seconds=True),
    dict(seam_tolerance_m=.002,seconds=60,path='/tmp/candidate.obj')])
def test_native_geometry_does_not_accept_candidate_coordinates_paths_or_unbounded_cost(args):
    p,calls=fake()
    with pytest.raises(ValueError):p.request(dict(id=2,op='geometry',**args))
    assert not calls


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='actual installed CGAL observer; no native integration or model')
def test_real_geometry_worker_measures_crossing_and_binds_unchanged_input(tmp_path):
    from clothbenchagent.native_geometry import payload, observe
    snap,parts=sample_geometry();q=payload(snap,parts,[],.002);before=digest(q)
    cfg=dict(python='/home/gts/garmentcode_env/bin/python',maximum_seconds=120)
    result=observe(cfg,q,tmp_path/'geometry',dict(run_id='synthetic'),dict(step=0,time=0.),60)
    assert result['status']=='MEASURED' and result['geometry']['nonadjacent_cloth_intersections']==1
    assert result['geometry']['body_triangle_intersections']==0
    assert result['input_sha256']==before==digest(q)
    assert not result['scene_accepted'] and result['coordinates_modified'] is False
