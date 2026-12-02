"""Synthetic protocol tests; no claims about model or solver success."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent import intent_semantics as sem, intent_resolution as res
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.intent_authoring import author_from_text
from clothbenchagent.intent_authoring_v3 import Journal
from tests.test_intent_ir import fixture
from tests.test_intent_compiler_v2 import compiler_fixture
from tests.test_scene_package_pipeline import tmp_path


def scoped(raw):
    value=copy.deepcopy(raw); value['schema_version']='intent-extraction-v3'
    for row in value['facts']:
        domain=sem.legacy.FIELDS[row[1]]['domain']
        scope=domain if domain in ('workflow','production') else (
            'initial' if row[1].startswith('geometry.') else 'stage' if row[1].startswith('time.') else 'throughout')
        scope=sem.required_scope(row[1]) or scope
        row += [scope,'explicit']
    return value


def readings():
    req,raw,row=fixture(); a=scoped(raw); b=copy.deepcopy(a)
    b['facts'][5][2]=[1,3]; b['facts'][6][2]=[5,6]
    first,second=sem.normalize(req,a),sem.normalize(req,b)
    return req,a,b,first,second,res.inventory(req,first,second)


def answer(req,ledger,raw,ids=None):
    decisions={}
    for item in ledger['items']:
        if ids is not None and item['issue_id'] not in ids:
            continue
        rows=[r for r in raw['facts'] if (r[0],r[1],r[4])==tuple(item['target'])]
        decisions[item['issue_id']]=dict(action='replace',facts=copy.deepcopy(rows),auxiliary=None,
            source_units=sorted({s for r in rows for s in r[8]}),reason='The source states this original requirement.')
    return dict(schema_version='intent-resolution-v1',request_digest=digest(req),ledger_digest=digest(ledger),decisions=decisions)


def full_fixture():
    req,raw,_,compiled,_=compiler_fixture(); _,_,row=fixture()
    raw['facts'] += [row('time.step',.02,'s',subject='scene'),row('time.advance_physics',False,subject='scene'),
        row('time.restart_from_initial',True,subject='scene'),row('time.export_every_step',True,subject='scene'),
        row('evidence.complete_sampling',True,subject='scene')]
    original=scoped(raw)
    for r in original['facts']:
        if r[1] in ('geometry.row_axis','geometry.column_axis'):
            r[5]=[]; r[9]='production'
    intent=sem.normalize(req,original); lowered=sem.lower(req,intent)
    old_facts={f['field']:f for f in sem.legacy.normalize(req,raw)['facts']}
    new_facts={f['field']:f for f in lowered['facts']}
    # Source references from the existing synthetic compiler fixture retain IDs
    # because its scientific V2 rows are unchanged by the V3 proof lowering.
    assert all(old_facts[k]['fact_id']==new_facts[k]['fact_id'] for k in old_facts)
    ref=lambda k:{'fact':new_facts[k]['fact_id']}
    check=copy.deepcopy(compiled['scene_package']['checks'][0])
    check.update(check_id='stage',predicate_id='execution.stage_policy',
        parameters={k:ref(v) for k,v in (
            ('advance_physics','time.advance_physics'),('export_every_step','time.export_every_step'),
            ('restart_from_initial','time.restart_from_initial'),('complete_sampling','evidence.complete_sampling'),('dt','time.step'))},
        evidence_requirements=['execution_state'])
    compiled['scene_package']['checks'].append(check)
    return req,original,intent,lowered,compiled


def test_explicit_local_and_world_centers_do_not_conflict():
    req,raw,_=fixture(); a=scoped(raw)
    local=copy.deepcopy(a['facts'][-1]); local[4]='local'; local[5]=[]; local[9]='production'
    a['facts'].append(local)
    r=sem.normalize(req,a)
    assert not r['issues'] and len([f for f in r['facts'] if f['field']=='geometry.center'])==2
    changed=copy.deepcopy(a); changed['facts'].reverse()
    assert sem.normalize(req,changed)['facts']==r['facts']


def test_global_scope_expands_to_all_roles_but_not_other_roles_material():
    req,raw,row=fixture(); a=scoped(raw)
    extra=copy.deepcopy(a['facts'])
    for r in extra:r[0]='second_cloth'
    a['facts']+=extra
    a['facts'].append(row('material.density',10,'kg/m3',subject='scene')+['throughout','explicit'])
    global_read=sem.normalize(req,a)
    assert {f['subject'] for f in global_read['facts'] if f['field']=='material.density'}=={'cloth','second_cloth'}
    b=copy.deepcopy(a); b['facts'][-1][0]='cloth'
    one=sem.normalize(req,b)
    assert res.inventory(req,global_read,one)['items']
    b['facts'].append(row('material.density',20,'kg/m3',subject='second_cloth')+['throughout','explicit'])
    distinct=sem.normalize(req,b)
    assert {f['value'] for f in distinct['facts'] if f['field']=='material.density'}=={10,20}


def test_equivalent_policy_scope_is_not_a_false_disagreement():
    req,raw,row=fixture(); a=scoped(raw)
    a['facts'].append(row('production.from_zero',True,subject='scene',phases=[])+['production','explicit'])
    b=copy.deepcopy(a); b['facts'][-1][0]='cloth'
    assert not res.inventory(req,sem.normalize(req,a),sem.normalize(req,b))['items']


def test_partial_decision_tracks_exact_missing_ids_and_accepts_only_pending_patch():
    req,a,b,first,second,ledger=readings(); ids=[i['issue_id'] for i in ledger['items']]
    assert len(ids)==2
    candidate,progress=res.apply(req,ledger,ids,first,answer(req,ledger,a,ids[:1]))
    assert progress['accepted']==ids[:1] and progress['pending']==ids[1:]
    assert progress['errors'][0]['code']=='missing_decision'
    final,done=res.apply(req,ledger,progress['pending'],candidate,answer(req,ledger,a,ids[1:]))
    assert not done['pending'] and not final['issues'] and not final['approval']
    with pytest.raises(ValueError,match='already handled'):
        res.apply(req,ledger,ids[1:],candidate,answer(req,ledger,a))


@pytest.mark.parametrize('attack',['unknown_id','wrong_identity','unrelated_field','erase_dimension','bad_source','missing_scope'])
def test_resolution_rejects_unsafe_or_incomplete_patches(attack):
    req,a,b,first,second,ledger=readings(); ids=[i['issue_id'] for i in ledger['items']]
    response=answer(req,ledger,a); ident=ids[0]; decision=response['decisions'][ident]
    if attack=='unknown_id':response['decisions']['invented']=decision
    if attack=='wrong_identity':response['ledger_digest']='0'*64
    if attack=='unrelated_field':decision['facts'][0][1]='material.density'
    if attack=='erase_dimension':decision.update(action='reject',facts=[])
    if attack=='bad_source':decision['source_units']=['not_a_sentence']
    if attack=='missing_scope':decision['facts'][0].pop()
    if attack in ('unknown_id','wrong_identity'):
        with pytest.raises(ValueError):res.apply(req,ledger,ids,first,response)
    else:
        _,progress=res.apply(req,ledger,ids,first,response)
        assert ident in progress['pending'] and progress['errors']


def test_initial_scope_lowers_only_with_retained_restart_obligations():
    req,raw,intent,lowered,compiled=full_fixture()
    assert not lowered['issues'] and lowered['semantic_source_v3']==intent
    sem.validate_lowering(req,lowered)
    changed=copy.deepcopy(intent)
    next(f for f in changed['facts'] if f['field']=='time.restart_from_initial')['value']=False
    with pytest.raises(ValueError,match='restart'):sem.lower(req,changed)
    tampered=copy.deepcopy(lowered); tampered['facts'][0]['value']=999
    with pytest.raises(ValueError,match='altered'):sem.validate_lowering(req,tampered)


def test_scoped_compilation_replays_proofs_and_requires_actual_consumers():
    from clothbenchagent.intent_compiler_v2 import compile_draft
    req,raw,intent,lowered,compiled=full_fixture()
    proposal,review=compile_draft(req,lowered,compiled)
    assert review['canonical_outlets_complete'] and not review['definition_review']['issues']
    assert not proposal['scene_package']['canonical_intent']['approval']
    compiled['scene_package']['checks'].pop()
    with pytest.raises(ValueError,match='restart/export'):compile_draft(req,lowered,compiled)


def test_no_initial_instant_is_silently_changed_to_whole_trajectory():
    req,raw,intent,lowered,compiled=full_fixture()
    changed=copy.deepcopy(raw)
    next(r for r in changed['facts'] if r[1]=='geometry.center')[9]='throughout'
    other=sem.normalize(req,changed)
    assert res.inventory(req,intent,other)['items']


class Provider:
    spec={}
    def __init__(self,callback):self.callback=callback; self.calls=0
    def __call__(self,context):
        self.calls+=1
        response=self.callback(context)
        self.last_receipt=dict(context_digest=digest(context),token_usage_complete=True,
            usage=dict(input_tokens=10,output_tokens=5))
        return response


def test_authoring_recovers_partial_response_and_terminal_resume_does_not_reinvoke(tmp_path):
    req,raw,intent,lowered,compiled=full_fixture(); blind=copy.deepcopy(raw)
    next(r for r in blind['facts'] if r[1]=='geometry.size')[2]=[1,3]
    next(r for r in blind['facts'] if r[1]=='geometry.grid_cells')[2]=[5,6]
    first,second=sem.normalize(req,raw),sem.normalize(req,blind); ledger=res.inventory(req,first,second)
    ids=[i['issue_id'] for i in ledger['items']]
    def extract(c):
        if c['schema_version']=='intent-extraction-contract-v3':return copy.deepcopy(raw)
        selected=c['required_issue_ids']
        # First repair deliberately omits one response; next repairs only that ID.
        if len(selected)>1:selected=selected[:1]
        return answer(req,ledger,raw,selected)
    a=Provider(extract); b=Provider(lambda _:copy.deepcopy(blind)); c=Provider(lambda _:copy.deepcopy(compiled))
    args=(req['original_text'],req['request_id'],a,c,b,tmp_path/'run')
    result=author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3')
    assert result['status']=='DRAFT_REQUIRES_OWNER_REVIEW',result['issues']
    assert result['agent_calls']==5 and result['agent_tokens']==75
    assert result['solver_executions']==0 and result['asset_generation_calls']==0
    before=(a.calls,b.calls,c.calls)
    cached=author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3',resume=True)
    assert cached==result and (a.calls,b.calls,c.calls)==before


def test_crash_after_completed_call_replays_without_second_model_call(tmp_path,monkeypatch):
    req,raw,intent,lowered,compiled=full_fixture()
    a=Provider(lambda _:copy.deepcopy(raw)); b=Provider(lambda _:copy.deepcopy(raw)); c=Provider(lambda _:copy.deepcopy(compiled))
    args=(req['original_text'],req['request_id'],a,c,b,tmp_path/'run')
    original=Journal.validation
    def crash(self,value):raise KeyboardInterrupt()
    monkeypatch.setattr(Journal,'validation',crash)
    with pytest.raises(KeyboardInterrupt):
        author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3')
    assert a.calls==1
    monkeypatch.setattr(Journal,'validation',original)
    result=author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3',resume=True)
    assert result['status']=='DRAFT_REQUIRES_OWNER_REVIEW',result['issues']
    assert a.calls==1 and b.calls==1 and c.calls==1 and result['agent_tokens']==45
    with pytest.raises(ValueError,match='immutable'):
        author_from_text(*args,max_calls=7,max_seconds=30,protocol_version='v3',resume=True)


def test_actual_failed_v2_response_reports_all_13_missing_pairs_without_model_calls():
    root=Path(__file__).resolve().parents[1]/'output/text_e2e_clear_20261105_r01'
    if not root.exists():pytest.skip('local retained experiment not distributed with source')
    request=load(root/'request.json'); readings=load(root/'authoring/interpretations.json')
    response=load(root/'authoring/calls/2/response.json')
    with pytest.raises(ValueError) as error:
        sem.legacy.reconcile(request,readings['first'],readings['blind'],response)
    assert len(error.value.missing_pairs)==13
    assert [list(p) for p in error.value.missing_pairs]==load(root/'diagnostic_review.json')['unhandled_pairs']


def test_agreed_phase_cannot_be_weakened_inside_a_disputed_group():
    req,a,b,first,second,_=readings()
    for raw in (a,b):
        r=copy.deepcopy(next(r for r in a['facts'] if r[1]=='geometry.size'))
        r[5]=['formal']; raw['facts'].append(r)
    first,second=sem.normalize(req,a),sem.normalize(req,b)
    ledger=res.inventory(req,first,second); ids=[i['issue_id'] for i in ledger['items']]
    response=answer(req,ledger,a)
    issue=next(i for i in ledger['items'] if i['target'][1]=='geometry.size')
    row=next(r for r in response['decisions'][issue['issue_id']]['facts'] if r[5]==['formal'])
    row[6]=False
    _,progress=res.apply(req,ledger,ids,first,response)
    assert issue['issue_id'] in progress['pending']
    assert any('agreed source obligation' in e.get('reason','') for e in progress['errors'])


def test_auxiliary_resolution_exposes_both_readings_and_preserves_agreed_investigation():
    req,raw,intent,lowered,compiled=full_fixture()
    raw['investigations']=[['native_material_mapping','cloth',['text_0']]]
    other=copy.deepcopy(raw)
    other['investigations'].append(['native_material_mapping','another_role',['text_0']])
    first,second=sem.normalize(req,raw),sem.normalize(req,other)
    ledger=res.inventory(req,first,second); ids=[i['issue_id'] for i in ledger['items']]
    context=res.contract(req,ledger,ids,first)
    assert context['pending_items'][0]['auxiliary_readings'][1]['investigations']==other['investigations']
    auxiliary={s:copy.deepcopy(raw[s]) for s in sem.AUXILIARY}
    response=answer(req,ledger,raw,[])
    response['decisions'][ids[0]]=dict(action='replace',facts=[],auxiliary=auxiliary,
        source_units=['text_0'],reason='No other role is declared in the text.')
    _,progress=res.apply(req,ledger,ids,first,response)
    assert not progress['pending']
    auxiliary['investigations']=[]
    _,progress=res.apply(req,ledger,ids,first,response)
    assert progress['pending']==ids
    assert 'agreed implementation obligation' in progress['errors'][0]['reason']


@pytest.mark.parametrize('mode',['explicit_unresolved','no_progress'])
def test_bounded_failures_do_not_reach_compilation_or_execution(tmp_path,mode):
    req,raw,intent,lowered,compiled=full_fixture(); blind=copy.deepcopy(raw)
    next(r for r in blind['facts'] if r[1]=='geometry.size')[2]=[1,3]
    ledger=res.inventory(req,sem.normalize(req,raw),sem.normalize(req,blind))
    def extract(context):
        if context['schema_version']=='intent-extraction-contract-v3':return raw
        response=answer(req,ledger,raw,[])
        if mode=='explicit_unresolved':
            response['decisions']={ident:dict(action='unresolved',facts=[],auxiliary=None,
                source_units=['text_0'],reason='Source could not be resolved without inventing a value.')
                for ident in context['required_issue_ids']}
        return response
    a=Provider(extract); b=Provider(lambda _:blind); c=Provider(lambda _:compiled)
    result=author_from_text(req['original_text'],req['request_id'],a,c,b,tmp_path/'run',
        max_calls=6,max_seconds=30,protocol_version='v3')
    assert result['status']=='UNRESOLVED' and c.calls==0
    assert result['agent_calls']==(3 if mode=='explicit_unresolved' else 4)
    assert result['agent_tokens']==15*result['agent_calls']
    assert result['solver_executions']==result['asset_generation_calls']==0
    assert any(i['code']=='unresolved_issue' for i in result['issues'])


def test_missing_receipt_does_not_turn_an_inflight_call_into_a_free_retry(tmp_path,monkeypatch):
    from clothbenchagent import intent_authoring_v3 as controller
    req,raw,intent,lowered,compiled=full_fixture()
    a=Provider(lambda _:raw); b=Provider(lambda _:raw); c=Provider(lambda _:compiled)
    original=controller.immutable_json
    def crash(path,value):
        if path.name=='receipt.json':raise KeyboardInterrupt()
        return original(path,value)
    monkeypatch.setattr(controller,'immutable_json',crash)
    args=(req['original_text'],req['request_id'],a,c,b,tmp_path/'run')
    with pytest.raises(KeyboardInterrupt):
        author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3')
    monkeypatch.setattr(controller,'immutable_json',original)
    result=author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3',resume=True)
    assert result['status']=='UNRESOLVED' and (a.calls,b.calls,c.calls)==(1,0,0)
    assert result['agent_tokens'] is None and result['agent_seconds'] is None and result['agent_calls']==1
    assert 'unreconciled in-flight call' in result['issues'][0]['reason']
    assert author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3',resume=True)==result


@pytest.mark.parametrize('artifact',['result.json','production_proposal.draft.json','calls/0/validation.json'])
def test_terminal_resume_rejects_artifact_tampering(tmp_path,artifact):
    req,raw,intent,lowered,compiled=full_fixture()
    a=Provider(lambda _:raw); b=Provider(lambda _:raw); c=Provider(lambda _:compiled)
    root=tmp_path/'run'; args=(req['original_text'],req['request_id'],a,c,b,root)
    result=author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3')
    assert result['status']=='DRAFT_REQUIRES_OWNER_REVIEW'
    value=load(root/artifact); value['tampered']=True
    (root/artifact).write_text(json.dumps(value))
    with pytest.raises(ValueError,match='artifacts changed'):
        author_from_text(*args,max_calls=6,max_seconds=30,protocol_version='v3',resume=True)
    assert (a.calls,b.calls,c.calls)==(1,1,1)


def test_derived_pitch_requires_math_and_cannot_erase_a_runtime_obligation():
    req,raw,intent,lowered,compiled=full_fixture()
    size=next(r for r in raw['facts'] if r[1]=='geometry.size')
    cells=next(r for r in raw['facts'] if r[1]=='geometry.grid_cells')
    cells[2]=[int(v*2) for v in size[2]]
    spacing=copy.deepcopy(size)
    spacing[1:5]=['geometry.edge_spacing',.5,'m','none']; spacing[10]='derived_grid_spacing'
    raw['facts'].append(spacing)
    lowered=sem.lower(req,sem.normalize(req,raw))
    assert any(p['rule']=='derived_rectangular_cell_pitch_v1' for p in lowered['semantic_lowering_v3']['proofs'])
    spacing[2]=.6
    with pytest.raises(ValueError,match='unproved'):sem.lower(req,sem.normalize(req,raw))
    spacing[9]='throughout'
    with pytest.raises(ValueError,match='trajectory constraint'):sem.normalize(req,raw)


def test_machine_vocabulary_and_batch_feedback_cover_all_row_errors():
    req,raw,intent,lowered,compiled=full_fixture()
    contract=sem.contract(req)
    assert contract['phase_values']==['loaded','probe','formal']
    assert contract['frame_values']==['world','local','none']
    assert all(v['allowed_scopes']==sem.allowed_scopes(k) for k,v in contract['field_catalog'].items())
    damaged=copy.deepcopy(raw)
    damaged['facts'][0][4]=None
    damaged['facts'][1][5]=['load','smoke','full']
    next(r for r in damaged['facts'] if r[1]=='geometry.size')[9]='production'
    with pytest.raises(ValueError) as error:sem.normalize(req,damaged)
    assert {'frame','phases','scope','scope_phases'}.issubset({e['code'] for e in error.value.field_errors})


def test_one_format_retry_receives_all_problems_and_preserves_total_calls(tmp_path):
    req,raw,intent,lowered,compiled=full_fixture(); damaged=copy.deepcopy(raw)
    damaged['facts'][0][4]=None; damaged['facts'][1][5]=['full']
    seen=[]
    def extract(context):
        seen.append(context)
        return damaged if len(seen)==1 else raw
    a=Provider(extract); b=Provider(lambda _:raw); c=Provider(lambda _:compiled)
    result=author_from_text(req['original_text'],req['request_id'],a,c,b,tmp_path/'run',
        max_calls=6,max_seconds=30,protocol_version='v3')
    assert result['status']=='DRAFT_REQUIRES_OWNER_REVIEW',result['issues']
    assert result['agent_calls']==4 and result['agent_tokens']==60
    assert {'frame','phases'}.issubset({e['code'] for e in seen[1]['protocol_correction']['field_errors']})


def test_retained_real_protocol_failure_reports_more_than_the_first_error():
    root=Path(__file__).resolve().parents[1]/'output/text_e2e_recovery_20261105_r01'
    if not (root/'workflow_result.json').is_file():pytest.skip('local retained experiment not distributed with source')
    request=load(root/'request.json'); response=load(root/'authoring/calls/0/response.json')
    with pytest.raises(ValueError) as error:sem.normalize(request,response)
    assert {'frame','phases','scope','derived_scope'}.issubset({e['code'] for e in error.value.field_errors})
    # An offline diagnosis is not a repaired model reading or successful run.
    assert load(root/'workflow_result.json')['status']=='UNRESOLVED'


def test_citation_binding_is_typed_and_never_changes_scientific_values():
    from clothbenchagent.intent_compiler_v2 import compile_draft
    req,raw,intent,lowered,response=full_fixture()
    role=response['scene_package']['roles']['cloth']
    fid=next(f['fact_id'] for f in lowered['facts'] if f['field']=='object.count')
    role['source_refs']=[fid,'original_text'];before=copy.deepcopy(response)
    proposal,review=compile_draft(req,lowered,response)
    assert not review['definition_review']['issues'] and response==before
    package=proposal['scene_package']
    assert package['roles']['cloth']['source_refs']==['original_text']
    bindings=package['intent_compilation']['source_citation_bindings']
    assert bindings[0]['fact_id']==fid and bindings[0]['source_units']
    role['source_refs']=['fact_does_not_exist']
    with pytest.raises(ValueError,match='unknown citation'):compile_draft(req,lowered,response)
    role['source_refs']=[fid]
    response['scene_package']['sources'][fid]={'visibility':'construction'}
    with pytest.raises(ValueError,match='ambiguous'):compile_draft(req,lowered,response)
    response['scene_package']['sources'].pop(fid)
    response['scene_package']['sources']['original_text']['visibility']='evaluation'
    with pytest.raises(ValueError,match='accessible'):compile_draft(req,lowered,response)


def test_retained_real_compilation_replay_keeps_the_original_failure_and_values():
    from clothbenchagent.intent_compiler_v2 import compile_draft
    from clothbenchagent.text_owner_review import review_facts
    root=Path(__file__).resolve().parents[1]/'output/text_e2e_recovery_20261105_r02'
    if not (root/'workflow_result.json').is_file():pytest.skip('local retained experiment not distributed with source')
    request=load(root/'request.json'); intent=load(root/'authoring/canonical_intent.json')
    raw=load(root/'authoring/calls/3/response.json'); before=copy.deepcopy(raw)
    labels=load(root.parents[1]/'docs/development_texts/two_pins_review_v1.json')
    assert review_facts(request,intent,labels)['status']=='PASS'
    proposal,review=compile_draft(request,intent,raw)
    assert review['canonical_outlets_complete'] and not review['definition_review']['issues']
    assert raw==before and len(proposal['scene_package']['checks'])==62
    assert load(root/'workflow_result.json')['status']=='UNRESOLVED'
