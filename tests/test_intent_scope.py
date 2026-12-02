import copy

import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.intent_ir import COLUMNS, normalize
from clothbenchagent.intent_scope import apply_scope_review, scope_contract, rotation_frame_equivalence
from clothbenchagent.text_owner_review import review_facts
from tests.test_intent_compiler_v2 import compiler_fixture
from tests.test_intent_ir import fixture


def case():
    request,raw,_,_,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('object.count',1,subject='scene'))
    gap=next(f for f in raw['facts'] if f[1]=='time.max_sample_gap')
    gap[5]=['probe','formal']
    raw['facts'] += [row('time.export_every_step',True,subject='scene',phases=['probe','formal']),
                     row('time.restart_from_initial',True,subject='scene',phases=['probe','formal'])]
    intent=normalize(request,raw)
    response=dict(schema_version='intent-scope-review-v1',request_digest=digest(request),
        replacements=[],rejections=[['scene','object.count',raw['facts'][0][-1],'Same named role count, not another physical object.']],unresolved=[])
    for field in ('time.max_sample_gap','time.export_every_step','time.restart_from_initial'):
        f=next(f for f in intent['facts'] if f['field']==field)
        r=[copy.deepcopy(f[k]) for k in COLUMNS];r[5]=['loaded','probe','formal']
        response['replacements'].append(r)
    return request,intent,response


def test_model_scope_extension_preserves_old_facts_and_retraction_proof():
    request,intent,response=case();before=copy.deepcopy(intent)
    result=apply_scope_review(request,intent,response)
    assert intent==before and result['approval'] is False
    assert not any(f['subject']=='scene' and f['field']=='object.count' for f in result['facts'])
    record=result['scope_resolution']['retained_retractions'][0]
    assert record['original_fact']['value']==1
    assert record['proof']['rule']=='declared_role_count_sum_v1'
    assert result['scope_resolution']['prior_canonical_digest']==digest(before)
    assert next(f for f in result['facts'] if f['field']=='time.max_sample_gap')['phases']==['loaded','probe','formal']


@pytest.mark.parametrize('mutation',['number','flag','phase','subject','source','total','role_gap','unsupported_retraction'])
def test_scope_review_does_not_repair_physics_or_remove_conflicts(mutation):
    request,intent,response=case()
    if mutation=='number':response['replacements'][0][2]=.4
    if mutation=='flag':response['replacements'][0][6]=False
    if mutation=='phase':response['replacements'][0][5]=['loaded']
    if mutation=='subject':response['replacements'][0][0]='other'
    if mutation=='source':response['replacements'][0][-1]=['fabricated']
    if mutation=='total':next(f for f in intent['facts'] if f['subject']=='scene' and f['field']=='object.count')['value']=2
    if mutation=='role_gap':next(f for f in intent['facts'] if f['subject']=='cloth' and f['field']=='object.count')['phases']=['probe']
    if mutation=='unsupported_retraction':response['rejections'][0][1]='time.end'
    with pytest.raises(ValueError):apply_scope_review(request,intent,response)


def test_scope_contract_has_no_default_flags_or_independent_labels():
    request,intent,response=case()
    contract=scope_contract(request,intent)
    assert {r['field'] for r in contract['issues'] if r['code']=='zero_duration_phase_scope_review'}=={
        'time.export_every_step','time.restart_from_initial'}
    assert 'expected' not in contract and 'labels' not in contract
    response['replacements']=[];response['unresolved']=['Original scope remains ambiguous.']
    result=apply_scope_review(request,intent,response)
    assert any(i['code']=='scope_review_unresolved' for i in result['issues'])


def rotation_case():
    request,raw,_,_,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('production.from_zero',True,subject='scene',phases=[]))
    intent=normalize(request,raw)
    labels=dict(schema_version='independent-text-review-labels-v1',
        columns=['subject','field','value','unit','frame','phases'],physical_roles=['cloth'],global_physical_fields=[],
        facts=[[copy.deepcopy(f[k]) for k in ('subject','field','value','unit','frame','phases')] for f in intent['facts']])
    next(f for f in intent['facts'] if f['field']=='transform.rotation_axis')['frame']='world'
    return request,intent,labels


def test_first_patch_rotation_equivalence_is_a_proof_not_a_global_axis_alias():
    request,intent,labels=rotation_case()
    result=review_facts(request,intent,labels)
    assert result['status']=='PASS' and len(result['proved_equivalences'])==1
    assert next(f for f in intent['facts'] if f['field']=='transform.rotation_axis')['frame']=='world'


@pytest.mark.parametrize('field,value',[('transform.order',['translate','rotate']),
    ('production.from_zero',False),('geometry.shape','custom'),('transform.rotation_axis',[0,1,0])])
def test_rotation_equivalence_does_not_accept_other_axes_or_unproved_basis(field,value):
    request,intent,labels=rotation_case()
    next(f for f in intent['facts'] if f['field']==field)['value']=value
    assert review_facts(request,intent,labels)['status']=='FAIL'
    if field!='transform.rotation_axis':assert rotation_frame_equivalence(intent,'cloth') is None
