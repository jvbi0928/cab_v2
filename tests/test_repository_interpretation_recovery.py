"""Synthetic lineage/budget tests; these are not model or physics evidence."""
import copy
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_revision import parent
from tests.test_workspace_scene import raw_reading,policy
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import repository_interpretation_recovery as recovery
from clothbenchagent import repository_target_recovery as target
from clothbenchagent.workspace_revision import accounting


def leaf(root,*,metered=False,calls=3,tokens=30,seconds=9,limits=None,local=None):
    request=dict(original_text='All synthetic fixture requirements.')
    immutable_json(root/'request.json',request);immutable_json(root/'engineering_policy.json',policy())
    limits=limits or dict(calls=6,seconds=100,tokens=100)
    campaign=dict(root=str(root/'interpretation_budget'),limits={'max_'+k:v for k,v in limits.items()},
        skill_mode='off',campaign_id=root.name)
    if metered:campaign['token_mode']='observe_only'
    report=dict(schema_version='shared-proposal-budget-report-v1',campaign=campaign,limits=limits,
        totals=dict(calls=calls,seconds=seconds,tokens=tokens),calls=[dict(id=i,status='COMPLETE') for i in range(calls)],
        token_accounting=dict(complete=True,confirmed_total_tokens=tokens,accounted_tokens=tokens))
    immutable_json(root/'authoring/authority.json',dict(request_digest=digest(request),limits=local or dict(max_calls=6,max_seconds=100)))
    for i in range(calls):
        p=root/'authoring/calls'/str(i);context=dict(synthetic=i);response=raw_reading()
        immutable_json(p/'context.json',context);immutable_json(p/'response.json',response)
        immutable_json(p/'receipt.json',dict(status='RETURNED',context_digest=digest(context),response_digest=digest(response),wall_seconds=seconds/calls))
    immutable_json(root/'result.json',dict(status='STOPPED',stage='text_interpretation',scene_accepted=False,interpretation_budget=report))
    return dict(schema_version='parser-metered-settlement-v1' if metered else 'parser-reservation-settlement-v1',
        source_root=str(root),charged_tokens=tokens,previous_reservation=None if metered else limits['tokens'],
        released_reservation=0 if metered else limits['tokens']-tokens,report=report,
        bindings={str(p):file_digest(p) for p in root.rglob('*.json')})


def fixture(tmp_path,monkeypatch,*,metered=False):
    (tmp_path/'parent').mkdir();w=parent(tmp_path/'parent');cost=accounting(w.root)
    root=tmp_path/'failed';row=leaf(root,metered=metered)
    immutable_json(root/'handoff.json',dict(schema_version='repository-target-handoff-v1',selection={'synthetic':True},
        inherited_accounting=cost,extension={'additional_tokens':0,'additional_tool_calls':0,'reason':'fixture'},
        target_workspace=str(root/'workspace'),target_token_ceiling=None if metered else 9900,
        cumulative_token_ceiling=None if metered else 10000,parser_token_reservation=100))
    immutable_json(w.owner/'revision_successor.json',dict(child=str(root/'workspace'),parent_accounting_digest=digest(cost)))
    def settle(path,*,failed_interpretation=False):
        assert Path(path)==root and failed_interpretation
        return copy.deepcopy(row)
    monkeypatch.setattr(target,'settle_parser',settle)
    return w,root,row


@pytest.mark.parametrize('metered',[False,True])
def test_recovery_keeps_unique_original_claim_and_cost(tmp_path,monkeypatch,metered):
    w,root,row=fixture(tmp_path,monkeypatch,metered=metered)
    before={str(p):file_digest(p) for p in root.rglob('*') if p.is_file()}
    old_claim=file_digest(w.owner/'revision_successor.json');cost=accounting(w.root)
    child=tmp_path/'child';record=recovery.reserve(root,child)
    assert record['balance']['shared_limits']==dict(max_calls=3,max_seconds=91,max_tokens=100 if metered else 70)
    assert record['balance']['authoring_limits']==dict(max_calls=3,max_seconds=91)
    assert load(child/'handoff.json')['inherited_accounting']==cost
    assert file_digest(w.owner/'revision_successor.json')==old_claim
    assert all(file_digest(p)==sha for p,sha in before.items())
    assert not (root/'workspace').exists() and not (child/'workspace').exists()
    assert recovery.verify_ownership(child,cost)['reservation_root']==str(root)
    with pytest.raises(ValueError,match='already handed off'):recovery.reserve(root,tmp_path/'branch')
    with pytest.raises(ValueError,match='already handed off'):recovery.verify_ownership(root,cost)


