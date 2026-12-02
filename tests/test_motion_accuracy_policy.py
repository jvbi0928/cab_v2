"""Engineering tolerance tests; no synthetic fixture is a physics run."""
from copy import deepcopy
import subprocess
import sys

import pytest

from clothbenchagent.garment_dynamics import (
    motion_accuracy_policy, motion_accuracy_limit, validate_motion_accuracy,
    dynamics_checks, PostInitializationSchedule,
    DEFAULT_MOTION_ACCURACY, MOTION_ACCURACY_POLICIES,
)
from clothbenchagent.garment_initialization import policy
from tests.test_garment_dynamics import sample


REFERENCE_MEDIAN = .009714936952960674


def manifest(name='balanced-v2',median=REFERENCE_MEDIAN):
    accuracy=motion_accuracy_policy(name)
    return dict(motion_accuracy_policy=accuracy,body_median_edge_m=median,
        body_max_error_m=motion_accuracy_limit(median,accuracy),body_relative_l2_error=.01)


@pytest.mark.parametrize('median',[.0001,.001,REFERENCE_MEDIAN,.016,.019,.04])
def test_relaxation_is_mesh_relative_and_never_exceeds_absolute_cap(median):
    old=manifest('strict-v1',median);new=manifest('balanced-v2',median)
    assert old['body_max_error_m']==min(.005,median*.25)
    assert new['body_max_error_m']==min(.005,median*.3125)
    assert old['body_max_error_m']<=new['body_max_error_m']<=.005
    assert new['body_relative_l2_error']==old['body_relative_l2_error']==.01
    validate_motion_accuracy(old);validate_motion_accuracy(new)


@pytest.mark.parametrize('median',[.0001,.001,REFERENCE_MEDIAN,.016,.019,.04])
def test_new_default_is_exactly_five_mm_independent_of_mesh_resolution(median):
    assert DEFAULT_MOTION_ACCURACY=='absolute-5mm-v3'
    m=manifest(DEFAULT_MOTION_ACCURACY,median)
    assert m['body_max_error_m']==.005
    assert m['body_relative_l2_error']==.01
    assert m['motion_accuracy_policy']['metric']=='maximum_absolute_coordinate_error'
    assert m['motion_accuracy_policy']['reference']=='absolute_metre'
    validate_motion_accuracy(m)


def test_recorded_dress_error_only_changes_precision_verdict_under_new_policy():
    # Recorded scalar in a synthetic row; not a re-run or acceptance of the old run.
    row=sample();row['body_max_error_m']=.0030579676476315334
    old_manifest=manifest('balanced-v2');frozen=deepcopy(old_manifest)
    old=dynamics_checks(row,'body_motion',policy(),old_manifest,True)
    new=dynamics_checks(row,'body_motion',policy(),manifest(DEFAULT_MOTION_ACCURACY),True)
    assert [k for k,v in old.items() if not v]==['body_target_precision']
    assert all(new.values())
    assert {k:v for k,v in old.items() if k!='body_target_precision'}=={
        k:v for k,v in new.items() if k!='body_target_precision'}
    assert old_manifest==frozen
    assert not dynamics_checks(row,'static_validation',policy(),manifest(DEFAULT_MOTION_ACCURACY),True)['body_fixed']


def test_observed_error_changes_only_motion_precision_verdict():
    row=sample();row['body_max_error_m']=.0025822173950671434
    old=dynamics_checks(row,'body_motion',policy(),manifest('strict-v1'),True)
    new=dynamics_checks(row,'body_motion',policy(),manifest(),True)
    assert not old['body_target_precision'] and all(new.values())
    assert {k:v for k,v in old.items() if k!='body_target_precision'}=={
        k:v for k,v in new.items() if k!='body_target_precision'}
    # Static fixation remains 1 micrometre, not the relaxed moving-body limit.
    assert not dynamics_checks(row,'static_validation',policy(),manifest(),True)['body_fixed']


