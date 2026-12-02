"""Owner-authored protocol fixtures. These are NOT native/garment evidence."""
import copy
import os
import socket

import pytest
from clothbenchagent.adapter_schedule import Schedule,SCHEMA,validate,coverage,stage_ready
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.repository_adapter_runtime import SessionBroker,freeze_inputs
from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_environment import workspace
from tests.test_repository_adapter_protocol import task,executable


def stage(name='warmup',mode='verified_condition',lo=2,hi=4,dt=.04):
    return dict(id=name,dt=dt,min_steps=lo,max_steps=hi,completion=mode)


def plan(*stages):return dict(schema_version=SCHEMA,stages=list(stages or [stage()]))


def test_conditions_belong_to_owner_and_every_interval_counts():
    s=Schedule(plan(stage(),stage('run','count',2,2,.01)))
    s.observe(s.command())
    s.observe(s.command(),True)  # condition does not waive the minimum
    assert s.command()['arguments']['stage_step']==2
    s.observe(s.command(),True)
    assert s.command()['arguments']==dict(dt=.01,stage='run',stage_step=1)
    s.observe(s.command());s.observe(s.command())
    assert s.command()['op']=='close'
    assert s.receipt()['all_stages_completed'] and not s.receipt()['closed']
    s.observe(s.command())
    assert s.receipt()['time']==pytest.approx(.1) and s.total_steps==4
    with pytest.raises(ValueError,match='terminal'):s.command()


def test_no_readiness_or_candidate_boolean_coercion():
    s=Schedule(plan());s.observe(s.command())
    for value in (None,1,'true',{}):
        with pytest.raises(ValueError,match='boolean|fields'):s.observe(s.command(),value)
    assert s.total_steps==0
    with pytest.raises(ValueError,match='unavailable'):stage_ready(s,s.command(),None)


def test_exhaustion_retains_all_intervals_but_is_not_success():
    s=Schedule(plan(stage(lo=1,hi=2)));s.observe(s.command());s.observe(s.command(),False)
    with pytest.raises(ValueError,match='exhausted'):s.observe(s.command(),False)
    assert s.failed and s.total_steps==2 and not s.receipt()['all_stages_completed']
    assert s.receipt()['terminal_outcome']['status']=='EVIDENCE_UNAVAILABLE'
    with pytest.raises(ValueError,match='terminal'):s.command()


def test_observed_pending_exhaustion_is_bounded_completion_failure_not_crash():
    from clothbenchagent.adapter_schedule import outcome,StageTerminated
    s=Schedule(plan(stage(lo=1,hi=1)));s.observe(s.command())
    pending=outcome('PENDING','full loading not achieved',dict(full_controls=False))
    with pytest.raises(StageTerminated,match='exhausted'):s.observe(s.command(),pending)
    terminal=s.receipt()['terminal_outcome']
    assert terminal['status']=='VERIFIED_FAILURE'
    assert terminal['evidence']['condition_outcome']==pending
    assert terminal['completed_intervals']==1


def test_historical_exhaustion_replay_does_not_rewrite_receipt():
    s=Schedule(plan(stage(lo=1,hi=1)),terminal_on_exhaustion=False);s.observe(s.command())
    with pytest.raises(ValueError,match='exhausted'):s.observe(s.command(),False)
    assert 'terminal_outcome' not in s.receipt()


def test_condition_can_complete_on_last_allowed_interval():
    s=Schedule(plan(stage(lo=1,hi=2)));s.observe(s.command());s.observe(s.command(),False)
    s.observe(s.command(),True)
    assert s.command()['op']=='close' and not s.failed


@pytest.mark.parametrize('status',['VERIFIED_FAILURE','EVIDENCE_UNAVAILABLE'])
@pytest.mark.parametrize('initial',[False,True])
def test_terminal_owner_outcomes_count_completed_intervals_and_never_send_next(status,initial):
    from clothbenchagent.adapter_schedule import outcome,StageTerminated
    s=Schedule(plan())
    if not initial:s.observe(s.command())
    with pytest.raises(StageTerminated):
        s.observe(s.command(),outcome(status,'retained independent observation',dict(sequence=0 if initial else 1)))
    r=s.receipt()
    assert r['failed'] and not r['all_stages_completed']
    assert r['total_steps']==(0 if initial else 1)
    assert r['terminal_outcome']['status']==status
    with pytest.raises(ValueError,match='terminal'):s.command()


