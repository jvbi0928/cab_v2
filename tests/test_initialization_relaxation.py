"""Synthetic control/coordination checks, not garment simulation success."""
import copy
from types import SimpleNamespace
import pytest

from clothbenchagent.initialization_relaxation import SCHEMA, validate, validate_sewn_binding
from clothbenchagent.sewn_stage_checks import PhaseChecks
from tests.test_sewn_stage_checks import fixture, metrics
from tests.test_cipc_sewn_observation import feedback_fixture, StreamInspector, INIT, command, step


def plan(strategy='native_velocity_reset', cutoff=2):
    return dict(schema_version=SCHEMA,strategy=strategy,rationale='Bound assembly motion; independently verify release.',
        native_binding='Repository public velocity operation, before next integration, not inside the snapshot.',
        sources=[dict(path='source/repository/driver.py',sha256='a'*64,start=1,end=1,quote='public control')],
        withdraw_after_step=cutoff,observation_order='retain_completed_state_before_next_intervention',
        exit_condition='full_load_closed_safe_quiet_unassisted_endpoint',
        validation='existing_continuous_static_window',failure_action='retain_prefix_and_use_existing_repair_budget')


def append(check,phase,n,changed=False,geometry=None,**kw):
    state=dict(sequence=check.count,phase=phase,phase_step=n,initialization_intervention=dict(
        changed_velocity=changed,pre_speed_m_s=.1 if changed else 0.,post_speed_m_s=0.,
        pre_kinetic_energy_j=.01 if changed else 0.,post_kinetic_energy_j=0.))
    geometry=geometry or dict(status='MEASURED',geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0))
    check.consume(state,metrics(**kw),geometry,True)


def test_withdrawal_then_existing_window_not_a_second_qualification():
    _,p,_=fixture();c=PhaseChecks(p,4,plan(),20)
    append(c,'initialization',0);append(c,'initialization',1,cloth_max_speed_m_s=2.)
    append(c,'initialization',2,changed=True)
    assert not c.stage_ready('initialization',2)  # Reset cannot qualify its interval.
    append(c,'initialization',3,cloth_max_speed_m_s=.2)
    assert not c.stage_ready('initialization',3)  # Closure is not quietness.
    append(c,'initialization',4)
    assert c.stage_ready('initialization',4)
    assert c.window.steps==0
    for i in range(1,6):append(c,'static',i)
    assert c.stage_ready('static',5)
    assert c.window.summary()['accepted_window']==[1,5]
    assert c.relaxation.summary()['observed_interventions'][0]['pre_speed_m_s']==.1


@pytest.mark.parametrize('strategy,cutoff,maximum',[
    ('natural_decay',1,20),('native_velocity_reset',0,20),('native_velocity_reset',20,20),
    ('native_velocity_reset',True,20),('native_velocity_reset',-1,20)])
def test_incoherent_plans_fail_before_launch(strategy,cutoff,maximum):
    with pytest.raises(ValueError):validate(plan(strategy,cutoff),maximum)


def test_natural_decay_explicit_and_native_damping_requires_observer_support():
    validate(plan('natural_decay',0),10)
    with pytest.raises(ValueError,match='coverage'):
        validate_sewn_binding(plan('native_damping'),dict(initialization=dict(max_steps=20,velocity_reset_steps=2)))
    with pytest.raises(ValueError,match='differs'):
        validate_sewn_binding(plan(),dict(initialization=dict(max_steps=20,velocity_reset_steps=0)))


@pytest.mark.parametrize('phase,n,strategy,cutoff',[
    ('initialization',3,'native_velocity_reset',2),
    ('initialization',1,'natural_decay',0),('static',1,'native_velocity_reset',2)])
def test_undeclared_or_late_interventions_rejected(phase,n,strategy,cutoff):
    _,p,_=fixture();c=PhaseChecks(p,4,plan(strategy,cutoff),20);append(c,'initialization',0)
    with pytest.raises(ValueError,match='scope'):append(c,phase,n,changed=True)


def test_intersection_prefix_cannot_be_erased_by_dissipation():
    _,p,_=fixture();c=PhaseChecks(p,4,plan(),20);append(c,'initialization',0)
    g=dict(status='MEASURED',geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=1))
    append(c,'initialization',1,geometry=g)
    append(c,'initialization',2,changed=True);append(c,'initialization',3)
    assert c.stage_outcome('initialization',3)['status']=='VERIFIED_FAILURE'


