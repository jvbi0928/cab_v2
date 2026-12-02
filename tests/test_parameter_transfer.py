"""Protocol/adversarial tests and opt-in OWNER-authored native fixtures.

None of these synthetic sources or drivers are an autonomous model success,
physical calibration, or a solution supplied to production scene agents.
"""
import copy
import json
import os
import time
from types import SimpleNamespace

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_scene import plan
from tests.test_workspace_investigation import candidate, citation
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest, immutable_json, file_digest
from clothbenchagent.workspace_decisions import commit_parameters, selected_choice, PARAMETERS
from clothbenchagent.workspace_scene import requirements, workspace_policy, check_job
from clothbenchagent.parameter_transfer import (FACTORS, applicability, plan_probe,
    probe_record, probe_requirements, verify_probe_controls, review_probe, validation_status)
from clothbenchagent.cipc_diagnostic_adapter import CipcDiagnostics


def workspace(tmp_path, native=None,mainline=False):
    source=tmp_path/'native'; source.mkdir()
    (source/'material.py').write_text('# synthetic engineering evidence\n# E and bending coefficient are coupled\n')
    contract=dict(schema_version='agent-parameter-contract-v2',user_values={'youngs_modulus':20000.},
        defaults_allowed=True,transfer_review_required=True)
    p=plan();g=p['groups'][0]
    g.update(geometry=dict(size=[.3,.2],segments=[4,3]),mode='free_dynamics',fixed_regions=[])
    g['placement']['center']=[0,.8,0]
    p.update(duration=.015,gravity=[0,-3,0],requested_execution=dict(dt=.005,output_interval=.005),parameter_contract=contract)
    req=requirements(p,workspace_policy()); task=tmp_path/'task';task.mkdir()
    immutable_json(task/'requirements.json',req)
    w=create(tmp_path/'trial','OWNER protocol test, NOT autonomous or calibrated.',
        {'native':str(source),'task':str(task)},parameter_contract=contract,native=native,mainline=mainline)
    return w,req


def comparison(w):
    return dict(search_scope='Synthetic source only; no experimentally calibrated analogue.',
        references=[dict(label='fixture',sources=[citation(w)],conditions={k:'Synthetic condition' for k in FACTORS})],
        selected='fixture',comparison={k:dict(relation='different',reason='Synthetic test, not a transfer claim.') for k in FACTORS},
        groups=[dict(parameters=list(PARAMETERS),decision='user_required',reason='Synthetic coupling test only; not material advice.')],
        validation=dict(question='Does the mechanism preserve the declared conditions?',
            expected_observation='Independent source/control records, not a physical success label.',risks=['Synthetic references are not scientific evidence.']))


def selection(w):
    row=candidate(w);row['applicability']=comparison(w)
    (w.work/'selection.json').write_text(json.dumps(row))
    return row


def test_citation_alone_no_longer_completes_new_contract(tmp_path):
    w,req=workspace(tmp_path);candidate(w)
    with pytest.raises(ValueError):commit_parameters(w,'work/selection.json')
    selection(w);result=commit_parameters(w,'work/selection.json')
    saved=selected_choice(w)
    assert saved['task_requirements_digest']==digest(req)
    assert saved['applicability_status']=='AGENT_SOURCE_COMPARISON_RECORDED_NOT_RUNTIME_VALIDATED'
    assert 'NOT_SCIENTIFIC' in result['evidence_status']


@pytest.mark.parametrize('mutation',[
    lambda r:r['comparison'].pop('constraints'),
    lambda r:r['references'][0]['conditions'].update(numerics=None),
    lambda r:r['groups'][0]['parameters'].append('density'),
    lambda r:r['validation'].update(risks=[]),
    lambda r:r.update(selected='nonexistent'),
    lambda r:r['references'][0]['sources'][0].update(quote='fabricated source'),
])
def test_missing_unknown_or_forged_reference_comparisons_rejected(tmp_path,mutation):
    w,_=workspace(tmp_path);row=comparison(w);mutation(row)
    with pytest.raises(ValueError):applicability(w,row)


def test_unknown_is_retained_not_forced_into_equivalence(tmp_path):
    w,_=workspace(tmp_path);row=comparison(w)
    row['references'][0]['conditions']['scale']=None
    row['comparison']['scale']['relation']='unknown'
    assert applicability(w,row)['references'][0]['conditions']['scale'] is None


