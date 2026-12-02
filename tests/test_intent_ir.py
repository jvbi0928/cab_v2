"""Protocol/normalization tests, not a language-model comprehension score."""
import copy
import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.intent_ir import COLUMNS, contract, normalize, compare, reconcile, reconciliation_contract


def fixture(text='一块 cloth 布，宽 1 米、高 2 米，4 乘 6 个单元，中心在原点。初始及正式阶段自由运动。'):
    request={'schema_version':'production-request-v1','request_id':'synthetic-ir','original_text':text,
             'units':'m-s-kg','up_axis':'y','handedness':'right','source_refs':['original_text']}
    def row(field,value,unit='1',phases=None,source='text_0',subject='cloth',frame='none'):
        return [subject,field,value,unit,frame,phases if phases is not None else ['loaded'],True,False,[source]]
    facts=[row('object.count',1),row('object.kind','cloth'),row('object.representation','shell'),
           row('object.mode','free_dynamics',phases=['loaded','formal'],source='text_1'),
           row('geometry.shape','rectangle'),row('geometry.size',[1,2],'m'),
           row('geometry.grid_cells',[4,6]),row('geometry.center',[0,0,0],'m',frame='world')]
    response={'schema_version':'intent-extraction-v2','request_digest':digest(request),'facts':facts,
              'context':[],'choices':[],'investigations':[],'gaps':[]}
    return request,response,row


def test_phase_grouping_units_and_order_normalize_without_weakening():
    request,first,_=fixture();second=copy.deepcopy(first)
    second['facts'][5][2:4]=[[100,200],'cm']
    second['facts'][3][5]=['formal']
    second['facts'].append(copy.deepcopy(first['facts'][3]));second['facts'][-1][5]=['loaded']
    second['facts'].reverse()
    a,b=normalize(request,first),normalize(request,second)
    assert not a['issues'] and not b['issues'] and not compare(a,b)
    assert a['facts']==b['facts'] and a['approval'] is False


@pytest.mark.parametrize('column,value',[(2,'static'),(5,['loaded']),(6,False),(7,True)])
def test_physical_mode_window_or_obligation_changes_are_not_synonyms(column,value):
    request,a,_=fixture();b=copy.deepcopy(a);b['facts'][3][column]=value
    assert compare(normalize(request,a),normalize(request,b))


@pytest.mark.parametrize('field,value,unit',[('geometry.size',[2,2],'m'),('geometry.grid_cells',[3,6],'1'),
    ('physics.gravity',[0,9.81,0],'m/s2'),('time.end',.2,'s')])
def test_changed_quantities_or_new_conditions_remain_differences(field,value,unit):
    req,a,row=fixture();b=copy.deepcopy(a)
    old=next((r for r in b['facts'] if r[1]==field),None)
    if old:old[2]=value
    else:b['facts'].append(row(field,value,unit,phases=['formal']))
    assert compare(normalize(req,a),normalize(req,b))


def test_native_investigation_is_retained_without_claiming_implementation():
    req,a,_=fixture();a['investigations']=[['native_material_mapping','cloth',['text_0']]]
    r=normalize(req,a)
    assert not r['issues'] and r['investigations']==a['investigations'] and not r['approval']


def test_dimensions_cannot_be_hidden_in_implementation_choices():
    req,a,_=fixture();a['choices']=[['cloth_size',['text_0']]]
    with pytest.raises(ValueError,match='physical conditions'):normalize(req,a)


def test_both_readers_omitting_a_required_dimension_is_still_a_gap():
    req,a,_=fixture();a['facts']=[r for r in a['facts'] if r[1]!='geometry.size']
    r=normalize(req,a)
    assert any(i['code']=='missing_scene_condition' and i['field']=='geometry.size' for i in r['issues'])


def test_finite_multidimensional_fields_are_categorical_names_not_one_physical_unit():
    req,a,row=fixture();a['facts'].append(row('evidence.finite_fields',['positions','velocities','masses','body_forces'],
                                           phases=['loaded','probe','formal']))
    r=normalize(req,a);assert not r['issues']
    a['facts'][-1][3]='m'
    with pytest.raises(ValueError,match='unit'):normalize(req,a)