def test_missing_intervention_evidence_is_not_assumed_absent():
    _,p,_=fixture();c=PhaseChecks(p,4,plan(),20);append(c,'initialization',0)
    with pytest.raises(ValueError,match='unavailable'):
        c.consume(dict(sequence=1,phase='initialization',phase_step=1),metrics(),None,True)


def test_contract_requires_plan_only_in_new_authority_and_exposes_exact_schema():
    from clothbenchagent.workspace_proposal_contract import document_schema
    from clothbenchagent.cipc_sewn_target import initialization_policy
    from clothbenchagent.initialization_relaxation import schema
    a=dict(manifest=dict(execution=dict(observations={'state':'cipc-sewn-passive-readback-v1'})))
    w=SimpleNamespace(authority=dict(adapter_target=a))
    assert 'initialization_plan' not in document_schema(w,'adapter_exec')['required']
    a['initialization_policy']=initialization_policy({})
    contract=document_schema(w,'adapter_exec')
    assert 'initialization_plan' in contract['required']
    assert contract['properties']['initialization_plan']==schema()


def test_actual_arrays_retain_pre_reset_motion_and_energy_not_zero_echo():
    args,e,_=feedback_fixture();args[0]['configuration']['initialization']['velocity_reset_steps']=2
    c=StreamInspector(*args,record_interventions=True);c.consume(e,0,INIT)
    cmd=command('initialization',1);e=step(e,cmd,args[-1]);s=c.consume(e,1,cmd)
    assert not s['initialization_intervention']['changed_velocity']
    previous=copy.deepcopy(e['after']['nodes'])
    cmd=command('initialization',2);e=step(e,cmd,args[-1])
    for row in e['before']['nodes']:row[2]=[0.,0.,0.]
    s=c.consume(e,2,cmd);r=s['initialization_intervention']
    assert r['changed_velocity'] and r['pre_speed_m_s']==pytest.approx(.025)
    assert r['pre_kinetic_energy_j']==pytest.approx(6*.5*.1*.025**2)
    assert r['post_speed_m_s']==r['post_kinetic_energy_j']==0.
    assert s['velocities'][0][1]==pytest.approx(-.025)  # Completed velocity, not reset value.
    assert previous[0][2][1]==pytest.approx(-.025)


def test_legacy_stream_does_not_gain_new_fields_on_replay():
    args,e,_=feedback_fixture();c=StreamInspector(*args)
    assert 'initialization_intervention' not in c.consume(e,0,INIT)


def controller(**kw):
    from clothbenchagent.initialization_methods import make
    p=dict(initial_stiffness=2.,maximum_stiffness=8.,stiffness_factor=2.,gravity_increment=.5,
        closed_gap_m=.002,quiet_speed_m_s=.01,quiet_displacement_m=.001,quiet_duration_s=.2,
        stall_steps=2,stall_relative_progress=.01,maximum_steps=50,reset_until_step=12)
    p.update(kw);return make('assisted-seam-loading-v1',p)


def observe(c,**kw):
    cmd=c.command()
    m=dict(sequence=c.steps+1,dt=.1,seam_gap_m=.001,speed_m_s=.001,displacement_m=.0001,
        effective_stiffness=cmd['seam_stiffness'],effective_gravity_fraction=cmd['gravity_fraction'],
        safe=True,velocity_reset_applied=cmd['reset_velocity'])
    m.update(kw);return c.observe(m)


def test_helper_releases_assistance_before_load_changes_and_static():
    c=controller();r=observe(c,speed_m_s=2.,seam_gap_m=.1)
    assert r['next_command']['reset_velocity'] and c.gravity_fraction==0.
    r=observe(c);assert not r['next_command']['reset_velocity'] and c.quiet_steps==0
    observe(c);r=observe(c)
    assert c.gravity_fraction==.5 and r['next_command']['reset_velocity']
    while c.phase not in ('ready','failed'):r=observe(c)
    assert r['status']=='READY_FOR_STATIC' and c.steps==13 and not r['physics_accepted']


def test_helper_no_fake_safe_or_reset_observation():
    c=controller()
    with pytest.raises(ValueError):observe(c,velocity_reset_applied=False)
    assert c.steps==0
    r=observe(c,safe=None)
    assert r['status']=='EVIDENCE_UNAVAILABLE'
    c=controller();assert observe(c,safe=False)['status']=='VERIFIED_FAILURE'


def test_helper_natural_decay_has_no_resets_and_bounded_failure():
    c=controller(reset_until_step=0,maximum_steps=4)
    for _ in range(4):
        assert not c.command()['reset_velocity']
        r=observe(c,speed_m_s=3.)
    assert r['status']=='BUDGET_EXHAUSTED'
