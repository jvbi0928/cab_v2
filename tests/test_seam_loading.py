"""Pure helper and interface tests; not native garment success evidence."""
import pytest
from clothbenchagent.initialization_methods import make,catalog
from clothbenchagent.seam_loading import PARAMETERS,OBSERVATIONS
from clothbenchagent.seam_semantics import audit


def controller(**kw):
    p=dict(initial_stiffness=2.,maximum_stiffness=8.,stiffness_factor=2.,gravity_increment=.5,
        closed_gap_m=.002,quiet_speed_m_s=.01,quiet_displacement_m=.001,quiet_duration_s=.2,
        stall_steps=2,stall_relative_progress=.01,maximum_steps=50)
    p.update(kw);return make('observed-seam-loading-v1',p)


def sample(c,**kw):
    cmd=c.command()
    m=dict(sequence=c.steps+1,dt=.1,seam_gap_m=.001,speed_m_s=.001,displacement_m=.0001,
        effective_stiffness=cmd['seam_stiffness'],effective_gravity_fraction=cmd['gravity_fraction'],safe=True)
    m.update(kw);return c.observe(m)


def test_published_contract_matches_executable_required_fields():
    contract=catalog()['methods']['observed-seam-loading-v1']['call_contract']
    assert set(contract['parameters'])==set(PARAMETERS)
    assert set(contract['observation_fields'])==set(OBSERVATIONS)
    assert contract['defaults'] is None and not contract['physical_acceptance']


def test_progressing_seams_hold_controls_not_frame_ramp():
    c=controller()
    for gap in (.2,.1,.05,.025):
        r=sample(c,seam_gap_m=gap,speed_m_s=.1)
        assert r['next_command']['seam_stiffness']==2 and r['next_command']['gravity_fraction']==0
        assert not r['next_command']['reset_velocity']


def test_stalled_open_seams_tighten_within_bounds_and_stop_on_total_budget():
    c=controller(maximum_steps=8)
    for _ in range(8):r=sample(c,seam_gap_m=.1)
    assert c.stiffness==8 and c.gravity_fraction==0
    assert r['status']=='BUDGET_EXHAUSTED' and not r['physics_accepted']
    assert c.steps==8


def test_gravity_requires_new_no_reset_quiet_window_after_each_change():
    c=controller();sample(c);r=sample(c)
    assert c.gravity_fraction==.5
    sample(c);sample(c,speed_m_s=.1)
    assert c.gravity_fraction==.5 and c.quiet_steps==0
    sample(c);sample(c)
    assert c.gravity_fraction==1 and c.phase!='ready'
    sample(c);r=sample(c)
    assert r['status']=='READY' and r['native_convergence']=='NOT_ASSESSED'
    assert not r['physics_accepted'] and r['next_command'] is None


def test_new_load_reopening_keeps_load_and_restarts_quiet_measurement():
    c=controller();sample(c);sample(c)
    for _ in range(3):sample(c,seam_gap_m=.01)
    assert c.stiffness==4 and c.gravity_fraction==.5 and c.quiet_steps==0
    sample(c);sample(c)
    assert c.gravity_fraction==1 and c.phase!='ready'


@pytest.mark.parametrize('safe,status',[(None,'EVIDENCE_UNAVAILABLE'),(False,'VERIFIED_FAILURE')])
def test_unknown_and_failed_are_distinct_and_preserve_completed_step(safe,status):
    c=controller();r=sample(c,safe=safe)
    assert r['status']==status and r['step']==1 and r['next_command'] is None
    with pytest.raises(ValueError,match='terminal'):c.command()


@pytest.mark.parametrize('bad',[dict(sequence=2),dict(sequence=True),dict(dt=0),dict(speed_m_s=float('nan')),
    dict(effective_gravity_fraction=.5),dict(effective_stiffness=3),dict(safe='true')])
def test_invalid_or_unmapped_observations_do_not_advance(bad):
    c=controller()
    with pytest.raises(ValueError):sample(c,**bad)
    assert c.steps==0


def test_endpoint_and_interior_collision_semantics_are_diagnostic_only():
    r=audit([[0,1,2],[3,4,5],[6,7,8]],[0,1,.5],[[0,1],[0,2],[3,4],[3,5],[6,7],[6,8]],9)
    assert r['weight_cases']==dict(endpoint_zero=1,endpoint_one=1,interior=1)
    assert r['inactive_endpoint_exclusion_examples']==[[0,2],[3,4]]
    assert not r['physics_accepted'] and r['status']=='DIAGNOSTIC_ONLY'
    near=audit([[0,1,2]],[1e-100],[[0,1],[0,2]],3)
    assert near['inactive_endpoint_exclusion_count']==0  # No approximate snapping.


def test_active_pair_elsewhere_is_not_misreported_as_zero_weight_only():
    r=audit([[0,1,2],[0,2,3]],[0,0],[[0,1],[0,2]],4)
    assert r['inactive_endpoint_exclusion_count']==0


def test_degenerate_reencoding_and_unbound_indices_are_not_silently_accepted():
    with pytest.raises(ValueError,match='degenerate'):audit([[0,1,1]],[0],[],2)
    with pytest.raises(ValueError,match='index'):audit([[0,1,3]],[0],[],3)
    with pytest.raises(ValueError,match='weight'):audit([[0,1,2]],[1.01],[],3)
