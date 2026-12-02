"""Revision receipts are engineering history, never a reset benchmark grant."""
import copy
import pytest

from tools.run_text_scene_pipeline import revision_budgets,amended_request
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.stage_token_allocation import development_policy
from tests.test_scene_package_pipeline import tmp_path


def fixture():
    total={'schema_version':'execution-budget-v1','root':'/unused/total','task_id':'original',
           'limits':{'tokens':600000,'production_runs':2,'solver_runs':9,'proposal_calls':12,'tool_calls':24,'active_seconds':12000}}
    campaign={'root':'/unused/proposals','campaign_id':'original','skill_mode':'off',
        'limits':{'max_tokens':600000,'max_calls':12,'max_seconds':4500},
        'execution_budget':total,'token_allocation':development_policy(600000)}
    spent={'execution_budget':{'totals':{'tokens':60929,'production_runs':0,'solver_runs':0,'proposal_calls':3,'tool_calls':0,'active_seconds':688.1}},
           'proposal_budget':{'totals':{'tokens':60929,'calls':3,'seconds':688.01}}}
    return {'campaign':campaign},spent


def test_failed_calls_are_deducted_before_new_revision(tmp_path):
    old,spent=fixture();before=copy.deepcopy(old)
    result=revision_budgets(tmp_path,old,spent)
    assert old==before
    assert result['limits']=={'max_tokens':539071,'max_calls':9,'max_seconds':3811}
    assert result['execution_budget']['limits']['active_seconds']==11311
    assert result['execution_budget']['limits']['tokens']==539071
    assert result['execution_budget']['limits']['proposal_calls']==9
    assert result['token_allocation']==old['campaign']['token_allocation']


@pytest.mark.parametrize('key,value',[('tokens',600001),('proposal_calls',13),('active_seconds',12001)])
def test_exceeded_total_cannot_receive_another_revision(tmp_path,key,value):
    old,spent=fixture();spent['execution_budget']['totals'][key]=value
    with pytest.raises(ValueError):revision_budgets(tmp_path,old,spent)


def test_revision_cannot_refund_independent_proposal_limits(tmp_path):
    old,spent=fixture();spent['proposal_budget']['totals']['calls']=10
    with pytest.raises(ValueError):revision_budgets(tmp_path,old,spent)


@pytest.mark.parametrize('name,field,value',[('execution_budget','tokens',-1),
    ('execution_budget','proposal_calls',True),('proposal_budget','tokens',float('nan')),
    ('proposal_budget','calls',-1),('proposal_budget','seconds',float('inf'))])
def test_malformed_spent_values_cannot_increase_the_grant(tmp_path,name,field,value):
    old,spent=fixture();spent[name]['totals'][field]=value
    with pytest.raises(ValueError):revision_budgets(tmp_path,old,spent)


def test_new_allocation_version_repartitions_remaining_tokens_without_refund(tmp_path):
    old,spent=fixture();before=copy.deepcopy(old)
    spent['execution_budget']['totals']['tokens']=209773
    spent['proposal_budget']['totals']['tokens']=209773
    result=revision_budgets(tmp_path,old,spent,'remaining-cap-v2')
    assert old==before and result['limits']['max_tokens']==390227
    assert result['execution_budget']['limits']['tokens']==390227
    assert result['token_allocation']['stages']['author_extract']['max_tokens_per_call']==50000
    assert result['token_allocation']['stages']['author_extract']['reserve_after_tokens']==234136
    with pytest.raises(ValueError):revision_budgets(tmp_path,old,spent)
    with pytest.raises(ValueError):revision_budgets(tmp_path,old,spent,'invented')


def amendment_fixture():
    request={'schema_version':'production-request-v1','request_id':'prior','original_text':'Only one cloth. Collision enabled.',
        'units':'m-s-kg','up_axis':'y','handedness':'right','source_refs':['original_text']}
    record={'schema_version':'text-input-amendment-v1','parent_request_digest':digest(request),
        'user_message':'开启','append_text':'Enable self-collision, without requiring a contact event.'}
    return request,record


def test_append_only_amendment_preserves_input_and_requires_new_identity():
    request,record=amendment_fixture();before=copy.deepcopy(request)
    result=amended_request(request,record,'new-input')
    assert request==before
    assert result['original_text']==before['original_text']+'\n\n'+record['append_text']+'\n'
    assert result['source_refs']==request['source_refs']
    assert digest(result)!=digest(request)
    with pytest.raises(ValueError):amended_request(request,record,'prior')


