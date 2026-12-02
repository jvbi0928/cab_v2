"""A settled semantic check may be reused only with exact evidence identity."""
import copy
import json

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_adapter_target_workflow import gate_fixture,answer,ToyInspector
from clothbenchagent import adapter_target,repository_execution
from clothbenchagent.contracts.scene_package import immutable_json


def checked(tmp_path,monkeypatch):
    w,folder,gate,broker,sock=gate_fixture(tmp_path,monkeypatch)
    try:
        for i in range(5):answer(broker,i)
        immutable_json(folder/'job_result.json',gate.finish(dict(returncode=0),True,None,{}))
        report=adapter_target.check_job(w,dict(dt=.01,steps=4),folder.name,tmp_path/'check')
    finally:gate.close();sock.close()
    return w,folder,report


def test_repeated_positive_check_verifies_identity_without_recomputing_physics(tmp_path,monkeypatch):
    w,folder,report=checked(tmp_path,monkeypatch)
    def forbid(*a,**k):raise AssertionError('semantic replay must not repeat for an exact owner-checked stream')
    monkeypatch.setattr(ToyInspector,'consume',forbid)
    result=repository_execution.verify(w,folder.name,check=report)
    assert result['state_stream_sha256']==report['state_stream_sha256']
    legacy=dict(report);legacy.pop('stream_manifest_sha256')
    # Old reports did not bind the whole sealed stream, so retain full replay.
    with pytest.raises(AssertionError):repository_execution.verify(w,folder.name,check=legacy)


@pytest.mark.parametrize('fault',['projection','snapshot','input','manifest','freeze','report_root','report_state','report_requirement'])
def test_fast_path_rejects_changed_evidence_instead_of_trusting_old_success(tmp_path,monkeypatch,fault):
    w,folder,report=checked(tmp_path,monkeypatch)
    files={'projection':folder/'adapter/metrics.jsonl','snapshot':folder/'snapshots/0001/fabric.obj',
        'input':folder/'inputs/task.json','manifest':folder/'adapter/stream_manifest.json',
        'freeze':folder/'short_gate/frozen_candidate.json'}
    if fault in files:
        with files[fault].open('ab') as stream:stream.write(b'changed')
    else:report[{'report_root':'stream_manifest_sha256','report_state':'state_stream_sha256',
        'report_requirement':'requirements_digest'}[fault]]='0'*64
    with pytest.raises((ValueError,OSError,KeyError)):
        repository_execution.verify(w,folder.name,check=report)
