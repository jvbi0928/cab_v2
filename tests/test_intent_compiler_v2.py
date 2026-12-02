"""Synthetic source/consumer contracts, not an NLP or simulation success score."""
import copy
import json

import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.intent_compiler_v2 import compile_draft, derive, projection, resolve
from clothbenchagent.intent_ir import normalize
from tests.test_intent_ir import fixture
from tests.test_scene_package_pipeline import package_fixture, tmp_path


def compiler_fixture():
    request,raw,row=fixture()
    raw['facts'][3][5]=['loaded']
    raw['facts'] += [row('production.local_plane','xz',phases=[],frame='local'),
        row('geometry.row_axis','z',frame='local'),row('geometry.column_axis','x',frame='local'),
        row('transform.rotation_axis',[1,0,0],phases=[],frame='local'),
        row('transform.rotation_angle',0,'deg',phases=[]),row('transform.translation',[0,0,0],'m',phases=[],frame='world'),
        row('transform.order',['rotate','translate'],phases=[]),row('geometry.max_error',1e-7,'m'),
        row('time.start',0,'s',subject='scene'),row('time.end',0,'s',subject='scene'),
        row('time.max_sample_gap',.2,'s',subject='scene'),row('time.tolerance',1e-12,'s',subject='scene')]
    p=package_fixture()
    for key,value in p['budgets'].items():
        raw['facts'].append(row('workflow.'+key,value,'s' if key.endswith('seconds') else '1',subject='scene',phases=[]))
    intent=normalize(request,raw);assert not intent['issues']
    facts={f['field']:f for f in intent['facts']}
    def ref(field,part='value'):return {'fact':facts[field]['fact_id'],'part':part}
    def deriv(rule,fields):return {'derive':rule,'facts':[facts[f]['fact_id'] for f in fields]}
    reqs=[{k:r[k] for k in ('requirement_id','mandatory','source_refs')} for r in projection(request,intent)]
    ids=[r['requirement_id'] for r in reqs]
    p.update(definition_status='draft',sources={'original_text':{'kind':'original_text','visibility':'construction',
        'description':request['original_text']}},parameters={},requirements=reqs,
        roles={'cloth':{'count':ref('object.count'),'mode':ref('object.mode'),
            'representations':[ref('object.representation')],'source_refs':['original_text']}},
        phases={'loaded':{'stage':'loaded','time_unit':ref('time.start','unit'),'start':ref('time.start'),
            'end':ref('time.end'),'max_sample_gap':ref('time.max_sample_gap'),'time_tolerance':ref('time.tolerance'),
            'dependencies':[],'source_refs':['original_text']}},budgets={k:ref('workflow.'+k) for k in p['budgets']})
    def check(cid,pid,params,evidence):
        return dict(check_id=cid,requirement_refs=ids,predicate_id=pid,predicate_version='1.0',subjects=['cloth'],stage='loaded',
            phase_ref='loaded',parameters=params,evidence_requirements=evidence,mandatory=True,dependencies=[],source_refs=['original_text'])
    grid_fields=['object.count','geometry.size','geometry.grid_cells','geometry.center','geometry.row_axis','geometry.column_axis',
        'geometry.shape','production.local_plane','transform.rotation_axis','transform.rotation_angle']
    p['checks']=[check('objects','object.inventory',{},['object_state']),
        check('grid','geometry.rectangular_grid',{'references':[deriv('grid_reference',grid_fields)],
            'tolerance':ref('geometry.max_error'),'unit':ref('geometry.size','unit')},['vertex_positions'])]
    def op(name,tool,params,deps):return dict(operation_id=name,tool_id=tool,tool_version='1.0',parameters=params,
        depends_on=deps,requirement_refs=ids)
    recipe=[op('cloth','create_cloth_patch',{'object_id':'cloth','task_role':'cloth',
        'mechanical_role':ref('object.kind'),'representation':ref('object.representation'),
        'motion_mode':ref('object.mode'),'regions':{'all':{'kind':'all'}},'shape':ref('geometry.shape'),
        'size':ref('geometry.size'),'segments':ref('geometry.grid_cells')},[]),
        op('place','compose_scene',{'objects':[{'object_id':'cloth','matrix':deriv('rigid_matrix',[
            'transform.rotation_axis','transform.rotation_angle','transform.translation','transform.order'])}]},['cloth']),
        op('export','validate_and_export',{'object_ids':['cloth'],'profile':'canonical-mesh-v1'},['place'])]
    return request,raw,intent,dict(schema_version='intent-compilation-v2',request_digest=digest(request),recipe=recipe,scene_package=p),ref


