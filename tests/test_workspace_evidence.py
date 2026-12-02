"""Synthetic owner-record fixtures, never native or autonomous success claims."""
import copy
import json
from types import SimpleNamespace

import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_target_observation import StateWriter, lines


def record_fixture(tmp_path, failed=False):
    root=tmp_path/'workspace';owner=root/'owner';folder=owner/'jobs/job_0001'
    native=folder/'native';native.mkdir(parents=True);(root/'evidence').mkdir()
    authority=dict(native={'test_only':'synthetic-no-solver'})
    spec=dict(kind='native',input_inventory={},native_assets={})
    identity=dict(run_id='job_0001',workspace_authority_digest=digest(authority),
        native_config_digest=digest(authority['native']),candidate_inventory_digest=digest({}),assets_digest=digest({}))
    terminal=dict(status='NATIVE_SESSION_COMPLETE',identity=identity)
    result=dict(status='PROCESS_FAILED' if failed else 'COMPLETE',native=terminal,
        process=dict(returncode=1 if failed else 0,timed_out=False),
        native_process=dict(process=dict(returncode=0,timed_out=False)))
    immutable_json(folder/'spec.json',spec);immutable_json(folder/'job_result.json',result)
    immutable_json(native/'native_result.json',terminal)
    writer=StateWriter(native,identity)
    for i in range(5):
        writer.append(dict(sequence=i,time=i*.1,positions=[[i,0,0]],constraints=[]),dict(synthetic_raw=i))
    writer.finish(True)
    return SimpleNamespace(root=root,owner=owner,authority=authority,verify=lambda:None,
        limits={'max_work_bytes':1024**2}),folder


def test_selected_export_preserves_indices_parent_identity_and_default_raw_exclusion(tmp_path):
    from clothbenchagent.native_workspace import export_observations
    w,j=record_fixture(tmp_path)
    result=export_observations(w,'job_0001',frames=[1,4],include_raw=False)
    assert result['states']==2 and result['source_states']==5 and result['frame_indices']==[1,4]
    assert result['diagnostic_only'] and not result['scene_accepted']
    manifest=load(w.root/result['manifest'])
    assert manifest['source_manifest_sha256']==file_digest(j/'native/stream_manifest.json')
    assert manifest['source_identity']==load(j/'native/native_result.json')['identity']
    assert set(manifest['files'])=={'states.jsonl'}
    states=list(lines(w.root/result['files'][0]))
    assert [s['sequence'] for s in states]==[1,4]
    assert [s['time'] for s in states]==[.1,.4]
    assert export_observations(w,'job_0001',frames=[1,4],include_raw=False)==result
    (w.root/result['files'][0]).write_text('changed\n')
    with pytest.raises(ValueError,match='changed'):
        export_observations(w,'job_0001',frames=[1,4],include_raw=False)


@pytest.mark.parametrize('frames', [[],[True],[1.0],[-1],[5],[2,1],[1,1],list(range(17)),'last'])
def test_frame_selection_is_explicit_ordered_bounded_and_not_renumbered(tmp_path,frames):
    from clothbenchagent.native_workspace import export_observations
    w,j=record_fixture(tmp_path)
    with pytest.raises(ValueError):export_observations(w,'job_0001',frames=frames,include_raw=False)
    assert not list((w.root/'evidence').iterdir())


def test_failed_candidate_sealed_native_stream_is_diagnostic_only(tmp_path):
    from clothbenchagent.native_workspace import export_observations, observations
    w,j=record_fixture(tmp_path,failed=True)
    with pytest.raises(ValueError):list(observations(w,'job_0001'))
    with pytest.raises(ValueError):export_observations(w,'job_0001',frames=[4])
    result=export_observations(w,'job_0001',frames=[4],diagnostic_prefix=True)
    assert result['candidate_status']=='PROCESS_FAILED' and result['diagnostic_only']
    assert not result['scene_accepted'] and result['states']==1
    with pytest.raises(ValueError):list(observations(w,'job_0001'))


@pytest.mark.parametrize('fault',['native_failed','native_timed_out','native_process_missing','candidate_timed_out','identity','manifest','raw'])
def test_failed_candidate_diagnostic_export_never_accepts_unsealed_or_untrusted_prefix(tmp_path,fault):
    from clothbenchagent.native_workspace import export_observations
    w,j=record_fixture(tmp_path,failed=True)
    result=load(j/'job_result.json')
    if fault=='native_failed':result['native']['status']='NATIVE_SESSION_FAILED'
    elif fault=='native_timed_out':result['native_process']['process']['timed_out']=True
    elif fault=='native_process_missing':result.pop('native_process')
    elif fault=='candidate_timed_out':result['process']['timed_out']=True
    elif fault=='identity':result['native']['identity']['run_id']='job_0099'
    elif fault=='manifest':(j/'native/stream_manifest.json').unlink()
    else:(j/'native/raw_states.jsonl').write_text('fake\n')
    if fault not in ('manifest','raw'):(j/'job_result.json').write_text(json.dumps(result))
    with pytest.raises((ValueError,OSError)):
        export_observations(w,'job_0001',frames=[1],diagnostic_prefix=True)
    assert not list((w.root/'evidence').iterdir())


def test_check_feedback_is_valid_bounded_json_with_complete_readonly_report(tmp_path):
    from clothbenchagent.workspace_evidence import check_feedback
    w,j=record_fixture(tmp_path);folder=w.owner/'scene_checks/job_0001';folder.mkdir(parents=True)
    report=dict(job='job_0001',status='EVIDENCE_UNAVAILABLE_OR_REJECTED',requirements_digest='synthetic',
        issues=[dict(step=i,error='large error '+('x'*300),geometry={'examples':list(range(20))}) for i in range(400)],
        missing_evidence=['full geometry'],stream_fully_evaluated=False,states=2,available_native_states=5,
        scene_accepted=False,physics_certified=False)
    immutable_json(folder/'scene_check.json',report)
    result=check_feedback(w,'job_0001')
    text=json.dumps(result,ensure_ascii=False)
    assert len(text)<12000 and json.loads(text)==result
    assert result['issue_count']==400 and result['stream_fully_evaluated'] is False
    assert load(w.root/result['report'])==report
    assert result['report_sha256']==file_digest(folder/'scene_check.json')
    assert check_feedback(w,'job_0001')==result
    (w.root/result['report']).write_text('{}')
    with pytest.raises(ValueError,match='changed'):check_feedback(w,'job_0001')
