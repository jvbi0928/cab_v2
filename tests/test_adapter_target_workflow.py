"""Synthetic control-flow tests, NOT autonomous/native simulation evidence."""
import copy
import json
import os
from pathlib import Path
import socket
from types import SimpleNamespace

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_environment import workspace
from tests.test_repository_adapter_protocol import executable,task
from tests.test_workspace_revision import parent
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.repository_adapter_bundle import submit
from clothbenchagent.repository_adapter_runtime import SessionBroker,freeze_inputs
from clothbenchagent import adapter_target as target


def requirement():
    return dict(schema_version='workspace-shell-requirements-v2',geometry=dict(shape='rectangle'),
        initial_velocity=[0,0,0],mode='dynamic_constraint',collision=True,dt=.01,steps=4)


def test_self_collision_cannot_be_omitted_from_task_coverage():
    from clothbenchagent.cipc_adapter_target import coverage
    req=requirement()
    assert 'oipc_shell_self_collision' in coverage(req)['capabilities']
    req['collision']=False
    assert 'oipc_shell_self_collision' not in coverage(req)['capabilities']
    req['schema_version']='workspace-garment-requirements-v2'
    with pytest.raises(ValueError,match='COVERAGE_GAP'):coverage(req)


@pytest.mark.parametrize('formats',[{},dict(x='unknown'),dict(x='cipc-shell-readback-v1',y='unknown')])
def test_unknown_validation_formats_have_no_silent_solver_fallback(formats):
    from clothbenchagent.adapter_validation_registry import provider
    with pytest.raises(ValueError,match='VALIDATION_CAPABILITY_GAP'):
        provider(dict(execution=dict(observations=formats)))


def test_admission_uses_independent_requirements_not_owner_subset(tmp_path,monkeypatch):
    from clothbenchagent import adapter_reference_validation,repository_onboarding
    from clothbenchagent.adapter_observation_validation import FORMAT
    manifest=dict(environment_identity='env',execution=dict(observations={'native':FORMAT}))
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *a:dict(manifest=manifest))
    received=[]
    def trial(*args):
        received.extend(args[5]);raise ValueError('not qualified')
    monkeypatch.setattr(repository_onboarding,'require_trial',trial)
    selection=dict(registry='fixture',profile_id='fixture',version='1',roots={},activity_id='fixture',workspace='fixture',job='fixture')
    with pytest.raises(ValueError,match='not qualified'):
        target.admission(selection,'Original NL',requirement(),dict(identity='env'))
    assert 'oipc_shell_self_collision' in received


class ToyInspector:
    """Arithmetic test double only, not registered in the production registry."""
    reject=False
    def __init__(self,*args):self.count=0
    def consume(self,row):
        if row['seq']!=self.count:raise ValueError('toy sequence changed')
        self.count+=1
        return dict(sequence=row['seq'],time=row['reported_time']),dict(toy=row['seq']),dict(toy_metric=row['seq'])
    def summary(self,n):
        bad=self.reject or self.count!=n
        return dict(status='BINDING_REJECTED' if bad else 'TARGET_BINDING_VERIFIED',issues=['toy failure'] if bad else [],
            diagnostic_status='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',scene_accepted=False)


