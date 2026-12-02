"""Real native/check/render transport fixture, EXTERNAL authored, no model."""
import os
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json,digest,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_workspace import stop_recorded
from clothbenchagent.workspace_postprocess import run,deliver


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1' or os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',
    reason='opt-in actual IPC, isolated check, Blender interruption/recovery; not autonomous')
def test_real_render_interruption_recovers_without_repeating_native_simulation(tmp_path):
    root=tmp_path/'trial';root.mkdir()
    req=dict(schema_version='workspace-shell-requirements-v1',geometry=dict(size=[.3,.2],segments=[4,3],center=[0,.8,0]),
        mode='free_dynamics',dt=.005,steps=3,duration=.015,gravity=[0.,-3.,0.],collision=False,
        material=dict(density=500.,youngs_modulus=20000.,poisson_ratio=.25,thickness=.001),
        native_parameters={},stationary_tolerance_m=1e-8)
    w=create(root/'workspace','External native-to-delivery regression fixture; not natural language authoring.',native=NATIVE)
    (w.work/'mesh.obj').write_text(mesh_text());(w.work/'driver.py').write_text(DRIVER)
    job=w.start_job(['python3','driver.py'],30,native_assets=['work/mesh.obj'])['job']
    deadline=time.monotonic()+50
    while time.monotonic()<deadline:
        row=w.poll(job,0)
        if row['status']!='RUNNING':break
        time.sleep(.05)
    assert row['result']['status']=='COMPLETE',row
    native_receipt=w.owner/'jobs'/job/'job_result.json';before=file_digest(native_receipt)
    result=run(w,'check',job,req)
    assert result['status']=='SERVICE_COMPLETE',result
    assert load(w.owner/'scene_checks'/job/'scene_check.json')['status']=='TARGET_BINDING_VERIFIED'
    actual=dict(status='TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED',selected_job=job,requirements_digest=digest(req),
        workflow_class='external_owner_transport_fixture',internal_task_complete=False,scene_accepted=False)
    immutable_json(w.owner/'scene_result.json',actual);immutable_json(root/'requirements.json',req)
    immutable_json(root/'result.json',dict(actual,workspace_result_sha256=file_digest(w.owner/'scene_result.json')))
    immutable_json(root/'request.json',dict(origin='external_transport_fixture',autonomous_trial=False))
    first=run(w,'delivery',job,req,root,wait=False,seconds=120)
    attempt=w.owner/'postprocess'/first['service']/first['attempt'];injected=False
    deadline=time.monotonic()+130
    while time.monotonic()<deadline:
        if (attempt/'result.json').exists():break
        if (attempt/'payload/frame_0000.png').exists():
            stop_recorded(attempt/'process');injected=True;break
        time.sleep(.02)
    assert injected,'Renderer did not reach the injection point; inspect retained service logs'
    failed=run(w,'delivery',job,req,root)
    assert failed['status']=='SERVICE_FAILED',failed
    assert not (root/'delivery').exists() and not (root/'delivery_result.json').exists()
    assert (attempt/'payload/frame_0000.png').exists()
    recovered=deliver(root,retry=True,seconds=120)
    assert recovered['status']=='SERVICE_COMPLETE',recovered
    from tools.deliver_natural_scene import verify_delivery
    verified=verify_delivery(root)
    assert verified['native_frames']==4 and [r['step'] for r in verified['images']]==[0,1,2,3]
    assert '不作为内部 Agent 自主成功证明' in verified['acceptance_notice']
    assert (root/'delivery/index.html').is_file() and (root/'delivery/original.mp4').is_file()
    assert deliver(root)==recovered
    assert len(w.jobs())==1 and file_digest(native_receipt)==before
    assert not list((w.owner/'tools').iterdir())


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1' or os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',
    reason='opt-in actual IPC, killed check worker, scene continuation and Blender; not autonomous')
