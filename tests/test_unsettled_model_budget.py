"""Offline event-order tests. None are real-model success evidence."""
import pytest
from clothbenchagent.codex_monitor import LiveBudget
from tests.test_codex_monitor import counter


def update(guard, total_i, total_o, last_i, last_o):
    guard.update(dict(total=counter(total_i,total_o),last=counter(last_i,last_o)))


def test_historical_late_meter_sequence_does_not_release_fourth_tool():
    guard=LiveBudget(140000);guard.start(63872)
    # Reconstruct the formerly released history, not new admissibility claims.
    for size,args in [(5604,(25784,792,25784,792)),(2502,(54070,2652,28286,1860)),
                      (11509,(84878,2768,30808,116))]:
        guard.released(size);update(guard,*args)
    before=guard.input+guard.output
    f=guard.forecast(12466)
    assert f['unsettled_requests']==1 and f['unsettled_reserve_tokens']>0
    assert f['projected_tokens']>140000
    assert guard.reason(12466,before_tool=True)=='insufficient_reserve_for_next_model_response'
    assert guard.input+guard.output==before==87646  # reservation is not billed usage


def test_sufficient_explicit_grant_allows_historical_sequence():
    guard=LiveBudget(250000);guard.start(63872)
    for size,args in [(5604,(25784,792,25784,792)),(2502,(54070,2652,28286,1860)),
                      (11509,(84878,2768,30808,116)),(12466,(118653,2888,33775,120))]:
        assert guard.reason(size,before_tool=True) is None
        guard.released(size);update(guard,*args)
    update(guard,155619,9587,36966,6699)
    assert guard.input+guard.output==165206 and guard.pending==[]


def test_first_tool_before_any_meter_is_not_free():
    guard=LiveBudget(100000);guard.start(60000)
    assert guard.reason(100,before_tool=True)=='insufficient_reserve_for_next_model_response'
    assert guard.input+guard.output==0


def test_duplicate_notification_never_settles_another_pending_request():
    guard=LiveBudget(250000);guard.start(20000);guard.released(1000)
    update(guard,10000,500,10000,500)
    before=guard.forecast(2000)
    update(guard,10000,500,10000,500)
    assert guard.forecast(2000)==before and guard.settled_rounds==1


def test_multiple_releases_without_meter_are_reserved_conservatively():
    guard=LiveBudget(100000);guard.start(10000)
    guard.released(1000);guard.released(2000)
    assert guard.forecast(3000)['unsettled_requests']==3
    assert guard.reason(3000,before_tool=True) is not None
    # A coalesced update retires only one reservation, not every outstanding tool.
    update(guard,25000,2000,14000,1000)
    assert len(guard.pending)==2


def test_usage_before_tool_does_not_reserve_settled_current_round_again():
    guard=LiveBudget(100000);guard.start(20000)
    update(guard,10000,1000,10000,1000)
    f=guard.forecast(2000)
    assert f['unsettled_requests']==0 and f['unsettled_reserve_tokens']==0
    assert guard.reason(2000,before_tool=True) is None


def test_observation_mode_still_measures_but_never_stops_for_tokens():
    guard=LiveBudget(0,enforce=False);guard.start(60000);guard.released(10000)
    update(guard,90000,5000,90000,5000)
    assert guard.reason(999999,before_tool=True) is None
    assert guard.input+guard.output==95000


@pytest.mark.parametrize('value',[-1,True,1.5])
def test_reservation_counters_reject_nonbyte_values(value):
    guard=LiveBudget(100000)
    with pytest.raises(ValueError):guard.forecast(value)
    with pytest.raises(ValueError):guard.released(value)
