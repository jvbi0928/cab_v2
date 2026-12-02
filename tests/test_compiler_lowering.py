"""Source-preserving compiler elaboration, with no scenario-answer fixtures."""
import copy

import pytest

from clothbenchagent.intent_compiler_v2 import (compile_draft, derive, lower_evidence_dependencies,
    lower_global_check_subjects, lower_package_version, bind_locked_parameter_values)
from clothbenchagent.intent_ir import normalize
from tests.test_intent_compiler_v2 import compiler_fixture
from tests.test_intent_ir import fixture


def test_redundant_grid_placement_is_checked_not_discarded():
    _,_,intent,response,_=compiler_fixture()
    ref=response['scene_package']['checks'][1]['parameters']['references'][0]
    facts=[copy.deepcopy(f) for f in intent['facts'] if f['fact_id'] in ref['facts'] or
           f['field'] in ('transform.translation','transform.order')]
    baseline=derive('grid_reference',facts)
    next(f for f in facts if f['field']=='transform.translation')['value'][0]=1e-14
    with pytest.raises(ValueError,match='contradicts'):derive('grid_reference',facts)
    next(f for f in facts if f['field']=='transform.translation')['value'][0]=0
    next(f for f in facts if f['field']=='transform.order')['value']=['translate','rotate']
    with pytest.raises(ValueError):derive('grid_reference',facts)
    facts=[f for f in facts if f['field']!='transform.order']
    with pytest.raises(ValueError,match='both'):derive('grid_reference',facts)
    assert baseline['center']==[0,0,0]


def test_sourced_role_and_obligation_metadata_preserve_response_and_physics():
    request,_,intent,response,ref=compiler_fixture();before=copy.deepcopy(response)
    response['recipe'][0]['parameters']['task_role']=ref('object.kind','subject')
    response['scene_package']['checks'][0]['subjects']=[ref('object.count','subject')]
    response['scene_package']['checks'][0]['mandatory']=ref('object.count','mandatory')
    model=copy.deepcopy(response)
    proposal,review=compile_draft(request,intent,response)
    assert response==model and not review['canonical_outlet_issues']
    assert proposal['recipe'][0]['parameters']['size']==[1,2]
    assert proposal['scene_package']['checks'][0]['subjects']==['cloth']
    assert proposal['scene_package']['checks'][0]['mandatory'] is True
    response['recipe'][0]['parameters']['task_role']=ref('time.start','subject')
    with pytest.raises(ValueError):compile_draft(request,intent,response)


def global_scope_case():
    fact=dict(subject='scene',field='physics.gravity',domain='scene',phases=['loaded'],fact_id='g')
    resolved={'scene_package':{'roles':{'a':{},'b':{}},'checks':[dict(subjects=['scene'],stage='loaded')]}}
    trace=[dict(target=['scene_package','checks',0,'subjects',0],rule='fact.subject',facts=['g'],source_path=[])]
    return resolved,{'g':fact},trace


def test_global_scope_expands_to_every_role_and_retains_proof():
    r,f,t=global_scope_case();lower_global_check_subjects(r,f,t)
    assert r['scene_package']['checks'][0]['subjects']==['a','b']
    assert t[0]['rule']=='scene_subjects' and t[0]['expanded_roles']==['a','b']


@pytest.mark.parametrize('case',['literal','mixed','workflow','wrong_phase','scene_role','object_total'])
def test_global_scope_is_not_an_untyped_magic_wildcard(case):
    r,f,t=global_scope_case()
    if case=='literal':t=[]
    if case=='mixed':r['scene_package']['checks'][0]['subjects']=['scene','a']
    if case=='workflow':f['g']['domain']='workflow'
    if case=='wrong_phase':f['g']['phases']=['formal']
    if case=='scene_role':r['scene_package']['roles']['scene']={}
    if case=='object_total':f['g']['field']='object.count'
    with pytest.raises(ValueError):lower_global_check_subjects(r,f,t)


