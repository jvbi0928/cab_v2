"""Opt-in read-only audit of a new, preregistered no-maintenance replication."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest
from tools.build_handoff_evidence import code_lock
from tools.report_msc_asset_revision import audit


pytestmark=pytest.mark.skipif(not os.environ.get('CBA_ASSET_REPLICATION_ROOT'),reason='new frozen-code replication opt-in')


def root():
    return Path(os.environ['CBA_ASSET_REPLICATION_ROOT']).resolve()


def test_new_native_replication_matches_model_proposals_and_unchanged_checks():
    trial=root(); result=audit(trial/'revision_1')
    assert result['engineering_full_flow_success']
    assert result['old_failure_preserved'] and result['fault_assets']==['base']
    assert result['new_assets']==7 and result['mandatory_status_counts']=={'PASS':51}
    assert result['new_formal_completed'] and result['new_package_version']=='0.1.1'
    assert result['recipe_and_candidate_match_actual_model'] and result['actual_model_usage']['complete']
    assert result['execution_totals']['production_runs']==2 and result['execution_totals']['solver_runs']==4
    assert result['execution_totals']['proposal_calls']>=3
    assert not result['intervention_records']
    for relative in ('initial/production','revision_1/production'):
        produced=load(trial/relative/'production_result.json')
        assert produced['status']=='PRODUCED' and produced['returncode']==0
        assert produced['output_monitor']['version']=='fd-sampled-output-v1'


def test_replication_source_is_frozen_and_no_maintenance_resume_artifacts_exist():
    trial=root(); declaration=load(trial.parent/(trial.name+'_preregistration.json'))
    lock=load(declaration['source_lock'])
    assert file_digest(declaration['source_lock'])==declaration['source_lock_sha256']
    assert code_lock(Path(__file__).resolve().parents[1])['digest']==lock['digest']==declaration['source_digest']
    assert not (trial/'pipeline_error.json').exists()
    assert not (trial/'revision_fixed').exists()
    assert not list(trial.glob('*amendment*.json')) and not list(trial.glob('*reconciliation*.json'))
    assert load(trial/'result.json')==load(trial/'revision_1/result.json')
    assert load(trial/'initial/result.json')['status']=='FAIL'
    for path,sha in load(trial/'protocol.json')['baseline_files'].items(): assert file_digest(path)==sha
