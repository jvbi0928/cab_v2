"""Synthetic diagnostic fixtures, NOT real model or physical validation."""
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from tests.test_native_target_composition import stream_fixture
from clothbenchagent.native_target_observation import verified_stream
from clothbenchagent.workspace_diagnostics import shape, summarize, diagnose
from clothbenchagent.cipc_diagnostic_adapter import CipcDiagnostics


def test_shapes_are_bounded_and_do_not_treat_scalars_as_arrays():
    actual=shape(dict(count=3,positions=[[1.,2.,3.]]*100000))
    assert actual['fields']['count']=={'type':'int'}
    assert actual['fields']['positions']['sample_length']==100000
    assert len(json.dumps(actual))<600
    assert shape({str(i):i for i in range(100)})['omitted_fields']==36


def test_agent_can_request_explicit_failed_prefix_diagnostics(tmp_path,monkeypatch):
    from tests.test_agent_workspace import invoke
    w=bench(tmp_path);calls=[]
    def capture(workspace,job,diagnostic_prefix=False):
        calls.append((workspace,job,diagnostic_prefix));return dict(diagnostic_only=diagnostic_prefix)
    monkeypatch.setattr('clothbenchagent.workspace_diagnostics.diagnose',capture)
    tool,result=invoke(w,'prefix',op='diagnose',job='job_0001',diagnostic_prefix=True)
    assert tool['success'] and result['diagnostic_only']
    assert calls==[(w,'job_0001',True)]


@pytest.mark.parametrize('defect',[None,'collapse','no_convergence'])
def test_diagnostics_reuse_screen_and_never_certify(defect,tmp_path):
    case,root,identity=stream_fixture(tmp_path,defect)
    dest=tmp_path/'report';dest.mkdir()
    result=summarize(verified_stream(root,identity),dest,'job_0001',CipcDiagnostics())
    assert result['states']==4 and not result['scene_accepted'] and not result['physics_certified']
    assert (result['status']=='REVIEW_REQUIRED')==(defect is not None)
    metrics=[json.loads(l) for l in (dest/'metrics.jsonl').read_text().splitlines()]
    assert len(metrics)==4 and metrics[-1]['step']==3
    assert 'native_parameters' in metrics[-1]
    schema=json.loads((dest/'schema.json').read_text())
    assert schema['raw_sample']['fields']['snapshot']['fields']['node_count']['type']=='int'
    assert len(json.dumps(result))<12000


def test_unverified_or_truncated_native_stream_never_yields_success(tmp_path):
    _,root,identity=stream_fixture(tmp_path)
    with (root/'states.jsonl').open('a') as out:out.write('{}\n')
    dest=tmp_path/'bad';dest.mkdir()
    with pytest.raises(ValueError,match='changed'):summarize(verified_stream(root,identity),dest,'job_0001',CipcDiagnostics())
    assert not (dest/'summary.json').exists()


def test_readonly_diagnostic_export_replay_tamper_and_small_quota(tmp_path,monkeypatch):
    from clothbenchagent import native_workspace
    (tmp_path/'bench').mkdir();(tmp_path/'fixture').mkdir()
    w=bench(tmp_path/'bench');_,root,identity=stream_fixture(tmp_path/'fixture')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    (folder/'spec.json').write_text(json.dumps(dict(kind='native')))
    root.rename(folder/'native');root=folder/'native'
    monkeypatch.setattr(native_workspace,'observations',lambda *args:verified_stream(root,identity))
    monkeypatch.setattr('clothbenchagent.repository_execution.diagnostics',lambda workspace:CipcDiagnostics())
    w.limits['max_work_bytes']=100000
    a=diagnose(w,'job_0001');assert diagnose(w,'job_0001')==a
    assert not (w.root/'evidence/job_0001/raw_states.jsonl').exists()
    exported=w.root/a['files']['summary.json'];exported.write_text('{}')
    with pytest.raises(ValueError,match='export changed'):diagnose(w,'job_0001')


def test_fake_candidate_report_and_unsafe_job_are_not_observations(tmp_path):
    w=bench(tmp_path);(w.work/'summary.json').write_text('{"status":"PASS"}')
    for job in ('../work','job_0001'):
        with pytest.raises((ValueError,OSError)):diagnose(w,job)