def gate_fixture(tmp_path,monkeypatch,reject=False):
    w=workspace(tmp_path);manifest=executable(w);key=submit(w,manifest)['bundle_digest']
    req=dict(dt=.01,steps=4);immutable_json(w.root/'source/task/requirements.json',req)
    coverage=dict(capabilities=['toy'])
    monkeypatch.setattr(target,'target_provider',lambda _:SimpleNamespace(Inspector=ToyInspector,coverage=lambda r:coverage))
    monkeypatch.setattr(ToyInspector,'reject',reject)
    w.authority['adapter_target']=dict(bundle_digest=key,requirements_digest=digest(req),coverage=coverage)
    # Owner-test authority only. Rebind receipt to the synthetic authority;
    # never overwrite a real run or register the arithmetic provider.
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    receipt=w.owner/'adapter_candidates'/key/'receipt.json';r=load(receipt);r['authority_digest']=digest(w.authority);receipt.write_text(json.dumps(r))
    value=dict(bundle_digest=key,task=task(w),step_sizes=[.01]*4)
    folder=w.owner/'jobs/job_0001';folder.mkdir();(folder/'results').mkdir()
    frozen=freeze_inputs(w,folder,value['task'])
    spec=dict(kind='adapter_target',adapter_target=value,authority_digest=digest(w.authority),
        short_run=dict(plan=dict(count=2),candidate_number=1),mainline=dict(role='target'))
    immutable_json(folder/'spec.json',spec);(folder/'candidate_sources.zip').write_bytes(b'toy archive')
    gate=target.TargetGate(w,folder,spec,manifest,frozen)
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    broker=SessionBroker(w,folder,frozen,value['step_sizes'],listener,boundary=gate.consume)
    (folder/'results/state.obj').write_bytes((w.work/'sheet.obj').read_bytes())
    return w,folder,gate,broker,listener


def answer(broker,index):
    broker._response(dict(seq=index,ok=True,result=dict(time=index*.01,
        objects=dict(fabric=dict(path='state.obj',format='obj-tri-v1')))))


def test_short_freeze_continues_one_broker_and_recheck_never_launches(tmp_path,monkeypatch):
    w,folder,gate,b,s=gate_fixture(tmp_path,monkeypatch)
    try:
        for i in range(5):answer(b,i)
        b._response(dict(seq=5,ok=True,result={}))
        result=gate.finish(dict(returncode=0),True,None,{})
        immutable_json(folder/'job_result.json',result)
        assert b.commands[0]['op']=='initialize' and [c['op'] for c in b.commands].count('initialize')==1
        assert target.verify_freeze(w,folder.name)['prefix_states']==3
        assert len(list(target.observations(w,folder.name)))==5
        report=target.check_job(w,dict(dt=.01,steps=4),folder.name,tmp_path/'check')
        assert report['status']=='TARGET_BINDING_VERIFIED' and not report['scene_accepted']
        # Read-only repeat checks cannot rerun or add a simulation job.
        target.check_job(w,dict(dt=.01,steps=4),folder.name,tmp_path/'check_again')
        assert len(w.jobs())==1
        # Later candidate edits cannot invalidate frozen historical inputs.
        (w.work/'sheet.obj').write_text('next repair, unrelated mutable bytes')
        assert len(list(target.observations(w,folder.name)))==5
    finally:gate.close();s.close()


def test_negative_short_check_prevents_later_commands_and_retains_prefix(tmp_path,monkeypatch):
    w,folder,gate,b,s=gate_fixture(tmp_path,monkeypatch,reject=True)
    try:
        answer(b,0);answer(b,1)
        with pytest.raises(ValueError,match='no long-run command'):answer(b,2)
        assert b.index==3 and not (folder/'short_gate/frozen_candidate.json').exists()
        assert load(folder/'short_gate/decision.json')['status']=='SHORT_CHECK_REJECTED'
        result=gate.finish(dict(returncode=1),False,'short rejected',{})
        immutable_json(folder/'job_result.json',result)
        assert result['status']=='PROCESS_FAILED' and len(list((folder/'snapshots').glob('*.json')))==3
        assert len(list(target.observations(w,folder.name,diagnostic_prefix=True)))==3
        with pytest.raises((ValueError,OSError)):list(target.observations(w,folder.name))
    finally:gate.close();s.close()


def test_poll_exposes_adapter_progress_without_claiming_worker_provenance(tmp_path,monkeypatch):
    w,folder,gate,b,s=gate_fixture(tmp_path,monkeypatch)
    try:
        answer(b,0);answer(b,1)
        result=w.poll(folder.name,0)
        assert result['status']=='RUNNING'
        assert result['native_progress']['sequence']==1
        assert result['native_progress']['physical_time_s']==.01
        assert result['native_progress']['physics_verdict'] is None
        assert 'qualified_candidate_reader_not_unforgeable_native_channel' in result['evidence']
    finally:gate.close();s.close()


