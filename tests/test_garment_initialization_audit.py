from copy import deepcopy
import pytest
from tools.audit_garment_initialization import native_metrics


def fixture():
    nodes=[dict(id=i,position=p,velocity=[0.,0.,0.],mass=2.,body_force=[0.,-19.62,0.])
           for i,p in enumerate(([0.,0.,0.],[.001,0.,0.],[1.,0.,0.],[0.,-1.,0.]))]
    nodes[0]['velocity']=[3.,4.,0.]
    return dict(nodes=nodes,constraints=[[0,3,0.,-1.,0.]])


def evaluate(snap):
    return native_metrics(snap,[[0.,0.,0.],[0.,0.,0.],[1.,0.,0.],[0.,-1.,0.]],3,
        [([0,1,2],0.)],[0.,-9.81,0.],[2.]*4,{3:[0.,-1.,0.]})


def test_audit_reads_actual_pre_reset_velocity_not_reported_zero():
    result=evaluate(fixture())
    assert result['cloth_max_speed_m_s']==5.
    assert result['seam_max_m']==pytest.approx(.001)
    assert result['displacement_max_m']==pytest.approx(.001)
    assert result['effective_force_error_n']==0.


@pytest.mark.parametrize('fault',['mass','id','target','nan'])
def test_corrupt_native_evidence_refused(fault):
    snap=fixture()
    if fault=='mass':snap['nodes'][0]['mass']=3.
    elif fault=='id':snap['nodes'][0]['id']=1
    elif fault=='target':snap['constraints'][0][2]=1.
    else:snap['nodes'][0]['position'][0]=float('nan')
    with pytest.raises(ValueError):evaluate(snap)


def test_effective_force_is_checked_not_gravity_config_only():
    snap=fixture();snap['nodes'][1]['body_force']=[0.,0.,0.]
    assert evaluate(snap)['effective_force_error_n']==19.62
