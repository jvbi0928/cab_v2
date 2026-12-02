"""Synthetic owner/source gates; opt-in native tests live in test_native_workspace."""
import json
from types import SimpleNamespace

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_target_composition import stream_fixture
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest,immutable_json,file_digest
from clothbenchagent.native_target_observation import StateWriter,verified_stream,lines
from clothbenchagent.native_state_journal import PROTOCOL,HEAD
from clothbenchagent.native_workspace import observations,export_observations


def fixture(tmp_path,monkeypatch,status='PROCESS_FAILED',count=3,phases=None,clocks=None):
    upstream=tmp_path/'upstream';upstream.mkdir();_,original,old_identity=stream_fixture(upstream)
    root=tmp_path/'workspace';owner=root/'owner';job=owner/'jobs/job_0001';native=job/'native';native.mkdir(parents=True)
    (root/'evidence').mkdir()
    cfg=dict(port='synthetic-only',identity=dict(binary_sha256='not-native'),limits={})
    authority=dict(native=cfg);spec=dict(kind='native',authority_digest=digest(authority),input_inventory={},native_assets={})
    identity=dict(run_id=job.name,workspace_authority_digest=digest(authority),candidate_inventory_digest=digest({}),
        assets_digest=digest({}),binary_sha256='not-native',native_config_digest=digest(cfg))
    immutable_json(job/'spec.json',spec)
    immutable_json(job/'native_config.json',dict(identity=identity,output=str(native),assets={},port=cfg['port'],limits={},observation_protocol=PROTOCOL))
    immutable_json(native/'worker_ready.json',dict(identity=identity))
    immutable_json(native/'python_runtime_manifest.json',dict(profile={}))
    writer=StateWriter(native,identity,checkpointed=True)
    for i,(state,raw) in enumerate(list(verified_stream(original,old_identity))[:count]):
        if phases is not None:state['phase']=phases[i]
        if clocks is not None:
            state['time']=clocks[i]
            state['native_dt']=clocks[i]-clocks[i-1] if i else .005
        writer.append(state,raw)
    writer.states.write(b'{"incomplete_tail":');writer.states.flush()
    writer.states.close();writer.raw.close();writer.checkpoints.close()
    # A real tiny process supplies an exit receipt, but it is NOT a solver.
    from clothbenchagent.process_receipt import run_process
    process=run_process(['/usr/bin/python3','-c','raise SystemExit(7)'],native,{'PATH':'/usr/bin:/bin'},5,native)
    immutable_json(job/'job_result.json',dict(status=status,scene_accepted=False,
        native=dict(status='MISSING_NATIVE_TERMINAL'),native_process=dict(process=process)))
    monkeypatch.setattr('clothbenchagent.native_workspace.verify_registration',lambda cfg:None)
    monkeypatch.setattr('clothbenchagent.python_runtime.verified_readiness',lambda *a:dict(status='READY'))
    w=SimpleNamespace(root=root,owner=owner,authority=authority,verify=lambda:None,limits={'max_work_bytes':1024**2})
    return w,job


@pytest.mark.parametrize('status',['PROCESS_FAILED','CANCELLED','SUPERVISOR_ERROR','SUPERVISOR_INTERRUPTED'])
def test_failed_run_prefix_is_explicit_readonly_and_never_formal_acceptance(tmp_path,monkeypatch,status):
    w,job=fixture(tmp_path,monkeypatch,status)
    with pytest.raises(ValueError):list(observations(w,job.name))
    r=export_observations(w,job.name,frames=[0,2],diagnostic_prefix=True)
    assert r['source_states']==3 and r['source_coverage']['completed_steps']==2
    assert r['source_coverage']['uncommitted_tail_bytes']['states.jsonl']>0
    assert r['candidate_status']==status and r['diagnostic_only'] and not r['scene_accepted']
    assert [s['sequence'] for s in lines(w.root/r['files'][0])]==[0,2]
    assert export_observations(w,job.name,frames=[0,2],diagnostic_prefix=True)==r
    with pytest.raises(ValueError):export_observations(w,job.name,frames=[3],diagnostic_prefix=True)
    with pytest.raises(ValueError):list(observations(w,job.name))


@pytest.mark.parametrize('fault',['config','ready','head','raw','process','authority','runtime_ready'])
def test_prefix_requires_actual_owner_job_worker_and_exit_provenance(tmp_path,monkeypatch,fault):
    w,job=fixture(tmp_path,monkeypatch)
    if fault=='config':
        p=job/'native_config.json';v=load(p);v['identity']['run_id']='job_0099';p.write_text(json.dumps(v))
    elif fault=='authority':w.authority['changed']=True
    elif fault=='runtime_ready':monkeypatch.setattr('clothbenchagent.python_runtime.verified_readiness',lambda *a:dict(status='ERROR'))
    else:
        names=dict(ready='worker_ready.json',head=HEAD,raw='raw_states.jsonl',process='process_result.json')
        (job/'native'/names[fault]).write_text('{}')
    with pytest.raises((ValueError,KeyError,OSError)):export_observations(w,job.name,frames=[1],diagnostic_prefix=True)
    assert not list((w.root/'evidence').iterdir())


def test_diagnostic_metrics_disclose_prefix_coverage_and_do_not_replace_full_result(tmp_path,monkeypatch):
    from clothbenchagent.workspace_diagnostics import diagnose
    from clothbenchagent.cipc_diagnostic_adapter import CipcDiagnostics
    w,job=fixture(tmp_path,monkeypatch)
    monkeypatch.setattr('clothbenchagent.workspace_diagnostics.adapter_for',lambda cfg:CipcDiagnostics())
    r=diagnose(w,job.name,diagnostic_prefix=True)
    assert r['states']==3 and r['last']['step']==2 and r['diagnostic_only']
    assert r['source_coverage']['whole_task_verified'] is False
    assert diagnose(w,job.name,diagnostic_prefix=True)==r
    with pytest.raises(ValueError):diagnose(w,job.name)
    assert not (w.owner/'diagnostics'/job.name).exists()


def test_prefix_export_quota_failure_leaves_no_partial_evidence_or_hidden_cache(tmp_path,monkeypatch):
    w,job=fixture(tmp_path,monkeypatch);w.limits['max_work_bytes']=100
    with pytest.raises(ValueError,match='grant exceeded'):export_observations(w,job.name,frames=[1],diagnostic_prefix=True)
    assert not list(w.owner.glob('selected_export_*')) and not list((w.root/'evidence').iterdir())
