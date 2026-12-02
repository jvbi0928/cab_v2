"""Synthetic state-machine tests; not native garment success evidence."""
import copy
import pytest

from clothbenchagent.initialization_methods import make, catalog
from clothbenchagent.initialization_relaxation import COORDINATED_SCHEMA, validate_sewn_binding
from clothbenchagent.sewn_stage_checks import PhaseChecks
from tests.test_initialization_relaxation import plan, append
from tests.test_sewn_stage_checks import fixture, metrics


def controller(**changes):
    p=dict(initial_stiffness=2.,maximum_stiffness=8.,stiffness_factor=2.,gravity_increment=.5,
        closed_gap_m=.002,quiet_speed_m_s=.05,quiet_displacement_m=.002,quiet_duration_s=.2,
        stall_steps=2,stall_relative_progress=.01,maximum_steps=30,reset_until_step=20,
        loading_interval_s=.2,loading_speed_limit_m_s=.3,loading_displacement_limit_m=.03,
        maximum_release_trials=2)
    p.update(changes)
    return make('coordinated-seam-loading-v2',p)


def observe(c,**changes):
    cmd=c.command()
    m=dict(sequence=c.steps+1,dt=.1,seam_gap_m=.001,speed_m_s=.01,displacement_m=.001,
        effective_stiffness=cmd['seam_stiffness'],effective_gravity_fraction=cmd['gravity_fraction'],
        safe=True,velocity_reset_applied=cmd['reset_velocity'])
    m.update(changes)
    return c.observe(m)


def full_load(c):
    # Measured nonquiet closure must not be trapped at zero load. These are
    # synthetic inputs, not a counterfactual replay of an old native trajectory.
    for _ in range(4):r=observe(c,speed_m_s=.1,displacement_m=.01)
    assert c.gravity_fraction==1. and r['next_command']['reset_velocity']
    assert r['status']=='PENDING'  # New command is not consumed evidence.


def test_nonquiet_loading_then_actual_early_withdrawal_and_endpoint():
    c=controller();full_load(c)
    observe(c);r=observe(c)
    assert r['next_command']['reset_velocity'] is False
    assert r['status']=='PENDING'
    r=observe(c)
    assert r['status']=='READY_FOR_STATIC' and c.steps<c.p['reset_until_step']
    assert not r['physics_accepted']
    assert r['next_command']==c.command()
    assert not c.command()['reset_velocity'] and c.command()['gravity_fraction']==1.


def test_rebound_gets_bounded_reassistance_without_budget_reset():
    c=controller();full_load(c)
    observe(c);observe(c)
    r=observe(c,speed_m_s=.2)
    assert r['next_command']['reset_velocity'] and c.release_trials==1
    observe(c);observe(c)
    r=observe(c,speed_m_s=.2)
    assert c.release_trials==2 and not r['next_command']['reset_velocity']
    while c.phase!='failed':r=observe(c,speed_m_s=.2)
    assert c.steps==30 and r['reason'].endswith('closed_but_unquiet')


def test_original_reset_allowance_is_never_extended():
    c=controller(reset_until_step=5,maximum_steps=9);full_load(c)
    commands=[]
    while c.phase!='failed':
        commands.append((c.steps+1,c.command()['reset_velocity']))
        r=observe(c,speed_m_s=.1)
    assert all(not reset for step,reset in commands if step>5)
    assert r['status']=='BUDGET_EXHAUSTED'


@pytest.mark.parametrize('changes,condition',[
    ({'seam_gap_m':.1},'open_seams'),
    ({'speed_m_s':2.},'target_load_not_restored')])
def test_exhaustion_explains_different_causes_without_softening_gates(changes,condition):
    c=controller(reset_until_step=3,maximum_steps=5)
    for _ in range(5):r=observe(c,**changes)
    assert r['status']=='BUDGET_EXHAUSTED' and r['reason'].endswith(condition)
    assert c.gravity_fraction==0.