@pytest.mark.parametrize('fault',['frozen_asset','configuration','normalized','short_prefix','short_report','raw_export','missing_state','time'])
def test_tampered_evidence_never_becomes_target_success(tmp_path,monkeypatch,fault):
    w,folder,gate,b,s=gate_fixture(tmp_path,monkeypatch)
    try:
        for i in range(5):answer(b,i)
        immutable_json(folder/'job_result.json',gate.finish(dict(returncode=0),True,None,{}))
        if fault=='frozen_asset':(folder/'inputs/assets/sheet.obj').write_text('changed')
        if fault=='configuration':(folder/'inputs/task.json').write_text('{}')
        if fault in ('normalized','short_prefix','missing_state','time'):
            path=folder/'adapter/states.jsonl';path.write_text('changed')
        if fault=='short_report':(folder/'short_gate/report.json').write_text('{}')
        if fault=='raw_export':(folder/'snapshots/0001/fabric.obj').write_text('changed')
        with pytest.raises((ValueError,OSError,KeyError)):list(target.observations(w,folder.name))
    finally:gate.close();s.close()


def test_wrong_target_schedule_or_adapter_cannot_use_trial_authority(tmp_path,monkeypatch):
    w,folder,gate,b,s=gate_fixture(tmp_path,monkeypatch)
    try:
        value=copy.deepcopy(load(folder/'spec.json')['adapter_target'])
        value['step_sizes']=[.01]*2
        with pytest.raises(ValueError,match='complete independently'):target.validate(w,value)
        value['bundle_digest']='0'*64
        with pytest.raises(ValueError,match='cannot replace'):target.validate(w,value)
    finally:gate.close();s.close()


def test_additive_handoff_preserves_costs_and_cannot_branch(tmp_path,monkeypatch):
    from clothbenchagent.repository_target_handoff import reserve
    from clothbenchagent import adapter_reference_validation
    w=parent(tmp_path);original=file_digest(w.owner/'model_config.json')
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *a:{})
    selection=dict(workspace=str(w.root),job='fixture')
    extension=dict(additional_tokens=2000,additional_tool_calls=10,reason='Synthetic owner grant')
    row=reserve(selection,tmp_path/'target',extension,parser_tokens=1000)
    assert row['inherited_accounting']['usage']['total_tokens']==320
    assert row['inherited_accounting']['unknown_token_reserve']==680
    assert row['cumulative_token_ceiling']==12000 and row['target_token_ceiling']==11000
    assert file_digest(w.owner/'model_config.json')==original
    with pytest.raises(ValueError,match='already handed off'):reserve(selection,tmp_path/'branch',extension,parser_tokens=1000)


def test_exhausted_budget_blocks_before_target_directory_or_claim(tmp_path,monkeypatch):
    from clothbenchagent.repository_target_handoff import reserve
    from clothbenchagent import adapter_reference_validation
    w=parent(tmp_path);monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *a:{})
    out=tmp_path/'target'
    with pytest.raises(ValueError,match='shared token balance'):
        reserve(dict(workspace=str(w.root),job='fixture'),out,
            dict(additional_tokens=0,additional_tool_calls=0,reason='No new grant'),parser_tokens=9500)
    assert not out.exists() and not (w.owner/'revision_successor.json').exists()


def test_public_entry_selects_adapter_path_before_legacy_native_registration(tmp_path,monkeypatch,capsys):
    from tools import run_workspace_scene
    from clothbenchagent import repository_target_handoff,cipc_solver_policy
    monkeypatch.setattr(repository_target_handoff,'run_public',lambda a:dict(status='PREPARED_NO_MODEL_OR_SIMULATION'))
    def forbidden(*a,**k):raise AssertionError('must not select legacy native port')
    monkeypatch.setattr(cipc_solver_policy,'runtime_installation',forbidden)
    code=run_workspace_scene.main(['--text',str(tmp_path/'nl.txt'),'--output',str(tmp_path/'out'),
        '--adapter-selection',str(tmp_path/'selection.json'),'--prepare-only'])
    assert code==0


