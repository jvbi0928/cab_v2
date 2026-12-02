"""Pure policy fixtures, not native clothing or autonomous-success evidence."""
import pytest
from clothbenchagent.stability_window import StabilityWindow,continuous_window_policy,window_policy
from clothbenchagent.workspace_garments import policy_values,CONTINUOUS_POLICY


def test_exactly_five_intervals_no_second_qualification_window():
    w=StabilityWindow(continuous_window_policy(.04,.2))
    for _ in range(4):assert not w.observe(True,True)['ready']
    assert w.observe(True,True)['ready']
    assert w.accepted_window==[1,5] and w.steps==5
    with pytest.raises(ValueError,match='terminal'):w.observe(True,True)


def test_nonquiet_interval_restarts_only_window_not_total_budget():
    w=StabilityWindow(continuous_window_policy(.04,.2,.2))
    for q in [True,True,False,True,True,True,True,True]:w.observe(q,True)
    assert w.phase=='ready' and w.steps==8 and w.accepted_window==[4,8]
    assert w.rejected_windows==1


def test_bounded_wait_and_last_interval_boundary():
    p=continuous_window_policy(.04,.2,.2)
    w=StabilityWindow(p)
    for q in [False]*5+[True]*5:w.observe(q,True)
    assert w.phase=='ready' and w.steps==10
    w=StabilityWindow(p)
    for q in [False]*6+[True]*4:w.observe(q,True)
    assert w.phase=='failed' and w.failure=='stability_wait_budget_exhausted'


def test_unsafe_interval_is_never_stable():
    w=StabilityWindow(continuous_window_policy(.04,.2))
    assert w.observe(True,False)['failure']=='unsafe_observation'


def test_old_policy_stays_two_windows_and_old_requirements_stay_frozen():
    w=StabilityWindow(window_policy(.04,5))
    for _ in range(5):w.observe(True,True)
    assert w.phase=='static_validation' and w.validation_run==0
    req=dict(dt=.04,static_seconds=.2,gravity=[0,-9.81,0],seam_quality='dynamic-3mm-v1')
    assert policy_values(req)['qualification_seconds']==.2
    assert policy_values(dict(req,checking_policy_version=CONTINUOUS_POLICY))['qualification_seconds']==0


@pytest.mark.parametrize('args',[(.04,.21,10),(.04,.2,.21),(0,.2,10),(.04,True,10)])
def test_bad_durations_are_not_rounded_or_defaulted(args):
    with pytest.raises(ValueError):continuous_window_policy(*args)
