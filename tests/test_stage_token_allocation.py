"""Synthetic allocation tests; no paid model or physical success claims."""
import copy

import pytest

from clothbenchagent.stage_token_allocation import development_policy, validate, allowance, rule_for
from clothbenchagent.stage_token_allocation import planned_policy
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded
from tests.test_scene_package_pipeline import tmp_path
from tests.test_shared_proposal_budget import shared_fixture, synthetic_child, stage_context
from tests.test_execution_budget import budget_spec


def test_actual_stage_plan_excludes_phantom_construction_and_repair_reserves():
    limits={s:dict(max_tokens_per_call=100000,minimum_tokens_per_call=10000,reserved_tokens=20000)
            for s in ('author_extract','author_review','construction','repair')}
    before=copy.deepcopy(limits)
    short=planned_policy(600000,['author_extract','author_review'],limits)
    full=planned_policy(600000,['author_extract','author_review','construction','repair'],limits)
    assert limits==before
    assert short['stages']['author_extract']['reserve_after_tokens']==20000
    assert short['stages']['author_review']['reserve_after_tokens']==0
    assert allowance(short['stages']['author_extract'],47020,100000)==27020
    assert full['stages']['author_extract']['reserve_after_tokens']==60000
    with pytest.raises(WorkflowBudgetExceeded):allowance(full['stages']['author_extract'],47020,100000)
    with pytest.raises(ValueError):planned_policy(600000,['author_extract','author_extract'],limits)
    with pytest.raises(ValueError):planned_policy(30000,['author_extract','author_review'],limits)


def test_allocation_allows_larger_construction_without_increasing_total():
    policy=development_policy(600000); rules=policy['stages']
    assert allowance(rules['construction'],570000,600000)==450000
    assert allowance(rules['production'],600000,600000)==120000
    assert allowance(rules['repair'],120000,600000)==120000
    assert allowance(rules['construction'],220000,600000)==100000
    with pytest.raises(WorkflowBudgetExceeded):allowance(rules['construction'],150000,600000)
    assert allowance(None,570000,200000)==200000  # historical explicit cap unchanged


@pytest.mark.parametrize('field,value',[('max_tokens_per_call',600001),('minimum_tokens_per_call',0),
    ('reserve_after_tokens',600000),('reserve_after_tokens',True)])
def test_invalid_or_unfunded_allocation_rejected(field,value):
    p=development_policy(600000);p['stages']['construction'][field]=value
    with pytest.raises(ValueError):validate(p,600000)


def test_execution_total_preserves_reserve_before_launch(tmp_path):
    budget=ExecutionBudget(budget_spec(tmp_path));seen=[]
    budget.run('proposal',tmp_path/'owner','first',{},1,lambda a:seen.append(a) or {},
               tokens=300,token_reserve=100,minimum_tokens=50)
    assert seen[0]['tokens']==200
    with pytest.raises(WorkflowBudgetExceeded):
        budget.run('proposal',tmp_path/'owner','blocked',{},1,lambda a:pytest.fail('must not launch'),
                   tokens=300,token_reserve=100,minimum_tokens=50)
    assert len(budget.journal.rows())==1
    budget.run('proposal',tmp_path/'repair','remaining',{},1,lambda a:seen.append(a) or {},tokens=300)
    assert seen[-1]['tokens']==100 and budget.summary()['totals']['tokens']==300


def test_shared_policy_cannot_be_overridden_by_caller_or_replay(tmp_path,monkeypatch):
    rule={'max_tokens_per_call':100,'minimum_tokens_per_call':20,'reserve_after_tokens':220}
    campaign={'root':str(tmp_path/'campaign'),'campaign_id':'allocation_fixture','skill_mode':'off',
              'limits':{'max_calls':5,'max_seconds':20,'max_tokens':300},
              'token_allocation':{'schema_version':'stage-token-allocation-v1','stages':{'construction':rule}}}
    owner,path=shared_fixture(tmp_path,campaign=campaign)
    seen=synthetic_child(monkeypatch,owner,40)
    c=stage_context(agent_token_allowance=999999)
    owner.invoke(c,'first');owner.invoke(c,'first');owner.invoke(c,'second')
    assert [v['agent_token_allowance'] for v in seen]==[80,40]
    with pytest.raises(WorkflowBudgetExceeded):owner.invoke(c,'third')
    assert owner.summary()['totals']['tokens']==80 and owner.summary()['totals']['calls']==2
    assert load(owner.root/'campaign.json')==campaign


def test_stage_rules_required_for_new_members():
    c={'limits':{'max_tokens':600000},'token_allocation':development_policy(600000)}
    with pytest.raises(ValueError,match='lacks frozen'):rule_for(c,'author_compile')


