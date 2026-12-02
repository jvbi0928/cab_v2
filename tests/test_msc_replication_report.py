"""Synthetic report tests; never counted as real model/solver evidence."""
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from tests.test_scene_package_pipeline import tmp_path
from tools import report_msc_replications as module


def setup_plan(tmp_path, monkeypatch):
    baseline = tmp_path/'baseline'
    immutable_json(baseline/'result.json', {'status':'ACCEPTED'})
    immutable_json(baseline/'owner_package.json', {'frozen':True})
    root = tmp_path/'batch'
    plan = {'schema_version':'msc-autonomous-replication-plan-v1',
        'trial_ids':['r01','r02','r03'],'fixed_denominator':3,'baseline_in_denominator':False,
        'baseline_root':str(baseline),'baseline_result_sha256':file_digest(baseline/'result.json'),
        'code':{},'checker_code_digest':'fixture','physics_digest':digest({'fixed':True}),
        'skill_mode':'off','token_mode':'observe_only','model':'synthetic','reasoning_effort':'high',
        'purpose':'synthetic reporting fixture, not experiment evidence'}
    immutable_json(root/'protocol.json',plan)
    monkeypatch.setattr(module,'checker_code_digest',lambda:'fixture')
    monkeypatch.setattr(module,'physics',lambda:{'fixed':True})
    calls=[]
    def fake_audit(folder):
        calls.append(folder.name)
        return dict(engineering_full_flow_success=True,model_recipe_unchanged=True,
            current_candidate_matches_model_files=True,frozen_instance_unchanged=True,
            new_formal_completed=True,new_assets={str(i):{} for i in range(7)})
    monkeypatch.setattr(module,'audit_trial',fake_audit)
    return root,plan,calls


def make_trial(root,plan,name,status='ACCEPTED',complete=True,receipt=True):
    folder=root/name
    authority={k:plan[k] for k in ('skill_mode','token_mode','model','reasoning_effort')}
    authority.update(external_mesh_inputs=[],retained_model_proposals=[],retained_solver_outputs=[],code={})
    immutable_json(folder/'from_zero_authority.json',authority)
    immutable_json(folder/'owner_package.json',{'frozen':True})
    immutable_json(folder/'material_contract.json',{'values':{'fixed':True}})
    immutable_json(folder/'construction/scene_run/run_card.json',{'checker_code_digest':'fixture'})
    if receipt:
        immutable_json(folder/'construction_ledger/call_1/output/codex_usage_audit.json',{
            'input_tokens':100,'output_tokens':10,'cached_input_tokens':80,
            'complete':complete,'model_started':True,'unknown_inflight_tail':not complete})
    immutable_json(folder/'result.json',{'status':status,'repair_attempts':0,
        'proposal_budget':{'totals':{'calls':1,'seconds':1,'tokens':110 if complete else 500},
            'token_accounting':{'complete':complete}},
        'execution_budget':{'totals':{'solver_runs':3}},'solver_executions':3,'solver_seconds':2})


def test_all_planned_trials_exclude_baseline_and_do_not_double_count_cache(tmp_path,monkeypatch):
    root,plan,calls=setup_plan(tmp_path,monkeypatch)
    for name in plan['trial_ids']:make_trial(root,plan,name)
    # An extra unplanned success must not change numerator or denominator.
    make_trial(root,plan,'unplanned_success')
    report=module.summarize(root)
    assert report['fixed_denominator']==3 and report['audited_successes']==3
    assert report['finished'] and report['same_condition_set_valid'] and report['all_usage_complete']
    assert report['token_statistics_all_trials']=={'sum':330,'mean':110,'median':110,'min':110,'max':110,'sample_stdev':0.0}
    assert calls==plan['trial_ids']
    assert report['trials'][0]['usage']['cached_input_tokens_included']==80


def test_failures_and_not_started_remain_in_denominator(tmp_path,monkeypatch):
    root,plan,calls=setup_plan(tmp_path,monkeypatch)
    make_trial(root,plan,'r01')
    make_trial(root,plan,'r02',status='BUDGET_EXHAUSTED',complete=False)
    report=module.summarize(root)
    assert report['fixed_denominator']==3 and report['audited_successes']==1
    assert report['observed_success_fraction']==1/3 and not report['finished']
    assert not report['same_condition_set_valid'] and not report['all_usage_complete']
    assert report['token_statistics_all_trials'] is None
    assert report['trials'][1]['usage']['exact_reported_tokens'] is None
    assert report['trials'][1]['usage']['reported_tokens_lower_bound']==110
    assert report['trials'][1]['usage']['ledger_accounted_tokens']==500
    assert report['trials'][2]['status']=='NOT_STARTED' and calls==['r01']


