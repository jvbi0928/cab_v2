from copy import deepcopy
import pytest
from clothbenchagent.garment_initialization import InitializationController, policy, validate_policy


def measurement(c, **changes):
    cmd=c.command()
    row=dict(step=c.steps+1,time_s=c.time+cmd['dt'],seam_max_m=.001,
        cloth_max_speed_m_s=.01,displacement_max_m=.0004,body_max_error_m=0.,maximum_stretch=1.05,
        effective_force_error_n=0.,effective_gravity=cmd['gravity'],
        geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0),
        native_step=dict(available=True,sequence=c.steps+1,h=cmd['dt'],residual=.0001,tolerance=.001,
                         converged=True,collision_enabled=True))
    row.update(changes)
    return row


def test_full_sequence_includes_undamped_windows_and_effective_gravity():
    c=InitializationController(policy())
    phases=[];fractions=[];commands=[]
    while c.phase!='ready':
        assert c.steps<70
        cmd=c.command();commands.append(cmd);phases.append(cmd['phase']);fractions.append(cmd['gravity_fraction'])
        c.observe(measurement(c))
    assert set(phases)=={'closing','free_sewn','gravity_ramp','free_gravity'}
    assert set(fractions)=={0.,.25,.5,.75,1.}
    for phase in ('free_sewn','free_gravity'):
        free=[cmd for cmd in commands if cmd['phase']==phase]
        assert sum(cmd['dt'] for cmd in free)>=.2-1e-12
        assert all(not cmd['reset_velocity_after_step'] for cmd in free)
    assert commands[-1]['gravity']==[0.,-9.81,0.]
    with pytest.raises(ValueError):c.command()


def test_zero_after_reset_is_not_a_stationarity_witness():
    c=InitializationController(policy())
    for _ in range(10):
        c.observe(measurement(c,cloth_max_speed_m_s=3.,post_reset_max_speed_m_s=0.))
    assert c.phase=='closing'


def test_stationary_open_seams_tighten_from_measurements_not_frame_number():
    c=InitializationController(policy())
    for _ in range(4):c.observe(measurement(c,seam_max_m=.015))
    assert c.stiffness==10. and c.phase=='closing'
    for _ in range(3):c.observe(measurement(c,seam_max_m=.015))
    assert c.stiffness==100. and c.phase=='closing'
    for _ in range(20):c.observe(measurement(c,seam_max_m=.015))
    assert c.stiffness==100. and c.phase=='closing'


def test_fixed_ablation_does_not_change_stiffness():
    c=InitializationController(policy('fixed','sewn'))
    for _ in range(10):c.observe(measurement(c,seam_max_m=.01))
    assert c.stiffness==100. and c.phase=='closing'


def test_adaptive_dt_keeps_actual_clock_and_does_not_claim_rollback():
    c=InitializationController(policy())
    c.observe(measurement(c,displacement_max_m=.1))
    d=c.observe(measurement(c,displacement_max_m=.05))
    assert c.dt==.02 and c.time==.08 and 'reduce_next_step' in d['reason']
    c.observe(measurement(c))
    assert c.time==pytest.approx(.1) and c.phase!='failed'


def test_free_window_resets_when_motion_returns():
    c=InitializationController(policy('fixed','sewn'))
    for _ in range(3):c.observe(measurement(c))
    assert c.phase=='free_sewn'
    for _ in range(4):c.observe(measurement(c))
    c.observe(measurement(c,cloth_max_speed_m_s=.1))
    assert c.free_time==0
    for _ in range(4):c.observe(measurement(c))
    assert c.phase!='ready'
    c.observe(measurement(c))
    assert c.phase=='ready' and c.gravity_fraction==0.


@pytest.mark.parametrize('fault',['nan','missing_speed','body','stretch','force','gravity','clock','sequence',
    'collision_off','not_converged','missing_geometry','self_intersection','body_intersection','negative_geometry','negative_residual','dt'])
def test_unsafe_or_missing_evidence_stops_without_relaxing_gates(fault):
    c=InitializationController(policy());m=measurement(c)
    if fault=='nan':m['seam_max_m']=float('nan')
    elif fault=='missing_speed':del m['cloth_max_speed_m_s']
    elif fault=='body':m['body_max_error_m']=.01
    elif fault=='stretch':m['maximum_stretch']=1.5
    elif fault=='force':m['effective_force_error_n']=1.
    elif fault=='gravity':m['effective_gravity']=[0.,-9.81,0.]
    elif fault=='clock':m['time_s']=10.
    elif fault=='sequence':m['native_step']['sequence']=5
    elif fault=='collision_off':m['native_step']['collision_enabled']=False
    elif fault=='not_converged':m['native_step']['converged']=False
    elif fault=='missing_geometry':m['geometry']=None
    elif fault=='self_intersection':m['geometry']['nonadjacent_cloth_intersections']=1
    elif fault=='body_intersection':m['geometry']['body_triangle_intersections']=1
    elif fault=='negative_geometry':m['geometry']['body_triangle_intersections']=-1
    elif fault=='negative_residual':m['native_step']['residual']=-1.
    elif fault=='dt':m['native_step']['h']=.01
    assert c.observe(m)['phase_after']=='failed'
    with pytest.raises(ValueError):c.observe(m)


@pytest.mark.parametrize('key,value',[('dt',float('nan')),('min_dt',.1),('stable_steps',True),
    ('stable_steps',1),('gravity_m_s2',[0,0,0]),('gravity_m_s2',[0,float('inf'),0]),
    ('initial_stiffness',10000),('stiffness_factor',1),('free_window_s',.01),('target','motion'),
    ('mode','shirt'),('gravity_increment',2),('stretch_max',.5)])
def test_invalid_policy_refused(key,value):
    p=policy();p[key]=value
    with pytest.raises(ValueError):validate_policy(p)


def test_policy_does_not_accept_unknown_silent_options():
    p=policy();p['disable_collisions']=True
    with pytest.raises(ValueError):validate_policy(p)


@pytest.mark.parametrize('phase,expected',[
    ('closing','closing'),('free_sewn','closing'),
    ('gravity_ramp','gravity_ramp'),('free_gravity','gravity_ramp')])
def test_stationary_open_seams_can_be_retightened_in_every_initialization_phase(phase,expected):
    c=InitializationController(policy())
    c.phase=phase;c.stiffness=10.
    c.gravity_fraction=1. if 'gravity' in phase else 0.
    for _ in range(4):c.observe(measurement(c,seam_max_m=.00215))
    assert c.stiffness==100.
    assert c.phase==expected
    assert c.free_time==0.
