"""Synthetic control/evidence fixtures, never live model or physical evidence."""
import copy
import json
import os
from pathlib import Path

import pytest
from .test_scene_package_pipeline import tmp_path,session_fixture,proposal_fixture
from .test_scene_construction import build_fixture,construction_proposal
from .test_execution_budget import budget_spec
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.provider_service import (DEFAULT_SERVICE_RETRY,ProviderServiceError,
    verified_service_error,validate_service_retry,invoke_service_resilient)
from clothbenchagent.shared_proposal_budget import SharedProposalCommand
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded
from clothbenchagent.scene_construction import SceneConstruction


def outage(output,context='synthetic-context',code='serverOverloaded',change=None,events_change=None):
    output.mkdir(parents=True,exist_ok=True)
    terminal={'status':'failed','id':'synthetic-turn','error':{'codexErrorInfo':code,'message':'synthetic outage'}}
    events=[{'method':'turn/started','params':{'threadId':'synthetic-thread','turn':{'id':'synthetic-turn'}}},
        {'method':'turn/completed','params':{'threadId':'synthetic-thread','turn':terminal}}]
    if events_change: events_change(events)
    (output/'codex_events.jsonl').write_text(''.join(json.dumps(v)+'\n' for v in events))
    audit={'terminal':terminal,'context_digest':context,'complete':False,'model_started':True,
        'error':None,'interruption_reason':None,'input_tokens':0,'output_tokens':0,
        'events_sha256':file_digest(output/'codex_events.jsonl'),'fixture_not_model':True}
    if change: change(audit)
    immutable_json(output/'codex_usage_audit.json',audit)


def test_bound_capacity_failure_is_typed_but_not_free(tmp_path):
    outage(tmp_path)
    error=verified_service_error(tmp_path,'synthetic-context',1,1024**2)
    assert isinstance(error,ProviderServiceError)
    assert error.diagnostic['code']=='serverOverloaded' and not error.diagnostic['usage_complete']


@pytest.mark.parametrize('change',[
    lambda v:v.update(context_digest='foreign'),lambda v:v.update(complete=True),
    lambda v:v.update(model_started=False),lambda v:v.update(error='unknown interruption'),
    lambda v:v.update(interruption_reason='timeout'),lambda v:v['terminal'].update(status='completed'),
    lambda v:v.update(events_sha256='changed'),lambda v:v['terminal'].update(id='another-turn'),
])
def test_malformed_or_unknown_terminal_cannot_authorize_retry(tmp_path,change):
    outage(tmp_path,change=change)
    with pytest.raises(ValueError): verified_service_error(tmp_path,'synthetic-context',1,1024**2)


@pytest.mark.parametrize('artifact',['proposal.json','proposal_error.json','codex_last_message.json',
    'embedded_proposal.json','provider_stop.json'])
def test_service_error_cannot_hide_a_proposal_or_budget_stop(tmp_path,artifact):
    outage(tmp_path); immutable_json(tmp_path/artifact,{})
    with pytest.raises(ValueError,match='conflicts'): verified_service_error(tmp_path,'synthetic-context',1,1024**2)


@pytest.mark.parametrize('change',[
    lambda v:v.pop(0),lambda v:v.append(copy.deepcopy(v[-1])),
    lambda v:v[0]['params'].update(threadId='foreign'),
    lambda v:v.insert(1,{'method':'item/completed','params':{'item':{'type':'agentMessage','text':'final'}}}),
])
def test_hash_alone_is_not_enough_without_matching_turn_evidence(tmp_path,change):
    outage(tmp_path,events_change=change)
    with pytest.raises(ValueError): verified_service_error(tmp_path,'synthetic-context',1,1024**2)


@pytest.mark.parametrize('code',['unauthorized','timeout','rateLimitExceeded','internalError'])
def test_unregistered_errors_are_not_retried_by_string_matching(tmp_path,code):
    outage(tmp_path,code=code)
    assert verified_service_error(tmp_path,'synthetic-context',1,1024**2) is None


def test_killed_or_redirected_provider_output_is_not_retryable(tmp_path):
    outage(tmp_path)
    with pytest.raises(ValueError): verified_service_error(tmp_path,'synthetic-context',-9,1024**2)
    (tmp_path/'codex_events.jsonl').rename(tmp_path/'original.jsonl')
    (tmp_path/'codex_events.jsonl').symlink_to(tmp_path/'original.jsonl')
    with pytest.raises(ValueError,match='symlink'): verified_service_error(tmp_path,'synthetic-context',1,1024**2)


