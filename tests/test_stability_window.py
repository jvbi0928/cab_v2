"""Controller/protocol unit tests, not native physics evidence."""
from copy import deepcopy
import pytest

from clothbenchagent.stability_window import StabilityWindow,window_policy,validate_window
from clothbenchagent.garment_dynamics import PostInitializationSchedule,dynamics_checks
from clothbenchagent.garment_initialization import policy
from tests.test_garment_dynamics import sample


def config():
    return window_policy(.04,3,qualification_seconds=.08,extra_seconds=.4)


def test_rejected_window_is_not_reused_or_counted_as_accepted():
    window=StabilityWindow(config())
    decisions=[window.observe(quiet,True) for quiet in [True,True,True,False,True,True,True,True,True]]
    assert decisions[3]['reason']=='invalidate_window_and_settle'
    assert window.phase=='ready' and window.accepted_window==[7,9]
    assert window.steps==9 and window.attempts==2 and window.rejected_windows==1
    with pytest.raises(ValueError,match='terminal'):window.observe(True,True)


def test_wait_budget_is_total_not_per_attempt():
    window=StabilityWindow(config())
    for i in range(config()['maximum_steps']):
        decision=window.observe(i%4!=3,True)
    assert window.phase=='failed' and window.failure=='stability_wait_budget_exhausted'
    assert window.steps==config()['maximum_steps'] and window.accepted_window is None
    assert decision['reason']=='stability_wait_budget_exhausted'


def test_continuously_moving_state_never_enters_validation():
    window=StabilityWindow(config())
    while window.phase!='failed':window.observe(False,True)
    assert window.attempts==0 and window.accepted_window is None


@pytest.mark.parametrize('quiet',[True,False])
def test_unsafe_evidence_stops_without_retry(quiet):
    window=StabilityWindow(config());window.observe(quiet,False)
    assert window.phase=='failed' and window.failure=='unsafe_observation' and window.steps==1


def test_exact_budget_boundary_can_complete_but_never_one_step_late():
    p=config();p['maximum_steps']=p['qualification_steps']+p['validation_steps']
    window=StabilityWindow(p)
    for _ in range(p['maximum_steps']):window.observe(True,True)
    assert window.phase=='ready'
    window=StabilityWindow(p);window.observe(False,True)
    for _ in range(p['maximum_steps']-1):window.observe(True,True)
    assert window.phase=='failed'


@pytest.mark.parametrize('key,value', [('dt',0),('dt',float('nan')),('dt',True),
    ('maximum_steps',100000),('maximum_steps',2),('qualification_steps',1),
    ('validation_steps',False),('validation_steps',3.5),('schema_version','unknown')])
def test_invalid_config_rejected(key,value):
    p=config();p[key]=value
    with pytest.raises(ValueError):validate_window(p)


def test_fractional_step_duration_not_silently_rounded():
    with pytest.raises(ValueError,match='whole native steps'):
        window_policy(.04,125,extra_seconds=.21)
    with pytest.raises(ValueError):StabilityWindow(dict(config(),unknown=True))
    with pytest.raises(ValueError):StabilityWindow(config()).observe(1,True)


def schedule_config(bounded=True):
    cfg=dict(static_steps=3,motion=dict(dt=.04,body_max_error_m=.005,body_relative_l2_error=.01,
                                       frames=[dict(source_frame=0),dict(source_frame=1)]))
    if bounded:cfg['stability_window']=config()
    return cfg


def consume(schedule,row):
    phase,_=schedule.next()
    checks=dynamics_checks(row,phase,policy(),schedule.config['motion'],True,schedule.window is not None)
    decision=schedule.observe(schedule.initialization_steps+schedule.steps+1,checks)
    return phase,checks,decision


def test_transient_motion_keeps_original_threshold_false_then_requalifies():
    schedule=PostInitializationSchedule(schedule_config(),10)
    consume(schedule,sample());consume(schedule,sample())
    row=sample();row.update(cloth_max_speed_m_s=.0928,displacement_max_m=.003712)
    phase,checks,decision=consume(schedule,row)
    assert phase=='static_validation' and checks['stationary'] is False
    assert checks['bounded_settling_motion'] is True and schedule.failure is None
    assert decision['reason']=='invalidate_window_and_settle'
    for _ in range(5):consume(schedule,sample())
    assert schedule.next()==('body_motion',dict(source_frame=0))
    consume(schedule,sample());assert schedule.next()[1]['source_frame']==1
    consume(schedule,sample())
    r=schedule.result()
    assert r['completed'] and r['accepted_static_steps']==3
    assert r['static_steps_completed']==4 and r['settling_steps_completed']==4
    assert r['stability_window']['accepted_window']==[6,8]


@pytest.mark.parametrize('fault',['collision','seam','stretch','nan','body','reset','spike','solver'])
def test_every_safety_gate_remains_fatal_during_wait(fault):
    row=sample()
    if fault=='collision':row['geometry']['body_triangle_intersections']=1
    elif fault=='seam':row['seam_max_m']=.003
    elif fault=='stretch':row['maximum_stretch']=1.2
    elif fault=='nan':row['cloth_max_speed_m_s']=float('nan')
    elif fault=='body':row['body_max_error_m']=.001
    elif fault=='reset':row['relaxation']['applied']=True
    elif fault=='spike':row.update(displacement_max_m=.031,cloth_max_speed_m_s=.775)
    elif fault=='solver':row['native_step']['converged']=False
    schedule=PostInitializationSchedule(schedule_config(),10)
    consume(schedule,row)
    assert schedule.terminal and not schedule.result()['completed']
    assert schedule.failure['reason']=='unsafe_observation'
    with pytest.raises(ValueError):schedule.next()


def test_legacy_strict_request_still_stops_on_nonstationarity():
    schedule=PostInitializationSchedule(schedule_config(False),10)
    row=sample();row.update(cloth_max_speed_m_s=.0928,displacement_max_m=.003712)
    consume(schedule,row)
    assert schedule.terminal and schedule.failure['failed_checks']==['stationary']


def test_mismatched_window_or_missing_checks_cannot_pass():
    cfg=schedule_config();cfg['stability_window']['validation_steps']=4
    with pytest.raises(ValueError):PostInitializationSchedule(cfg,10)
    cfg=schedule_config();cfg['stability_window']['dt']=.02
    with pytest.raises(ValueError):PostInitializationSchedule(cfg,10)
    cfg=schedule_config()
    checks=dynamics_checks(sample(),'settling',policy(),cfg['motion'],True,True)
    for key in checks:
        bad=deepcopy(checks);del bad[key]
        with pytest.raises(ValueError):PostInitializationSchedule(cfg,10).observe(11,bad)
    with pytest.raises(ValueError):PostInitializationSchedule(cfg,10).observe(12,checks)
