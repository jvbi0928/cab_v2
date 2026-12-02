"""Local handoff scope guards, no inference."""
import pytest
from .test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json
from tools.package_msc_local import select_files,package
import tools.package_msc_local as delivery


def test_unfinished_study_cannot_be_packaged_as_complete(tmp_path):
    immutable_json(tmp_path/'study_plan.json',{})
    report=immutable_json(tmp_path/'report.json',{'all_trials_concluded':False})
    with pytest.raises(ValueError,match='finish every'):
        select_files(tmp_path,report,tmp_path,tmp_path)


def test_existing_delivery_never_overwritten(tmp_path):
    target=tmp_path/'preserved.tar.gz'
    target.write_bytes(b'previous local delivery')
    with pytest.raises(ValueError,match='new package'):
        package(tmp_path,tmp_path,tmp_path,tmp_path,target)
    assert target.read_bytes()==b'previous local delivery'


def test_source_changed_since_final_tests_cannot_be_packaged(tmp_path,monkeypatch):
    immutable_json(tmp_path/'study_plan.json',{'code_lock':{'digest':'study'}})
    report=immutable_json(tmp_path/'report.json',{'all_trials_concluded':True,'code_lock_digest':'study'})
    immutable_json(tmp_path/'acceptance_evidence.json',{'code_lock':{'digest':'tested'}})
    monkeypatch.setattr(delivery,'code_lock',lambda root:{'digest':'different source'})
    with pytest.raises(ValueError,match='source changed'):
        select_files(tmp_path,report,tmp_path,tmp_path)


def test_failed_final_suite_cannot_be_packaged(tmp_path,monkeypatch):
    immutable_json(tmp_path/'study_plan.json',{'code_lock':{'digest':'study'}})
    report=immutable_json(tmp_path/'report.json',{'all_trials_concluded':True,'code_lock_digest':'study'})
    immutable_json(tmp_path/'acceptance_evidence.json',{'code_lock':{'digest':'tested'},
        'suites':{'unit':{'summary':{'PASS':100,'FAIL':1}}}})
    monkeypatch.setattr(delivery,'code_lock',lambda root:{'digest':'tested'})
    with pytest.raises(ValueError,match='failing tests'):
        select_files(tmp_path,report,tmp_path,tmp_path)
