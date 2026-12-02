"""Budget continuation tests; no external model or native solver is invoked."""
import copy
import pytest

from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.workflow_budget import WorkflowJournal, WorkflowBudgetExceeded
from tools.initialization_repair_supplement import settled_journal, supplement_campaign, verify_history, prepare_supplement
from tests.test_scene_package_pipeline import tmp_path


def budget_fixture():
    old = dict(skill_mode='off', limits=dict(max_calls=6, max_tokens=390227, max_seconds=2961),
        execution_budget=dict(limits=dict(tokens=390227, active_seconds=10461)),
        token_allocation=dict(stages={'repair':dict(max_tokens_per_call=130075,
                                                  minimum_tokens_per_call=39022, reserve_after_tokens=0)}))
    proposals = dict(calls=6, tokens=156584, seconds=737.6186725660227)
    executions = dict(tokens=156584, active_seconds=800)
    return old, proposals, executions


def test_supplement_adds_calls_only_and_preserves_old_budget(tmp_path):
    old, proposals, executions = budget_fixture()
    before = copy.deepcopy((old, proposals, executions))
    result = supplement_campaign(tmp_path, old, proposals, executions, 3)
    assert (old, proposals, executions) == before
    assert result['limits'] == dict(max_calls=3, max_tokens=233643, max_seconds=2223)
    assert result['execution_budget']['limits']['proposal_calls'] == 3
    assert result['execution_budget']['limits']['tokens'] == 233643
    assert result['token_allocation']['stages']['repair']['max_tokens_per_call'] == 130075
    journal = WorkflowJournal(tmp_path/'new_calls', result, {'calls': 3})
    for i in range(3):
        row, _ = journal.reserve(str(i), {'i': i}, {'calls': 1})
        journal.finish(row, 'COMPLETE', {'calls': 1}, {})
    with pytest.raises(WorkflowBudgetExceeded):
        journal.reserve('fourth', {}, {'calls': 1})


@pytest.mark.parametrize('calls', [0, 4, True, 3.0, -1])
def test_supplement_cannot_increase_authorized_call_count(tmp_path, calls):
    with pytest.raises(ValueError):
        supplement_campaign(tmp_path, *budget_fixture(), added_calls=calls)


@pytest.mark.parametrize('change', ['unspent', 'negative', 'fractional', 'token_exhausted', 'time_exhausted'])
def test_no_refund_or_invalid_retained_costs(tmp_path, change):
    old, proposals, executions = budget_fixture()
    if change == 'unspent': proposals['calls'] = 5
    elif change == 'negative': proposals['tokens'] = -1
    elif change == 'fractional': proposals['tokens'] = 0.5
    elif change == 'token_exhausted': executions['tokens'] = 390228
    else: proposals['seconds'] = 2962
    with pytest.raises(ValueError):
        supplement_campaign(tmp_path, old, proposals, executions, 3)


def test_tighter_execution_ledger_is_not_ignored(tmp_path):
    old, proposals, executions = budget_fixture()
    executions.update(tokens=210227, active_seconds=9500.2)
    result = supplement_campaign(tmp_path, old, proposals, executions, 2)
    assert result['limits'] == dict(max_calls=2, max_tokens=180000, max_seconds=960)


def test_old_journal_read_only_and_change_detection(tmp_path):
    root = tmp_path/'old'
    journal = WorkflowJournal(root, {'task': 'old'}, {'calls': 1, 'tokens': 99})
    row, _ = journal.reserve('original', {}, {'calls': 1, 'tokens': 99})
    with pytest.raises(ValueError, match='unsettled'):
        settled_journal(root, ('calls', 'tokens'))
    journal.finish(row, 'ERROR', {'calls': 1, 'tokens': 99}, {'unknown_tail': True})
    before = file_digest(root/'budget.sqlite')
    snapshot = settled_journal(root, ('calls', 'tokens'))
    assert file_digest(root/'budget.sqlite') == before
    assert snapshot['totals'] == {'calls': 1, 'tokens': 99}
    verify_history(snapshot)
    (root/'budget.sqlite').write_bytes(b'changed')
    with pytest.raises(ValueError, match='historical evidence changed'):
        verify_history(snapshot)


def authorization_fixture(root):
    old, proposals, executions = budget_fixture()
    prior = root/'prior'; study = root/'study'; output = study/'schema_contract_r04'
    old.update(root=str(prior/'proposal_budget'))
    old['execution_budget'].update(root=str(prior/'execution_budget'))
    for path, totals in ((prior/'proposal_budget', proposals), (prior/'execution_budget', executions)):
        journal = WorkflowJournal(path, {'fixture': True}, {k: max(v, 1) for k, v in totals.items()})
        ident, _ = journal.reserve('retained', {}, totals)
        journal.finish(ident, 'COMPLETE', totals, {})
    immutable_json(prior/'pipeline_plan.json', {'campaign': old})
    immutable_json(prior/'proposal_budget/campaign.json', old)
    rows = settled_journal(prior/'proposal_budget', proposals)['rows']
    result = dict(status='BUDGET_EXHAUSTED', reason='shared proposal budget exhausted before total reservation',
                  solver_executions=3, proposal_budget=dict(campaign=old, calls=rows, totals=proposals))
    for suffix in ('', 'routing_fix_r02', 'context_budget_r03'):
        immutable_json(study/suffix/'result.json', result)
    previous = study/'context_budget_r03/result.json'
    authorization = dict(schema_version='initialization-model-supplement-v1', output_root=str(output),
        previous_result=str(previous), previous_result_sha256=file_digest(previous),
        previous_campaign_sha256=file_digest(prior/'proposal_budget/campaign.json'), additional_model_calls=3,
        retain_history=True, user_message='可以', scope='schema_contract_retest_same_combined_initialization_task')
    return output, study, prior, authorization


def test_bound_supplement_preparation_does_not_write_old_or_new_evidence(tmp_path):
    args = authorization_fixture(tmp_path)
    campaign, history = prepare_supplement(*args)
    assert campaign['limits']['max_calls'] == 3
    assert history['old_combined_solver_starts'] == 9
    assert not args[0].exists()
    verify_history(history)


@pytest.mark.parametrize('change', ['root', 'old_result', 'campaign', 'consent', 'scope', 'extra_call'])
def test_authorization_cannot_be_reused_or_expanded(tmp_path, change):
    output, study, prior, authorization = authorization_fixture(tmp_path)
    if change == 'root': output = output.with_name('another_grant')
    elif change == 'old_result': authorization['previous_result_sha256'] = '0'*64
    elif change == 'campaign': authorization['previous_campaign_sha256'] = '0'*64
    elif change == 'consent': authorization['retain_history'] = False
    elif change == 'scope': authorization['scope'] = 'fresh_scene'
    else: authorization['additional_model_calls'] = 4
    with pytest.raises(ValueError):
        prepare_supplement(output, study, prior, authorization)
