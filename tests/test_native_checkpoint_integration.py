"""Opt-in real solver fault injection, externally authored, NOT model trials."""
import os
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_state_journal import HEAD
from clothbenchagent.native_workspace import observations,export_observations,stop_recorded
from clothbenchagent.workspace_diagnostics import diagnose


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real isolated native worker faults, not autonomous evidence')
@pytest.mark.parametrize('fault',['client_exit','worker_kill','cancel'])
def test_real_completed_steps_survive_worker_failure_without_full_acceptance(tmp_path,fault):
    w=create(tmp_path/'trial','EXTERNAL fault fixture, two real native steps then an injected exit.',native=NATIVE)
    (w.work/'mesh.obj').write_text(mesh_text())
    program=DRIVER.replace('range(3)','range(2)')
    if fault=='client_exit':
        # Bypass Client.__exit__, hence no complete stream manifest.
        program+='    import os\n    os._exit(7)\n'
    else:
        # No further physical steps; the owner injects a stop after publication.
        program+='    import time\n    while True:\n        client.status()\n        time.sleep(.05)\n'
    (w.work/'driver.py').write_text(program)
    job=w.start_job(['/usr/bin/python3','driver.py'],30,native_assets=['work/mesh.obj'])['job']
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
                    request_cancel(w,job,'EXTERNAL cancellation fixture after two completed steps')
                injected=True
            time.sleep(.05)
        assert injected and state['status']=='FINISHED',state
        assert state['result']['status']==('CANCELLED' if fault=='cancel' else 'PROCESS_FAILED'),state
        assert not state['result']['scene_accepted']
        assert not (native/'stream_manifest.json').exists()
        with pytest.raises(ValueError):list(observations(w,job))
        exported=export_observations(w,job,frames=[0,2],diagnostic_prefix=True,include_raw=True)
        assert exported['source_states']==3 and exported['states']==2
        coverage=exported['source_coverage']
        assert coverage['completed_steps']==2 and coverage['last_committed_time']==pytest.approx(.01)
        assert coverage['whole_task_verified'] is False
        assert coverage['native_returncode']!=0
        if fault=='worker_kill':assert coverage['native_terminal_present'] is False
        assert exported['diagnostic_only'] and not exported['scene_accepted']
        assert export_observations(w,job,frames=[0,2],diagnostic_prefix=True,include_raw=True)==exported
        result=diagnose(w,job,diagnostic_prefix=True)
        assert result['states']==3 and result['last']['step']==2
        assert result['source_coverage']==coverage and not result['scene_accepted']
        with pytest.raises(ValueError):diagnose(w,job)
        with pytest.raises(ValueError):export_observations(w,job)
    finally:
        # Cleanup only this fixture's registered process groups on assertion failure.
        if not (folder/'job_result.json').exists():
            stop_recorded(native);stop_recorded(folder/'process')