def test_scope_metadata_never_counts_as_a_physics_outlet():
    request,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('physics.gravity',[0,-9.81,0],'m/s2',subject='scene',frame='world'))
    intent=normalize(request,raw);f=next(f for f in intent['facts'] if f['field']=='physics.gravity')
    response['scene_package']['checks'][0]['subjects']=[dict(fact=f['fact_id'],part='subject')]
    _,review=compile_draft(request,intent,response)
    assert any(i['field']=='physics.gravity' for i in review['canonical_outlet_issues'])


def test_consumer_input_types_are_added_without_modifying_conditions():
    package={'checks':[
        dict(check_id='grid',predicate_id='geometry.rectangular_grid',parameters={'tolerance':1e-8},evidence_requirements=['vertex_positions']),
        dict(check_id='top',predicate_id='geometry.mesh_validity',parameters={'representation':'shell'},evidence_requirements=['mesh_topology']),
        dict(check_id='v',predicate_id='physics.vector_parameter',parameters={'expected':[1,2,3]},evidence_requirements=['effective_parameter']),
        dict(check_id='e',predicate_id='evidence.effective_quantities',parameters={'quantities':['physics.gravity','material.density']},evidence_requirements=['effective_parameter'])]}
    before=[copy.deepcopy(c['parameters']) for c in package['checks']]
    receipts=lower_evidence_dependencies(package)
    assert len(receipts)==4 and [c['parameters'] for c in package['checks']]==before
    assert all('effective_vector' in c['evidence_requirements'] for c in package['checks'][2:])
    assert all(set(c['evidence_requirements'])=={'mesh_topology','vertex_positions'} for c in package['checks'][:2])
    assert lower_evidence_dependencies(package)==[]


@pytest.mark.parametrize('version,expected',[('1.0','1.0.0'),('12.4','12.4.0'),('1.2.3','1.2.3'),
    ('01.2','01.2'),('x','x'),('1','1'),('1.2-beta','1.2-beta')])
def test_version_shorthand_is_a_narrow_metadata_rule(version,expected):
    p={'package_version':version};record=lower_package_version(p)
    assert p['package_version']==expected
    assert bool(record)==(expected!=version)


def parameter_case():
    package={'parameters':{'material.density':dict(type='number',unit='kg/m3',required=True,
        override_allowed=False,source_refs=['original_text'])}}
    intent={'facts':[dict(field='material.density',value=321,unit='kg/m3',mandatory=True,
        override_allowed=False,fact_id='density')]}
    return package,intent


def test_locked_parameter_binding_uses_exact_sourced_value_and_cannot_be_overridden():
    p,i=parameter_case();t=[];before=copy.deepcopy(i)
    result=bind_locked_parameter_values(p,i,t)
    assert p['parameters']['material.density']['default']==321
    assert p['parameters']['material.density']['override_allowed'] is False and i==before
    assert result[0]['fact_ids']==['density'] and t[0]['rule']=='fact.value'
    assert bind_locked_parameter_values(p,i,t)==[]


@pytest.mark.parametrize('mutation',['missing','conflict','unit','optional_source'])
def test_no_default_for_missing_or_ambiguous_source_nominal(mutation):
    p,i=parameter_case()
    if mutation=='missing':i['facts']=[]
    if mutation=='conflict':i['facts'].append(dict(i['facts'][0],value=322,fact_id='other'))
    if mutation=='unit':i['facts'][0]['unit']='Pa'
    if mutation=='optional_source':i['facts'][0]['mandatory']=False
    with pytest.raises(ValueError,match='unambiguous'):bind_locked_parameter_values(p,i,[])


def test_overridable_parameters_are_not_silently_defaulted():
    p,i=parameter_case();p['parameters']['material.density']['override_allowed']=True
    assert bind_locked_parameter_values(p,i,[])==[]
    assert 'default' not in p['parameters']['material.density']