@pytest.mark.parametrize('count,code',[(0,'TOO_FEW_ITEMS'),(13,'TOO_MANY_ITEMS'),(20,'TOO_MANY_ITEMS')])
def test_source_count_error_reports_actual_field_and_range(tmp_path,count,code):
    w,_=workspace(tmp_path);row=comparison(w)
    row['references'][0]['sources']=[citation(w)]*count
    with pytest.raises(ValueError) as caught:applicability(w,row)
    help=caught.value.tool_help
    assert help['code']==code and help['observed_count']==count
    assert help['field']=='applicability.references[0].sources'
    assert (help['minimum'],help['maximum'])==(1,12)


def test_source_type_and_broker_help_are_actionable(tmp_path):
    w,_=workspace(tmp_path);row=selection(w)
    row['applicability']['references'][0]['sources']={}
    (w.work/'selection.json').write_text(json.dumps(row))
    result=w.dispatch('bad-type',dict(op='commit_parameters',path='work/selection.json'))
    payload=json.loads(result['contentItems'][0]['text'])
    assert not result['success'] and payload['help']['code']=='INVALID_PROPOSAL_STRUCTURE'
    assert payload['help']['field']=='document.applicability.references[0].sources'
    assert payload['help']['expected']['type']=='array'


def mocked_baseline(w,req,monkeypatch):
    selection(w);commit_parameters(w,'work/selection.json')
    base=w.owner/'jobs/job_0001';base.mkdir();(base/'native').mkdir()
    spec=dict(kind='native',engineering_choice=selected_choice(w),native_assets={'work/mesh.obj':dict(sha256='1'*64)},seconds=1)
    immutable_json(base/'spec.json',spec);immutable_json(base/'job_result.json',dict(status='COMPLETE',charged_seconds=0))
    immutable_json(base/'native/stream_manifest.json',dict(synthetic=True))
    (base/'native/states.jsonl').write_text('synthetic fixture only\n')
    report=w.owner/'scene_checks/job_0001';report.mkdir(parents=True)
    immutable_json(report/'scene_check.json',dict(job='job_0001',status='TARGET_BINDING_VERIFIED',requirements_digest=digest(req),
        diagnostic_status='REVIEW_REQUIRED',flags=[dict(kind='synthetic')],state_stream_sha256=file_digest(base/'native/states.jsonl')))
    w.authority['native']={'limits':{'max_steps':100}}  # direct protocol calls only; not a valid native registration
    state=dict(positions=[[0,0,0]],triangles=[],velocities=[[0,0,0]],constraints=[])
    raw=dict(input=dict(rest_metric={'synthetic':True},parameters=dict(h=.005,tolerance=.001,collision=True,kappa=[1,2,0])))
    rows=[(state,raw)]*4
    monkeypatch.setattr('clothbenchagent.native_workspace.observations',lambda *a:iter(rows))
    # This fixture deliberately has no valid native registration or stream.
    # Mock the new retained-source collaborator too, not production authority
    # checks. Keep the ACTUAL fixture file hash so the changed-state negative
    # test still exercises retained_check's binding. Real native tests below
    # and test_native_stream_validation cover the full verification boundary.
    monkeypatch.setattr('clothbenchagent.native_stream_validation.verify',lambda workspace,job:
        dict(state_stream_sha256=file_digest(workspace.owner/'jobs'/job/'native/states.jsonl')))
    monkeypatch.setattr('clothbenchagent.diagnostic_adapters.adapter_for',lambda *a:CipcDiagnostics())
    return spec,rows


def probe_proposal(w,**changes):
    row=dict(baseline_job='job_0001',question='Synthetic tolerance sensitivity question.',parameters={},
        numerics={'tolerance':.0001},dt=None,coupling_reason='Only the declared control changes.',
        expected_observation='Compare independent state records without relabelling the target.',sources=[citation(w)])
    row.update(changes);(w.work/'probe.json').write_text(json.dumps(row));return row