def test_real_validators_accept_sourced_recipe_and_compact_checks_without_approval():
    req,_,intent,response,_=compiler_fixture()
    proposal,review=compile_draft(req,intent,response)
    assert not review['canonical_outlet_issues'] and review['definition_review']['definition_valid']
    assert not review['definition_review']['execution_ready']
    assert proposal['scene_package']['intent_compilation']['approval'] is False
    assert proposal['recipe'][0]['parameters']['size']==[1,2]
    assert 'vertices' not in proposal['scene_package']['checks'][1]['parameters']['references'][0]


def collision_fixture():
    req,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts'] += [row('collision.enabled',True),row('collision.scope','self')]
    intent=normalize(req,raw);facts={f['field']:f for f in intent['facts']}
    check=copy.deepcopy(response['scene_package']['checks'][0])
    check.update(check_id='self_collision',predicate_id='physics.collision_policy',
        parameters={k:{'fact':facts[field]['fact_id']} for k,field in
            (('enabled','collision.enabled'),('required_scope','collision.scope'))},
        evidence_requirements=['effective_parameter'])
    response['scene_package']['checks'].append(check)
    return req,intent,response


def test_collision_policy_compiles_without_contact_event_or_numeric_threshold():
    from clothbenchagent.intent_compiler_v2 import compilation_gaps
    req,intent,response=collision_fixture()
    proposal,review=compile_draft(req,intent,response)
    assert not compilation_gaps(intent) and not review['canonical_outlet_issues']
    assert review['definition_review']['definition_valid']
    assert not review['definition_review']['execution_ready']
    assert proposal['scene_package']['checks'][-1]['parameters']=={'enabled':True,'required_scope':'self'}


def test_readiness_rejects_scene_count_and_missing_phase_field_before_compiler():
    from clothbenchagent.intent_compiler_v2 import compilation_gaps
    req,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('object.count',1,subject='scene'))
    intent=normalize(req,raw)
    issues=compilation_gaps(intent)
    assert any(i['code']=='canonical_subject_consumer_not_implemented' for i in issues)
    intent['facts']=[f for f in intent['facts'] if not (f['subject']=='scene' and f['field']=='object.count')]
    next(f for f in intent['facts'] if f['field']=='time.max_sample_gap')['phases']=['probe']
    assert any(i['code']=='canonical_phase_input_missing' and i['field']=='time.max_sample_gap' and
               i['phases']==['loaded'] for i in compilation_gaps(intent))


@pytest.mark.parametrize('case',['literal','swap','diagnostic','wrong_phase'])
def test_collision_policy_cannot_lose_source_mandatory_or_phase(case):
    req,intent,response=collision_fixture();check=response['scene_package']['checks'][-1]
    if case=='literal':check['parameters']['enabled']=True
    if case=='swap':check['parameters']['enabled']=check['parameters']['required_scope']
    if case=='diagnostic':check['mandatory']=False
    if case=='wrong_phase':check['stage']='formal'
    with pytest.raises(ValueError):compile_draft(req,intent,response)


def test_omitted_collision_policy_keeps_both_required_facts_blocking():
    req,intent,response=collision_fixture();response['scene_package']['checks'].pop()
    _,review=compile_draft(req,intent,response)
    assert {i['field'] for i in review['canonical_outlet_issues']}=={'collision.enabled','collision.scope'}