def test_missing_usage_receipt_is_not_zero_cost(tmp_path,monkeypatch):
    root,plan,_=setup_plan(tmp_path,monkeypatch)
    for name in plan['trial_ids']:make_trial(root,plan,name,receipt=name!='r02')
    report=module.summarize(root)
    assert report['finished'] and not report['all_usage_complete']
    assert report['token_statistics_all_trials'] is None
    assert report['trials'][1]['usage']['ledger_accounted_tokens']==110
    assert report['trials'][1]['usage']['exact_reported_tokens'] is None


def test_finished_failure_cost_stays_in_all_trial_statistics(tmp_path,monkeypatch):
    root,plan,_=setup_plan(tmp_path,monkeypatch)
    for name in plan['trial_ids']:
        make_trial(root,plan,name,status='FAILED' if name=='r02' else 'ACCEPTED')
    report=module.summarize(root)
    assert report['finished'] and report['all_usage_complete']
    assert report['audited_successes']==2 and report['fixed_denominator']==3
    assert report['token_statistics_all_trials']['sum']==330
    assert report['token_statistics_all_trials']['mean']==110


def test_usage_ledger_disagreement_is_not_exact_cost():
    rows=[{'total_tokens':110,'input_tokens':100,'output_tokens':10,
           'cached_input_tokens':80,'complete':True}]
    report=module.token_summary(rows,{'totals':{'calls':1,'tokens':109},
                                      'token_accounting':{'complete':True}})
    assert not report['complete'] and report['exact_reported_tokens'] is None
    assert report['reported_tokens_lower_bound']==110
    assert report['ledger_accounted_tokens']==109


def test_missing_material_contract_cannot_pass_same_condition_audit(tmp_path,monkeypatch):
    root,plan,_=setup_plan(tmp_path,monkeypatch)
    for name in plan['trial_ids']:make_trial(root,plan,name)
    (root/'r02/material_contract.json').unlink()
    report=module.summarize(root)
    assert not report['same_condition_set_valid']
    assert report['audited_successes']==2
    assert 'material contract is missing' in report['trials'][1]['audit_issues']


def test_running_trial_keeps_completed_model_cost_visible(tmp_path,monkeypatch):
    root,plan,_=setup_plan(tmp_path,monkeypatch)
    immutable_json(root/'r01/production_ledger/call_1/output/codex_usage_audit.json',{
        'input_tokens':100,'output_tokens':10,'cached_input_tokens':0,'complete':True})
    report=module.summarize(root)
    assert not report['finished'] and not report['all_usage_complete']
    assert report['reported_tokens_lower_bound']==110
    assert report['trials'][0]['status']=='RUNNING'


def test_accepted_label_without_verified_provenance_is_not_success(tmp_path,monkeypatch):
    root,plan,_=setup_plan(tmp_path,monkeypatch)
    for name in plan['trial_ids']:make_trial(root,plan,name)
    def fail_audit(folder):raise ValueError('native output changed')
    monkeypatch.setattr(module,'audit_trial',fail_audit)
    report=module.summarize(root)
    assert report['audited_successes']==0 and not report['same_condition_set_valid']
    assert all('native output changed' in r['audit_issues'][0] for r in report['trials'])


def test_implementation_drift_cannot_be_called_same_condition(tmp_path,monkeypatch):
    root,plan,_=setup_plan(tmp_path,monkeypatch)
    for name in plan['trial_ids']:make_trial(root,plan,name)
    monkeypatch.setattr(module,'checker_code_digest',lambda:'changed')
    report=module.summarize(root)
    assert report['implementation_drift']==['checker_code_digest']
    assert not report['same_condition_set_valid']


def test_cached_tokens_cannot_exceed_input(tmp_path):
    immutable_json(tmp_path/'production_ledger/call_1/output/codex_usage_audit.json',{
        'complete':True,'input_tokens':5,'output_tokens':1,'cached_input_tokens':6})
    with pytest.raises(ValueError,match='cached'):module.usage_rows(tmp_path)


@pytest.mark.skipif(not os.environ.get('CBA_MSC_REPLICATION_ROOT'),reason='explicit completed real-model replication evidence required')
def test_real_three_independent_trials_with_complete_cost_and_provenance():
    report=module.summarize(Path(os.environ['CBA_MSC_REPLICATION_ROOT']))
    assert report['finished'] and report['same_condition_set_valid']
    assert report['fixed_denominator']==3 and report['audited_successes']==3
    assert report['all_usage_complete']
    assert all(r['fresh_asset_count']==7 and r['full_flow_audit']['new_formal_completed'] for r in report['trials'])
