import copy
import pytest
from tests.test_native_observations import native_fixture,with_step
from clothbenchagent.native_cipc import snapshot_rows


@pytest.mark.parametrize('fault',[None,'clock','target','duplicate','unknown_entry','wrong_h'])
def test_cpp_bound_driver_identity_requires_matching_native_entries(fault):
    raw,components,settings=native_fixture(); with_step(raw)
    components[0]['representation']='rigid_surface'
    driver={'schema':'cipc-native-target-driver-v1','sequence':1,'h':.1,'constraints':copy.deepcopy(raw['constraints'])}
    raw['external_dirichlet_driver']=driver
    if fault=='clock': driver['sequence']=0
    if fault=='target': driver['constraints'][0][2]=99
    if fault=='duplicate': driver['constraints'].append(driver['constraints'][0])
    if fault=='unknown_entry': driver['constraints'][0][0]=99
    if fault=='wrong_h': driver['h']=.02
    if fault:
        with pytest.raises(ValueError): snapshot_rows(raw,components,.1,settings,'bbox_center')
    else:
        rows=snapshot_rows(raw,components,.1,settings,'bbox_center')
        obj=next(r['value'] for r in rows if r['kind']=='object_state' and r['subjects']==['shell:0'])
        assert obj['mode']=='prescribed' and obj['representation']=='rigid_surface'


def test_bound_native_target_controller_remains_prescribed_at_initial_hold():
    raw,components,settings=native_fixture()
    raw['external_dirichlet_driver']={'schema':'cipc-native-target-driver-v1','sequence':0,'h':0,
        'constraints':copy.deepcopy(raw['constraints'])}
    rows=snapshot_rows(raw,components,0,settings,'bbox_center')
    assert next(r['value']['mode'] for r in rows if r['kind']=='object_state' and r['subjects']==['shell:0'])=='prescribed'


def test_deforming_contact_identity_is_distinct_from_rigid_pose():
    raw,components,settings=native_fixture(); with_step(raw)
    components[0]['representation']='kinematic_surface'
    raw['external_dirichlet_driver']={'schema':'cipc-native-target-driver-v1','sequence':1,'h':.1,
        'constraints':copy.deepcopy(raw['constraints'])}
    rows=snapshot_rows(raw,components,.1,settings,'bbox_center')
    obj=next(r['value'] for r in rows if r['kind']=='object_state' and r['subjects']==['shell:0'])
    assert obj=={'present':True,'mode':'prescribed','representation':'kinematic_surface'}
