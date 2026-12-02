import math
import pytest
from clothbenchagent.paper_metrics import stretch_extrema


@pytest.mark.parametrize('sx,sy',[(1.,1.),(1.2,.8),(2.,3.),(0.,1.)])
def test_paper_stretch_is_material_relative_not_position_height(sx,sy):
    r=stretch_extrema([[10,5,20],[10+sx,5,20],[10,5+2*sy,20]],[[0,1,2]],[[1.,0.,0.,4.]])
    assert r['maximum_stretch']==pytest.approx(max(sx,sy))
    assert r['minimum_stretch']==pytest.approx(min(sx,sy))


def test_nonorthogonal_rest_metric_and_rigid_rotation():
    r=stretch_extrema([[0,1,0],[1,1,0],[1,1,1]],[[0,1,2]],[[1.,1.,1.,2.]])
    assert r['maximum_stretch']==pytest.approx(1.) and r['minimum_stretch']==pytest.approx(1.)
    with pytest.raises(ValueError):stretch_extrema([[0,0,0]]*3,[[0,1,2]],[[1,1,1,1]])