@pytest.mark.parametrize('fault',['request','policy','claim','integration_grant','selection','snapshot','result','workspace'])
def test_recovery_rejects_tampering(tmp_path,monkeypatch,fault):
    w,root,row=fixture(tmp_path,monkeypatch);child=tmp_path/'child';recovery.reserve(root,child)
    if fault=='request':(child/'request.json').write_text('{}')
    if fault=='policy':(child/'engineering_policy.json').write_text('{}')
    if fault=='claim':(root/'interpretation_successor.json').write_text('{}')
    if fault in ('integration_grant','selection'):
        h=load(child/'handoff.json');h['extension' if fault=='integration_grant' else 'selection']={'changed':True}
        (child/'handoff.json').write_text(json.dumps(h))
    if fault=='snapshot':(child/'prior_segment_settlement.json').write_text('{}')
    if fault=='result':(root/'result.json').write_text('{}')
    if fault=='workspace':(root/'workspace').mkdir()
    with pytest.raises((ValueError,KeyError)):recovery.verify_ownership(child,accounting(w.root))


@pytest.mark.parametrize('metered',[False,True])
def test_combined_settlement_does_not_forget_old_cost_or_double_count(tmp_path,metered):
    first=tmp_path/'first';a=leaf(first,metered=metered)
    second=tmp_path/'second';b=leaf(second,metered=metered,calls=2,tokens=25,seconds=8,
        limits=dict(calls=3,seconds=91,tokens=100 if metered else 70),local=dict(max_calls=3,max_seconds=91))
    pa=immutable_json(tmp_path/'a.json',a);pb=immutable_json(tmp_path/'b.json',b)
    combined=recovery.combine_settlements([pa,pb]);path=immutable_json(tmp_path/'combined.json',combined)
    assert target.verify_settlement(path)==combined
    assert combined['charged_tokens']==55 and combined['report']['totals']==dict(calls=5,seconds=17,tokens=55)
    assert combined['released_reservation']==(0 if metered else 45)
    with pytest.raises(ValueError,match='twice'):recovery.combine_settlements([pa,pa])
    combined['charged_tokens']=25;path.write_text(json.dumps(combined))
    with pytest.raises(ValueError,match='differs'):target.verify_settlement(path)


@pytest.mark.parametrize('fault',['calls','seconds','tokens','local','task','mode'])
def test_lineage_never_increases_remaining_allowance(tmp_path,fault):
    a=leaf(tmp_path/'a');limits=dict(calls=3,seconds=91,tokens=70);local=dict(max_calls=3,max_seconds=91)
    if fault in limits:limits[fault]+=1
    if fault=='local':local['max_calls']+=1
    b=leaf(tmp_path/'b',calls=2,tokens=20,seconds=4,limits=limits,local=local,metered=fault=='mode')
    if fault=='task':
        p=tmp_path/'b/request.json';p.write_text('{}');b['bindings'][str(p)]=file_digest(p)
    pa=immutable_json(tmp_path/'sa.json',a);pb=immutable_json(tmp_path/'sb.json',b)
    with pytest.raises(ValueError):recovery.combine_settlements([pa,pb])


def test_insufficient_calls_does_not_claim_recovery(tmp_path,monkeypatch):
    w,root,row=fixture(tmp_path,monkeypatch);row['report']['totals']['calls']=5
    with pytest.raises(ValueError,match='two independent'):recovery.reserve(root,tmp_path/'child')
    assert not (tmp_path/'child').exists() and not (root/'interpretation_successor.json').exists()


