import numpy as np
import pytest
from clothbenchagent.garment_geometry import plane_loops, section_summary, validate_panel_mesh, paired_stitches
from clothbenchagent.garment_geometry import sewn_vertex_classes


def cube():
    v=np.array([[x,y,z] for z in (-1.,1.) for y in (-1.,1.) for x in (-1.,1.)])
    f=np.array([[0,1,3],[0,3,2],[4,6,7],[4,7,5],[0,4,5],[0,5,1],
                [2,3,7],[2,7,6],[0,2,6],[0,6,4],[1,5,7],[1,7,3]])
    return v,f


def test_section_measurement_and_disconnected_loops():
    v,f=cube();loops=plane_loops(v,f,1,.1234567)
    assert len(loops)==1
    assert section_summary(loops[0])['perimeter_m']==pytest.approx(8.)
    loops=plane_loops(np.vstack((v,v+[4,0,0])),np.vstack((f,f+8)),1,.1234567)
    assert len(loops)==2


def test_open_and_vertex_degenerate_sections_refuse_fake_perimeter():
    v,f=cube()
    with pytest.raises(ValueError):plane_loops(v,f,1,1.)
    with pytest.raises(ValueError):plane_loops(v,f[1:],1,.1234567)


def panel():
    r=np.array([[0,0],[1,0],[1,1],[0,1]],float)
    p=np.column_stack((r,np.ones(4)))
    return r,p,np.array([[0,1,2],[0,2,3]]),[[0,1],[1,2],[2,3],[3,0]]


def test_panel_rest_placement_and_boundary():
    r,p,f,c=panel();result=validate_panel_mesh(r,p+[3,2,1],f,c)
    assert result['material_area_m2']==pytest.approx(1.)
    assert result['triangles']==2


@pytest.mark.parametrize('fault',['stretched','missing_boundary','reversed','unused','degenerate','duplicate_boundary'])
def test_panel_rejects_geometry_damage(fault):
    r,p,f,c=panel()
    if fault=='stretched':p[0,0]+=.1
    if fault=='missing_boundary':c=c[:-1]
    if fault=='reversed':f[1]=f[1][::-1]
    if fault=='unused':r=np.vstack((r,[.5,.5]));p=np.vstack((p,[.5,.5,1]))
    if fault=='degenerate':r[1]=r[0]
    if fault=='duplicate_boundary':c.append(c[0])
    with pytest.raises(ValueError):validate_panel_mesh(r,p,f,c)


def test_explicit_seam_order_and_endpoints():
    assert paired_stitches([3,2,1],[7,8,9])==[[3,7,8,0.],[2,8,9,0.],[1,8,9,1.]]
    with pytest.raises(ValueError):paired_stitches([1,2],[2,3])
    with pytest.raises(ValueError):paired_stitches([1,2],[3,4,5])


def test_same_material_dart_apex_needs_no_self_constraint_or_weld():
    assert paired_stitches([0,1,2],[0,3,4],True)==[[1,3,4,0.],[2,3,4,1.]]
    assert paired_stitches([0,1,2],[3,4,2],True)==[[0,3,4,0.],[1,4,2,0.]]
    for a,b in [([0,1,2],[3,1,4]),([0,1,2],[1,3,4]),([0,1],[0,1]),([0,1,1],[0,3,4])]:
        with pytest.raises(ValueError):paired_stitches(a,b,True)


def test_panel_rejects_noninteger_connectivity():
    r,p,f,c=panel()
    with pytest.raises(ValueError):validate_panel_mesh(r,p,f+.1,c)


def test_seam_adjacency_requires_explicit_closed_endpoint_identity():
    points=[[0.,0,0],[.001,0,0],[1.,0,0],[.001,0,0]]
    ids,unsupported=sewn_vertex_classes(points,[([0,1,2],0.)],.002)
    assert ids[0]==ids[1] and ids[0]!=ids[3] and unsupported==0
    ids,_=sewn_vertex_classes(points,[([0,1,2],0.)],.0001)
    assert ids[0]!=ids[1]
    ids,unsupported=sewn_vertex_classes(points,[([0,1,2],.5)],.002)
    assert ids[0]!=ids[1] and unsupported==1
