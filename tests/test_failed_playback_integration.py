"""Actual IPC failures and Blender playback, EXTERNAL fixtures, no model calls."""
import os
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_workspace import stop_recorded,observations
from clothbenchagent.native_state_journal import HEAD
from clothbenchagent.workspace_postprocess import failure_playback,failed_target_playback
from clothbenchagent.workspace_failure_playback import verify


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1' or os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',
    reason='opt-in actual solver failure and diagnostic encoder; externally authored, not autonomous')
@pytest.mark.parametrize('fault',['client_exit','worker_kill','cancel'])
def test_real_failed_prefix_video_and_retry_never_restart_or_promote_native_job(tmp_path,fault):
    root=tmp_path/'trial';root.mkdir()
    w=create(root/'workspace','EXTERNAL regression: two real steps then injected failure. Not an Agent trial.',native=NATIVE)
    (w.work/'mesh.obj').write_text(mesh_text())
    program=DRIVER.replace('range(3)','range(2)')
    if fault=='client_exit':program+='    import os\n    os._exit(7)\n'
    else:program+='    import time\n    while True:\n        client.status()\n        time.sleep(.05)\n'
    (w.work/'driver.py').write_text(program)
    job=w.start_job(['python3','driver.py'],30,native_assets=['work/mesh.obj'])['job']
    folder=w.owner/'jobs'/job;native=folder/'native';injected=fault=='client_exit'
    deadline=time.monotonic()+50
    try:
        while time.monotonic()<deadline:
            state=w.poll(job,0)
            if state['status']!='RUNNING':break
            if not injected and (native/HEAD).exists() and load(native/HEAD)['state_count']==3:
                if fault=='worker_kill':stop_recorded(native)
                else:
                    from clothbenchagent.workspace_progress import request_cancel
                    request_cancel(w,job,'EXTERNAL cancellation fixture after two real steps')
                injected=True
            time.sleep(.05)
        assert injected and state['status']=='FINISHED',state
        assert state['result']['status']==('CANCELLED' if fault=='cancel' else 'PROCESS_FAILED'),state
        original=dict(status='STOPPED',selected_job=job,scene_accepted=False,physics_certified=False,
            workflow_class='external_failure_transport_fixture',autonomous_trial=False)
        immutable_json(root/'result.json',original);immutable_json(w.owner/'scene_result.json',original)
        preserved=[root/'result.json',w.owner/'scene_result.json']+[p for p in folder.rglob('*') if p.is_file()]
        before={p:file_digest(p) for p in preserved}
        destination=w.owner/'failure_playbacks'/job
        if fault=='client_exit':
            # Kill this renderer only, after actual PNG output. Retry must not
            # relaunch either author or native simulation.
            first=failure_playback(w,job,wait=False,seconds=120)
            attempt=w.owner/'postprocess'/first['service']/first['attempt'];killed=False
            deadline=time.monotonic()+130
            while time.monotonic()<deadline:
                if (attempt/'result.json').exists():break
                if (attempt/'payload/frame_0000.png').exists():
                    stop_recorded(attempt/'process');killed=True;break
                time.sleep(.01)
            assert killed,'Renderer missed the injection point; this is not a successful fault test'
            failed=failure_playback(w,job)
            assert failed['status']=='SERVICE_FAILED',failed
            assert not destination.exists() and (attempt/'payload/frame_0000.png').exists()
            outcome=failure_playback(w,job,retry=True,seconds=120)
        else:outcome=failed_target_playback(w,seconds=120)
        assert outcome['status']=='SERVICE_COMPLETE',outcome
        rendered=verify(w,job,destination)
        assert rendered['native_frames']==3 and rendered['physical_duration_s']==pytest.approx(.01)
        assert [r['step'] for r in rendered['images']]==[0,1,2]
        assert rendered['source']['diagnostic_report']['failure_time_s'] is None
        assert all('INCOMPLETE / DIAGNOSTIC ONLY' in r['diagnostic_banner'] for r in rendered['images'])
        assert (destination/'original.mp4').stat().st_size>1000 and (destination/'index.html').is_file()
        assert outcome['diagnostic_playback']['whole_task_verified'] is False
        assert failure_playback(w,job)==outcome
        assert len(w.jobs())==1 and not list((w.owner/'tools').iterdir())
        assert all(file_digest(p)==sha for p,sha in before.items())
        assert not (root/'delivery_result.json').exists() and not (root/'delivery').exists()
        assert not (w.owner/'scene_recovery.json').exists()
        assert not (w.owner/'scene_checks'/job).exists()
        assert len(list((w.owner/'postprocess'/('diagnostic_'+job)).glob('attempt_*')))==(2 if fault=='client_exit' else 1)
        with pytest.raises(ValueError):list(observations(w,job))
    finally:
        if not (folder/'job_result.json').exists():
            stop_recorded(native);stop_recorded(folder/'process')


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1' or os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',
    reason='actual sewn-shell phases and diagnostic video; tiny external interface fixture, not a wearable scene')
