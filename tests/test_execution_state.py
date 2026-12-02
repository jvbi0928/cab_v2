"""Native clock/restart consumer tests; synthetic complete-state evidence."""
import copy
import pytest
from clothbenchagent.scene_verifier.predicates import evaluate_predicate,EvidenceUnavailable


def fixture():
    check=dict(check_id='clock',predicate_id='execution.stage_policy',predicate_version='1.0',subjects=['cloth'],stage='formal',
        parameters=dict(advance_physics=True,export_every_step=True,restart_from_initial=True,complete_sampling=True,dt=.1))
    rows=[dict(kind='execution_state',subjects=['cloth:0'],source_stage=stage,time=i*.1,unit='1',basis='native_completed_step_clock',
        value=dict(sequence=i,step_dt=.1 if i else 0,initial_state_digest='a'*64,state_scope='complete_integration_state_v1'))
        for stage,steps in (('loaded',1),('formal',3)) for i in range(steps)]
    return check,rows,dict(start=0,end=.2,max_sample_gap=.1,time_tolerance=1e-12)


def evaluate(check,rows,phase):return evaluate_predicate(check,rows,{'cloth':{'object_ids':['cloth:0']}},{},phase)


def test_complete_stage_with_same_full_initial_state_passes():
    assert evaluate(*fixture())[0]=='PASS'


@pytest.mark.parametrize('case',['restart','continued','step_gap','retimed','dt','late_end'])
def test_stage_obligations_reject_observed_violations(case):
    check,rows,phase=fixture()
    if case=='restart':rows[1]['value']['initial_state_digest']='b'*64
    if case=='continued':rows[1]['value'].update(sequence=8,step_dt=.1)
    if case=='step_gap':rows[-1]['value']['sequence']=9
    if case=='retimed':rows[2]['time']=.11;phase['max_sample_gap']=.2
    if case=='dt':rows[-1]['value']['step_dt']=.2
    if case=='late_end':rows.append(copy.deepcopy(rows[-1]));rows[-1]['time']=.3;rows[-1]['value']['sequence']=3
    assert evaluate(check,rows,phase)[0]=='FAIL'


@pytest.mark.parametrize('case',['partial_state','missing_loaded','missing_export','wrong_basis'])
def test_incomplete_stage_evidence_stays_unavailable(case):
    check,rows,phase=fixture()
    if case=='partial_state':rows[1]['value']['state_scope']='positions_only'
    if case=='missing_loaded':rows.pop(0)
    if case=='missing_export':rows.pop(2)
    if case=='wrong_basis':rows[1]['basis']='requested_config'
    with pytest.raises(EvidenceUnavailable):evaluate(check,rows,phase)


def test_loaded_no_advance_cannot_hide_an_extra_step_outside_zero_window():
    check,rows,phase=fixture();check.update(stage='loaded',parameters={'advance_physics':False})
    phase.update(end=0)
    assert evaluate(check,rows,phase)[0]=='PASS'
    rows[2]['source_stage']='loaded'
    assert evaluate(check,rows,phase)[0]=='FAIL'
