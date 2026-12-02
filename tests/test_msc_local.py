"""Local delivery entry tests; no model calls."""
import sys
import pytest
from .test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json
from tools import msc_local


def test_execution_requires_explicit_flag(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,'argv',['msc_local.py','run','--output',str(tmp_path/'new')])
    monkeypatch.setattr(msc_local,'fresh',lambda *a,**k:pytest.fail('must not invoke model'))
    with pytest.raises(SystemExit): msc_local.main()
    assert not (tmp_path/'new').exists()


def test_existing_root_never_restarts_a_pipeline(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,'argv',['msc_local.py','run','--output',str(tmp_path),'--execute'])
    monkeypatch.setattr(msc_local,'fresh',lambda *a,**k:pytest.fail('must not restart'))
    with pytest.raises(ValueError,match='new run directory'): msc_local.main()


def test_unaccepted_output_never_becomes_final_preview(tmp_path):
    immutable_json(tmp_path/'construction/scene_run/run_card.json',{'status':'ERROR'})
    with pytest.raises(ValueError,match='accepted native'): msc_local.render(tmp_path,tmp_path/'preview')
    assert not (tmp_path/'preview').exists()


def test_error_report_retains_terminal_and_unknown_usage(tmp_path):
    immutable_json(tmp_path/'pipeline_error.json',{'error':'example only','type':'RuntimeError'})
    immutable_json(tmp_path/'construction_ledger/call_1/receipt.json',{'charged':{'tokens':90}})
    result=msc_local.summarize(tmp_path)
    assert not result['success'] and not result['usage']['complete']
    assert (tmp_path/'local_report_001.json').exists()
    assert msc_local.summarize(tmp_path)['report'].endswith('local_report_002.json')


def test_asset_recovery_requires_explicit_execution(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,'argv',['msc_local.py','recover-assets','--output',str(tmp_path)])
    monkeypatch.setattr(msc_local,'recover_assets',lambda *a:pytest.fail('not authorized'))
    with pytest.raises(SystemExit): msc_local.main()


def test_foreign_or_redirected_revision_pointer_is_rejected(tmp_path):
    from clothbenchagent.contracts.scene_package import file_digest
    immutable_json(tmp_path/'asset_revision/result.json',{'status':'ACCEPTED'})
    immutable_json(tmp_path/'asset_revision/authority.json',{'scene_root':'/different/scene'})
    immutable_json(tmp_path/'local_asset_revision.json',{'relative_root':'asset_revision',
        'result_sha256':file_digest(tmp_path/'asset_revision/result.json')})
    with pytest.raises(ValueError,match='different predecessor'): msc_local.active_version(tmp_path)
