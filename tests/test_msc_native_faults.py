"""Synthetic input-contract tests and explicitly opted-in real fault evidence."""
import copy
import os
from pathlib import Path
import pytest

from tools import msc_fault_driver


def fixture(monkeypatch):
    monkeypatch.setattr(msc_fault_driver,'validate_base',lambda c:None)
    return {'base':{'objects':[{'object_id':'base'},{'object_id':'ball'}]},
        'translations':{'base':[0.,0.,0.],'ball':[.2,0.,0.]},'fixed_object_ids':['base']}


@pytest.mark.parametrize('fault',['none','missing','unknown','duplicate','nan','large','shape'])
def test_native_fault_fixture_is_bounded_and_explicit(monkeypatch,fault):
    config=fixture(monkeypatch)
    if fault=='missing': config['translations'].pop('ball')
    if fault=='unknown': config['fixed_object_ids']=['not-an-object']
    if fault=='duplicate': config['fixed_object_ids']=['base','base']
    if fault=='nan': config['translations']['ball'][0]=float('nan')
    if fault=='large': config['translations']['ball'][0]=11
    if fault=='shape': config['translations']['ball']=[0,0]
    if fault=='none': msc_fault_driver.validate_config(config)
    else:
        with pytest.raises(ValueError): msc_fault_driver.validate_config(config)


@pytest.mark.skipif(not os.environ.get('CBA_NATIVE_FAULT_ROOT'),reason='completed real native fault campaign required')
def test_real_fault_outcomes_are_not_misreported_as_all_repaired():
    from tools.report_msc_native_faults import audit
    result=audit(Path(os.environ['CBA_NATIVE_FAULT_ROOT']))
    assert result['all_faults_detected']
    ball=result['cases']['ball_offset']
    assert ball['status']=='ACCEPTED' and ball['repair_attempts']==1
    assert ball['solver_executions']==4 and ball['restored_to_predeclared_config']
    assert ball['changed_config_fields']==['/translations/volume:0/0']
    assert ball['stages'][0]['stage_pass'] is False and ball['stages'][-1]['final_accepted'] is True
    support=result['cases']['wrong_support']
    assert support['status']=='FAIL' and support['repair_attempts']==0 and support['agent_calls']==0
    assert support['solver_executions']==1 and support['changed_config_fields']==[]
    assert 'loaded_whole_base_constraints' in support['diagnostic_blocked_check_ids']
    assert result['all_faults_repaired'] is False
