"""Synthetic launch wiring/authority tests; no model, Blender or native solver."""
import copy
import json

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path
from tools import run_cipc_gallery_pilot as pilot


def authorization(tmp_path):
    previous=tmp_path/'prior.json'; previous.write_text('{"status":"BUDGET_EXHAUSTED"}\n')
    root=tmp_path/'fresh'
    value={'schema_version':'s01-development-budget-authorization-v1','trial_root':str(root),
        'max_tokens':300000,'max_proposal_calls':4,'user_approved':True,'user_message':'synthetic approval',
        'token_mode':'enforce','independent_trial':True,'previous_result_path':str(previous),
        'previous_result_sha256':file_digest(previous)}
    path=tmp_path/'authority.json'; path.write_text(json.dumps(value))
    return root,path,value,previous


def test_higher_budget_is_explicit_bound_and_keeps_both_ledgers_equal(tmp_path):
    root,path,value,previous=authorization(tmp_path)
    record=pilot.token_authorization(root,300000,path)
    assert record['record']==value and record['sha256']==file_digest(path)
    total,campaign=pilot.pilot_budgets(root,300000)
    assert total['limits']['tokens']==campaign['limits']['max_tokens']==300000
    assert total['limits']['proposal_calls']==campaign['limits']['max_calls']==4
    assert campaign['execution_budget']==total
    assert total['limits']['solver_runs']==4 and total['limits']['production_runs']==2
    assert not root.exists() and file_digest(previous)==value['previous_result_sha256']


@pytest.mark.parametrize('fault',['missing','root','tokens','calls','approved','message','mode','independent','history','schema'])
def test_unauthorized_budget_change_is_rejected_before_work(tmp_path,fault):
    root,path,value,previous=authorization(tmp_path)
    if fault=='root': value['trial_root']=str(tmp_path/'other')
    if fault=='tokens': value['max_tokens']=300001
    if fault=='calls': value['max_proposal_calls']=5
    if fault=='approved': value['user_approved']=False
    if fault=='message': value['user_message']=''
    if fault=='mode': value['token_mode']='observe_only'
    if fault=='independent': value['independent_trial']=False
    if fault=='schema': value['schema_version']='wrong'
    if fault=='history': previous.write_text('{"changed":true}\n')
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError): pilot.token_authorization(root,300000,None if fault=='missing' else path)
    assert not root.exists()


@pytest.mark.parametrize('value',[0,-1,True,300000.5,'300000'])
def test_token_limit_requires_positive_integer(tmp_path,value):
    with pytest.raises(ValueError): pilot.token_authorization(tmp_path/'fresh',value)


def test_original_default_budget_stays_bounded(tmp_path):
    assert pilot.token_authorization(tmp_path/'fresh',180000) is None
    total,campaign=pilot.pilot_budgets(tmp_path/'fresh',180000)
    assert total['limits']['tokens']==campaign['limits']['max_tokens']==180000


def test_preflight_restart_subtracts_failed_call_and_rounds_time_up(tmp_path):
    history={'execution_totals':{'production_runs':0,'solver_runs':0,'proposal_calls':1,
        'tool_calls':0,'tokens':0,'active_seconds':.4},'proposal_totals':{'calls':1,'seconds':.3,'tokens':0}}
    total,campaign=pilot.pilot_budgets(tmp_path,300000,history)
    assert total['limits']['proposal_calls']==campaign['limits']['max_calls']==3
    assert total['limits']['active_seconds']==1799 and campaign['limits']['max_seconds']==1199
    assert total['limits']['tokens']==campaign['limits']['max_tokens']==300000
    assert campaign['execution_budget']==total


@pytest.mark.parametrize('fault',[None,'started','tokens','events','assets','chain','reason','candidate','incomplete','authority'])
def test_only_verified_zero_model_admission_failure_is_restartable(tmp_path,monkeypatch,fault):
    prior=tmp_path/'prior'; prior.mkdir()
    execution={'production_runs':0,'solver_runs':0,'proposal_calls':1,'tool_calls':0,'tokens':0,'active_seconds':.4}
    result={'status':'ERROR','candidate_id':'S03',
        'error':'WorkflowBudgetExceeded: provider stopped live before more work: initial_response_reserve_unavailable',
        'execution_budget':{'totals':execution,'token_accounting':{'complete':True}},
        'proposal_budget':{'totals':{'calls':1,'seconds':.3,'tokens':0},'token_accounting':{'complete':True}}}
    authority={'candidate_id':'S03','execution_budget':{'limits':{'tokens':300000}}}
    usage={'model_started':False,'input_tokens':0,'output_tokens':0}
    folder=prior/'production_ledger/call_1/output'; folder.mkdir(parents=True)
    if fault=='started': usage['model_started']=True
    if fault=='tokens': usage['input_tokens']=1
    if fault=='events': (folder/'codex_events.jsonl').write_text('{}')
    if fault=='assets': (prior/'asset_attempt_1').mkdir()
    if fault=='chain': authority['prior_failed_work']={'root':'older'}
    if fault=='reason': result['error']='something else'
    if fault=='candidate': result['candidate_id']='S02'
    if fault=='incomplete': result['execution_budget']['token_accounting']['complete']=False
    (prior/'authority.json').write_text(json.dumps(authority))
    (prior/'pipeline_error.json').write_text(json.dumps(result))
    (folder/'codex_usage_audit.json').write_text(json.dumps(usage))
    bound={'record':{'previous_result_path':str(prior/'pipeline_error.json'),
        'previous_result_sha256':file_digest(prior/'pipeline_error.json'),'max_tokens':300000}}
    if fault=='authority': bound['record']['previous_result_sha256']='changed'
    class Budget:
        def __init__(self,spec): pass
        def summary(self): return {'totals':execution}
    monkeypatch.setattr(pilot,'ExecutionBudget',Budget)
    if fault:
        with pytest.raises(ValueError): pilot.preflight_history(prior,bound,'S03')
    else:
        h=pilot.preflight_history(prior,bound,'S03')
        assert h['model_invocations']==0 and h['artifact_reuse'] is False and h['execution_totals']==execution


