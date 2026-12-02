"""Controller receipt reconciliation fixtures, not model/solver experiments."""
import time
import pytest
from .test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools import resume_msc_completion_dispatch as recovery


def fixture(root):
    row={'id':'fresh_on_02','kind':'fresh','skill':'on'}
    folder=root/'dispatch'/row['id']
    immutable_json(folder/'launch.json',{'controller_pid':101,'argv':['synthetic']})
    immutable_json(folder/'process.json',{'pid':102,'started_at':time.time()-10})
    (folder/'stdout.log').write_text('synthetic stopped child\n')
    immutable_json(folder/'adoption.json',{'verified_identity':None,
        'recorded_child':{'pid':102,'started_at':time.time()-10},
        'launch_sha256':file_digest(folder/'launch.json'),'process_sha256':file_digest(folder/'process.json')})
    return row,folder


def test_live_old_controller_blocks_second_writer(tmp_path,monkeypatch):
    row,folder=fixture(tmp_path)
    monkeypatch.setattr(recovery,'process_identity',lambda pid:{'pid':pid})
    with pytest.raises(ValueError,match='old controller'):
        recovery.prove_adoption(folder)


def test_missing_terminal_never_becomes_a_receipt_or_rerun(tmp_path):
    row,folder=fixture(tmp_path)
    with pytest.raises(ValueError,match='lacks terminal'):
        recovery.adopt(tmp_path,row,tmp_path/'baseline')
    assert not (folder/'receipt.json').exists()


def test_accepted_terminal_must_pass_actual_artifact_audit(tmp_path,monkeypatch):
    row,folder=fixture(tmp_path)
    immutable_json(tmp_path/row['id']/'result.json',{'status':'ACCEPTED'})
    monkeypatch.setattr(recovery,'audit_fresh',lambda path:{'engineering_full_flow_success':False})
    with pytest.raises(ValueError,match='independent audit'):
        recovery.adopt(tmp_path,row,tmp_path/'baseline')
    assert not (folder/'receipt.json').exists()


def test_failed_terminal_preserves_unknown_exit_and_never_adds_calls(tmp_path):
    row,folder=fixture(tmp_path)
    immutable_json(tmp_path/row['id']/'pipeline_error.json',{'error':'synthetic failure'})
    result=recovery.adopt(tmp_path,row,tmp_path/'baseline')
    assert result['pipeline_status']=='ERROR'
    assert result['returncode'] is None and not result['shell_exit_code_observed']
    assert result['extra_model_calls']==result['extra_solver_executions']==0
    assert not result['audit_success']