@pytest.mark.parametrize('key,value',[('parent_request_digest','0'*64),('schema_version','unknown'),
    ('append_text',''),('append_text','x'*20001),('user_message',None),('approved',True)])
def test_amendment_cannot_retarget_or_approve_or_omit_context(key,value):
    request,record=amendment_fixture();record[key]=value
    with pytest.raises(ValueError):amended_request(request,record,'new-input')


def prepared_amendment(tmp_path,monkeypatch):
    import json
    import tools.run_text_scene_pipeline as pipeline
    from clothbenchagent.contracts.scene_package import file_digest
    request,record=amendment_fixture();old,spent=fixture();old['request']=request
    spent['execution_budget']['token_accounting']={'complete':True}
    text=tmp_path/'docs/development_texts/two_pins_complete_zh.txt'
    text.parent.mkdir(parents=True);text.write_text(request['original_text'])
    old['source_files']={'docs/development_texts/two_pins_complete_zh.txt':file_digest(text)}
    amendment=tmp_path/'amendment.json';amendment.write_text(json.dumps(record))
    def manifest(extra=()):
        return {name:file_digest(tmp_path/name) for name in ['docs/development_texts/two_pins_complete_zh.txt']+list(extra)}
    monkeypatch.setattr(pipeline,'ROOT',tmp_path)
    monkeypatch.setattr(pipeline,'sources',manifest)
    monkeypatch.setattr(pipeline,'retained_costs',lambda _: (old,spent,{'old_failure.json':'retained-hash'}))
    root=tmp_path/'new-input'
    plan=pipeline.prepare(root,tmp_path/'prior',amendment)
    return pipeline,root,plan,amendment


def test_prepared_amendment_freezes_source_and_deducts_prior_costs(tmp_path,monkeypatch):
    pipeline,root,plan,amendment=prepared_amendment(tmp_path,monkeypatch)
    assert pipeline.verify(root,True)==plan
    assert plan['campaign']['limits']['max_tokens']==539071
    assert plan['campaign']['limits']['max_calls']==9
    assert plan['history']['cumulative_totals']['proposal_budget']['tokens']==60929
    assert plan['input_amendment']['value']['user_message']=='开启'
    assert not (root/'authoring').exists()
    amendment.write_text('{}')
    assert pipeline.verify(root)==plan  # historical frozen copy remains valid
    with pytest.raises(ValueError,match='code changed'):pipeline.verify(root,True)


def test_current_base_file_cannot_be_silently_edited_for_a_revision(tmp_path,monkeypatch):
    pipeline,root,plan,amendment=prepared_amendment(tmp_path,monkeypatch)
    (tmp_path/'docs/development_texts/two_pins_complete_zh.txt').write_text('Replacement input')
    with pytest.raises(ValueError,match='base input file changed'):
        pipeline.prepare(tmp_path/'another-input',tmp_path/'prior',amendment)
    assert not (tmp_path/'another-input').exists()


@pytest.mark.parametrize('case',['input','record','snapshot','remove_binding'])
def test_amended_plan_tampering_does_not_pass_history_validation(tmp_path,monkeypatch,case):
    import json
    pipeline,root,plan,_=prepared_amendment(tmp_path,monkeypatch)
    if case=='input':plan['request']['original_text']=plan['request']['original_text'].replace('one cloth','two cloths')
    if case=='record':plan['input_amendment']['value']['append_text']='Change the material too.'
    if case=='snapshot':(root/'source_snapshot/amendment.json').write_text('{}')
    if case=='remove_binding':plan.pop('input_amendment')
    (root/'pipeline_plan.json').write_text(json.dumps(plan))
    with pytest.raises(ValueError):pipeline.verify(root)


def test_amendment_cannot_reset_the_campaign_as_a_fresh_run(tmp_path,monkeypatch):
    import tools.run_text_scene_pipeline as pipeline
    monkeypatch.setattr(pipeline,'ROOT',tmp_path)
    text=tmp_path/'docs/development_texts/two_pins_complete_zh.txt'
    text.parent.mkdir(parents=True);text.write_text('Synthetic input')
    with pytest.raises(ValueError,match='retained prior work'):
        pipeline.prepare(tmp_path/'new-input',amendment=tmp_path/'amendment.json')
    assert not (tmp_path/'new-input').exists()
