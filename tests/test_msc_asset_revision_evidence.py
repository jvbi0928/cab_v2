"""Opt-in read-only evidence; no model/production/solver invocation in tests."""
import copy
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.asset_revision import AssetRevisionWorkflow,diagnose
from tools.msc_asset_revision import roles
from tools.report_msc_asset_revision import audit


pytestmark=pytest.mark.skipif(not os.environ.get('CBA_ASSET_REVISION_ROOT'),reason='actual asset-revision pilot opt-in')


def trial():
    return Path(os.environ['CBA_ASSET_REVISION_ROOT']).resolve()


def test_actual_wrong_asset_returns_to_production_then_completes_unchanged_native_protocol():
    root=trial(); report=audit(root/'revision_fixed')
    assert report['engineering_full_flow_success'] and report['old_failure_preserved']
    assert report['fault_assets']==['base']
    assert report['old_package_version']=='0.1.0' and report['new_package_version']=='0.1.1'
    assert report['new_assets']==7 and report['mandatory_status_counts']=={'PASS':51}
    assert report['unchanged_checks'] and report['recipe_and_candidate_match_actual_model']
    assert report['execution_totals']['production_runs']==2
    assert report['execution_totals']['proposal_calls']==3
    assert report['execution_totals']['solver_runs']==4
    assert report['actual_model_usage']['complete'] and len(report['actual_model_usage']['calls'])==3
    assert load(root/'initial/result.json')['status']=='FAIL'
    assert load(root/'initial_production_summary.json')['status']=='PRODUCED'


def test_actual_terminal_reopen_is_idempotent_with_no_new_leaf_work():
    owner=AssetRevisionWorkflow(trial()/'revision_fixed')
    before=owner.total.summary(); rows=owner.journal.rows()
    no_call=lambda *a:pytest.fail('completed revision must not invoke providers or tools')
    result=owner.run(no_call,no_call,no_call)
    assert result['status']=='ACCEPTED'
    assert owner.total.summary()==before and owner.journal.rows()==rows


def test_maintenance_interventions_and_every_initial_byte_remain_disclosed():
    root=trial(); first=load(root/'continuation_amendment.json')
    for p,sha in first['initial_files'].items(): assert file_digest(p)==sha
    assert file_digest(root/'pipeline_error.json')==first['initial_error_sha256']
    controller=load(root/'controller_reconciliation.json')
    assert controller['global_before']==controller['global_after'] and not controller['budget_or_usage_changed']
    for before,after in zip(controller['rows_before'],controller['rows_after']):
        assert {k:v for k,v in before.items() if k!='request'}=={k:v for k,v in after.items() if k!='request'}
    provider=load(root/'provider_reconciliation.json')
    assert provider['execution_budget_before']==controller['global_after']
    assert load(root/'revision_fixed/controller_preflight_failure/authority.json')['implementation_sha256']==controller['old_controller_sha256']
    assert (root/'revision_1/PAUSED_BEFORE_START.md').is_file()


def test_native_failure_alone_does_not_authorize_asset_rework_without_source_mismatch(monkeypatch):
    # Synthetic counterfactual of the geometry review; retained native evidence
    # stays untouched. This is a routing guard test, not a second real trial.
    import clothbenchagent.asset_revision as module
    scene=trial()/'initial/construction/scene_run'
    positive=diagnose(scene,roles()); assert positive['eligible']
    correct=copy.deepcopy(positive['asset_checks'])
    for rows in correct.values():
        for row in rows: row['matches']=True
    monkeypatch.setattr(module,'geometry_review',lambda *a:correct)
    negative=diagnose(scene,roles())
    assert not negative['eligible'] and negative['fault_asset_ids']==[]
