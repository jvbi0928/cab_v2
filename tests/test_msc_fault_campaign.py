"""Fault-harness tests use synthetic payloads, never real-model evidence."""
import copy
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_construction import SceneConstruction
from tools.msc_fault_campaign import AdmissionInjection, total_policy, revise
from tests.test_scene_package_pipeline import tmp_path


def test_injection_keeps_model_response_intact_and_only_mutates_first_admission(tmp_path,monkeypatch):
    owner=object.__new__(AdmissionInjection)
    owner.root=tmp_path/'construction'
    proposal={'type':'construction','mapping':{'roles':{'loading_body':{'field_path':'objects[].mode'}}},'files':{'config':'unchanged'}}
    original=copy.deepcopy(proposal)
    seen=[]
    def admit(self,value,candidate,recovering=False):
        seen.append(copy.deepcopy(value))
        return value
    monkeypatch.setattr(SceneConstruction,'_admit',admit)
    owner._admit(proposal,tmp_path/'candidate1')
    owner._admit(proposal,tmp_path/'candidate2')
    assert proposal==original
    assert seen[0]['mapping']['roles']['loading_body']['field_path']=='objects[].unknown_motion_mode'
    assert seen[1]==original and seen[0]['files']==original['files']
    record=load(tmp_path/'admission_intervention.json')
    assert record['original_digest']==digest(original) and record['injected_digest']==digest(seen[0])


def test_retest_subtracts_actual_previous_work_without_refunding(tmp_path):
    previous={'execution_budget':{'authority':total_policy(tmp_path), 'totals':{'production_runs':0,'solver_runs':1,'proposal_calls':2,
        'tool_calls':0,'tokens':100000,'active_seconds':20.2}}}
    result=total_policy(tmp_path,previous)
    assert result['limits']['solver_runs']==5 and result['limits']['proposal_calls']==2
    assert result['limits']['active_seconds']==6579
    assert result['token_mode']=='observe_only'


def test_third_revision_carries_all_older_costs_not_just_latest(tmp_path):
    prior=total_policy(tmp_path)
    for index in range(2):
        prior=total_policy(tmp_path,{'execution_budget':{'authority':prior,'totals':{
            'production_runs':0,'solver_runs':1,'proposal_calls':1,'tool_calls':0,
            'tokens':100,'active_seconds':0.1}}})
    assert prior['limits']['solver_runs']==4
    assert prior['limits']['proposal_calls']==2
    assert prior['limits']['active_seconds']==6598


def test_accepted_trial_cannot_be_replaced(tmp_path):
    immutable_json(tmp_path/'execution_input/v1/result.json',{'status':'ACCEPTED'})
    with pytest.raises(ValueError,match='successful'):
        revise(tmp_path,'execution_input','v2','v1')
