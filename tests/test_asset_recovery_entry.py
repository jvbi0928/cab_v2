"""Synthetic entry/control tests, not evidence of real simulation success."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from .test_scene_package_pipeline import tmp_path
from clothbenchagent.asset_revision import tree_hashes
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from tools import msc_asset_revision as entry


def forbid_work(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('blocked entry must not diagnose, create a workflow, call a model or reserve work')
    for name in ('diagnose','AssetRevisionWorkflow','model','SceneProduction','SceneConstruction','ExecutionBudget'):
        monkeypatch.setattr(entry,name,forbidden)


def terminal(root,status='ERROR',reason='required provider usage missing; no zero-cost assumption'):
    value={'status':status,'reason':reason,'solver_executions':0,'instance_digest':'synthetic'}
    immutable_json(root/'result.json',value)
    return value


def native_failure(root,stage='loaded',change=None,embedded=True):
    card={'status':'FAIL','reason':'synthetic loaded check failure','stage':stage,
        'solver_executions':1,'instance_digest':'synthetic'}
    result=dict(card,scene_run_dir=str(root/'construction/scene_run'))
    result.pop('stage')
    if embedded: result['scene_result']=copy.deepcopy(card)
    if change: change(result,card)
    immutable_json(root/'result.json',result)
    immutable_json(root/'construction/scene_run/run_card.json',card)


def failed_provider(root,complete=False,tokens=0):
    output=root/'construction_ledger/call_1/output'
    event={'method':'turn/completed','params':{'turn':{'status':'failed','error':{
        'codexErrorInfo':'serverOverloaded','message':'synthetic provider capacity error'}}}}
    output.mkdir(parents=True)
    (output/'codex_events.jsonl').write_text(json.dumps(event)+'\n')
    value={'complete':complete,'model_started':True,'input_tokens':tokens,'output_tokens':0,
        'events_sha256':file_digest(output/'codex_events.jsonl'),'terminal':event['params']['turn']}
    immutable_json(output/'codex_usage_audit.json',value)
    return output


@pytest.mark.parametrize('status',['ERROR','BUDGET_EXHAUSTED','ACCEPTED','BUILT','UNAVAILABLE','INCOMPLETE'])
def test_non_failure_terminal_does_not_attempt_native_diagnosis_or_rework(tmp_path,monkeypatch,status):
    old=tmp_path/'old'; original=terminal(old,status)
    before=tree_hashes(old); forbid_work(monkeypatch)
    result=entry.recover_existing(old,tmp_path/'never_created',{'synthetic':True})
    assert result['status']=='NOT_ELIGIBLE' and not result['asset_revision_started']
    assert result['admission']['predecessor_status']==status
    assert result['admission']['predecessor_reason']==original['reason']
    assert tree_hashes(old)==before and not (tmp_path/'never_created').exists()


def test_missing_terminal_is_not_assumed_to_be_asset_failure(tmp_path,monkeypatch):
    forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path/'absent',tmp_path/'revision',{})
    assert result['admission']['code']=='MISSING_CONSTRUCTION_RESULT'
    assert result['model_usage']['confirmed_total_tokens'] is None
    assert not (tmp_path/'absent').exists() and not (tmp_path/'revision').exists()


def test_reported_fail_without_native_card_preserves_reason(tmp_path,monkeypatch):
    terminal(tmp_path,'FAIL','synthetic missing native evidence')
    forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert result['admission']['code']=='MISSING_NATIVE_RESULT'
    assert 'synthetic missing native evidence' in result['reason']
    assert not (tmp_path/'revision').exists()


@pytest.mark.parametrize('stage',['probe','formal',None])
def test_other_stages_are_not_sent_to_loaded_asset_diagnosis(tmp_path,monkeypatch,stage):
    native_failure(tmp_path,stage)
    forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert result['admission']['code']=='NOT_LOADED_FAILURE'


@pytest.mark.parametrize('change',[
    lambda r,c:r.update(scene_run_dir='/foreign/scene'),
    lambda r,c:r.update(instance_digest='foreign'),
    lambda r,c:c.update(status='ERROR'),
    lambda r,c:c.update(reason='different'),
    lambda r,c:c.update(solver_executions=2),
    lambda r,c:r['scene_result'].update(stage='formal'),
])
def test_disagreeing_terminal_and_native_records_fail_closed(tmp_path,monkeypatch,change):
    native_failure(tmp_path,change=change)
    forbid_work(monkeypatch)
    with pytest.raises(ValueError,match='disagree'):
        entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert not (tmp_path/'revision').exists()


@pytest.mark.parametrize('executions',[0,True,-1])
def test_loaded_claim_without_positive_native_counter_is_rejected(tmp_path,monkeypatch,executions):
    def change(result,card):
        result['solver_executions']=card['solver_executions']=executions
        result['scene_result']=copy.deepcopy(card)
    native_failure(tmp_path,change=change)
    forbid_work(monkeypatch)
    with pytest.raises(ValueError,match='without native execution'):
        entry.recover_existing(tmp_path,tmp_path/'revision',{})


@pytest.mark.parametrize('embedded',[True,False])
def test_loaded_failure_still_requires_independent_strict_diagnosis(tmp_path,monkeypatch,embedded):
    native_failure(tmp_path,embedded=embedded)
    forbid_work(monkeypatch)
    called=[]
    def diagnosis(scene,roles):
        called.append(scene)
        return {'eligible':False,'reason':'no independently proved upstream asset defect'}
    monkeypatch.setattr(entry,'diagnose',diagnosis)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert called==[tmp_path/'construction/scene_run']
    assert result=={'status':'NOT_ELIGIBLE','reason':'no independently proved upstream asset defect'}
    assert not (tmp_path/'revision').exists()


def test_strict_diagnosis_error_is_not_bypassed(tmp_path,monkeypatch):
    native_failure(tmp_path); forbid_work(monkeypatch)
    def diagnosis(*args): raise ValueError('synthetic changed raw evidence')
    monkeypatch.setattr(entry,'diagnose',diagnosis)
    with pytest.raises(ValueError,match='changed raw evidence'):
        entry.recover_existing(tmp_path,tmp_path/'revision',{})


@pytest.mark.parametrize('redirect',['result','scene_directory','root'])
def test_redirected_records_are_not_admitted(tmp_path,monkeypatch,redirect):
    old=tmp_path/'old'; native_failure(old)
    if redirect=='result':
        (old/'result.json').rename(old/'real_result.json')
        (old/'result.json').symlink_to(old/'real_result.json')
    elif redirect=='scene_directory':
        (old/'construction/scene_run').rename(old/'construction/real_scene')
        (old/'construction/scene_run').symlink_to(old/'construction/real_scene')
    else:
        old.rename(tmp_path/'real_old'); old.symlink_to(tmp_path/'real_old')
    forbid_work(monkeypatch)
    with pytest.raises(ValueError,match='symlink'):
        entry.recover_existing(old,tmp_path/'revision',{})


def test_malformed_result_is_not_silently_classified_as_missing(tmp_path,monkeypatch):
    immutable_json(tmp_path/'result.json',[]); forbid_work(monkeypatch)
    with pytest.raises(ValueError,match='invalid construction terminal'):
        entry.recover_existing(tmp_path,tmp_path/'revision',{})


@pytest.mark.parametrize('tokens',[0,123])
def test_provider_capacity_keeps_original_failure_and_unknown_usage(tmp_path,monkeypatch,tokens):
    terminal(tmp_path); failed_provider(tmp_path,tokens=tokens)
    forbid_work(monkeypatch); before=tree_hashes(tmp_path)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert 'required provider usage missing' in result['reason']
    assert result['provider_failures'][0]['code']=='serverOverloaded'
    assert not result['model_usage']['complete']
    assert result['model_usage']['confirmed_total_tokens'] is None
    assert result['model_usage']['observed_total_tokens']==tokens
    assert tree_hashes(tmp_path)==before


def test_missing_provider_receipt_is_unknown_not_free(tmp_path,monkeypatch):
    terminal(tmp_path)
    (tmp_path/'construction_ledger/call_1/output').mkdir(parents=True)
    forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert not result['model_usage']['complete']
    assert result['model_usage']['confirmed_total_tokens'] is None


def test_missing_entire_provider_ledger_is_not_confirmed_zero(tmp_path,monkeypatch):
    terminal(tmp_path); forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert result['model_usage']['calls']==[] and not result['model_usage']['complete']
    assert result['model_usage']['confirmed_total_tokens'] is None


def test_malformed_provider_audit_does_not_hide_construction_failure(tmp_path,monkeypatch):
    terminal(tmp_path)
    immutable_json(tmp_path/'construction_ledger/call_1/output/codex_usage_audit.json',[])
    forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert result['admission']['predecessor_status']=='ERROR'
    assert result['model_usage']['confirmed_total_tokens'] is None


def test_corrupted_usage_does_not_cover_original_failure(tmp_path,monkeypatch):
    terminal(tmp_path); output=failed_provider(tmp_path)
    (output/'codex_events.jsonl').write_text('changed')
    forbid_work(monkeypatch)
    result=entry.recover_existing(tmp_path,tmp_path/'revision',{})
    assert 'required provider usage missing' in result['reason']
    assert result['provider_failures']==[]
    assert result['model_usage']['confirmed_total_tokens'] is None
    assert 'event stream changed' in result['model_usage']['diagnostic_error']


def test_harness_stops_cleanly_before_asset_route_on_initial_error(tmp_path,monkeypatch):
    """Fake adapters test routing only; no synthetic ACCEPTED/native claim."""
    baseline=tmp_path/'baseline'; production=tmp_path/'retained'
    immutable_json(baseline/'result.json',{'production_root':str(production)})
    immutable_json(production/'proposal.json',{'recipe':[{'tool_id':'create_cloth_patch',
        'parameters':{'object_id':'base','segments':[20,20]}}]})
    monkeypatch.setattr(entry,'BASELINE',baseline)
    def prepare(root,*args,**kwargs):
        for name in ('request.json','owner_package.json','owner_intent.json','production_policy.json'):
            immutable_json(root/name,{})
    monkeypatch.setattr(entry,'prepare',prepare)
    monkeypatch.setattr(entry,'assemble_initial_recipe',lambda request,package,intent,response:response)
    monkeypatch.setattr(entry,'configure',lambda *a:({'instance_digest':'synthetic'},{}))
    model_calls=[]
    monkeypatch.setattr(entry,'model',lambda *a:model_calls.append(a) or object())
    monkeypatch.setattr(entry,'SceneProduction',lambda *a:SimpleNamespace(run=lambda *a:{'status':'PRODUCED','intent_audit':{}}))
    error={'status':'ERROR','reason':'synthetic initial provider failure','solver_executions':0}
    monkeypatch.setattr(entry,'SceneConstruction',lambda *a:SimpleNamespace(run=lambda *a:error))
    monkeypatch.setattr(entry,'ExecutionBudget',lambda *a:SimpleNamespace(summary=lambda:{'synthetic':True}))
    monkeypatch.setattr(entry,'diagnose',lambda *a:pytest.fail('no native diagnostic authorized'))
    monkeypatch.setattr(entry,'AssetRevisionWorkflow',lambda *a:pytest.fail('no revision authorized'))
    root=tmp_path/'trial'
    assert entry.run(root)==1 and len(model_calls)==1
    result=load(root/'result.json')
    assert result['status']=='NOT_ELIGIBLE' and not result['asset_revision_started']
    assert result['admission']['predecessor_status']=='ERROR'
    assert load(root/'initial/result.json')==error
    assert not (root/'revision_1').exists() and not (root/'pipeline_error.json').exists()


def test_local_cli_shows_provider_cause_without_starting_rework(tmp_path,monkeypatch,capsys):
    import sys
    from tools import msc_local
    terminal(tmp_path); failed_provider(tmp_path); before=tree_hashes(tmp_path)
    forbid_work(monkeypatch)
    monkeypatch.setattr(sys,'argv',['msc_local.py','recover-assets','--output',str(tmp_path),'--execute'])
    assert msc_local.main()==1
    result=json.loads(capsys.readouterr().out)
    assert result['provider_failures'][0]['code']=='serverOverloaded'
    assert result['model_usage']['confirmed_total_tokens'] is None
    assert tree_hashes(tmp_path)==before