def test_probe_is_predeclared_and_cannot_rewrite_target(tmp_path,monkeypatch):
    w,req=workspace(tmp_path);spec,rows=mocked_baseline(w,req,monkeypatch)
    original=copy.deepcopy(selected_choice(w));probe_proposal(w,parameters={'youngs_modulus':10000.})
    started=plan_probe(w,'work/probe.json');p=probe_record(w,started['probe'])
    assert p['role']=='DIAGNOSTIC_ONLY_NEVER_TARGET' and p['effective_steps']==3
    assert p['effective_parameters']['youngs_modulus']==10000.
    assert selected_choice(w)==original and req['material'] is None
    effective=probe_requirements(w,req,dict(spec,parameter_probe=p))
    assert effective['material']['youngs_modulus']==10000. and req['material'] is None
    assert 'scene_accepted' not in started
    (w.owner/'jobs/job_0001/native/stream_manifest.json').write_text('{}')
    with pytest.raises(ValueError,match='baseline changed'):probe_record(w,started['probe'])


@pytest.mark.parametrize('changes',[
    dict(numerics={}),dict(numerics={'universal_residual':.001}),dict(numerics={'tolerance':.1}),
    dict(dt=.004),dict(dt=float('inf')),dict(parameters={'youngs_modulus':-1}),dict(sources=[]),
])
def test_probe_rejects_noop_unsupported_unsafe_or_retimed_plan(tmp_path,monkeypatch,changes):
    w,req=workspace(tmp_path);mocked_baseline(w,req,monkeypatch);probe_proposal(w,**changes)
    with pytest.raises(ValueError):plan_probe(w,'work/probe.json')


def test_refinement_keeps_physical_duration(tmp_path,monkeypatch):
    w,req=workspace(tmp_path);mocked_baseline(w,req,monkeypatch);probe_proposal(w,dt=.0025)
    result=plan_probe(w,'work/probe.json')
    assert result['steps']==6 and result['steps']*result['dt']==req['duration']


@pytest.mark.parametrize('change',['material','dt','forged_binding'])
def test_initial_and_final_checks_share_the_same_registered_probe_requirements(tmp_path,monkeypatch,change):
    from clothbenchagent.workspace_decisions import execution_requirements
    w,req=workspace(tmp_path);spec,rows=mocked_baseline(w,req,monkeypatch)
    original=copy.deepcopy(req);choice=copy.deepcopy(selected_choice(w))
    probe_proposal(w,parameters={'youngs_modulus':10000.} if change=='material' else {},dt=.0025 if change!='material' else None,numerics={})
    probe=probe_record(w,plan_probe(w,'work/probe.json')['probe']);submitted=dict(spec,parameter_probe=copy.deepcopy(probe))
    if change=='forged_binding':
        submitted['parameter_probe']['effective_dt']=.001
        with pytest.raises(ValueError,match='binding changed'):execution_requirements(w,req,submitted)
    else:
        effective=execution_requirements(w,req,submitted)
        assert effective['material']['youngs_modulus']==(10000. if change=='material' else 20000.)
        assert effective['dt']==(.0025 if change=='dt' else req['dt'])
        assert effective['steps']*effective['dt']==pytest.approx(req['duration'])
        for key in ('gravity','geometry','fixed_regions'):
            if key in req:assert effective[key]==req[key]
    assert req==original and selected_choice(w)==choice


def test_cannot_choose_old_target_after_a_new_failed_target(tmp_path,monkeypatch):
    w,req=workspace(tmp_path);mocked_baseline(w,req,monkeypatch)
    p=w.owner/'jobs/job_0002';p.mkdir()
    immutable_json(p/'spec.json',dict(kind='native'));immutable_json(p/'job_result.json',dict(status='PROCESS_FAILED'))
    probe_proposal(w)
    with pytest.raises(ValueError,match='latest original'):plan_probe(w,'work/probe.json')


def test_retained_binding_does_not_allow_changed_state_evidence(tmp_path,monkeypatch):
    from clothbenchagent.workspace_scene import retained_check
    w,req=workspace(tmp_path);mocked_baseline(w,req,monkeypatch)
    assert retained_check(w,req,'job_0001')['status']=='TARGET_BINDING_VERIFIED'
    (w.owner/'jobs/job_0001/native/states.jsonl').write_text('different evidence\n')
    with pytest.raises(ValueError,match='different state stream'):retained_check(w,req,'job_0001')


