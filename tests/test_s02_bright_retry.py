import copy
import pytest
from tools.study_s02_fine_retry import contract
from tools.gallery_motion_audit import audit_frame


def case():
    return {'scene':'S02','segments':80,'dt':.01,'steps':200,'motion':{'steps':50,'velocities':[[.15,0,0],[-.15,0,0]]}}


def test_retry_uses_existing_native_rule_not_observed_error_as_threshold():
    old=case(); before=copy.deepcopy(old); spec=contract(old)
    assert old==before
    assert spec['clamp_acceptance']['profile']=='cipc-moving-dbc-l2-v1'
    assert spec['clamp_acceptance']['relative_position_residual']==.01
    assert spec['clamp_acceptance']['absolute_vertex_cap_m']==.1/80
    assert spec['stationary_position_tolerance_m']==1e-6
    assert spec['clamp_motion']['trajectories'][0]['displacements']==[[0,0,0],[.075,0,0],[.075,0,0]]


def fixture():
    config={'objects':[{'object_id':'cloth','mode':'dynamic_constraint','constraint_boxes':[
        {'minimum':[0,0,0],'maximum':[0,1,1],'coordinate_space':'native_normalized_component_bounds'},
        {'minimum':[1,0,0],'maximum':[1,1,1],'coordinate_space':'native_normalized_component_bounds'}]}]}
    rest={'cloth':{'vertices':[[-.5,1.,0],[.5,1.,0]]}}
    previous={'nodes':[{'position':p} for p in rest['cloth']['vertices']]}
    snap={'constraints':[[0,0,-.4985,1.,0],[1,1,.4985,1.,0]],
        'nodes':[{'position':[-.49851,1.,0]},{'position':[.498505,1.,0]}]}
    components=[{'object_id':'cloth','range':[0,0,2,0]}]
    return config,rest,previous,snap,components


def test_native_progress_passes_bounded_motion_but_rejects_noop_and_wrong_target():
    config,rest,previous,snap,components=fixture(); spec=contract(case())
    valid,_=audit_frame(config,spec,rest,snap,components,1,previous_snapshot=previous)
    assert valid
    bad=copy.deepcopy(snap); bad['nodes']=copy.deepcopy(previous['nodes'])
    assert not audit_frame(config,spec,rest,bad,components,1,previous_snapshot=previous)[0]
    bad=copy.deepcopy(snap); bad['constraints'][0][2]+=.0001
    assert not audit_frame(config,spec,rest,bad,components,1,previous_snapshot=previous)[0]


@pytest.mark.parametrize('key,value',[('scene','S01'),('segments',20),('dt',.02),('steps',100)])
def test_unregistered_retry_changes_rejected(key,value):
    value_case=case(); value_case[key]=value
    with pytest.raises(ValueError): contract(value_case)