def test_natural_decay_and_safety_missing_are_not_fabricated():
    c=controller(reset_until_step=0)
    while c.phase!='ready':
        assert not c.command()['reset_velocity']
        observe(c)
    for safe,status in [(None,'EVIDENCE_UNAVAILABLE'),(False,'VERIFIED_FAILURE')]:
        c=controller();assert observe(c,safe=safe)['status']==status


@pytest.mark.parametrize('changes',[{'velocity_reset_applied':False},{'sequence':2},
    {'speed_m_s':float('nan')},{'effective_gravity_fraction':.5},{'safe':1}])
def test_invalid_observations_do_not_mutate_state(changes):
    c=controller();before=copy.deepcopy(c.__dict__)
    with pytest.raises(ValueError):observe(c,**changes)
    assert c.__dict__==before


@pytest.mark.parametrize('changes',[{'loading_interval_s':0},{'maximum_release_trials':True},
    {'reset_until_step':30},{'loading_speed_limit_m_s':.01},{'loading_displacement_limit_m':.001}])
def test_explicit_bounds_required(changes):
    with pytest.raises(ValueError):controller(**changes)


def test_v2_audit_accepts_only_actual_unassisted_full_load_quiet_endpoint():
    _,policy,_=fixture();p=plan(cutoff=15);p['schema_version']=COORDINATED_SCHEMA
    validate_sewn_binding(p,dict(initialization=dict(max_steps=20,velocity_reset_steps=15)))
    c=PhaseChecks(policy,4,p,20);append(c,'initialization',0)
    append(c,'initialization',1,changed=True)
    assert not c.stage_ready('initialization',1)
    append(c,'initialization',2,cloth_max_speed_m_s=.2)
    assert not c.stage_ready('initialization',2)
    assert 'closed_but_unquiet' in c.stage_outcome('initialization',2)['evidence']['pending_conditions']
    append(c,'initialization',3)
    c.last['full_controls']=False
    assert not c.stage_ready('initialization',3)
    assert 'target_controls_not_restored' in c.stage_outcome('initialization',3)['evidence']['pending_conditions']
    c.last['full_controls']=True
    assert c.stage_ready('initialization',3) and c.window.steps==0
    for i in range(1,6):append(c,'static',i)
    assert c.stage_ready('static',5)
    with pytest.raises(ValueError,match='scope'):append(c,'motion',1,changed=True)


def test_catalog_discloses_no_default_driver_and_v2_requirement():
    m=catalog()['methods']['coordinated-seam-loading-v2']
    assert m['call_contract']['defaults'] is None
    assert 'v2' in m['call_contract']['compatibility']
    assert 'revocable' in m['call_contract']['terminal']


def reach_ready(c):
    while c.phase not in ('ready','failed'):r=observe(c)
    assert r['status']=='READY_FOR_STATIC'
    return r


def test_owner_wait_revokes_current_ready_without_reassistance_or_budget_reset():
    c=controller();reach_ready(c)
    steps,time,releases=c.steps,c.time,c.release_trials
    r=observe(c,speed_m_s=.2)
    assert r['status']=='PENDING' and c.phase=='owner_pending'
    assert r['ever_ready'] and not r['current_endpoint_ready']
    assert r['owner_wait_intervals']==1 and r['pending_condition']=='closed_but_unquiet'
    assert c.steps==steps+1 and c.time==pytest.approx(time+.1) and c.release_trials==releases
    assert not r['next_command']['reset_velocity'] and r['next_command']['gravity_fraction']==1.
    r=observe(c,seam_gap_m=.1)
    assert r['status']=='PENDING' and r['pending_condition']=='open_seams'
    r=observe(c)
    assert r['status']=='READY_FOR_STATIC' and r['owner_wait_intervals']==3


