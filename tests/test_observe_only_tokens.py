"""Opt-in accounting mode must not weaken time, isolation, or default limits."""
import copy
import os

import pytest

from clothbenchagent.codex_monitor import LiveBudget
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.proposal_provider import IsolatedProposalCommand
from clothbenchagent.shared_proposal_budget import SharedProposalCommand
from clothbenchagent.workflow_budget import WorkflowJournal,WorkflowBudgetExceeded
from tests.test_scene_package_pipeline import tmp_path
from tests.test_codex_monitor import counter
from tests.test_managed_workflows import provider_fixture,context
from tests.test_execution_budget import budget_spec


def test_live_observation_never_triggers_a_token_stop_but_validates_counters():
    guard=LiveBudget(0,enforce=False)
    guard.update({'total':counter(900000,100000),'last':counter(200000,10000)})
    assert guard.input+guard.output==1000000
    assert guard.stop_at is None and guard.reason(1000000,before_tool=True) is None
    with pytest.raises(ValueError):
        guard.update({'total':counter(-1,1),'last':counter(1,1)})


def test_journal_observes_tokens_but_preserves_other_budgets(tmp_path):
    journal=WorkflowJournal(tmp_path/'j',{}, {'calls':2,'tokens':1},('tokens',))
    for i in range(2):
        ident,_=journal.reserve(str(i),{}, {'calls':1,'tokens':0})
        journal.finish(ident,'COMPLETE',{'calls':1,'tokens':1000},{})
    assert journal.totals()=={'calls':2,'tokens':2000}
    with pytest.raises(WorkflowBudgetExceeded):
        journal.reserve('extra',{}, {'calls':1,'tokens':0})
    with pytest.raises(ValueError,match='identity'):
        WorkflowJournal(tmp_path/'j',{}, {'calls':2,'tokens':1})


def test_execution_budget_records_actual_tokens_without_a_token_reservation(tmp_path):
    spec=dict(budget_spec(tmp_path),token_mode='observe_only')
    spec['limits']['tokens']=0
    owner=ExecutionBudget(spec)
    for i in range(2):
        owner.run('proposal',tmp_path/'owner',str(i),{},5,
            lambda a: {'tokens_reserved':a['tokens']},tokens=1,costs=lambda r:{'tokens':800000})
    assert owner.summary()['totals']['tokens']==1600000
    assert all(r['status']=='COMPLETE' for r in owner.journal.rows())


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='actual isolated synthetic subprocess, not inference')
def test_shared_and_child_accept_measured_over_nominal_tokens(tmp_path):
    _,base=provider_fixture(tmp_path)
    spec=load(base)
    spec.update(token_mode='observe_only',ledger_root=str(tmp_path/'observe_child'))
    child=immutable_json(tmp_path/'child_observe.json',spec)
    total=dict(budget_spec(tmp_path),token_mode='observe_only')
    definition={'schema_version':'shared-proposal-command-v1',
        'campaign':{'root':str(tmp_path/'shared'),'campaign_id':'unit','skill_mode':'off','token_mode':'observe_only',
            'limits':{'max_calls':3,'max_seconds':30,'max_tokens':1},'execution_budget':total},
        'stage':{'id':'construction','task_identity':'synthetic-test-task'},
        'provider':{'command_file':str(child),'sha256':file_digest(child)}}
    command=immutable_json(tmp_path/'shared.json',definition)
    owner=SharedProposalCommand(command,tmp_path/'unused',tmp_path,30)
    c=dict(context('overrun'),task_type='initial_scene_construction')
    for i in range(2): owner.invoke(c,str(i))
    assert owner.summary()['totals']['tokens']==20000
    assert ExecutionBudget(total).summary()['totals']['tokens']==20000
    assert all(r['status']=='COMPLETE' for r in owner.journal.rows())


def test_shared_rejects_mismatched_token_modes(tmp_path):
    _,child=provider_fixture(tmp_path)
    definition={'schema_version':'shared-proposal-command-v1',
        'campaign':{'root':str(tmp_path/'shared'),'campaign_id':'unit','skill_mode':'off','token_mode':'observe_only',
            'limits':{'max_calls':3,'max_seconds':30,'max_tokens':1}},
        'stage':{'id':'construction','task_identity':'synthetic-test-task'},
        'provider':{'command_file':str(child),'sha256':file_digest(child)}}
    command=immutable_json(tmp_path/'shared.json',definition)
    with pytest.raises(ValueError,match='policies disagree'):
        SharedProposalCommand(command,tmp_path/'unused',tmp_path,30)


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='actual isolated synthetic subprocess, not inference')
def test_recovery_preserves_observation_only_token_policy(tmp_path,monkeypatch):
    from pathlib import Path
    from tests.test_construction_recovery import InjectedCrash
    import clothbenchagent.shared_proposal_budget as module
    _,base=provider_fixture(tmp_path)
    spec=load(base)
    spec.update(token_mode='observe_only',ledger_root=str(tmp_path/'observe_child'))
    child=immutable_json(tmp_path/'child_observe.json',spec)
    definition={'schema_version':'shared-proposal-command-v1',
        'campaign':{'root':str(tmp_path/'shared'),'campaign_id':'recovery','skill_mode':'off','token_mode':'observe_only',
            'limits':{'max_calls':3,'max_seconds':30,'max_tokens':1}},
        'stage':{'id':'construction','task_identity':'synthetic-test-task'},
        'provider':{'command_file':str(child),'sha256':file_digest(child)}}
    command=immutable_json(tmp_path/'shared.json',definition)
    owner=SharedProposalCommand(command,tmp_path/'unused',tmp_path,30)
    original=module.immutable_json
    def lose_parent_receipt(path,value):
        if Path(path).name=='receipt.json':
            raise InjectedCrash()
        return original(path,value)
    monkeypatch.setattr(module,'immutable_json',lose_parent_receipt)
    c=dict(context('overrun'),task_type='initial_scene_construction')
    with pytest.raises(InjectedCrash):
        owner.invoke(c,'lost_parent')
    assert owner.child.journal.rows()[0]['status']=='COMPLETE'
    monkeypatch.setattr(module,'immutable_json',original)
    owner.reconcile(1)
    assert owner.journal.rows()[0]['status']=='COMPLETE'
    assert owner.summary()['totals']['tokens']==10000
    owner.invoke(c,'lost_parent')
    assert len(owner.child.journal.rows())==1  # receipt replay, no second process