@pytest.mark.parametrize('change',[
    lambda p:p.update(max_attempts=4),lambda p:p.update(max_attempts=True),
    lambda p:p.update(backoff_seconds=[0,60]),lambda p:p.update(backoff_seconds=[30,61]),
    lambda p:p.update(backoff_seconds=[30]),lambda p:p.update(retryable_codes=['any']),
    lambda p:p.update(unknown_usage='assume_zero'),
])
def test_retry_policy_is_finite_and_cannot_allow_unknown_free_use(change):
    policy=copy.deepcopy(DEFAULT_SERVICE_RETRY); change(policy)
    with pytest.raises(ValueError): validate_service_retry(policy)


def provider(root,mode='observe_only',stage='production',task='synthetic-task',policy=True,calls=3,fixture_mode='first_unavailable'):
    fixture=Path(__file__).parent/'fixtures/service_adapter_fixture.py'
    spec={'schema_version':'isolated-proposal-command-v1','ledger_root':str(root/'child'),
        'argv':['/usr/bin/python3',str(fixture.resolve())],'executable_sha256':file_digest('/usr/bin/python3'),
        'runtime_roots':['/usr','/bin','/lib','/lib64'],
        'read_files':[{'path':str(fixture.resolve()),'sha256':file_digest(fixture)}],
        'network':'disabled','environment':{'PROVIDER_FIXTURE_MODE':fixture_mode},'usage_required':True,'token_mode':mode,
        'limits':{'max_calls':calls,'max_seconds':20,'seconds_per_call':4,'max_tokens':300,
            'tokens_per_call':100,'max_output_bytes':1024**2,'max_memory_bytes':1024**3}}
    child=immutable_json(root/'child.json',spec)
    total=budget_spec(root); total['token_mode']=mode; total['limits']['proposal_calls']=calls
    campaign={'root':str(root/'shared'),'campaign_id':'synthetic-service-retry','skill_mode':'off','token_mode':mode,
        'limits':{'max_calls':calls,'max_seconds':20,'max_tokens':300},'execution_budget':total}
    if policy: campaign['service_retry']=dict(copy.deepcopy(DEFAULT_SERVICE_RETRY),backoff_seconds=[1,1])
    command=immutable_json(root/'command.json',{'schema_version':'shared-proposal-command-v1','campaign':campaign,
        'stage':{'id':stage,'task_identity':task},'provider':{'command_file':str(child),'sha256':file_digest(child)}})
    return SharedProposalCommand(command,root/'unused',root,20),command


def context():
    return {'owner_task_identity':'synthetic-task','task_type':'production_recipe_repair','skill_mode':'off',
        'skill':None,'procedures':[],'agent_call_timeout_seconds':6,'fixed_requirement':'unchanged'}


class Clock:
    def __init__(self): self.now=1000.; self.waits=[]
    def monotonic(self): return self.now
    def sleep(self,seconds): self.waits.append(seconds); self.now+=seconds


def synthetic_child(monkeypatch,owner,failures=1,clock=None):
    """Writes explicit synthetic receipts; never used as a real-model audit."""
    seen=[]
    def invoke(c,key):
        seen.append(key)
        allocation={'calls':1,'seconds':c['agent_call_timeout_seconds'],'tokens':0 if owner.observe_tokens else 100}
        ident,replay=owner.child.journal.reserve(key,c,allocation)
        assert not replay
        folder=owner.child.root/('call_'+str(ident)); folder.mkdir()
        receipt={'context_digest':digest(c),'delivered_context_digest':digest(c),'provider_key':key,
            'returncode':1 if len(seen)<=failures else 0,'usage_basis':'synthetic service fixture',
            'token_usage_complete':len(seen)>failures,'usage':None}
        charged={'calls':1,'seconds':.1,'tokens':0 if len(seen)<=failures else 18}
        if clock: clock.now+=.1
        if len(seen)<=failures:
            outage(folder/'output',digest(c))
            error=verified_service_error(folder/'output',digest(c),1,1024**2)
            status='SERVICE_UNAVAILABLE'; receipt['service_error']=error.diagnostic
        else:
            status='COMPLETE'; response={'type':'investigation','findings':'synthetic complete'}
            immutable_json(folder/'response.json',response); receipt['response_digest']=digest(response)
        saved=dict(receipt,status=status,charged=charged)
        immutable_json(folder/'receipt.json',saved)
        owner.child.journal.finish(ident,status,charged,receipt)
        owner.child.last_receipt=saved
        if status=='SERVICE_UNAVAILABLE': raise error
        return response
    monkeypatch.setattr(owner.child,'invoke',invoke)
    return seen