@pytest.mark.parametrize('reported_job',[None,'job_0002'])
def test_retained_check_rejects_missing_or_other_job_identity(tmp_path,monkeypatch,reported_job):
    from clothbenchagent.workspace_scene import retained_check
    w,req=workspace(tmp_path);mocked_baseline(w,req,monkeypatch)
    path=w.owner/'scene_checks/job_0001/scene_check.json';report=json.loads(path.read_text())
    if reported_job is None:report.pop('job')
    else:report['job']=reported_job
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError,match='job identity changed'):retained_check(w,req,'job_0001')


@pytest.mark.parametrize('defect',['none','unchanged_tolerance','extra_control','geometry','supports','mesh','coverage'])
def test_independent_probe_control_checks(tmp_path,monkeypatch,defect):
    w,req=workspace(tmp_path);spec,rows=mocked_baseline(w,req,monkeypatch)
    probe_proposal(w);started=plan_probe(w,'work/probe.json');p=probe_record(w,started['probe'])
    rows=copy.deepcopy(rows);spec=copy.deepcopy(spec);spec['parameter_probe']=p
    # deepcopy preserves shared-row aliases; assign one value, do not simulate
    # dynamics with these fixtures. This tests identity/control checks only.
    rows[0][1]['input']['parameters']['tolerance']=.0001
    if defect=='unchanged_tolerance':rows[0][1]['input']['parameters']['tolerance']=.001
    if defect=='extra_control':rows[0][1]['input']['parameters']['collision']=False
    if defect=='geometry':rows[0][0]['positions'][0][0]=1
    if defect=='supports':rows[0][0]['constraints']=[dict(vertex=0,target=[0,0,0],dofs=[0,1,2])]
    if defect=='mesh':spec['native_assets']['work/mesh.obj']['sha256']='2'*64
    if defect=='coverage':rows=rows[:-1]
    if defect=='none':verify_probe_controls(w,spec,iter(rows))
    else:
        with pytest.raises(ValueError):verify_probe_controls(w,spec,iter(rows))


