"""Auxiliary analysis boundaries; real fixtures are externally authored."""
import json
import os
import time
from types import SimpleNamespace

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workflow_mainline import intent, propose
from tests.test_agent_workspace import invoke
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workflow_state as flow
from clothbenchagent.workspace_scratch import start, command


ARGS=dict(job='job_0001',program='print("bounded analysis")',purpose='Check retained input coordinates',
    question='Are the declared input units consistent?',exit_condition='Return a measurement or explicit missing input',
    obligation_ids=['task:goal'],seconds=2)


def running(tmp_path,**limits):
    w=create(tmp_path/'w','Synthetic original task',mainline=True,limits=limits)
    propose(w,intent('target','READY'));binding=flow.authorize_execution(w,'native','a'*64)
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native',seconds=10))
    flow.execution_started(w,'job_0001',binding)
    return w


def launch_stub(monkeypatch):
    calls=[]
    def launch(argv,**kw):calls.append(argv);return SimpleNamespace(pid=99999999)
    monkeypatch.setattr('clothbenchagent.workspace_scratch.subprocess.Popen',launch)
    return calls


def test_auxiliary_launch_preserves_target_and_intent_and_shares_budget(tmp_path,monkeypatch):
    w=running(tmp_path);before=flow.state(w);calls=launch_stub(monkeypatch)
    ok,r=invoke(w,'analysis',op='analysis_exec',**ARGS)
    assert ok['success'] and r['job']=='job_0002' and len(calls)==1
    after=flow.state(w)
    for key in ('selected_target','active_intent','next_action','stage'):assert after[key]==before[key]
    assert after['job_roles']['job_0002']=='analysis'
    spec=load(w.owner/'jobs/job_0002/spec.json')
    assert spec['analysis_parent']=='job_0001' and spec['mainline']['obligation_ids']==ARGS['obligation_ids']
    assert spec['scratch_limits']['max_address_space_bytes']<=256*1024**2
    with pytest.raises(ValueError,match='single active'):start(w,**ARGS)
    result,_=invoke(w,'still_readonly',op='write',path='work/no.py',content='no',expected_sha256=None)
    assert not result['success']
    immutable_json(w.owner/'jobs/job_0002/job_result.json',dict(status='COMPLETE',charged_seconds=2))
    with pytest.raises(ValueError,match='identical'):start(w,**ARGS)


@pytest.mark.parametrize('change',[dict(obligation_ids=['unrelated']),dict(seconds=31),dict(purpose=''),
    dict(job='job_9999'),dict(program=''),dict(obligation_ids=[{}])])
def test_invalid_analysis_cannot_create_jobs_or_change_mainline(tmp_path,change):
    w=running(tmp_path);before=flow.state(w)
    with pytest.raises((ValueError,OSError)):start(w,**dict(ARGS,**change))
    assert len(w.jobs())==1 and flow.state(w)==before


@pytest.mark.parametrize('limits',[dict(max_jobs=1),dict(max_total_job_seconds=11)])
def test_analysis_has_no_extra_execution_budget(tmp_path,limits):
    w=running(tmp_path,**limits)
    with pytest.raises(ValueError,match='exhausted'):start(w,**ARGS)


def test_sandbox_has_no_work_owner_native_mount_or_inherited_environment(tmp_path,monkeypatch):
    w=running(tmp_path);launch_stub(monkeypatch);r=start(w,**ARGS)
    f=w.owner/'jobs'/r['job'];spec=load(f/'spec.json');cmd=command(w,f,spec)
    assert str(w.work) not in cmd and str(w.owner) not in cmd and '/work' not in cmd
    assert cmd[cmd.index('--chdir')+1]=='/scratch' and '--unshare-all' in cmd
    assert cmd[cmd.index(str(w.root/'evidence'))-1]=='--ro-bind'
    assert spec['program_sha256']==file_digest(f/'program.py')


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real native and scratch isolation, externally authored fixture')
def test_real_analysis_does_not_interrupt_native_or_change_mainline(tmp_path):
    from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
    from clothbenchagent.native_workspace import observations,stop_recorded
    from clothbenchagent.workspace_observation_query import query
    from clothbenchagent.workspace_input_snapshot import export_inputs
    from clothbenchagent.workflow_scheduler import await_job
    w=create(tmp_path/'real','EXTERNAL isolation/observation test, not an autonomous scene.',native=NATIVE,mainline=True)
    propose(w,intent('target','READY'))
    (w.work/'mesh.obj').write_text(mesh_text())
    (w.work/'driver.py').write_text('import time\ntime.sleep(5)\n'+DRIVER)
    job=w.start_job(['/usr/bin/python3','driver.py'],45,native_assets=['work/mesh.obj'])['job']
    target=w.owner/'jobs'/job;before=flow.state(w)
    try:
        snapshot=export_inputs(w,job,['work/mesh.obj']);path='/'+snapshot['files']['work/mesh.obj']['path']
        program='''import os,json
assert not os.path.exists('/work') and not os.path.exists('/owner')
assert not os.path.exists('/native_tools') and not os.environ.get('OPENAI_API_KEY')
path=PATH
assert sum(1 for line in open(path) if line.startswith('v '))==20
try:
    open(path,'w')
    raise AssertionError('writable evidence')
except OSError:
    pass
json.dump({'vertices':20,'scope':'candidate analysis'},open('summary.json','w'))
print('READ_ONLY_ANALYSIS_FINISHED')
'''.replace('PATH',repr(path))
        child=start(w,**dict(ARGS,job=job,program=program,seconds=20))['job']
        row=await_job(w,child)
        receipt=load(w.owner/'jobs'/child/'job_result.json')
        assert receipt['status']=='COMPLETE',row
        assert receipt['export_status']=='EXPORTED_CANDIDATE_ANALYSIS'
        assert flow.state(w)['selected_target']==job and flow.state(w)['active_intent']==before['active_intent']
        await_job(w,job)
        assert load(target/'job_result.json')['status']=='COMPLETE'
        states=list(observations(w,job));assert len(states)==4
        result=query(w,job,metrics=['max_speed','native:iterations'],frames=[0,3])
        assert [r['sequence'] for r in result['rows']]==[0,3] and not result['scene_accepted']
        assert flow.state(w)['selected_target']==job
    finally:
        for folder in w.jobs():
            if not (folder/'job_result.json').exists():
                stop_recorded(folder/'native');stop_recorded(folder/'process')