@pytest.mark.parametrize('case',['literal','wrong_field','wrong_budget','wrong_subject','approval','partial','metadata','phase'])
def test_compiler_rejects_values_without_the_correct_semantic_consumer(case):
    req,_,intent,r,ref=compiler_fixture()
    if case=='literal':r['recipe'][0]['parameters']['size']=[1,2]
    if case=='wrong_field':r['recipe'][0]['parameters']['size']=ref('geometry.grid_cells')
    if case=='wrong_budget':r['scene_package']['budgets']['max_agent_calls']=ref('workflow.max_solver_executions')
    if case=='wrong_subject':r['scene_package']['roles']['other']=r['scene_package']['roles'].pop('cloth')
    if case=='approval':r['scene_package']['definition_status']='confirmed'
    if case=='partial':r['recipe'][0]['parameters']['size']=dict(ref('geometry.size'),path=[0])
    if case=='metadata':r['scene_package']['description']=ref('geometry.size')
    if case=='phase':r['scene_package']['checks'][1]['stage']='formal'
    with pytest.raises((ValueError,KeyError)):compile_draft(req,intent,r)


def test_unconsumed_required_fact_is_a_blocking_outlet_gap_not_group_coverage():
    req,raw,_,response,_=compiler_fixture()
    _,_,row=fixture()
    raw['facts'].append(row('physics.gravity',[0,-9.81,0],'m/s2',frame='world'))
    intent=normalize(req,raw)
    proposal,review=compile_draft(req,intent,response)
    assert any(i['field']=='physics.gravity' for i in review['canonical_outlet_issues'])
    assert not review['canonical_outlets_complete']


def test_global_tolerance_can_bound_one_object_but_not_another_object():
    req,raw,_,_,_=compiler_fixture();_,_,row=fixture()
    raw['facts'] += [row('material.youngs_modulus',2000,'Pa'),
        row('physics.parameter_absolute_tolerance',.01,'parameter_unit',subject='scene')]
    intent=normalize(req,raw);facts=[f for f in intent['facts'] if f['field'] in
        ('material.youngs_modulus','physics.parameter_absolute_tolerance')]
    assert derive('parameter_minimum',facts)==1999.99
    assert derive('parameter_maximum',facts)==2000.01
    next(f for f in facts if f['subject']=='scene')['subject']='other'
    with pytest.raises(ValueError):derive('parameter_minimum',facts)


def test_resolver_does_not_accept_arbitrary_code_or_unknown_facts():
    for value in ({'derive':'eval','facts':[]},{'fact':'does_not_exist'},{'derive':'grid_vertex_count','facts':[]}):
        with pytest.raises(ValueError):resolve(value,{},[])


def test_grid_derivation_checks_single_component_and_redundant_geometry():
    req,raw,intent,response,_=compiler_fixture()
    ref=response['scene_package']['checks'][1]['parameters']['references'][0]
    facts=[copy.deepcopy(f) for f in intent['facts'] if f['fact_id'] in ref['facts']]
    next(f for f in facts if f['field']=='object.count')['value']=2
    with pytest.raises(ValueError,match='single-component'):derive('grid_reference',facts)


def test_v2_workflow_stops_at_unresolved_candidate_and_retains_canonical_intent(tmp_path):
    from clothbenchagent.intent_authoring import author_from_text
    req,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('geometry.radii',[.1,.2],'m'))
    result=author_from_text(req['original_text'],req['request_id'],lambda _:raw,lambda _:response,
        lambda _:raw,tmp_path/'author',protocol_version='v2')
    assert result['status']=='UNRESOLVED' and result['canonical_intent_ready']
    assert (tmp_path/'author/compilation_readiness.json').is_file()
    assert not (tmp_path/'author/production_proposal.draft.json').exists()
    assert result['agent_calls']==2 and result['solver_executions']==0
    assert any(i['code']=='canonical_consumer_not_implemented' for i in result['issues'])


def test_missing_outlet_also_blocks_existing_scene_execution():
    from clothbenchagent.contracts.scene_package import validate_scene_package, instantiate_task
    from tests.test_scene_package_pipeline import registered
    req,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('physics.gravity',[0,-9.81,0],'m/s2',frame='world'))
    candidate,_=compile_draft(req,normalize(req,raw),response)
    candidate['scene_package']['definition_status']='confirmed'
    review=validate_scene_package(candidate['scene_package'])
    assert review['issues'] and not review['execution_ready']
    with pytest.raises(ValueError):instantiate_task(registered(candidate['scene_package']))


def test_registered_displacement_enum_maps_semantics_not_numeric_constants():
    fact={'subject':'cloth','field':'witness.reduction','value':'max_excursion'}
    assert derive('displacement_reduction',[fact])=='excursion'
    fact['value']='net_displacement'
    assert derive('displacement_reduction',[fact])=='net'