def test_ready_pending_outcomes_keep_minimum_and_legacy_boolean_replay():
    from clothbenchagent.adapter_schedule import outcome
    s=Schedule(plan());s.observe(s.command(),outcome('PENDING','initial export'))
    s.observe(s.command(),outcome('READY','minimum still applies'))
    assert s.stage_steps==1
    s.observe(s.command(),outcome('PENDING','recoverable seam closure'))
    assert s.stage_steps==2
    s.observe(s.command(),outcome('READY','observed condition'))
    assert s.command()['op']=='close'
    class Inspector:
        def stage_ready(self,*args):return False
        def stage_outcome(self,*args):return outcome('VERIFIED_FAILURE','independent failure')
    old=Schedule(plan());old.observe(old.command())
    assert stage_ready(old,old.command(),Inspector(),legacy=True) is False
    assert stage_ready(old,old.command(),Inspector())['status']=='VERIFIED_FAILURE'


@pytest.mark.parametrize('mutation',[
    dict(dt=True),dict(dt=0),dict(dt=float('nan')),dict(min_steps=True),dict(max_steps=2001),
    dict(min_steps=0),dict(min_steps=5),dict(completion='candidate_ready'),dict(completion='count'),dict(id='../x')])
def test_malformed_unbounded_or_ambiguous_stage_rejected(mutation):
    value=plan();value['stages'][0].update(mutation)
    with pytest.raises(ValueError):validate(value)


def test_duplicates_cumulative_cap_and_probe_conditions_rejected():
    with pytest.raises(ValueError,match='duplicate'):validate(plan(stage(),stage()))
    with pytest.raises(ValueError,match='total'):validate(plan(stage('a',hi=1200),stage('b',hi=1200)))
    with pytest.raises(ValueError,match='independent'):validate(plan(),allow_conditions=False)


def test_protocol_rejects_hidden_restarts_skips_and_stage_reordering():
    s=Schedule(plan());s.observe(s.command());command=s.command()
    for op,args in [('initialize',{}),('close',{}),('advance',dict(command['arguments'],stage_step=2)),
                    ('advance',dict(command['arguments'],dt=.02)),('advance',dict(command['arguments'],stage='other'))]:
        with pytest.raises(ValueError,match='skipped'):s.observe(dict(op=op,arguments=args),True)
    assert s.total_steps==0


def test_coverage_is_unknown_until_conditional_schedule_completed():
    value=dict(schedule=plan())
    assert coverage(value,2,False)==dict(expected_states=None,minimum_states=3,maximum_states=5,schedule_kind=SCHEMA)
    assert coverage(value,4,True)['expected_states']==4
    assert coverage(dict(step_sizes=[.1,.2]),1,False)==dict(expected_states=3)


def test_exact_one_schedule_schema_and_protocol_version(tmp_path):
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent.repository_adapter_protocol import validate_probe
    w=workspace(tmp_path);bundle=executable(w)
    bundle['execution'].update(protocol='adapter-session-v3',observations={'state':'test-readback-v1'})
    key=submit(w,bundle)['bundle_digest']
    v=dict(bundle_digest=key,task=task(w),schedule=plan(stage(mode='count',lo=2,hi=2)))
    assert validate_probe(w,v)==v
    for other in (dict(v,step_sizes=[]),{k:x for k,x in v.items() if k!='schedule'}):
        with pytest.raises(ValueError):validate_probe(w,other)
    v['schedule']=plan()
    with pytest.raises(ValueError,match='independent'):validate_probe(w,v)
    bundle['execution'].update(protocol='adapter-session-v2')
    bundle['version']='9.0.1'
    v['bundle_digest']=submit(w,bundle)['bundle_digest']
    with pytest.raises(ValueError,match='v3'):validate_probe(w,v,operation='adapter_exec')


def test_broker_retains_initial_state_and_each_stage_in_one_command_chain(tmp_path):
    w=workspace(tmp_path);folder=tmp_path/'probe';folder.mkdir();(folder/'results').mkdir()
    frozen=freeze_inputs(w,folder,task(w));path=folder/'results/state.obj'
    path.write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
    retained=[]
    class Inspector:
        def stage_ready(self,name,index):
            assert retained[-1]['command']['arguments']['stage_step']==index
            return index==3
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        b=SessionBroker(w,folder,frozen,[],listener,boundary=retained.append,
            schedule=plan(stage(),stage('run','count',2,2,.01)),inspector=Inspector())
        elapsed=0.
        while b.index<len(b.commands):
            cmd=b.commands[b.index]
            if cmd['op']=='advance':elapsed+=cmd['arguments']['dt']
            result={} if cmd['op']=='close' else dict(time=elapsed,objects={'fabric':dict(path='state.obj',format='obj-tri-v1')})
            b._response(dict(seq=b.index,ok=True,result=result))
        assert b.schedule.closed and b.schedule.total_steps==5
        assert len(retained)==6 and len(b.responses)==7
        assert retained[0]['command']['op']=='initialize'
        assert [r['command']['arguments']['stage'] for r in retained[1:]]==['warmup']*3+['run']*2
        assert load(folder/'snapshots/0005.json')['requested_time']==pytest.approx(.14)
        assert b.initial['fabric']['status']=='PASS'