def test_known_stage_exhaustion_does_not_charge_phantom_global_tokens(tmp_path,monkeypatch):
    spec=budget_spec(tmp_path)
    campaign={'root':str(tmp_path/'campaign'),'campaign_id':'preflight','skill_mode':'off',
        'limits':{'max_calls':5,'max_seconds':20,'max_tokens':100},'execution_budget':spec,
        'token_allocation':{'schema_version':'stage-token-allocation-v1','stages':{'construction':{
            'max_tokens_per_call':80,'minimum_tokens_per_call':20,'reserve_after_tokens':60}}}}
    owner,_=shared_fixture(tmp_path,campaign=campaign);seen=synthetic_child(monkeypatch,owner,40)
    owner.invoke(stage_context(),'first')
    before=ExecutionBudget(spec).summary()['totals']
    with pytest.raises(WorkflowBudgetExceeded):owner.invoke(stage_context(),'blocked')
    assert len(seen)==1 and ExecutionBudget(spec).summary()['totals']==before


def test_exhaustion_between_preflight_and_local_reservation_is_not_unknown_usage(tmp_path,monkeypatch):
    spec=budget_spec(tmp_path)
    campaign={'root':str(tmp_path/'campaign'),'campaign_id':'admission-race','skill_mode':'off',
        'limits':{'max_calls':5,'max_seconds':20,'max_tokens':300},'execution_budget':spec}
    owner,_=shared_fixture(tmp_path,campaign=campaign)
    def rejected(*args,**kwargs):
        raise WorkflowBudgetExceeded('another completed stage consumed the remaining local allowance')
    monkeypatch.setattr(owner,'_invoke_local',rejected)
    with pytest.raises(WorkflowBudgetExceeded):owner.invoke(stage_context(),'raced')
    result=ExecutionBudget(spec).summary()
    assert not owner.journal.rows() and not owner.child.journal.rows()
    assert result['totals']['tokens']==0 and result['totals']['proposal_calls']==1
    assert result['token_accounting']['complete'] is True
    assert owner.last_receipt['usage']['input_tokens']==owner.last_receipt['usage']['output_tokens']==0


def test_reserved_local_work_keeps_unknown_usage_charged(tmp_path,monkeypatch):
    spec=budget_spec(tmp_path)
    campaign={'root':str(tmp_path/'campaign'),'campaign_id':'unknown-child','skill_mode':'off',
        'limits':{'max_calls':5,'max_seconds':20,'max_tokens':300},'execution_budget':spec}
    owner,_=shared_fixture(tmp_path,campaign=campaign)
    def interrupted(context,key,allocation,retry):
        owner.journal.reserve(key,context,{'calls':1,'seconds':1,'tokens':allocation['tokens']})
        raise RuntimeError('interrupted after durable child admission; completion unknown')
    monkeypatch.setattr(owner,'_invoke_local',interrupted)
    with pytest.raises(RuntimeError):owner.invoke(stage_context(),'uncertain')
    result=ExecutionBudget(spec).summary()
    assert result['totals']['tokens']==100 and result['token_accounting']['complete'] is False
    assert owner.journal.rows()[0]['status']=='RESERVED'


def test_real_provider_factory_uses_owner_stage_ceiling_not_legacy_200k(tmp_path,monkeypatch):
    from clothbenchagent import model_provider_factory as mod
    from tools.run_msc_from_zero import provider as legacy_provider
    assert legacy_provider is mod.provider  # Legacy entry retains the same transport, not a duplicate.
    from clothbenchagent.contracts.scene_package import immutable_json
    observed=[]
    def write(folder,ledger,access,limits,*args,**kwargs):
        observed.append(copy.deepcopy(limits))
        return immutable_json(folder/'provider.json',{'synthetic_factory_probe':True,'limits':limits})
    monkeypatch.setattr(mod,'write_provider',write)
    monkeypatch.setattr(mod,'SharedProposalCommand',lambda path,*args:load(path))
    campaign={'root':str(tmp_path/'budget'),'campaign_id':'factory','skill_mode':'off',
              'limits':{'max_calls':8,'max_seconds':3600,'max_tokens':600000},
              'token_allocation':development_policy(600000)}
    mod.provider(tmp_path/'new','construction','task',campaign,{},[])
    legacy=copy.deepcopy(campaign);legacy.pop('token_allocation')
    mod.provider(tmp_path/'legacy','construction','task',legacy,{},[])
    assert [v['tokens_per_call'] for v in observed]==[480000,200000]


@pytest.mark.parametrize('stage',['author_extract','author_review','author_compile'])
def test_text_stages_share_budget_and_do_not_borrow_other_stage_roles(tmp_path,monkeypatch,stage):
    owner,_=shared_fixture(tmp_path,stage)
    seen=synthetic_child(monkeypatch,owner)
    c=stage_context(task_type='repository_independent_text_authoring')
    owner.invoke(c,'author')
    assert len(seen)==1
    with pytest.raises(ValueError,match='wrong shared'):owner.invoke(stage_context(),'not_authoring')