def test_global_workflow_needs_no_simulation_phase_or_tolerance():
    req,a,row=fixture();a['facts'].append(row('workflow.max_agent_calls',6,subject='scene',phases=[]))
    assert not normalize(req,a)['issues']


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),True,-1])
def test_bad_lengths_cannot_be_normalized_into_valid_values(bad):
    req,a,_=fixture();a['facts'][5][2]=[bad,2]
    with pytest.raises(ValueError):normalize(req,a)


def test_contradictory_resolution_and_counts_are_not_auto_repaired():
    req,a,row=fixture();a['facts'].append(row('geometry.vertex_count',99))
    assert any(i['code']=='source_conflict' for i in normalize(req,a)['issues'])


def test_original_unit_coverage_is_not_replaced_by_reader_confidence():
    req,a,_=fixture();a['facts'][3][8]=['text_0']
    assert any(i['code']=='original_text_unit_omitted' for i in normalize(req,a)['issues'])


def resolution(req,a,b,replacements):
    return {'schema_version':'intent-reconciliation-v2','request_digest':digest(req),
        'replacements':replacements,'auxiliary':{k:copy.deepcopy(a[k]) for k in ('context','choices','investigations','gaps')},
        'unresolved':[]}


def test_targeted_reconciliation_can_correct_either_reader_without_self_approval():
    req,raw,_=fixture();other=copy.deepcopy(raw);other['facts'][5][2]=[1,3]
    a,b=normalize(req,raw),normalize(req,other)
    context=reconciliation_contract(req,a,b)
    assert len(context['differences'])==1 and 'prior_extraction' not in context and 'independent_interpretation' not in context
    result=reconcile(req,a,b,resolution(req,a,b,[raw['facts'][5]]))
    assert not result['issues'] and not compare(result,a) and result['reconciliation']['owner_review_required']
    assert not result['reconciliation']['independent_agreement'] and not result['approval']


def test_targeted_reread_cannot_change_uncontested_physics_or_hide_contested_condition():
    req,raw,_=fixture();other=copy.deepcopy(raw);other['facts'][5][2]=[1,3]
    a,b=normalize(req,raw),normalize(req,other)
    with pytest.raises(ValueError,match='uncontested'):
        reconcile(req,a,b,resolution(req,a,b,[raw['facts'][5],raw['facts'][3]]))
    with pytest.raises(ValueError,match='disappear'):reconcile(req,a,b,resolution(req,a,b,[]))


def test_agreed_native_investigation_cannot_be_removed_by_reread():
    req,raw,_=fixture();raw['investigations']=[['native_algorithm_settings','cloth',['text_0']]]
    a=normalize(req,raw);r=resolution(req,a,a,[]);r['auxiliary']['investigations']=[]
    with pytest.raises(ValueError,match='agreed implementation'):reconcile(req,a,a,r)


def test_contract_is_generic_and_does_not_contain_candidate_dimensions():
    req,_,_=fixture();c=contract(req)
    assert c['fact_columns']==COLUMNS and 'garment.waist_radius' in c['field_catalog']
    assert all(k not in c for k in ('scene_package','recipe','accepted_example','repository'))


def test_scene_time_window_conflict_is_not_skipped_as_metadata():
    req,raw,row=fixture()
    raw['facts'] += [row('time.start',2,'s',subject='scene',phases=['formal']),
                     row('time.end',1,'s',subject='scene',phases=['formal'])]
    assert any(i['code']=='source_conflict' and i['subject']=='scene' for i in normalize(req,raw)['issues'])


def test_scalar_coordinate_label_is_not_a_direction_but_world_vectors_are():
    req,a,row=fixture();b=copy.deepcopy(a);b['facts'][0][4]='world'
    assert not compare(normalize(req,a),normalize(req,b))
    b['facts'][-1][4]='local'
    assert compare(normalize(req,a),normalize(req,b))


