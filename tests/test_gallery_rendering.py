from tools.render_cipc_gallery import clamp_geometry,page
from tools.render_cipc_gallery import tet_boundary,surface_groups,gallery_camera
from tools.render_cipc_gallery import display_colors
from tools.render_cipc_gallery import NATIVE_REMEASUREMENT_TIMEOUT_SECONDS
import pytest


def test_overlay_uses_actual_nodes_not_requested_target_coordinates():
    record={'native_snapshot':{'nodes':[{'position':p} for p in [[0,0,0],[1,0,0],[0,0,1],[1,0,1]]],
        'constraints':[[0,0,99,99,99],[1,2,99,99,99]],'triangles':[[0,0,2,1],[1,1,2,3]]},
        'components':[{'object_id':'cloth','representation':'cloth','range':[0,0,4,2]}]}
    result=clamp_geometry(record)
    assert result==[{'object_id':'cloth','material_vertex_ids':[0,2],'positions':[[0,0,0],[0,0,1]],'edges':[(0,1)]}]
    record['components'][0]['representation']='rigid_surface'
    assert clamp_geometry(record)==[]


def test_page_labels_overlay_and_does_not_misformat_css():
    text=page({'candidate_id':'S10','name':'test <safe>','segments':80},
        [{'path':'frame_%d.png'%i,'time_s':i*.02} for i in range(61)],'s10.mp4')
    assert 'body{font:' in text and '&lt;safe&gt;' in text and '可视化叠加' in text


def test_tet_boundary_removes_only_opposing_internal_faces():
    faces=tet_boundary([[0,1,2,3],[0,2,1,4]])
    assert len(faces)==6 and not any(set(f)=={0,1,2} for f in faces)
    with pytest.raises(ValueError): tet_boundary([[0,1,2,3],[0,1,2,4]])
    with pytest.raises(ValueError): tet_boundary([[0,1,2,3]]*3)


def test_mixed_shell_volume_renderer_uses_native_volume_boundary():
    positions=[[2,0,0],[3,0,0],[2,1,0],[0,0,0],[1,0,0],[0,1,0],[0,0,1]]
    record={'native_snapshot':{'nodes':[{'id':i,'position':p} for i,p in enumerate(positions)],
        'triangles':[[0,0,1,2]],'tetrahedra':[[0,3,4,5,6]]},'components':[
        {'object_id':'cloth','representation':'cloth','range':[0,0,3,1]},
        {'object_id':'ball','representation':'deformable','range':[3,0,7,1]}]}
    groups=surface_groups(record)
    assert groups[1][1]==positions[3:] and len(groups[1][2])==4
    assert groups[0][2]==[[0,1,2]]


def test_incline_camera_changes_only_fixed_view_not_geometry():
    frames=[(0,0,[('cloth',[[0,0,0],[1,1,1]],[])])]
    default=gallery_camera(frames,'S05'); incline=gallery_camera(frames,'S13')
    assert default['target']==incline['target'] and default['ortho_scale']==incline['ortho_scale']
    assert incline['location'][0]<incline['target'][0] and incline['location'][1]>incline['target'][1]


def test_middle_layer_display_identity_is_distinct_and_order_independent():
    objects=[{'object_id':name,'kind':'cloth'} for name in ('cloth','lower_cloth','upper_cloth')]
    spec={'candidate_id':'S20','objects':objects}
    colors=display_colors(spec)
    assert len(set(colors.values()))==3
    assert display_colors(dict(spec,objects=list(reversed(objects))))==colors
    assert objects==[{'object_id':name,'kind':'cloth'} for name in ('cloth','lower_cloth','upper_cloth')]


def test_large_stream_remeasurement_has_bounded_independent_resource_allowance():
    assert NATIVE_REMEASUREMENT_TIMEOUT_SECONDS==900