def test_shared_postprocess_recognizes_adapter_target_without_relaunch(tmp_path,monkeypatch):
    from clothbenchagent import workflow_scheduler,workflow_state,workspace_short_run,workspace_postprocess,workspace_scene,workspace_evidence
    w=workspace(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='adapter_target',mainline=dict(role='target'),short_run={'toy':True}))
    immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    immutable_json(w.root/'source/task/requirements.json',dict(toy=True))
    monkeypatch.setattr(workflow_state,'enabled',lambda w:True)
    monkeypatch.setattr(workspace_short_run,'feedback',lambda *a:dict(status='SHORT_PASSED_CONTINUE_SAME_STATE'))
    monkeypatch.setattr(workspace_postprocess,'enabled',lambda w:True)
    calls=[]
    def run(*a,**k):calls.append((a,k));return dict(status='SERVICE_COMPLETE',service='fixture')
    monkeypatch.setattr(workspace_postprocess,'run',run)
    monkeypatch.setattr(workspace_scene,'retained_check',lambda *a:None)
    monkeypatch.setattr(workspace_evidence,'check_feedback',lambda *a:dict(status='TARGET_BINDING_VERIFIED'))
    result=workflow_scheduler.settled_checks(w,folder.name)
    assert result['service_state']=='SERVICE_COMPLETE' and calls[0][0][1]=='check'
    assert len(w.jobs())==1


@pytest.mark.skipif(os.environ.get('CBA_RUN_UPSTREAM_ENV_TESTS')!='1',reason='read-only archived official-state integration opt-in')
def test_provider_reads_real_archived_native_prefix_and_rejects_changed_clock(tmp_path):
    """Previously run base data, NOT a new target or new autonomous execution."""
    from clothbenchagent.adapter_reference_validation import archived_probe
    from clothbenchagent.cipc_adapter_target import Inspector
    root=Path(__file__).resolve().parents[1]/'output/repository_onboarding_20261121_base_validation_v1/base/hinged_grid/candidate'
    probe=archived_probe(root,'job_0001');folder=root/'owner/jobs/job_0001'
    frozen=load(folder/'inputs/task.json');c=frozen['configuration']
    req=dict(schema_version='workspace-shell-requirements-v1',geometry=dict(shape='rectangle',size=[.27,.19],
        segments=[2,2],center=[.005,.81,.165]),mode='dynamic_constraint',initial_velocity=[0,0,0],
        fixed_regions=[dict(minimum=[0,0],maximum=[0,0]),dict(minimum=[1,0],maximum=[1,0])],
        gravity=c['gravity_m_per_s2'],collision=True,dt=.005,steps=3,stationary_tolerance_m=1e-8,geometry_tolerance_m=1e-6,
        material=dict(density=245.,youngs_modulus=72000.,poisson_ratio=.27,thickness=.00032,bending_multiplier=1.3,strain_limit=1.052),
        native_parameters=dict(mu=.08,offset=0.,dhat2=.00032**2,kappa_s=[333.,0.]))
    immutable_json(tmp_path/'source/task/requirements.json',req)
    spec=dict(adapter_target=dict(step_sizes=[.005]*3))
    inspector=Inspector(SimpleNamespace(root=tmp_path),folder,spec,probe['manifest'],frozen)
    for row in probe['rows'][:2]:inspector.consume(row)
    assert inspector.summary(2)['status']=='TARGET_BINDING_VERIFIED'
    inspector.consume(probe['rows'][2])
    assert inspector.summary(3)['status']=='BINDING_REJECTED'