def clocked(monkeypatch):
    from clothbenchagent import shared_proposal_budget,execution_budget
    clock=Clock()
    monkeypatch.setattr(shared_proposal_budget,'time',clock)
    monkeypatch.setattr(execution_budget,'time',clock)
    return clock


def test_recipe_retry_counts_each_call_and_wait_in_original_ledgers(tmp_path,monkeypatch):
    owner,_=provider(tmp_path); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,clock=clock)
    result=invoke_service_resilient(owner,context(),'recipe')
    assert result['findings']=='synthetic complete' and len(seen)==2 and sum(clock.waits)==1
    shared=owner.summary(); total=ExecutionBudget(owner.spec['campaign']['execution_budget']).summary()
    assert shared['totals']['calls']==total['totals']['proposal_calls']==2
    assert shared['totals']['seconds']==pytest.approx(1.2)
    assert total['totals']['active_seconds']==pytest.approx(1.2)
    assert shared['totals']['tokens']==total['totals']['tokens']==18
    assert not shared['token_accounting']['complete'] and total['token_accounting']['confirmed_total_tokens'] is None
    assert [r['status'] for r in shared['calls']]==['SERVICE_UNAVAILABLE','COMPLETE']
    before=copy.deepcopy(total)
    assert invoke_service_resilient(owner,context(),'recipe')==result
    assert len(seen)==2 and sum(clock.waits)==1
    assert ExecutionBudget(owner.spec['campaign']['execution_budget']).summary()==before


def test_max_three_attempts_survives_reopen_and_cannot_be_reset(tmp_path,monkeypatch):
    owner,path=provider(tmp_path); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,failures=99,clock=clock)
    with pytest.raises(ProviderServiceError): invoke_service_resilient(owner,context(),'recipe')
    assert len(seen)==3 and sum(clock.waits)==2
    reopened=SharedProposalCommand(path,tmp_path/'unused',tmp_path,20)
    monkeypatch.setattr(reopened.child,'invoke',lambda *a:pytest.fail('exhausted chain must not invoke child'))
    with pytest.raises(ProviderServiceError): invoke_service_resilient(reopened,context(),'recipe')
    assert reopened.journal.totals()['calls']==3 and sum(clock.waits)==2


@pytest.mark.parametrize('mode,policy',[('enforce',True),('observe_only',False)])
def test_missing_authority_or_unknown_enforced_usage_blocks_retry(tmp_path,monkeypatch,mode,policy):
    owner,_=provider(tmp_path,mode=mode,policy=policy); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,clock=clock)
    with pytest.raises(ProviderServiceError): invoke_service_resilient(owner,context(),'one')
    assert len(seen)==1 and clock.waits==[]
    assert not owner.next_service_retry('one')['allowed']


@pytest.mark.parametrize('bad',['context','key','receipt','events'])
def test_retry_cannot_swap_request_or_tamper_with_old_failure(tmp_path,monkeypatch,bad):
    owner,_=provider(tmp_path); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,clock=clock)
    with pytest.raises(ProviderServiceError): owner.invoke(context(),'one')
    c=context(); key='one:service_retry_2'
    if bad=='context': c['fixed_requirement']='relaxed'
    elif bad=='key': key='reset_attempt_1'
    elif bad=='receipt': (owner.root/'call_1/receipt.json').write_text('{}')
    else: (owner.child.root/'call_1/output/codex_events.jsonl').write_text('changed')
    with pytest.raises((ValueError,KeyError)): owner.invoke(c,key,retry_of='one')
    assert len(seen)==1 and owner.journal.totals()['calls']==1


def test_exhausted_leaf_call_budget_does_not_launch_retry(tmp_path,monkeypatch):
    owner,_=provider(tmp_path,calls=1); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,clock=clock)
    with pytest.raises(WorkflowBudgetExceeded): invoke_service_resilient(owner,context(),'one')
    assert len(seen)==1 and not clock.waits