def test_real_check_interruption_resumes_scene_and_delivery_without_new_simulation(tmp_path):
    from tests.test_workflow_mainline import intent,propose
    from clothbenchagent.workspace_scene_recovery import checkpoint,continue_scene,resolve
    from clothbenchagent.workspace_finalization import close_report
    from clothbenchagent.workflow_state import state
    root=tmp_path/'trial';root.mkdir()
    req=dict(schema_version='workspace-shell-requirements-v1',geometry=dict(size=[.3,.2],segments=[4,3],center=[0,.8,0]),
        mode='free_dynamics',dt=.005,steps=3,duration=.015,gravity=[0.,-3.,0.],collision=False,
        material=dict(density=500.,youngs_modulus=20000.,poisson_ratio=.25,thickness=.001),
        native_parameters={},stationary_tolerance_m=1e-8)
    # No author and no source/task auto-check: this fixture explicitly starts
    # the independent checker to inject a real worker interruption.
    w=create(root/'workspace','External check-continuation transport fixture; not autonomous.',native=NATIVE,mainline=True)
    propose(w,intent('target','READY'))
    (w.work/'mesh.obj').write_text(mesh_text());(w.work/'driver.py').write_text(DRIVER)
    job=w.start_job(['python3','driver.py'],30,native_assets=['work/mesh.obj'])['job']
    deadline=time.monotonic()+50
    while time.monotonic()<deadline:
        row=w.poll(job,0)
        if row['status']!='RUNNING':break
        time.sleep(.05)
    assert row['result']['status']=='COMPLETE',row
    receipt=w.owner/'jobs'/job/'job_result.json';before=file_digest(receipt)
    first=run(w,'check',job,req,wait=False,seconds=30)
    attempt=w.owner/'postprocess'/first['service']/first['attempt'];injected=False
    deadline=time.monotonic()+35
    while time.monotonic()<deadline:
        if (attempt/'result.json').exists():break
        if (attempt/'process/process_identity.json').exists():
            stop_recorded(attempt/'process');injected=True;break
        time.sleep(.005)
    assert injected,'Checker finished before injection; retained attempt is not an injected failure'
    failed=run(w,'check',job,req)
    assert failed['status']=='SERVICE_FAILED',failed
    assert not (w.owner/'scene_checks'/job/'scene_check.json').exists()
    actual=dict(status='STOPPED',error='ServiceUnavailable: actual injected checker termination',
        requirements_digest=digest(req),workflow_class='external_owner_transport_fixture',
        internal_task_complete=False,usage=None,usage_complete=False,unknown_token_reserve=0,
        postprocess_checkpoint=checkpoint(w,req,job,failed,True),scene_accepted=False,physics_certified=False)
    immutable_json(w.owner/'scene_result.json',actual);immutable_json(root/'requirements.json',req)
    immutable_json(root/'result.json',dict(actual,workspace_result_sha256=file_digest(w.owner/'scene_result.json')))
    immutable_json(root/'request.json',dict(origin='external_transport_fixture',autonomous_trial=False))
    old={p:file_digest(p) for p in (root/'result.json',w.owner/'scene_result.json',attempt/'result.json',receipt)}
    with w.lock():assert close_report(w,True)['stage']=='PAUSED'
    recovered=continue_scene(root,retry=True,seconds=120)
    assert recovered['status']=='SCENE_RECOVERY_COMPLETE',recovered
    assert recovered['scene_status']=='TARGET_EXECUTED_AGENT_HANDOFF_INCOMPLETE'
    assert recovered['completion']['stage']=='CLOSED'
    assert recovered['completion']['unmet_obligations']==['agent_handoff']
    assert state(w)['completion']['scene_recovery_sha256']==file_digest(w.owner/'scene_recovery.json')
    from tools.deliver_natural_scene import verify_delivery
    verified=verify_delivery(root)
    assert verified['native_frames']==4 and [r['step'] for r in verified['images']]==[0,1,2,3]
    assert '原始 STOPPED 记录保留' in verified['acceptance_notice']
    assert '不作为内部 Agent 自主成功证明' in verified['acceptance_notice']
    assert str(w.owner/'scene_recovery.json') in verified['source']['bindings']
    assert resolve(w)[0]['original_stop']['status']=='STOPPED'
    assert continue_scene(root)==recovered
    assert all(file_digest(p)==sha for p,sha in old.items()) and file_digest(receipt)==before
    assert len(w.jobs())==1 and not list((w.owner/'tools').iterdir())
    assert len(list((w.owner/'postprocess'/('check_'+job)).glob('attempt_*')))==2
    assert len(list((w.owner/'postprocess'/('delivery_'+job)).glob('attempt_*')))==1
