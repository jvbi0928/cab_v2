"""Synthetic aggregation fixtures; real evidence enabled only explicitly."""
import os
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import immutable_json
from tools import report_msc_fault_campaign as module
from tests.test_scene_package_pipeline import tmp_path


def setup_plan(tmp_path,monkeypatch):
    baseline=tmp_path/'baseline'; baseline.mkdir()
    root=tmp_path/'batch'
    immutable_json(root/'protocol.json',{'cases':list(module.CASES),'fixed_denominator':3,
        'baseline_root':str(baseline),'baseline_inventory':{}})
    monkeypatch.setattr(module,'inventory',lambda p:{})
    monkeypatch.setattr(module,'code_identity',lambda:{'fixture':'current'})
    for name in module.CASES:
        for rev in ('v1','v2'):
            immutable_json(root/name/rev/'revision.json',{'code':{'fixture':'current'}})
    return root


def test_initial_failure_remains_and_retest_cost_is_not_zeroed(tmp_path,monkeypatch):
    root=setup_plan(tmp_path,monkeypatch)
    def trial(folder,name,baseline):
        started=folder.name=='v2' or name=='execution_input'
        success=folder.name=='v2'
        return {'finished':started,'success':success,'tokens':{'complete':started,
            'total_tokens':100 if success else 50 if started else 0}}
    monkeypatch.setattr(module,'audit_trial',trial)
    report=module.summarize(root)
    assert report['finished'] and report['fixed_denominator']==3
    assert report['initial_domain_successes']==2 and report['latest_domain_successes']==3
    assert report['tokens']['complete'] and report['tokens']['exact_total_tokens']==350


def test_live_costs_remain_visible_without_claiming_exact_total(tmp_path,monkeypatch):
    root=setup_plan(tmp_path,monkeypatch)
    monkeypatch.setattr(module,'audit_trial',lambda folder,name,baseline:{
        'finished':False,'success':False,'tokens':{'complete':False,'total_tokens':7 if folder.name=='v2' else 0}})
    report=module.summarize(root)
    assert not report['finished'] and not report['tokens']['complete']
    assert report['tokens']['exact_total_tokens'] is None and report['tokens']['reported_lower_bound']==21


def test_successful_prior_revision_is_not_mislabeled_as_current_code(tmp_path,monkeypatch):
    root=setup_plan(tmp_path,monkeypatch)
    (root/'construction_admission/v2/revision.json').write_text(json.dumps({'code':{'fixture':'older'}}))
    monkeypatch.setattr(module,'audit_trial',lambda folder,name,baseline:{
        'finished':folder.name=='v2','success':folder.name=='v2',
        'tokens':{'complete':True,'total_tokens':0}})
    report=module.summarize(root)
    assert report['latest_domain_successes']==3
    assert not report['current_revision_code_matches'] and not report['single_implementation_cohort']
    assert len(report['implementation_cohorts'])==2


@pytest.mark.skipif(not os.environ.get('CBA_FAULT_CAMPAIGN_ROOT'),reason='explicit completed real-model fault study required')
def test_real_three_domain_fault_detection_and_model_correction():
    report=module.summarize(Path(os.environ['CBA_FAULT_CAMPAIGN_ROOT']))
    assert report['finished'] and report['latest_domain_successes']==3
    assert report['tokens']['complete']
    assert not report['current_revision_code_matches'] and not report['single_implementation_cohort']
    assert report['cases']['execution_input']['current_code_matches']
    assert report['initial_domain_successes']==2
    old=report['cases']['execution_input']['revisions']['v1']
    assert old['status']=='ERROR' and old['tokens']['total_tokens']==0
    assert old['solver_executions']==1 and old['repair_attempts']==0
    route=report['cases']['execution_input']['revisions']['v2']
    assert route['status']=='ERROR' and route['tokens']['total_tokens']==0
    assert route['solver_executions']==1 and route['repair_attempts']==0
    for name,c in report['cases'].items():
        current=c['revisions'][c['latest_revision']]
        assert current['detected'] and current['tokens']['total_tokens']>0
        assert current['native']['stages'][-1]['mandatory_status_counts']['PASS']==51