def test_recipe_reopen_after_settled_failure_reuses_context_not_completed_assets(tmp_path,monkeypatch):
    owner,path=provider(tmp_path); clock=clocked(monkeypatch)
    synthetic_child(monkeypatch,owner,clock=clock)
    with pytest.raises(ProviderServiceError): owner.invoke(context(),'recipe')
    reopened=SharedProposalCommand(path,tmp_path/'unused',tmp_path,20)
    seen=synthetic_child(monkeypatch,reopened,failures=0,clock=clock)
    assert invoke_service_resilient(reopened,context(),'recipe')['type']=='investigation'
    assert len(seen)==1 and reopened.journal.totals()['calls']==2


def test_unsettled_leaf_never_becomes_a_free_retry(tmp_path,monkeypatch):
    from .test_construction_recovery import InjectedCrash
    from clothbenchagent import execution_budget as module
    owner,_=provider(tmp_path); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,clock=clock)
    original=module.immutable_json
    def crash(path,value):
        if Path(path).name=='receipt.json' and Path(path).parent.name=='work_1': raise InjectedCrash()
        return original(path,value)
    monkeypatch.setattr(module,'immutable_json',crash)
    with pytest.raises(InjectedCrash): owner.invoke(context(),'one')
    monkeypatch.setattr(module,'immutable_json',original)
    with pytest.raises(RuntimeError,match='unresolved'): invoke_service_resilient(owner,context(),'one')
    assert len(seen)==1 and not clock.waits
    assert ExecutionBudget(owner.spec['campaign']['execution_budget']).journal.rows()[0]['status']=='RESERVED'


def test_mutated_retry_policy_cannot_reset_attempt_limit(tmp_path,monkeypatch):
    owner,path=provider(tmp_path); clock=clocked(monkeypatch)
    synthetic_child(monkeypatch,owner,clock=clock)
    with pytest.raises(ProviderServiceError): owner.invoke(context(),'one')
    definition=load(path); definition['campaign']['service_retry']['backoff_seconds']=[2,2]
    changed=immutable_json(tmp_path/'changed.json',definition)
    with pytest.raises(ValueError,match='identity'):
        SharedProposalCommand(changed,tmp_path/'unused',tmp_path,20)


def test_mutated_retry_ordinal_cannot_reset_chain_after_second_failure(tmp_path,monkeypatch):
    owner,_=provider(tmp_path); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,failures=99,clock=clock)
    with pytest.raises(ProviderServiceError): owner.invoke(context(),'one')
    with pytest.raises(ProviderServiceError): owner.invoke(context(),'one:service_retry_2',retry_of='one')
    path=owner.root/'call_2/binding.json'; value=load(path)
    value['service_retry']['attempt']=1
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='metadata changed'): owner.next_service_retry('one:service_retry_2')
    assert len(seen)==2 and owner.journal.totals()['calls']==2


