from collections import Counter
import numpy as np
import pytest
from clothbenchagent.implicit_surface import generate,field,validate_parameters


def test_connected_closed_union_not_intersecting_separate_shells():
    primitives=[{'kind':'ellipsoid','center':[0,0,0],'radii':[.12,.2,.09]},
        {'kind':'capsule','start':[-.2,.1,0],'end':[.2,.1,0],'radius':.04}]
    vertices,faces=generate(primitives,[[-.3,-.3,-.2],[.3,.3,.2]],.025)
    edges=Counter((a,b) for f in faces for a,b in zip(f,f[1:]+f[:1]))
    assert all(count==1 and edges[(b,a)]==1 for (a,b),count in edges.items())
    p=np.array(vertices)[np.array(faces)]
    assert np.sum(np.einsum('ij,ij->i',p[:,0],np.cross(p[:,1],p[:,2])))/6>0
    assert abs(field(vertices,primitives)).max()<.025
    assert len(vertices)>100 and len(faces)==2*len(vertices)-4


def test_clipped_or_unbounded_contact_geometry_rejected():
    primitive=[{'kind':'ellipsoid','center':[0,0,0],'radii':[.1,.1,.1]}]
    with pytest.raises(ValueError): generate(primitive,[[-.05]*3,[.05]*3],.02)
    with pytest.raises(ValueError): validate_parameters(primitive,[[-2]*3,[2]*3],.002)


def test_mannequin_survives_actual_float32_export_without_degenerate_faces():
    from tools.gallery_garment_specs import specification
    from tools.run_cipc_gallery_pilot import material
    from clothbenchagent.asset_formats import inspect_mesh
    body=specification('S22',20,'test',material())['objects'][1]
    p,f=generate(body['primitives'],body['grid_bounds'],body['grid_spacing'])
    result=inspect_mesh({'vertices':np.array(p,dtype=np.float32).tolist(),'faces':f,'tets':[]},'rigid_surface')
    assert result['components']==1 and result['boundary_edges']==0