@pytest.mark.parametrize('failure',[None,'VERIFIED_FAILURE','EVIDENCE_UNAVAILABLE','EXHAUSTED'])
def test_staged_target_freezes_then_replays_independent_transitions(tmp_path,monkeypatch,failure):
    import json
    from types import SimpleNamespace
    from clothbenchagent import adapter_target as target
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent.contracts.scene_package import digest,immutable_json
    from tests.test_adapter_target_workflow import ToyInspector

    class StagedInspector(ToyInspector):
        threshold=2
        def stage_ready(self,name,index):return failure!='EXHAUSTED' and index>=self.threshold
        def short_ready(self,index,minimum,total):return failure!='EXHAUSTED' and index==3
        def stage_outcome(self,name,index):
            from clothbenchagent.adapter_schedule import outcome
            return outcome(failure if failure in ('VERIFIED_FAILURE','EVIDENCE_UNAVAILABLE') and index==1 else 'READY' if self.stage_ready(name,index) else 'PENDING',
                'Synthetic owner observation only',dict(sequence=self.count-1))

    w=workspace(tmp_path);manifest=executable(w)
    manifest['execution'].update(protocol='adapter-session-v3',observations={'state':'test-readback-v1'})
    key=submit(w,manifest)['bundle_digest'];req=dict(schema_version='fixture-only')
    immutable_json(w.root/'source/task/requirements.json',req)
    declaration=plan(stage(),stage('motion','count',3,3,.01))
    def validate_schedule(r,v):
        assert r==req
        if v['schedule']!=declaration:raise ValueError('requested stages changed')
    cov=dict(capabilities=['test-only'])
    monkeypatch.setattr(target,'target_provider',lambda _:SimpleNamespace(Inspector=StagedInspector,
        coverage=lambda r:cov,validate_schedule=validate_schedule))
    w.authority['adapter_target']=dict(bundle_digest=key,requirements_digest=digest(req),coverage=cov)
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    path=w.owner/'adapter_candidates'/key/'receipt.json';r=load(path)
    r['authority_digest']=digest(w.authority);path.write_text(json.dumps(r))
    value=dict(bundle_digest=key,task=task(w),schedule=declaration)
    folder=w.owner/'jobs/job_0001';folder.mkdir();(folder/'results').mkdir()
    frozen=freeze_inputs(w,folder,value['task'])
    spec=dict(kind='adapter_target',adapter_target=value,authority_digest=digest(w.authority),
        short_run=dict(plan=dict(count=1),candidate_number=1),mainline=dict(role='target'))
    immutable_json(folder/'spec.json',spec);(folder/'candidate_sources.zip').write_bytes(b'fixture')
    (folder/'results/state.obj').write_bytes((w.work/'sheet.obj').read_bytes())
    (folder/'results/raw.json').write_text('{}')
    gate=target.TargetGate(w,folder,spec,manifest,frozen)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        b=SessionBroker(w,folder,frozen,[],sock,manifest['execution']['observations'],
            boundary=gate.consume,schedule=declaration,inspector=gate.inspector)
        elapsed=0.;freeze=None
        try:
            while b.index<len(b.commands):
                command=b.commands[b.index]
                if command['op']=='advance':elapsed+=command['arguments']['dt']
                result={} if command['op']=='close' else dict(time=elapsed,
                    objects={'fabric':dict(path='state.obj',format='obj-tri-v1')},
                    observations={'state':dict(path='raw.json',format='test-readback-v1')})
                failure_step=4 if failure=='EXHAUSTED' else 1
                if failure and b.index==failure_step:
                    from clothbenchagent.adapter_schedule import StageTerminated
                    with pytest.raises(StageTerminated):b._response(dict(seq=b.index,ok=True,result=result))
                    break
                b._response(dict(seq=b.index,ok=True,result=result))
                if b.index==4 and not failure:freeze=(folder/'short_gate/frozen_candidate.json').read_bytes()
            immutable_json(folder/'schedule_receipt.json',dict(b.schedule.receipt(),outcome_policy='owner-stage-outcome-v2'))
            result=gate.finish(dict(returncode=-9 if failure else 0),not failure,None,{})
            immutable_json(folder/'job_result.json',result)
            if failure:
                assert b.schedule.total_steps==failure_step and b.index==failure_step+1
                assert not (folder/'short_gate/frozen_candidate.json').exists()
                verified=failure in ('VERIFIED_FAILURE','EXHAUSTED')
                assert result['status']==('STAGE_REQUIREMENT_FAILED' if verified else 'STAGE_EVIDENCE_UNAVAILABLE')
                assert len(list(target.observations(w,folder.name,diagnostic_prefix=True)))==failure_step+1
                report=target.check_job(w,req,folder.name,tmp_path/'check')
                assert report['status']==('BINDING_REJECTED' if verified else 'EVIDENCE_UNAVAILABLE_OR_REJECTED')
                assert report['candidate_violation_established']==verified
                assert not report['scene_accepted'] and not report['trajectory_complete']
                from clothbenchagent.workspace_failure_playback import latest_failed_target
                assert latest_failed_target(w)==folder.name
                # Rewriting the sealed decision cannot fabricate physics evidence.
                p=folder/'schedule_receipt.json';r=load(p);r['terminal_outcome']['reason']='forged';p.write_text(json.dumps(r))
                rejected=target.check_job(w,req,folder.name,tmp_path/'tampered')
                assert rejected['failure_scope']=='evidence_verification' and not rejected['candidate_violation_established']
                return
            assert freeze==(folder/'short_gate/frozen_candidate.json').read_bytes()
            assert target.verify_freeze(w,folder.name)['prefix_states']==4
            assert b.schedule.total_steps==5 and len(list(target.observations(w,folder.name)))==6
            report=target.check_job(w,req,folder.name,tmp_path/'check')
            assert report['status']=='TARGET_BINDING_VERIFIED' and not report['scene_accepted']
            target.verify_checked_identity(w,folder.name,report)
            monkeypatch.setattr(StagedInspector,'threshold',3)
            with pytest.raises(ValueError,match='command'):list(target.observations(w,folder.name))
        finally:gate.close()


