"""Toy protocol/geometry fixtures only; not native physics or model success."""
import json
import os
import subprocess
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_adapter_target_workflow import gate_fixture,answer,ToyInspector
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent import workspace_failure_playback as playback


def failed(tmp_path,monkeypatch,count=3,native_dt=True,status=None):
    original=ToyInspector.consume
    def geometry(self,row):
        state,raw,metric=original(self,row)
        state.update(positions=[[0,0,0],[1,0,0],[0,1,0]],triangles=[[0,1,2]])
        if native_dt:state['native_dt']=.01
        return state,raw,metric
    monkeypatch.setattr(ToyInspector,'consume',geometry)
    # gate_fixture explicitly changes a synthetic authority/source snapshot.
    # Native/bundle/input/projection checks below remain real protocol checks.
    monkeypatch.setattr(Workspace,'verify',lambda _:None)
    w,folder,gate,b,s=gate_fixture(tmp_path,monkeypatch,reject=count>=3)
    try:
        for i in range(count):
            if i==2:
                with pytest.raises(ValueError,match='short target check rejected'):answer(b,i)
            else:answer(b,i)
        result=gate.finish(dict(returncode=1,timed_out=False),False,'Synthetic stopped target',{})
        if status is not None:result['status']=status  # Synthetic status coverage, not a native run.
        immutable_json(folder/'job_result.json',result)
    finally:gate.close();s.close()
    return w,folder


@pytest.mark.parametrize('count',[1,3])
@pytest.mark.parametrize('status',['STAGE_REQUIREMENT_FAILED','STAGE_EVIDENCE_UNAVAILABLE'])
def test_stage_failure_display_does_not_require_solver_specific_dt(tmp_path,monkeypatch,count,status):
    from clothbenchagent.workspace_render_source import prefix_frames
    w,folder=failed(tmp_path,monkeypatch,count,native_dt=False,status=status)
    info=playback.describe(w,folder.name)
    assert playback.validate_info(info)['stop']['candidate_status']==status
    assert len(list(prefix_frames(info)))==count and info['dt']==pytest.approx(.01)
    assert info['steps']==count-1 and not info['diagnostic_report']['whole_task_verified']
    expected='last_completed_sample_interval' if count>1 else 'planned_first_interval_initial_state_only_not_integrated'
    assert info['last_sample_hold_basis']==expected
    # These extra statuses belong only to the replay-verified adapter reader.
    plain=dict(info);plain.pop('reader')
    with pytest.raises(ValueError,match='scope/coverage'):playback.validate_info(plain)


def test_display_hold_uses_completed_clocks_and_labels_initial_planned_interval():
    spec=dict(kind='adapter_target',adapter_target=dict(schedule=dict(
        schema_version='bounded-adapter-schedule-v1',stages=[dict(
            id='initialization',dt=.005,min_steps=1,max_steps=20,completion='verified_condition')])) )
    assert playback.display_hold(spec,[0],{})==(.005,'planned_first_interval_initial_state_only_not_integrated')
    dt,basis=playback.display_hold(spec,[0,.005,.045],dict(native_dt=9))
    assert dt==pytest.approx(.04) and basis=='last_completed_sample_interval'
    with pytest.raises(ValueError):playback.display_hold(dict(kind='adapter_target',adapter_target={}),[0],{})
    with pytest.raises(ValueError):playback.display_hold(spec,[0,0],{})


@pytest.mark.parametrize('count',[1,3])
def test_adapter_failure_is_replayable_but_never_promoted_to_complete(tmp_path,monkeypatch,count):
    w,folder=failed(tmp_path,monkeypatch,count);before={p:file_digest(p) for p in folder.rglob('*') if p.is_file()}
    assert playback.latest_failed_target(w)==folder.name
    info=playback.describe(w,folder.name);rows=list(playback.frames(info))
    report=playback.validate_info(info)
    assert len(rows)==count and report['source_coverage']['completed_steps']==count-1
    assert rows[0][2][0][0]=='fabric' and info['object_id']=='fabric'
    assert info['observation_origin']=='qualified_candidate_reader_not_unforgeable_native_channel'
    assert '不是不可伪造' in playback.notice(info)
    assert report['stop']['recorded_error']=='Synthetic stopped target'
    assert not report['scene_accepted'] and not report['whole_task_verified']
    assert all(file_digest(p)==sha for p,sha in before.items())


@pytest.mark.parametrize('fault',['stream','snapshot','missing_manifest'])
def test_changed_or_unsealed_adapter_failure_is_not_rendered(tmp_path,monkeypatch,fault):
    w,folder=failed(tmp_path,monkeypatch)
    if fault=='stream':(folder/'adapter/states.jsonl').write_text('{}\n')
    elif fault=='snapshot':(folder/'snapshots/0000/fabric.obj').write_text('changed')
    else:(folder/'adapter/stream_manifest.json').unlink()
    from clothbenchagent.workspace_postprocess import failed_target_playback
    result=failed_target_playback(w)
    assert result['status']=='DIAGNOSTIC_PLAYBACK_UNAVAILABLE'
    assert not result['simulation_restarted'] and not result['scene_accepted']
    assert not (w.owner/'postprocess').exists()


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='real Blender on an explicitly synthetic failed adapter prefix')
def test_failed_adapter_prefix_through_owner_preparation_and_real_blender(tmp_path,monkeypatch):
    from clothbenchagent import workspace_postprocess as service
    from clothbenchagent.contracts.strict_io import load
    w,folder=failed(tmp_path,monkeypatch,native_dt=False,status='STAGE_REQUIREMENT_FAILED')
    before={p:file_digest(p) for p in folder.rglob('*') if p.is_file()}
    req=load(w.root/'source/task/requirements.json')
    spec=service.definition(w,'diagnostic',folder.name,req)
    service_dir=tmp_path/'diagnostic_transport';attempt=service_dir/'attempt_0001';attempt.mkdir(parents=True)
    immutable_json(service_dir/'spec.json',spec);immutable_json(attempt/'request.json',dict(seconds=120))
    result=subprocess.run(service.command(w,service_dir,attempt,spec),cwd=str(service.ROOT),env=service.ENV,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
    assert result.returncode==0,(result.stdout[-6000:],result.stderr[-6000:])
    files=service.verify_payload(w,spec,attempt)
    assert 'index.html' in files and 'original.mp4' in files and 'failure_scope.json' in files
    view=playback.verify(w,folder.name,attempt/'payload')
    assert view['native_frames']==3 and view['diagnostic_only'] is True and view['whole_task_verified'] is False
    assert all('INCOMPLETE / DIAGNOSTIC ONLY' in r['diagnostic_banner'] for r in view['images'])
    assert all(file_digest(p)==sha for p,sha in before.items()) and len(w.jobs())==1