def test_compiler_requires_canonical_input_from_this_request():
    req,_,intent,response,_=compiler_fixture();intent['request_digest']='0'*64
    with pytest.raises(ValueError,match='input identity'):compile_draft(req,intent,response)


def test_fact_metadata_cannot_substitute_for_the_declared_value():
    req,_,intent,response,ref=compiler_fixture()
    response['recipe'][0]['parameters']['mechanical_role']=ref('object.kind','unit')
    with pytest.raises(ValueError,match='original fact value'):compile_draft(req,intent,response)


def test_source_question_does_not_hide_known_implementation_gaps(tmp_path):
    from clothbenchagent.intent_authoring import author_from_text
    req,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts'].append(row('geometry.radii',[.1,.2],'m'))
    raw['gaps']=[['missing_scene_condition','cloth','collision.scope',['text_0'],'Scope absent in synthetic source.']]
    result=author_from_text(req['original_text'],req['request_id'],lambda _:raw,lambda _:response,
        lambda _:raw,tmp_path/'author',protocol_version='v2',max_calls=3)
    codes={i['code'] for i in result['issues']}
    assert {'missing_scene_condition','canonical_consumer_not_implemented'}.issubset(codes)
    assert not result['canonical_intent_ready'] and result['agent_calls']==2
    assert (tmp_path/'author/canonical_intent.unresolved.json').is_file()


def test_unresolved_candidate_keeps_blind_only_issues_and_cannot_be_recompiled(tmp_path):
    from clothbenchagent.intent_authoring import author_from_text
    req,raw,_,response,_=compiler_fixture();blind=copy.deepcopy(raw)
    blind['gaps']=[['missing_scene_condition','cloth','collision.scope',['text_0'],'Explicit blind-reader concern.']]
    result=author_from_text(req['original_text'],req['request_id'],lambda _:raw,lambda _:response,
        lambda _:blind,tmp_path/'author',protocol_version='v2',max_calls=3)
    assert result['status']=='UNRESOLVED'
    candidate=json.loads((tmp_path/'author/canonical_intent.unresolved.json').read_text())
    assert any(i['field']=='collision.scope' for i in candidate['issues'])
    with pytest.raises(ValueError,match='unresolved'):compile_draft(req,candidate,response)


def test_external_sources_are_not_silently_misattributed_to_original_text(tmp_path):
    from clothbenchagent.intent_authoring import author_from_text
    def never(_):raise AssertionError('unsupported provenance must stop before a model call')
    with pytest.raises(ValueError,match='external source-unit'):
        author_from_text('Synthetic text.','citation-test',never,never,never,tmp_path/'author',
            protocol_version='v2',cited_sources={'material_table':{'density':42}})
    assert not (tmp_path/'author').exists()


def test_v2_blind_reader_error_can_be_reconciled_without_overwriting_history(tmp_path):
    from clothbenchagent.intent_authoring import author_from_text
    from tests.test_intent_ir import resolution
    req,raw,_,response,_=compiler_fixture();blind=copy.deepcopy(raw)
    blind['facts'][5][2]=[1,3]
    count=[0]
    def extract(context):
        count[0]+=1
        if count[0]==1:return raw
        assert 'prior_extraction' not in context and 'independent_interpretation' not in context
        assert context['differences'] and context['request']['original_text']==req['original_text']
        return resolution(req,raw,blind,[raw['facts'][5]])
    def read(context):
        assert 'differences' not in context and 'facts' not in context
        return blind
    result=author_from_text(req['original_text'],req['request_id'],extract,lambda _:response,read,
        tmp_path/'author',protocol_version='v2')
    assert result['status']=='DRAFT_REQUIRES_OWNER_REVIEW',result
    assert result['agent_calls']==4 and not result['execution_ready']
    history=json.loads((tmp_path/'author/interpretations.json').read_text())
    assert history['differences'] and history['blind']!=history['first']
    canonical=json.loads((tmp_path/'author/canonical_intent.json').read_text())
    assert not canonical['reconciliation']['independent_agreement'] and not canonical['approval']
