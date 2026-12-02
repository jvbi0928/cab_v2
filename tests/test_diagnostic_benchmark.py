import copy

import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.evaluation.diagnostic_benchmark import COSTS, score_diagnostic_trials


def fixtures():
    def case(cid, family, split='development', basis='synthetic_fixture', support='supported'):
        return {'case_id':cid,'fault_family':family,'split':split,'evidence_basis':basis,
                'pre_run_support':support,'support_basis':'independent pre-run synthetic test protocol',
                'expected_routes':['repair_mapping'],'known_causes':['missing_constraint'],
                'requires_repair':True,'label_refs':['independent fixture labels, not online Checker']}
    manifest = {'schema_version':'diagnostic-benchmark-v1','manifest_id':'synthetic','label_owner':'test author',
                'cases':[case('a','constraint'),case('b','constraint'),case('c','clock','heldout') ,
                         case('d','unsupported',support='unsupported')]}
    result = {'case_id':'a','manifest_digest':digest(manifest),'evidence_basis':'synthetic_fixture',
        'route':'repair_mapping','decision_refs':['scripted decision fixture'],
        'hypotheses':[{'hypothesis_id':'h','cause_id':'missing_constraint','state':'supported',
                       'support_refs':['independently authored query response'],'refutation_refs':[]}],
        'modified':True,'final_status':'ACCEPTED','new_candidate_evidence':True,
        'independent_review':{'reviewer':'fixture author','truth':'PASS','new_required_violation':False,
                              'evidence_refs':['independent final label']},
        'costs':{k:1 for k in COSTS}}
    return manifest, result


def group(manifest, outcomes):
    return score_diagnostic_trials(manifest, outcomes)['groups']['development:synthetic_fixture']


def test_unrun_and_preunsupported_denominators_stay_visible():
    manifest, result = fixtures()
    summary = group(manifest, [result])
    assert summary['planned'] == 3 and summary['pre_supported'] == 2 and summary['pre_unsupported'] == 1
    assert summary['complete_recovery_rate_planned']['value'] == .5
    assert summary['route_decision_coverage']['value'] == .5
    assert summary['known_cause_coverage']['value'] == .5
    assert summary['unrun_case_ids'] == ['b','d']


def test_post_failure_unsupported_does_not_remove_a_trial():
    manifest, result = fixtures()
    result.update(final_status='UNSUPPORTED', route='unresolved')
    summary = group(manifest, [result])
    assert summary['pre_supported'] == 2 and summary['attempted_supported'] == 1
    assert summary['complete_recovery_rate_planned']['value'] == 0


@pytest.mark.parametrize('case', ['no_fresh','no_edit','no_review','new_violation','unresolved_truth'])
def test_online_accepted_is_not_automatically_complete_recovery(case):
    manifest, result = fixtures()
    if case == 'no_fresh': result['new_candidate_evidence'] = False
    if case == 'no_edit': result['modified'] = False
    if case == 'no_review': result['independent_review'] = None
    if case == 'new_violation': result['independent_review']['new_required_violation'] = True
    if case == 'unresolved_truth': result['independent_review']['truth'] = 'UNRESOLVED'
    assert group(manifest,[result])['complete_recovery_rate_planned']['numerator'] == 0


def test_unknown_cost_is_not_zero_and_unrun_is_not_cost_free():
    manifest, result = fixtures()
    result['costs']['agent_tokens'] = None
    summary = group(manifest,[result])
    tokens = summary['costs']['agent_tokens']
    assert tokens['complete_total'] is None and tokens['measured_trials'] == 0 and tokens['unrun_trials'] == 2


@pytest.mark.parametrize('case', ['duplicate','wrong_basis','stale_manifest','unsupported_hypothesis','split_leak'])
def test_invalid_evaluation_inputs_rejected(case):
    manifest, result = fixtures()
    records = [result]
    if case == 'duplicate': records.append(copy.deepcopy(result))
    if case == 'wrong_basis': result['evidence_basis'] = 'new_native_run'
    if case == 'stale_manifest': result['manifest_digest'] = 'wrong'
    if case == 'unsupported_hypothesis': result['hypotheses'][0]['support_refs'] = []
    if case == 'split_leak': manifest['cases'][2]['fault_family'] = 'constraint'
    with pytest.raises(ValueError):
        score_diagnostic_trials(manifest, records)


def test_support_and_independent_cause_coverage_are_separate():
    manifest, result = fixtures()
    result['hypotheses'][0]['cause_id'] = 'another_supported_but_not_true_cause'
    summary = group(manifest,[result])
    assert summary['hypothesis_support_rate']['value'] == 1
    assert summary['known_cause_coverage']['value'] == 0


def test_unsupported_attempt_cost_is_not_hidden():
    manifest, result = fixtures()
    other = copy.deepcopy(result)
    other['case_id'] = 'd'
    summary = group(manifest,[result,other])
    assert summary['attempted_supported'] == 1
    assert summary['costs']['solver_seconds']['complete_total'] == 2