@pytest.mark.parametrize('fault',[None,'unknown_usage','events_hash','unaccounted','assets','ancestry_cost','ancestry_hash'])
def test_failed_production_continuation_recounts_billable_ancestry(tmp_path,monkeypatch,fault):
    def failed(name,tokens,started):
        root=tmp_path/name; folder=root/'production_ledger/call_1/output'; folder.mkdir(parents=True)
        totals={'production_runs':0,'solver_runs':0,'proposal_calls':1,'tool_calls':0,'tokens':tokens,'active_seconds':.4}
        result={'status':'ERROR','candidate_id':'S03','execution_budget':{'totals':totals,'token_accounting':{'complete':True}},
            'proposal_budget':{'totals':{'calls':1,'tokens':tokens,'seconds':.3},'token_accounting':{'complete':True}}}
        authority={'candidate_id':'S03','execution_budget':{'test_totals':totals}}
        usage={'model_started':started,'input_tokens':tokens,'output_tokens':0,'complete':True,'unknown_inflight_tail':False}
        if started:
            events=folder/'codex_events.jsonl'; events.write_text('{}\n'); usage['events_sha256']=file_digest(events)
        for path,value in ((root/'pipeline_error.json',result),(root/'authority.json',authority),(folder/'codex_usage_audit.json',usage)):
            path.write_text(json.dumps(value))
        return root,authority,usage,totals
    class Budget:
        def __init__(self,spec): self.spec=spec
        def summary(self): return {'totals':self.spec['test_totals']}
    monkeypatch.setattr(pilot,'ExecutionBudget',Budget)
    def bound(root):
        return {'record':{'previous_result_path':str(root/'pipeline_error.json'),
            'previous_result_sha256':file_digest(root/'pipeline_error.json'),'max_tokens':300000}}
    prior,_,_,_=failed('prior',0,False)
    retained=pilot.failed_production_history(prior,bound(prior),'S03')
    root,authority,usage,totals=failed('latest',60783,True)
    authority['prior_failed_work']=retained
    if fault=='unknown_usage': usage['unknown_inflight_tail']=True
    if fault=='events_hash': usage['events_sha256']='changed'
    if fault=='unaccounted': usage['input_tokens']+=1
    if fault=='assets': (root/'asset_attempt_1').mkdir()
    if fault=='ancestry_cost': retained['proposal_totals']['calls']=0
    if fault=='ancestry_hash': retained['result_sha256']='changed'
    (root/'authority.json').write_text(json.dumps(authority))
    (root/'production_ledger/call_1/output/codex_usage_audit.json').write_text(json.dumps(usage))
    if fault:
        with pytest.raises(ValueError): pilot.failed_production_history(root,bound(root),'S03')
    else:
        history=pilot.failed_production_history(root,bound(root),'S03')
        assert history['proposal_totals']=={'calls':2,'seconds':.6,'tokens':60783}
        assert history['model_invocations']==1 and history['artifact_reuse'] is False
        ex,prop=pilot.pilot_budgets(tmp_path/'next',300000,history)
        assert ex['limits']['tokens']==prop['limits']['max_tokens']==239217
        assert ex['limits']['proposal_calls']==prop['limits']['max_calls']==2


def test_construction_and_runtime_repair_share_one_campaign_and_policy(tmp_path,monkeypatch):
    _,campaign=pilot.pilot_budgets(tmp_path,300000)
    calls=[]; providers={}
    def factory(root,stage,identity,actual_campaign,access,docs,tokens):
        calls.append((stage,actual_campaign,access,docs,tokens))
        providers[stage]=object()
        return providers[stage]
    policy={'plan':{'repair_policy':{'allowed_json_fields':{'config':['/objects/0/mode']}}}}
    original=copy.deepcopy(policy)
    class Owner:
        def __init__(self,root,instance,repository,actual_policy,mode):
            assert actual_policy is policy and mode=='on'
        def run(self,builder,run_after_build,repair_provider):
            assert builder is providers['construction'] and repair_provider is providers['repair']
            assert run_after_build is True
            return {'status':'SYNTHETIC_WIRING_ONLY'}
    monkeypatch.setattr(pilot,'provider',factory)
    monkeypatch.setattr(pilot,'SceneConstruction',Owner)
    result=pilot.construct_and_execute(tmp_path,{'instance_digest':'synthetic'},policy,campaign)
    assert result['status']=='SYNTHETIC_WIRING_ONLY'
    assert [row[0] for row in calls]==['construction','repair']
    assert all(row[1] is campaign and row[4]==300000 for row in calls)
    assert calls[0][2:4]==calls[1][2:4] and policy==original