def test_real_garment_failure_preserves_initialization_static_and_motion_in_video(tmp_path):
    from tests.test_workspace_garments import NATIVE as garment_native
    w=create(tmp_path/'garment','External two-paper-triangle phase transport fixture, NOT an autonomous garment.',
        native=dict(garment_native,limits=dict(max_steps=6)))
    vertices=[[-.2,1,0],[0,1,0],[0,1,.2],[.002,1,0],[.2,1,0],[.002,1,.2]]
    lines=['v '+' '.join(map(str,p)) for p in vertices]+['vt %g %g'%(p[0],p[2]) for p in vertices]
    lines+=['f 1/1 2/2 3/3','f 4/4 5/5 6/6','stitch 1 3 5 0','stitch 2 3 5 1']
    (w.work/'paper.obj').write_text('\n'.join(lines)+'\n')
    (w.work/'body.obj').write_text('v 2 0 0\nv 2.2 0 0\nv 2 0 .2\nf 1 2 3\n')
    (w.work/'pose.obj').write_text('v 2 .002 0\nv 2.2 .002 0\nv 2 .002 .2\nf 1 2 3\n')
    (w.work/'driver.py').write_text('''from native_client import Client
with Client() as c:
    v=lambda *x:c.vector('JGSL.Vector3d',*x)
    s=c.create('Drivers.FEMDiscreteShellBase','double',3)
    s.dt=s.frame_dt=.01;s.gravity=v(0,0,0);s.withCollision=True;s.mu=.1;s.k_stitch=1
    s.add_garment_3D(c.asset('work/paper.obj'),v(0,0,0),v(1,1,1),v(0,0,0),v(1,0,0),0)
    s.add_mannequin(c.asset('work/body.obj'),v(0,0,0),v(1,1,1),v(0,0,0),v(1,0,0),0)
    s.initialize(500,20000,.25,.001,0)
    s.initialize_garment();s.initialize_OIPC(.001,0)
    s.kappa_s=c.vector('JGSL.Vector2d',1000,0);s.s=c.vector('JGSL.Vector2d',1.05,0)
    s.advance_one_time_step(.01);s.advance_one_time_step(.01)
    s.begin_phase('static');s.advance_one_time_step(.01);s.advance_one_time_step(.01)
    s.begin_phase('motion')
    s.load_body_targets('work/body.obj',c.asset('work/pose.obj'),v(0,0,0))
    s.advance_one_time_step(.01)
    import os
    os._exit(7)
''')
    job=w.start_job(['python3','driver.py'],60,native_assets=['work/paper.obj','work/body.obj'],
        auxiliary_assets=['work/pose.obj'])['job']
    folder=w.owner/'jobs'/job
    try:
        deadline=time.monotonic()+80
        while time.monotonic()<deadline:
            state=w.poll(job,0)
            if state['status']!='RUNNING':break
            time.sleep(.05)
        assert state['status']=='FINISHED' and state['result']['status']=='PROCESS_FAILED',state
        before=file_digest(folder/'job_result.json')
        result=failure_playback(w,job,seconds=120)
        assert result['status']=='SERVICE_COMPLETE',result
        rendered=verify(w,job,w.owner/'failure_playbacks'/job)
        info=rendered['source'];phases=info['diagnostic_report']['phase_observations']
        assert info['native_phases']==['initialization']*3+['static']*2+['motion']
        assert [r['completed_steps'] for r in phases]==[2,2,1]
        assert [r['observed_duration_s'] for r in phases]==pytest.approx([.02,.02,.01])
        assert rendered['native_frames']==6 and rendered['physical_duration_s']==pytest.approx(.05)
        assert len(info['display_specs'])==2 and rendered['whole_task_verified'] is False
        assert file_digest(folder/'job_result.json')==before and len(w.jobs())==1
        assert not list((w.owner/'tools').iterdir())
    finally:
        if not (folder/'job_result.json').exists():
            stop_recorded(folder/'native');stop_recorded(folder/'process')