@pytest.mark.parametrize('safe,status',[(None,'EVIDENCE_UNAVAILABLE'),(False,'VERIFIED_FAILURE')])
def test_owner_wait_does_not_ignore_evidence_or_verified_failure(safe,status):
    c=controller();reach_ready(c)
    r=observe(c,safe=safe)
    assert r['status']==status and not r['current_endpoint_ready'] and r['ever_ready']
    assert r['next_command'] is None
    with pytest.raises(ValueError):c.command()


def test_owner_wait_exhaustion_keeps_original_limit():
    c=controller(reset_until_step=10,maximum_steps=12);reach_ready(c)
    first_ready=c.steps
    while c.phase!='failed':r=observe(c,speed_m_s=.2)
    assert c.steps==12 and r['owner_wait_intervals']==12-first_ready
    assert r['status']=='BUDGET_EXHAUSTED' and r['reason'].endswith('closed_but_unquiet')
    assert not r['current_endpoint_ready'] and r['next_command'] is None


def test_ready_at_upper_bound_permits_transition_but_not_extra_interval():
    c=controller(reset_until_step=10,maximum_steps=12);reach_ready(c)
    while c.steps<12:r=observe(c)
    assert r['status']=='READY_FOR_STATIC' and r['next_command'] is None
    before=copy.deepcopy(c.__dict__)
    with pytest.raises(ValueError,match='budget'):c.command()
    assert c.__dict__==before


@pytest.mark.parametrize('changes',[{'velocity_reset_applied':True},{'effective_gravity_fraction':.5},
    {'sequence':1},{'speed_m_s':float('nan')}])
def test_owner_wait_invalid_input_is_recoverable_without_spending_interval(changes):
    c=controller();reach_ready(c);before=copy.deepcopy(c.__dict__)
    with pytest.raises(ValueError):observe(c,**changes)
    assert c.__dict__==before
    assert observe(c)['status']=='READY_FOR_STATIC'


def test_controller_and_real_owner_schedule_do_not_race_readiness():
    # The schedule/checker implementation is real; measurements are synthetic.
    # Extra owner predicates may remain pending after the helper has said ready.
    from clothbenchagent.adapter_schedule import Schedule,stage_ready
    _,policy,value=fixture()
    stages=value['schedule']['stages']
    stages[0].update(dt=.1,min_steps=8,max_steps=12)
    p=plan(cutoff=11);p['schema_version']=COORDINATED_SCHEMA
    check=PhaseChecks(policy,4,p,12)
    schedule=Schedule(value['schedule'])
    c=controller(reset_until_step=11,maximum_steps=12)
    cmd=schedule.command();append(check,'initialization',0)
    schedule.observe(cmd,stage_ready(schedule,cmd,check))
    for n in range(1,11):
        cmd=schedule.command()
        assert cmd['arguments']['stage']=='initialization' and cmd['arguments']['stage_step']==n
        applied=c.command()
        speed=.2 if n==8 else .01
        r=observe(c,speed_m_s=speed)
        append(check,'initialization',n,changed=applied['reset_velocity'],
            cloth_max_speed_m_s=speed,maximum_stretch=2. if n==9 else 1.)
        check.last['full_controls']=applied['gravity_fraction']==1.
        decision=stage_ready(schedule,cmd,check)
        schedule.observe(cmd,decision)
        if n==7:assert r['status']=='READY_FOR_STATIC' and schedule.stage_index==0
        if n==8:assert r['status']=='PENDING' and decision['status']=='PENDING'
        if n==9:assert r['status']=='READY_FOR_STATIC' and decision['status']=='PENDING'
    assert schedule.command()['arguments']['stage']=='static' and c.steps==10
    assert c.owner_wait_intervals==3 and check.window.steps==0
    for n in range(1,6):
        cmd=schedule.command();append(check,'static',n)
        schedule.observe(cmd,stage_ready(schedule,cmd,check))
    assert schedule.command()['arguments']['stage']=='motion'
    assert check.window.summary()['accepted_window']==[1,5]