@pytest.mark.parametrize('name',MOTION_ACCURACY_POLICIES)
def test_exact_limit_is_inclusive_but_over_limit_is_rejected(name):
    m=manifest(name);row=sample();row['body_max_error_m']=m['body_max_error_m']
    assert dynamics_checks(row,'body_motion',policy(),m,True)['body_target_precision']
    row['body_max_error_m']+=1e-12
    assert not dynamics_checks(row,'body_motion',policy(),m,True)['body_target_precision']


@pytest.mark.parametrize('fault',['gap','intersection','stretch','solver','nan','relative','target','reset'])
@pytest.mark.parametrize('name',MOTION_ACCURACY_POLICIES)
def test_relaxed_precision_never_bypasses_other_gates(fault,name):
    row=sample();row['body_max_error_m']=manifest(name)['body_max_error_m']*.9
    if fault=='gap':row['seam_max_m']=.00201
    if fault=='intersection':row['geometry']['body_triangle_intersections']=1
    if fault=='stretch':row['maximum_stretch']=2.
    if fault=='solver':row['native_step']['converged']=False
    if fault=='nan':row['body_max_error_m']=float('nan')
    if fault=='relative':row['dbc_progress']['target_error_squared_m2']=.000101
    if fault=='target':row['motion_target_readback_error_m']=1e-6
    if fault=='reset':row['relaxation']['applied']=True
    assert not all(dynamics_checks(row,'body_motion',policy(),manifest(name),True).values())


@pytest.mark.parametrize('bad',[None,0,-1,True,float('nan'),float('inf')])
@pytest.mark.parametrize('name',MOTION_ACCURACY_POLICIES)
def test_invalid_reference_scale_is_rejected(bad,name):
    with pytest.raises(ValueError):motion_accuracy_limit(bad,motion_accuracy_policy(name))


@pytest.mark.parametrize('fault',['name','fraction','cap','absolute','metric','reference','limit','relative','scale'])
@pytest.mark.parametrize('name',MOTION_ACCURACY_POLICIES)
def test_inconsistent_or_forged_policy_cannot_enter_schedule(fault,name):
    m=manifest(name)
    if fault=='name':m['motion_accuracy_policy']['name']='anything-goes'
    if fault=='fraction':m['motion_accuracy_policy']['median_edge_fraction']=1.
    if fault=='cap':m['motion_accuracy_policy']['maximum_error_cap_m']=.1
    if fault=='absolute':m['motion_accuracy_policy']['maximum_error_m']=.1
    if fault=='metric':m['motion_accuracy_policy']['metric']='maximum_euclidean_error'
    if fault=='reference':m['motion_accuracy_policy']['reference']='arbitrary_scale'
    if fault=='limit':m['body_max_error_m']=.1
    if fault=='relative':m['body_relative_l2_error']=1.
    if fault=='scale':m['body_median_edge_m']=float('nan')
    with pytest.raises(ValueError):validate_motion_accuracy(m)
    m.update(dt=.04,frames=[{}])
    with pytest.raises(ValueError):PostInitializationSchedule(dict(static_steps=1,motion=m),0)


def test_legacy_request_keeps_its_recorded_limit_and_policy_objects_are_fresh():
    old=dict(body_max_error_m=REFERENCE_MEDIAN*.25,body_relative_l2_error=.01)
    frozen=deepcopy(old);validate_motion_accuracy(old)
    row=sample();row['body_max_error_m']=.0025822173950671434
    assert not dynamics_checks(row,'body_motion',policy(),old,True)['body_target_precision']
    assert old==frozen
    changed=motion_accuracy_policy();changed['maximum_error_m']=.1
    assert motion_accuracy_policy()['maximum_error_m']==.005
    assert motion_accuracy_policy('balanced-v2')['median_edge_fraction']==.3125


def test_runner_exposes_all_policies_without_starting_native_solver():
    result=subprocess.run([sys.executable,'-B','tools/run_garment_initialization.py','--help'],
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert '--motion-accuracy-policy {strict-v1,balanced-v2,absolute-5mm-v3}' in result.stdout
    assert 'Default absolute-5mm-v3' in result.stdout