def test_garment_checker_dispatches_by_real_backend_not_old_domain_port(tmp_path,monkeypatch):
    from clothbenchagent.workspace_scene import check_job
    from clothbenchagent.contracts.scene_package import immutable_json
    w=workspace(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='adapter_target'))
    monkeypatch.setattr('clothbenchagent.adapter_target.check_job',lambda *a:dict(route='adapter'))
    def forbidden(*a):raise AssertionError('old garment port must not be invoked')
    monkeypatch.setattr('clothbenchagent.workspace_garments.check_job',forbidden)
    assert check_job(w,dict(schema_version='workspace-garment-requirements-v2'),'job_0001',tmp_path/'check')==dict(route='adapter')


def test_mapping_objects_do_not_mistake_pose_assets_for_additional_geometry(tmp_path):
    from clothbenchagent.repository_adapter_protocol import object_assets,validate_task
    w=workspace(tmp_path);t=task(w)
    t['assets']['pose']=dict(t['assets']['sheet'])
    t['assets']['pose']['path']='work/pose.obj'
    (w.work/'pose.obj').write_bytes((w.work/'sheet.obj').read_bytes())
    schema=dict(type='object')
    validate_task(w,t,schema)
    assert set(object_assets(t))=={'work/sheet.obj'}
    (w.work/'pose.obj').write_text('changed')
    with pytest.raises(ValueError,match='asset changed'):validate_task(w,t,schema)


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolated transport, no solver/model')
def test_real_v3_process_and_archived_command_reconstruction(tmp_path):
    from tests.test_repository_adapter_protocol import PROGRAM,run_probe
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent.adapter_reference_validation import archived_probe
    w=workspace(tmp_path)
    # Real isolated arithmetic child, explicitly not a native solver.
    code=PROGRAM.replace("return {'time':state['time'], 'objects':objects}",
        "Path(output, 'readback.json').write_text(json.dumps({'arithmetic_only':True, 'time':state['time']}))\n"
        "    return {'time':state['time'], 'objects':objects, 'observations':{'sample':{'path':'readback.json','format':'test-arithmetic-v1'}}}")
    manifest=executable(w,code)
    manifest['execution'].update(protocol='adapter-session-v3',observations={'sample':'test-arithmetic-v1'})
    key=submit(w,manifest)['bundle_digest']
    value=dict(bundle_digest=key,task=task(w),schedule=plan(stage('first','count',2,2,.01),stage('second','count',1,1,.02)))
    folder,result=run_probe(w,value)
    assert result['protocol_completed'] and not result['scene_accepted']
    receipt=load(folder/'schedule_receipt.json')
    assert receipt['closed'] and receipt['total_steps']==3
    assert len(list((folder/'process').glob('process_identity.json')))==1
    evidence=archived_probe(w.root,folder.name)
    assert len(evidence['rows'])==4