@pytest.mark.parametrize('fault',['workspace','normalized_plan','requirements','wrong_stage'])
def test_failed_parser_settlement_rejects_native_or_parsed_states_before_transport(tmp_path,fault):
    root=tmp_path/'failed';leaf(root)
    if fault=='workspace':(root/'workspace').mkdir()
    elif fault=='wrong_stage':
        p=root/'result.json';v=load(p);v['stage']='target_authoring_execution';p.write_text(json.dumps(v))
    else:immutable_json(root/(fault+'.json'),{})
    with pytest.raises(ValueError,match='pre-plan'):target.settle_parser(root,failed_interpretation=True)


def test_interpret_honors_remaining_calls_and_never_substitutes_an_answer(tmp_path):
    from clothbenchagent.workspace_scene import interpret
    seen=[]
    def a(context):seen.append(context);return raw_reading()
    def b(context):
        seen.append(context);r=raw_reading();r['groups'][0]['geometry']['size'][0]=.9;return r
    with pytest.raises(ValueError,match='budget exhausted'):
        interpret(tmp_path,dict(original_text='All synthetic fixture requirements.'),policy(),[a,b],
            authoring_limits=dict(max_calls=3,max_seconds=100))
    assert len(seen)==3 and not (tmp_path/'normalized_plan.json').exists()
    assert 'feedback' not in seen[0] and 'feedback' not in seen[1]


def test_workspace_revision_verifies_recovery_chain(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from clothbenchagent.workspace_revision import verify
    w,root,row=fixture(tmp_path,monkeypatch);child=tmp_path/'child';recovery.reserve(root,child)
    workspace=SimpleNamespace(root=child/'workspace',owner=child/'workspace/owner')
    cost=accounting(w.root)
    immutable_json(workspace.owner/'revision.json',dict(inherited_accounting=cost,interpretation_handoff=str(child),
        handoff_sha256=file_digest(child/'handoff.json')))
    assert verify(workspace)==cost
    (root/'result.json').write_text('{}')
    with pytest.raises(ValueError,match='evidence changed'):verify(workspace)


def test_second_recovery_inherits_all_prior_segments_not_only_latest(tmp_path,monkeypatch):
    w,root,a=fixture(tmp_path,monkeypatch);child=tmp_path/'child';recovery.reserve(root,child)
    b=leaf(child,calls=1,tokens=10,seconds=4,limits=dict(calls=3,seconds=91,tokens=70),
        local=dict(max_calls=3,max_seconds=91))
    monkeypatch.setattr(target,'settle_parser',lambda *args,**kw:copy.deepcopy(b))
    grandchild=tmp_path/'grandchild';record=recovery.reserve(child,grandchild)
    assert record['balance']['totals']==dict(calls=4,seconds=13,tokens=40)
    assert record['balance']['shared_limits']==dict(max_calls=2,max_seconds=87,max_tokens=60)
    assert len(record['prior_segments'])==2
    assert recovery.verify_ownership(grandchild,accounting(w.root))['reservation_root']==str(root)
    with pytest.raises(ValueError,match='already handed off'):recovery.reserve(child,tmp_path/'branch')


@pytest.mark.parametrize('fault',['unknown','receipt','time'])
def test_unsettled_or_changed_history_cannot_be_released(tmp_path,fault):
    root=tmp_path/'a';row=leaf(root)
    if fault=='unknown':row['report']['token_accounting']['complete']=False
    if fault=='receipt':(root/'authoring/calls/0/receipt.json').unlink()
    if fault=='time':
        p=root/'authoring/calls/0/receipt.json';v=load(p);v['wall_seconds']=-1;p.write_text(json.dumps(v))
        row['bindings'][str(p)]=file_digest(p)
    path=immutable_json(tmp_path/'leaf.json',row)
    with pytest.raises((ValueError,FileNotFoundError)):recovery.combine_settlements([path])