def test_qualified_target_briefing_does_not_send_agent_back_to_onboarding(tmp_path,monkeypatch):
    from clothbenchagent.workspace_native_api import contract
    from clothbenchagent.workspace_tool_contract import help_for
    from tests.test_repository_knowledge_transfer import qualified_fixture
    w,_=qualified_fixture(tmp_path)
    api=contract(w)
    assert api['status']=='QUALIFIED_ADAPTER_TARGET_INTERFACE' and api['api']['execute']=='adapter_exec'
    info=help_for(w,'adapter_exec')
    assert info['configuration_schema']=='source/qualified_adapter/configuration.schema.json'
    assert 'manifest' not in info['admission']


def test_target_child_installs_only_exact_adapter_not_prior_assets(tmp_path,monkeypatch):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent import adapter_reference_validation
    from clothbenchagent.repository_adapter_bundle import retained
    from clothbenchagent.repository_target_handoff import ENV_FIELDS
    w=workspace(tmp_path);manifest=executable(w);key=submit(w,manifest)['bundle_digest'];task(w)
    req=requirement();source=tmp_path/'requirements';source.mkdir();immutable_json(source/'requirements.json',req)
    selection=dict(workspace=str(w.root),job='synthetic_probe')
    a=dict(selection=selection,manifest=manifest,bundle_digest=key,probe_identity='synthetic',
        environment_identity=manifest['environment_identity'],coverage=dict(capabilities=['toy']),requirements_digest=digest(req))
    monkeypatch.setattr(target,'admission',lambda *args:a)
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *args:dict(identity='synthetic',manifest=manifest))
    env={k:w.authority['repository_environment'][k] for k in ENV_FIELDS}
    child=create(tmp_path/'child','Synthetic target; not a model trial',sources={'task':str(source)},
        repository_environment=env,mainline=True,short_run_admission=True,
        adapter_target=dict(selection=selection,original_request='Synthetic original NL'))
    child.verify();reused,path=retained(child,key,executable=True)
    assert reused==manifest and not list(child.work.iterdir())
    assert (path/'files/work/bridge.py').read_bytes()==(w.work/'bridge.py').read_bytes()
    assert not (path/'files/work/sheet.obj').exists()
    assert (child.root/'source/qualified_adapter/configuration.schema.json').is_file()
    assert (child.root/'source/qualified_adapter/files/work/bridge.py').read_bytes()==(w.work/'bridge.py').read_bytes()
    assert not (child.root/'source/qualified_adapter/files/work/sheet.obj').exists()
    assert child.authority['native'] is None and child.authority['short_run_policy']['maximum_repairs']==3
    from clothbenchagent.workspace_native_api import contract
    assert contract(child)['configuration_contract']['schema']==load(w.work/'config.json')


@pytest.mark.parametrize('reject',[False,True])
@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real local socket transport opt-in')
def test_socket_commands_stop_at_gate_or_continue_without_reinitialize(tmp_path,monkeypatch,reject):
    w,folder,gate,b,unused=gate_fixture(tmp_path,monkeypatch,reject)
    owner,client=socket.socketpair()
    class Listener:
        def accept(self):return owner,None
    b.listener=Listener()
    try:
        sent=[]
        for i in range(5):
            b.poll()
            command=json.loads(client.recv(65536).decode());sent.append(command['op'])
            client.sendall((json.dumps(dict(seq=i,ok=True,result=dict(time=i*.01,
                objects=dict(fabric=dict(path='state.obj',format='obj-tri-v1')))))+'\n').encode())
            if reject and i==2:
                with pytest.raises(ValueError,match='short target check rejected'):b.poll()
                client.setblocking(False)
                with pytest.raises(BlockingIOError):client.recv(65536)
                assert not (folder/'transcript/0003_request.json').exists()
                break
            b.poll()
            if i>=2:assert (folder/'short_gate/frozen_candidate.json').exists()
        assert sent==['initialize']+['advance']*(2 if reject else 4)
        assert b.connection is owner
    finally:gate.close();b.finish();client.close();unused.close()