def test_local_production_plane_does_not_conflict_with_world_plane():
    req,raw,row=fixture()
    raw['facts'] += [row('production.local_plane','xz',phases=[],frame='local'),row('geometry.plane','xy',frame='world')]
    assert not normalize(req,raw)['issues']


def test_transform_order_has_registered_operations_only():
    req,raw,row=fixture();raw['facts'].append(row('transform.order',['rotate','execute_code'],phases=[]))
    with pytest.raises(ValueError):normalize(req,raw)


def test_boundary_ids_are_not_sorted_away_from_their_position_correspondence():
    req,a,row=fixture();a['facts'].append(row('boundary.vertex_ids',[8,0]))
    b=copy.deepcopy(a);b['facts'][-1][2]=[0,8]
    result=normalize(req,a)
    assert next(f for f in result['facts'] if f['field']=='boundary.vertex_ids')['value']==[8,0]
    assert compare(result,normalize(req,b))


def test_explicit_rejection_corrects_reader_subject_error_without_keeping_fake_duplicate():
    req,raw,_=fixture();blind=copy.deepcopy(raw);blind['facts'][0][0]='scene'
    first,second=normalize(req,raw),normalize(req,blind)
    answer=resolution(req,raw,blind,[raw['facts'][0]])
    answer.update(schema_version='intent-reconciliation-v2.1',
        rejections=[['scene','object.count',['text_0'],'The count belongs to the explicitly named cloth object, not a second global object.']])
    result=reconcile(req,first,second,answer)
    assert not result['issues'] and not compare(result,first)
    assert result['reconciliation']['explicit_rejections'] and not result['approval']
    assert not any(f['subject']=='scene' and f['field']=='object.count' for f in result['facts'])


def test_rejection_cannot_delete_a_genuinely_missing_dimension_or_an_agreed_condition():
    req,raw,_=fixture();blind=copy.deepcopy(raw);blind['facts']=[r for r in blind['facts'] if r[1]!='geometry.size']
    a,b=normalize(req,raw),normalize(req,blind)
    answer=resolution(req,raw,blind,[])
    answer.update(schema_version='intent-reconciliation-v2.1',
        rejections=[['cloth','geometry.size',['text_0'],'Reader claims the size was unnecessary.']])
    result=reconcile(req,a,b,answer)
    assert any(i['code']=='missing_scene_condition' and i['field']=='geometry.size' for i in result['issues'])
    answer['rejections']=[['cloth','object.mode',['text_1'],'Delete an agreed fact.']]
    with pytest.raises(ValueError,match='contested'):reconcile(req,a,b,answer)


@pytest.mark.parametrize('action',['reject','shorten'])
def test_reconciliation_preserves_agreed_phases_inside_a_contested_field(action):
    req,raw,_=fixture();blind=copy.deepcopy(raw);blind['facts'][3][5]=['loaded','formal','probe']
    a,b=normalize(req,raw),normalize(req,blind)
    answer=resolution(req,raw,blind,[])
    answer.update(schema_version='intent-reconciliation-v2.1',rejections=[])
    if action=='reject':answer['rejections']=[['cloth','object.mode',['text_1'],'Try to discard shared loaded and formal obligations.']]
    else:
        row=copy.deepcopy(raw['facts'][3]);row[5]=['loaded'];answer['replacements']=[row]
    with pytest.raises(ValueError,match='agreed phase'):reconcile(req,a,b,answer)


def test_unsubstantiated_silent_removal_is_still_rejected_in_new_protocol():
    req,raw,_=fixture();blind=copy.deepcopy(raw);blind['facts'][0][0]='scene'
    a,b=normalize(req,raw),normalize(req,blind)
    answer=resolution(req,raw,blind,[raw['facts'][0]])
    answer.update(schema_version='intent-reconciliation-v2.1',rejections=[])
    with pytest.raises(ValueError,match='silently disappear'):reconcile(req,a,b,answer)
