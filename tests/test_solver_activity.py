"""Counter evidence is not an energy or scene acceptance oracle."""
import copy
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from tests.test_native_target_composition import stream_fixture
from clothbenchagent.contracts.scene_package import digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.cipc_diagnostic_adapter import CipcDiagnostics
from clothbenchagent.native_target_observation import verified_stream,evaluate
from clothbenchagent.solver_activity import ActivityTracker
from clothbenchagent.workspace_diagnostics import summarize


def step(sequence,counter,iterations=0):
    return dict(time=.01*sequence,sequence=sequence,integration_activity=dict(
        source='synthetic counter fixture',integrator_calls=counter,dt_s=.01,
        nonlinear_iterations=iterations,terminated=False))


def test_static_looking_states_and_zero_iterations_do_not_mean_pause():
    tracker=ActivityTracker()
    for i in range(4):
        row=tracker.consume(step(i,i),dict(free_max_step_displacement_m=0))
    assert row['status']=='NATIVE_INTEGRATION_RECORDED' and row['zero_free_displacement'] is True
    summary=tracker.summary()
    assert summary['completed_integrations_observed']==3
    assert summary['steps_reporting_zero_nonlinear_iterations']==3
    assert not summary['physics_certified']


def test_initial_state_only_is_not_reported_as_completed_integration():
    tracker=ActivityTracker();tracker.consume(step(0,0,None),{})
    assert tracker.summary()['status']=='INITIAL_STATE_ONLY'
    assert tracker.summary()['completed_integrations_observed']==0


@pytest.mark.parametrize('counter',[0,-1,True,1.2])
def test_bad_or_repeated_native_counter_cannot_be_disguised_by_output_time(counter):
    tracker=ActivityTracker();tracker.consume(step(0,0),{})
    with pytest.raises(ValueError,match='counter|did not advance'):
        tracker.consume(step(1,counter),{})


def test_unknown_counter_and_unknown_iterations_are_not_zero_or_success():
    tracker=ActivityTracker()
    a=tracker.consume(dict(time=0,sequence=0),{})
    b=tracker.consume(step(1,None,None),{})
    assert a['status']==b['status']=='UNAVAILABLE'
    assert b['reported_nonlinear_iterations'] is None
    assert tracker.summary()['states_without_counter']==2
    assert tracker.summary()['steps_reporting_zero_nonlinear_iterations']==0


def test_collapse_is_correlated_with_integration_not_explained_away(tmp_path):
    case,root,identity=stream_fixture(tmp_path,'collapse')
    report=evaluate(case,root,identity,tmp_path/'binding')
    assert report['diagnostic_status']=='REVIEW_REQUIRED'
    assert report['solver_activity']['completed_integrations_observed']==3
    flag=next(f for f in report['flags'] if f['kind']=='abrupt_kinetic_collapse')
    assert flag['native_activity']['native_integrator_calls']==flag['step']
    assert flag['native_activity']['status']=='NATIVE_INTEGRATION_RECORDED'
    assert not report['physics_certified']
    dest=tmp_path/'diagnostic';dest.mkdir()
    result=summarize(verified_stream(root,identity),dest,'fixture',CipcDiagnostics())
    assert result['solver_activity']==report['solver_activity']


def test_adapter_rejects_fake_counter_but_does_not_invent_missing_one(tmp_path):
    _,root,identity=stream_fixture(tmp_path)
    rows=list(verified_stream(root,identity));state,raw=rows[1]
    bad=copy.deepcopy(raw);bad['trace']['process_integrator_calls']=0
    adapter=CipcDiagnostics();adapter.adapt(*rows[0],job='fixture')
    with pytest.raises(ValueError,match='step identity mismatch'):adapter.adapt(state,bad,'fixture')


def test_short_gate_wait_is_not_claimed_as_solver_computation(tmp_path):
    from clothbenchagent.workspace_progress import progress
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    identity=dict(workspace_authority_digest=digest(w.authority))
    immutable_json(folder/'spec.json',{})
    immutable_json(folder/'native_config.json',dict(identity=identity))
    immutable_json(folder/'native/progress.json',dict(identity=identity,phase='SHORT_CHECK_WAIT',
        completed_steps=5,native_time=.1,updated_monotonic=time.monotonic(),call_started_monotonic=time.monotonic()-30))
    row=progress(w,'job_0001')
    assert row['completed_steps']==5 and row['active_call_seconds']==0
    assert 'expected wall-clock pause' in row['waiting_reason']
    assert 'Await' in row['next_action_hint'] and 'unavailable' in row['inner_iteration_metrics']


def test_garment_check_records_activity_on_existing_parameter_traversal(tmp_path,monkeypatch):
    # Synthetic wiring fixture only; the geometry audit is a separate boundary.
    from clothbenchagent import workspace_garments as garments,native_workspace,workspace_garment_audit
    from clothbenchagent import workspace_decisions,workspace_short_run
    w=bench(tmp_path);source=tmp_path/'synthetic';source.mkdir()
    _,root,identity=stream_fixture(source);rows=list(verified_stream(root,identity))
    for state,raw in rows:state['components']=[];raw['phase']='motion'
    folder=w.owner/'jobs/job_0001';folder.mkdir();root.rename(folder/'native')
    immutable_json(folder/'spec.json',{})
    req=dict(material={},native_parameters={});calls=[]
    def stream(*args):calls.append(1);return iter(rows)
    monkeypatch.setattr(native_workspace,'observations',stream)
    monkeypatch.setattr(workspace_short_run,'verify_freeze',lambda *args:{})
    monkeypatch.setattr(workspace_decisions,'effective_requirements',lambda *args:req)
    monkeypatch.setattr(garments,'component_lineage',lambda *args:dict(motion_assets=[]))
    monkeypatch.setattr(garments,'check_policy',lambda *args:{})
    monkeypatch.setattr(workspace_garment_audit,'run',lambda *args,**kwargs:dict(status='GARMENT_DECLARED_CHECKS_VERIFIED',states=4))
    report=garments.check_job(w,req,'job_0001',tmp_path/'report')
    assert report['status']=='TARGET_BINDING_VERIFIED',report
    assert report['solver_activity']['completed_integrations_observed']==3 and calls==[1]
    from clothbenchagent.native_target_observation import lines
    records=list(lines(tmp_path/'report/solver_activity.jsonl'))
    assert len(records)==4 and records[-1]['native_stopping']['iterations']==3
    assert records[-1]['native_integrator_calls']==3 and not report['physics_certified']


def test_agent_check_feedback_keeps_activity_and_flag_type(tmp_path):
    from tests.test_workspace_evidence import record_fixture
    from clothbenchagent.workspace_evidence import check_feedback
    w,_=record_fixture(tmp_path)
    immutable_json(w.owner/'scene_checks/job_0001/scene_check.json',dict(job='job_0001',
        status='TARGET_BINDING_VERIFIED',diagnostic_status='REVIEW_REQUIRED',
        flags=[dict(kind='abrupt_kinetic_collapse',step=27,previous_step=26)],
        solver_activity=dict(status='COMPLETED_STEP_ACTIVITY_RECORDED',completed_integrations_observed=40,
            physics_certified=False,raw_geometry=[0]*10000)))
    report=check_feedback(w,'job_0001')
    assert report['flags_examples'][0]['kind']=='abrupt_kinetic_collapse'
    assert report['solver_activity']['completed_integrations_observed']==40
    assert 'raw_geometry' not in report['solver_activity'] and not report['physics_certified']