def test_clean_diagnostic_cannot_clear_original_target_warning(tmp_path,monkeypatch):
    w,req=workspace(tmp_path);mocked_baseline(w,req,monkeypatch)
    check=dict(diagnostic_status='REVIEW_REQUIRED')
    probe=dict(job='job_0002',baseline_job='job_0001',status='DIAGNOSTIC_BINDING_VERIFIED',diagnostic_status='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS')
    result=validation_status(w,'job_0001',check,[probe])
    assert result['status']=='ANOMALY_WITH_CONTROLLED_COMPARISON'
    assert result['target_diagnostic_status']=='REVIEW_REQUIRED'
    assert not result['scene_accepted'] and not result['physics_certified']
    assert validation_status(w,'job_0003',check,[probe])['controlled_probe_jobs']==[]
    missing=validation_status(w,'job_0001',dict(diagnostic_status='INSUFFICIENT_EVIDENCE'),[probe])
    assert missing['status']=='DIAGNOSTIC_EVIDENCE_INSUFFICIENT'


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real native protocol regression, OWNER driver, not autonomous')
@pytest.mark.parametrize('case',['tolerance','unchanged_tolerance','gravity','short_duration','material','dt'])
@pytest.mark.parametrize('mainline',[False,True])
def test_real_native_controlled_probe_and_target_selection(tmp_path,monkeypatch,case,mainline):
    from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
    from clothbenchagent import workspace_session
    from clothbenchagent.workspace_scene import execute
    native=copy.deepcopy(NATIVE);native['limits']['max_steps']=8
    w,req=workspace(tmp_path,native=native,mainline=mainline);selection(w);commit_parameters(w,'work/selection.json')
    (w.work/'mesh.obj').write_text(mesh_text())
    program=DRIVER.replace('    sim.withCollision=False',
        "    sim.withCollision=True\n    sim.mu=.1\n    sim.bendingStiffMult=1\n    sim.s=client.vector('JGSL.Vector2d',1.1,0)\n    sim.kappa_s=client.vector('JGSL.Vector2d',1000,0)")
    program=program.replace('    sim.initialize(500,20000,.25,.001,0)',
        '    sim.initialize(500,20000,.25,.001,0)\n    sim.initialize_OIPC(.001,0)')
    def run(code,probe=None,expected='COMPLETE'):
        if mainline:
            from clothbenchagent.workflow_state import plan as plan_work
            plan_work(w,dict(role='diagnostic' if probe else 'target',purpose='External fixture: exercise the registered execution contract'))
        (w.work/'driver.py').write_text(code)
        job=w.start_job(['python3','driver.py'],30,native_assets=['work/mesh.obj'],probe=probe)['job']
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            state=w.poll(job,0,1)
            if state['status']!='RUNNING':break
        assert state['status']=='FINISHED' and state['result']['status']==expected,state
        if mainline:
            from clothbenchagent.workflow_scheduler import await_job
            assert await_job(w,job)['status']=='FINISHED'
        return job
    baseline=run(program)
    if mainline:
        from clothbenchagent.workspace_scene import retained_check
        baseline_check=retained_check(w,req,baseline)
    else:baseline_check=check_job(w,req,baseline,w.owner/'scene_checks'/baseline)
    assert baseline_check['status']=='TARGET_BINDING_VERIFIED',baseline_check
    probe_proposal(w,parameters={'youngs_modulus':10000.} if case=='material' else {},dt=.0025 if case=='dt' else None,
        numerics={} if case in ('material','dt') else {'tolerance':.0001})
    registered=plan_probe(w,'work/probe.json')
    changed=program if case in ('unchanged_tolerance','material','dt') else program.replace('    sim.dt=.005','    sim.dt=.005\n    sim.PNTol=.0001')
    if case=='gravity':changed=changed.replace('sim.gravity=v(0,-3,0)','sim.gravity=v(0,-2,0)')
    if case=='short_duration':changed=changed.replace('range(3)','range(2)')
    if case=='material':changed=changed.replace('initialize(500,20000,','initialize(500,10000,')
    if case=='dt':changed=changed.replace('sim.dt=.005','sim.dt=.0025').replace('advance_one_time_step(.005)','advance_one_time_step(.0025)').replace('range(3)','range(6)')
    diagnostic=run(changed,registered['probe'],expected='PROCESS_FAILED' if case=='gravity' else 'COMPLETE')
    from clothbenchagent.contracts.strict_io import load
    initial=load(w.owner/'jobs'/diagnostic/'native/initial_input_check.json')
    assert initial['experiment_role']=='DIAGNOSTIC_ONLY_NEVER_TARGET'
    assert initial['parameter_probe_id']==registered['probe']
    if case=='gravity':
        # A forbidden load change is rejected BEFORE integration, not allowed
        # to run merely so the old test can reject it at the end.
        from clothbenchagent.native_workspace import observation_source
        assert initial['status']=='INITIAL_STATE_REJECTED' and 'gravity' in initial['error']
        assert initial['experiment_role']=='DIAGNOSTIC_ONLY_NEVER_TARGET'
        states,binding=observation_source(w,diagnostic,True);states=list(states)
        assert len(states)==1 and states[0][0]['process_integrator_calls']==0
        result=check_job(w,req,diagnostic,w.owner/'scene_checks'/diagnostic)
    else:
        assert initial['status']=='INITIAL_INPUTS_VERIFIED_NOT_SHORT_PASS'
        result=review_probe(w,diagnostic)
        from clothbenchagent.workspace_diagnostics import diagnose
        screen=diagnose(w,diagnostic)
        assert screen['experiment_role']=='DIAGNOSTIC_ONLY_NEVER_TARGET' and screen['baseline_job']==baseline
    assert (result['status']=='DIAGNOSTIC_BINDING_VERIFIED')==(case in ('tolerance','material','dt')),result
    assert result['role']=='DIAGNOSTIC_ONLY_NEVER_TARGET' and result['baseline_job']==baseline
    assert not result['scene_accepted'] and not result['physics_certified']
    assert selected_choice(w)['parameters']['youngs_modulus']==20000.
    # Selection test uses a stub handoff ONLY; both native jobs above are real.
    monkeypatch.setattr(workspace_session,'Session',lambda *a:SimpleNamespace(run_task=lambda *a,**kw:dict(
        status='AGENT_TASK_COMPLETE',usage={},usage_complete=True,unknown_token_reserve=0,thread_id='OWNER-test-stub')))
    selected=execute(w,req,attempts=1)
    assert selected['selected_job']==baseline,selected
    assert len(selected['parameter_probes'])==1
    assert not selected['scene_accepted'] and not selected['physics_certified']
