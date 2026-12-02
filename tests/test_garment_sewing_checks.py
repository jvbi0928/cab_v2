from copy import deepcopy
import pytest
from clothbenchagent.garment_sewing_checks import sewing_checks

GATES=dict(seam_max_m=.002,body_max_error_m=1e-6,maximum_stretch=1.14,cloth_max_speed_m_s=.05,
           body_triangle_intersections=0,nonadjacent_cloth_intersections=0)


def records():
    initial=dict(step=0,time_s=0.,seam_max_m=.55,body_max_error_m=0.,maximum_stretch=1.,cloth_max_speed_m_s=0.,
        geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0),native_step=dict(available=False,sequence=0))
    final=deepcopy(initial);final.update(step=1,time_s=.04,seam_max_m=.001)
    final['native_step']=dict(available=True,sequence=1,converged=True,collision_enabled=True,h=.04,residual=.0001,tolerance=.001)
    return [initial,final]


def test_good_engineering_gate_is_not_formal_acceptance():
    assert all(sewing_checks(records(),1,.04,GATES,True,True).values())


@pytest.mark.parametrize('fault',['timeout','initial_only','no_frames','unbound','clock','collision_off','nonconverged',
                                  'gap','fast','body_drift','overstretch','intersection','nan','missing_geometry'])
def test_no_false_sewing_pass(fault):
    r=records();complete=True;bound=True
    if fault=='timeout':complete=False
    elif fault=='initial_only':r=r[:1]
    elif fault=='no_frames':r=[]
    elif fault=='unbound':bound=False
    elif fault=='clock':r[-1]['native_step']['sequence']=4
    elif fault=='collision_off':r[-1]['native_step']['collision_enabled']=False
    elif fault=='nonconverged':r[-1]['native_step']['converged']=False
    elif fault=='gap':r[-1]['seam_max_m']=.01
    elif fault=='fast':r[-1]['cloth_max_speed_m_s']=2.
    elif fault=='body_drift':r[0]['body_max_error_m']=.1
    elif fault=='overstretch':r[0]['maximum_stretch']=1.5
    elif fault=='intersection':r[-1]['geometry']['nonadjacent_cloth_intersections']=1
    elif fault=='nan':r[-1]['seam_max_m']=float('nan')
    elif fault=='missing_geometry':r[-1]['geometry']=None
    assert not all(sewing_checks(r,1,.04,GATES,complete,bound).values())
