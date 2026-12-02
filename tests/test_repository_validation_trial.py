"""Synthetic authority tests; no adapter registration or physical result."""
import hashlib
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json


def fixture(tmp_path,monkeypatch):
    from clothbenchagent import adapter_reference_validation,repository_environment
    from clothbenchagent.repository_validation_trial import SCHEMA
    probe=dict(identity='synthetic-probe',manifest=dict(environment_identity='synthetic-environment',
        execution=dict(observations={'native_state':'cipc-passive-readback-v1'})),environment=dict(identity='synthetic-environment'))
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *a:probe)
    monkeypatch.setattr(repository_environment,'verify',lambda *a:None)
    report=immutable_json(tmp_path/'audit.json',dict(schema_version='adapter-boundary-audit-v1',
        status='BOUNDARY_CHECKS_PASSED',probe_identity=probe['identity'],bundle_digest=digest(probe['manifest'])))
    selection=dict(schema_version=SCHEMA,workspace=str(tmp_path/'synthetic'),job='job_0001',accounting_parent=str(tmp_path/'synthetic'),
        bundle_digest=digest(probe['manifest']),environment_identity='synthetic-environment',
        request_sha256=hashlib.sha256(b'synthetic task').hexdigest(),evidence={str(report):file_digest(report)},
        deferred_findings=['Synthetic unresolved reference qualification'],reason='Synthetic owner permission, not a model decision')
    return selection,report


def test_explicit_trial_never_relabels_qualification(tmp_path,monkeypatch):
    from clothbenchagent.repository_validation_trial import verify
    selection,_=fixture(tmp_path,monkeypatch)
    result=verify(selection,'synthetic task',dict(identity='synthetic-environment'))
    assert result['status']=='OWNER_AUTHORIZED_UNREGISTERED_VALIDATION'
    assert result['qualification_passed'] is False and result['adapter_registered'] is False
    assert result['deferred_findings']==selection['deferred_findings']


@pytest.mark.parametrize('fault',['request','bundle','environment','evidence','missing_warning','self_report'])
def test_permission_cannot_move_to_changed_task_candidate_or_evidence(tmp_path,monkeypatch,fault):
    from clothbenchagent.repository_validation_trial import verify
    selection,report=fixture(tmp_path,monkeypatch);request='synthetic task'
    if fault=='request':request='different task'
    elif fault=='bundle':selection['bundle_digest']='0'*64
    elif fault=='environment':selection['environment_identity']='different'
    elif fault=='evidence':report.write_text('{}')
    elif fault=='missing_warning':selection['deferred_findings']=[]
    else:
        report.write_text('{"status":"MODEL_SAYS_PASS"}')
        selection['evidence'][str(report)]=file_digest(report)
    with pytest.raises(ValueError):verify(selection,request)


def test_target_admission_keeps_trial_separate_from_registered_profile(tmp_path,monkeypatch):
    from clothbenchagent.adapter_target import admission
    from tests.test_mixed_target_flow import mixed_requirements
    selection,_=fixture(tmp_path,monkeypatch)
    authority=admission(selection,'synthetic task',mixed_requirements(),dict(identity='synthetic-environment'))
    assert authority['target_execution_allowed']
    assert authority['unregistered_validation']
    assert authority['adapter_registered'] is False
    assert authority['eligibility']['qualification_passed'] is False