def test_remaining_time_must_cover_backoff_without_exceeding_original_budget(tmp_path,monkeypatch):
    owner,_=provider(tmp_path); clock=clocked(monkeypatch)
    seen=synthetic_child(monkeypatch,owner,clock=clock)
    with pytest.raises(ProviderServiceError): owner.invoke(context(),'one')
    c=context(); c['agent_call_timeout_seconds']=.5
    with pytest.raises(WorkflowBudgetExceeded,match='backoff'):
        owner.invoke(c,'one:service_retry_2',retry_of='one')
    assert len(seen)==1 and not clock.waits


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real kernel isolation with synthetic provider')
def test_real_isolated_service_retry_and_exact_accounting(tmp_path):
    owner,_=provider(tmp_path)
    result=invoke_service_resilient(owner,context(),'recipe')
    assert result['type']=='investigation'
    total=ExecutionBudget(owner.spec['campaign']['execution_budget']).summary()
    assert owner.journal.totals()['calls']==total['totals']['proposal_calls']==2
    assert owner.child.journal.totals()['calls']==2 and total['totals']['tokens']==18
    assert total['totals']['active_seconds']>=1 and owner.journal.totals()['seconds']>=1
    assert not total['token_accounting']['complete']
    assert [r['status'] for r in owner.child.journal.rows()]==['SERVICE_UNAVAILABLE','COMPLETE']


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolation with contradictory synthetic usage')
def test_incomplete_terminal_overrides_conflicting_zero_usage_without_refund(tmp_path):
    owner,_=provider(tmp_path,mode='enforce',fixture_mode='contradictory_usage')
    with pytest.raises(ProviderServiceError): invoke_service_resilient(owner,context(),'recipe')
    assert owner.journal.totals()['calls']==1 and owner.child.journal.totals()['calls']==1
    assert owner.journal.totals()['tokens']==owner.child.journal.totals()['tokens']==100
    assert not owner.next_service_retry('recipe')['allowed']
    assert owner.summary()['token_accounting']['confirmed_total_tokens'] is None
    assert ExecutionBudget(owner.spec['campaign']['execution_budget']).summary()['token_accounting']['confirmed_total_tokens'] is None


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolation and synthetic construction/runtime')
def test_construction_retry_does_not_rebuild_assets_or_spend_repair_slot(tmp_path,monkeypatch):
    builder=build_fixture(tmp_path,calls=3)
    model,path=provider(tmp_path/'model',stage='construction',task=builder.instance['instance_digest'])
    original=builder.context
    def c(candidate,feedback=None):
        value=original(candidate,feedback)
        value['fixture_response']=construction_proposal(builder,dict(value,candidate_relative='__CANDIDATE__'))
        return value
    monkeypatch.setattr(builder,'context',c)
    result=builder.run(model,True)
    assert result['status']=='ACCEPTED',result
    assert result['agent_calls']==2 and result['repair_attempts']==0 and result['solver_executions']==3
    assert [r['status'] for r in builder.journal.rows()]==['SERVICE_UNAVAILABLE','COMPLETE']
    assert model.journal.totals()['calls']==2


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolation and synthetic service outage')
def test_known_construction_failure_can_resume_without_resetting_local_calls(tmp_path,monkeypatch):
    from .test_construction_recovery import InjectedCrash
    builder=build_fixture(tmp_path,calls=3)
    model,path=provider(tmp_path/'model',stage='construction',task=builder.instance['instance_digest'])
    original_context=SceneConstruction.context
    def c(self,candidate,feedback=None):
        value=original_context(self,candidate,feedback)
        value['fixture_response']=construction_proposal(self,dict(value,candidate_relative='__CANDIDATE__'))
        return value
    monkeypatch.setattr(SceneConstruction,'context',c)
    original=model.next_service_retry
    monkeypatch.setattr(model,'next_service_retry',lambda key:(_ for _ in ()).throw(InjectedCrash()))
    with pytest.raises(InjectedCrash): builder.run(model)
    assert builder.journal.rows()[0]['status']=='SERVICE_UNAVAILABLE'
    monkeypatch.setattr(model,'next_service_retry',original)
    resumed=SceneConstruction.resume(builder.root)
    assert resumed.run(model,True)['status']=='ACCEPTED'
    assert resumed.calls==model.journal.totals()['calls']==2


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolation with synthetic outages only')
@pytest.mark.parametrize('kind',['calls','auth'])
def test_native_stage_never_starts_after_call_exhaustion_or_auth_error(tmp_path,monkeypatch,kind):
    builder=build_fixture(tmp_path,calls=1 if kind=='calls' else 3)
    model,_=provider(tmp_path/'model',stage='construction',task=builder.instance['instance_digest'],
        fixture_mode='always_unavailable' if kind=='calls' else 'auth')
    result=builder.run(model,True)
    assert result['status'] in ('ERROR','BUDGET_EXHAUSTED') and result['agent_calls']==1
    assert result['solver_executions']==0 and not (builder.root/'scene_run').exists()
    assert model.journal.totals()['calls']==1


def test_native_repair_service_retry_counts_calls_but_not_an_extra_solver_or_patch(tmp_path):
    session=session_fixture(tmp_path,offset=1,skill_mode='off')
    class Synthetic:
        def __init__(self): self.calls=0
        def invoke(self,c,key,retry_of=None):
            self.calls+=1
            if self.calls==1: raise ProviderServiceError({'code':'serverOverloaded','message':'synthetic only'})
            assert retry_of is not None
            proposal=proposal_fixture(session,c,0)
            proposal.pop('procedure_id',None); proposal.pop('procedure_version',None)
            return proposal
        def next_service_retry(self,key):
            return {'allowed':True,'key':key+':service_retry_2','previous_key':key}
    model=Synthetic(); result=session.run(model)
    assert result['status']=='ACCEPTED',result
    assert result['agent_calls']==2 and result['repair_attempts']==1 and result['solver_executions']==4
