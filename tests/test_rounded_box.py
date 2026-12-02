"""Independent geometric and topological checks for rounded contact bodies."""
from collections import Counter
import numpy as np
import pytest
from clothbenchagent.rounded_box import generate_rounded_box,validate_parameters


@pytest.mark.parametrize('size,radius,n',[([.65,.12,.65],.04,6),([1.,2.,3.],.1,2),([.2,.2,.2],.09,16)])
def test_rounded_box_is_outward_watertight_and_analytic(size,radius,n):
    points,faces=generate_rounded_box(size,radius,n); p=np.array(points); f=np.array(faces)
    inner=np.array(size)/2-radius
    # Distance to the inner box independently characterizes a rounded box.
    assert np.allclose(np.linalg.norm(np.maximum(abs(p)-inner,0),axis=1),radius,atol=1e-14,rtol=0)
    assert np.allclose(p.max(axis=0),np.array(size)/2,atol=1e-14,rtol=0)
    assert np.allclose(p.min(axis=0),-np.array(size)/2,atol=1e-14,rtol=0)
    normal=np.cross(p[f[:,1]]-p[f[:,0]],p[f[:,2]]-p[f[:,0]])
    assert np.all(np.sum(normal*p[f].mean(axis=1),axis=1)>0)
    edges=Counter(tuple(sorted((a,b))) for face in faces for a,b in zip(face,face[1:]+face[:1]))
    oriented=Counter((a,b) for face in faces for a,b in zip(face,face[1:]+face[:1]))
    assert set(edges.values())=={2}
    assert all(oriented[(a,b)]==oriented[(b,a)]==1 for a,b in edges)
    assert len(points)-len(edges)+len(faces)==2
    assert len(set(map(tuple,points)))==len(points)
    assert (points,faces)==generate_rounded_box(size,radius,n)


@pytest.mark.parametrize('size,radius,n',[([1,1,1],0,6),([1,1,1],.5,6),([1,0,1],.1,6),
    ([1,1,1],float('nan'),6),([1,1,1],.1,True),([1,1,1],.1,17)])
def test_invalid_rounding_is_not_silently_clamped(size,radius,n):
    with pytest.raises(ValueError): validate_parameters(size,radius,n)
