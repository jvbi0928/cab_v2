"""Synthetic extension-policy tests, NOT native contact evidence."""
import copy
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.cipc_adapter_contact_validation import fixture,decision,CAPABILITY
from clothbenchagent.cipc_adapter_base_validation import CAPABILITIES


def proof():
    base=dict(decision=dict(state='BASE_VALIDATED',capabilities=CAPABILITIES))
    a=dict(states=41,minimum_vertical_gap_m=.0005,final_gap_m=.0005,maximum_fixed_or_lateral_drift_m=0.,
        maximum_fixed_drift_m=0.,minimum_upper_centroid_support_margin_m=.1,
        native_stencils_available=True,maximum_native_stencils=4)
    b=dict(a,minimum_vertical_gap_m=-.1,final_gap_m=-.1,maximum_native_stencils=0)
    cases=dict(contact_on=dict(decision=dict(status='PASS'),witness=a),contact_off=dict(decision=dict(status='PASS'),witness=b))
    manifest=dict(capabilities=[dict(id=k,prerequisites=[]) for k in CAPABILITIES+[CAPABILITY]])
    return base,cases,manifest


@pytest.mark.parametrize('fault',['no_contact','no_off_crossing','on_penetration','wrong_motion','missing_native_stencils','short_prefix','reference_failed','base_failed','dependency'])
def test_contact_promotion_needs_all_distinguishing_evidence(fault):
    base,cases,manifest=proof();a=cases['contact_on']['witness'];b=cases['contact_off']['witness']
    if fault=='no_contact':a['maximum_native_stencils']=0
    if fault=='no_off_crossing':b['final_gap_m']=.01
    if fault=='on_penetration':a['minimum_vertical_gap_m']=-.002
    if fault=='wrong_motion':a['maximum_fixed_drift_m']=.01
    if fault=='missing_native_stencils':a['native_stencils_available']=False
    if fault=='short_prefix':a['states']=10
    if fault=='reference_failed':cases['contact_on']['decision']['status']='FAIL'
    if fault=='base_failed':base['decision']['state']='DRAFT'
    if fault=='dependency':manifest['capabilities'][-1]['prerequisites']=['not_qualified']
    report=decision(base,cases,manifest)
    assert CAPABILITY not in report['capabilities'] and not report['scene_accepted']


def test_passing_contact_case_remains_finite_not_scene_acceptance():
    base,cases,manifest=proof();r=decision(base,cases,manifest)
    assert r['self_contact_status']=='PASS' and CAPABILITY in r['capabilities']
    assert not r['trial_admitted'] and not r['adapter_registered'] and not r['scene_accepted']


def test_free_lateral_motion_is_not_a_fixed_constraint_and_old_policy_remains_reproducible():
    from clothbenchagent.cipc_adapter_contact_validation import SUITE
    base,cases,manifest=proof();cases['contact_on']['witness']['maximum_fixed_or_lateral_drift_m']=.001
    assert decision(base,cases,manifest)['self_contact_status']=='PASS'
    assert decision(base,cases,manifest,SUITE)['self_contact_status']=='NOT_QUALIFIED'
    cases['contact_on']['witness']['minimum_upper_centroid_support_margin_m']=-.01
    assert decision(base,cases,manifest)['self_contact_status']=='NOT_QUALIFIED'


def test_control_changes_only_collision_switch_not_geometry_or_load(tmp_path):
    from clothbenchagent.artifact_geometry import read
    task=dict(configuration={'unchanged':3});original=copy.deepcopy(task)
    a=fixture(task,True);b=fixture(task,False)
    assert a['mesh']==b['mesh'] and a['steps']==b['steps'] and task==original
    b['task']['configuration']['collision_enabled']=True
    assert a['task']==b['task']
    p=tmp_path/'fixture.obj';p.write_text(a['mesh']);geo=read(p,'obj-tri-v1')
    assert len(geo['vertices'])==8 and len(geo['faces'])==4
    assert a['task']['configuration']['fixed_vertex_ids']==[0,1,2,3]
