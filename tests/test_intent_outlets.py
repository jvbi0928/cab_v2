"""Source-to-runtime outlet tests; fixtures are not language model answers."""
import copy
import pytest

from clothbenchagent.intent_ir import normalize
from clothbenchagent.intent_compiler_v2 import compile_draft,derive,compilation_gaps
from clothbenchagent.scene_verifier.predicates import evaluate_predicate,EvidenceUnavailable
from tests.test_intent_compiler_v2 import compiler_fixture
from tests.test_intent_ir import fixture as ir_fixture


def fixture():
    request,raw,_,response,_=compiler_fixture();_,_,row=ir_fixture()
    raw['facts'] += [row('boundary.vertex_ids',[4,0]),row('boundary.positions',[[.5,0,-1],[-.5,0,-1]],'m',frame='world'),
        row('boundary.fixed_axes',['x','y','z'],frame='world'),row('boundary.constraint_type','fixed'),
        row('boundary.other_vertices_free',True),row('physics.gravity',[0,-9.81,0],'m/s2',frame='world'),
        row('motion.initial_velocity',[0,0,0],'m/s',frame='world'),
        row('physics.parameter_absolute_tolerance',1e-8,'parameter_unit',subject='scene'),
        row('time.advance_physics',False,subject='scene'),
        row('evidence.runtime_effective',['physics.gravity','motion.initial_velocity'],subject='scene')]
    intent=normalize(request,raw);facts={f['field']:f for f in intent['facts']}
    def ref(field,part='value'):return {'fact':facts[field]['fact_id'],'part':part}
    def d(rule,fields):return {'derive':rule,'facts':[facts[f]['fact_id'] for f in fields]}
    def check(cid,pid,p,evidence):
        value=copy.deepcopy(response['scene_package']['checks'][0]);value.update(check_id=cid,predicate_id=pid,parameters=p,evidence_requirements=evidence)
        response['scene_package']['checks'].append(value)
    fields=['object.count','boundary.vertex_ids','boundary.positions','boundary.fixed_axes','boundary.constraint_type','boundary.other_vertices_free']
    dofs=d('fixed_position_dofs',fields)
    check('fixed','boundary.effective_dofs',{'expected':dofs,'allowed':copy.deepcopy(dofs),
        'target_tolerance':d('dimensional_tolerance',['boundary.positions','physics.parameter_absolute_tolerance']),
        'unit':ref('boundary.positions','unit')},['constraint_dofs'])
    for field in ('physics.gravity','motion.initial_velocity'):
        check(field.replace('.','_'),'physics.vector_parameter',dict(parameter=field,expected=ref(field),unit=ref(field,'unit'),
            frame=ref(field,'frame'),tolerance=d('dimensional_tolerance',[field,'physics.parameter_absolute_tolerance'])),['effective_vector'])
    check('stage','execution.stage_policy',{'advance_physics':ref('time.advance_physics')},['execution_state'])
    check('effective','evidence.effective_quantities',{'quantities':ref('evidence.runtime_effective')},['effective_vector','effective_parameter'])
    return request,intent,response,facts


def test_whole_vectors_fixed_dofs_and_stage_obligations_compile_through_real_validators():
    req,intent,response,_=fixture();proposal,review=compile_draft(req,intent,response)
    assert not compilation_gaps(intent) and not review['canonical_outlet_issues']
    assert review['definition_review']['definition_valid'] and not review['definition_review']['execution_ready']
    dofs=proposal['scene_package']['checks'][2]['parameters']['expected']
    assert [r['vertex_id'] for r in dofs]==[4,4,4,0,0,0]  # no independent sorting of IDs
    assert dofs[0]['target']==.5 and dofs[3]['target']==-.5


@pytest.mark.parametrize('case',['partial_vector','wrong_vector_tolerance','target_drift','axis_frame','missing_position','extra_allowed'])
def test_outlets_do_not_weaken_or_substitute_facts(case):
    req,intent,response,facts=fixture();checks=response['scene_package']['checks']
    if case=='partial_vector':checks[3]['parameters']['expected']['path']=[1]
    if case=='wrong_vector_tolerance':checks[3]['parameters']['tolerance']['facts'][0]=facts['motion.initial_velocity']['fact_id']
    if case=='target_drift':checks[2]['parameters']['target_tolerance']={'fact':facts['physics.parameter_absolute_tolerance']['fact_id']}
    if case=='axis_frame':facts['boundary.fixed_axes']['frame']='local'
    if case=='missing_position':facts['boundary.positions']['value'].pop()
    if case=='extra_allowed':checks[2]['parameters']['allowed']=[]
    with pytest.raises(ValueError):compile_draft(req,intent,response)


def test_only_referencing_vector_in_tolerance_does_not_check_it():
    req,intent,response,facts=fixture();response['scene_package']['checks'].pop(3)
    _,review=compile_draft(req,intent,response)
    assert any(i['field']=='physics.gravity' for i in review['canonical_outlet_issues'])


def test_dof_evaluator_rejects_extra_or_missing_axes_and_wrong_target():
    req,intent,response,_=fixture();proposal,_=compile_draft(req,intent,response)
    check=proposal['scene_package']['checks'][2]
    dofs=[{k:v for k,v in e.items() if k not in ('role','index')} for e in check['parameters']['expected']]
    row=dict(kind='constraint_dofs',subjects=['cloth:0'],time=0,unit='m',value=dict(complete=True,dofs=dofs))
    phase=proposal['scene_package']['phases']['loaded'];bindings={'cloth':{'object_ids':['cloth:0']}}
    assert evaluate_predicate(check,[row],bindings,{},phase)[0]=='PASS'
    for case in ('extra','missing','target','partial'):
        bad=copy.deepcopy(row)
        if case=='extra':bad['value']['dofs'].append(dict(vertex_id=2,axis='x',kind='position',target=0))
        if case=='missing':bad['value']['dofs'].pop()
        if case=='target':bad['value']['dofs'][0]['target']+=.01
        if case=='partial':bad['value']['complete']=False
        assert evaluate_predicate(check,[bad],bindings,{},phase)[0]==('UNAVAILABLE' if case=='partial' else 'FAIL')


def vector_row(parameter,value,t=0):
    return dict(kind='effective_vector',subjects=['cloth:0'],time=t,unit='m/s' if parameter=='motion.initial_velocity' else 'm/s2',
        basis='runtime_effective',coordinate_space='world',state_epoch='initial' if t==0 else 'integrated',metric=parameter,
        value=dict(minimum=list(value),maximum=list(value),sample_count=10,complete=True))


@pytest.mark.parametrize('parameter,value',[('physics.gravity',[0,-9.81,0]),('motion.initial_velocity',[0,0,0])])
def test_vector_checks_all_axes_and_does_not_average_out_errors(parameter,value):
    check=dict(check_id='v',predicate_id='physics.vector_parameter',predicate_version='1.0',subjects=['cloth'],
        parameters=dict(parameter=parameter,expected=value,unit='m/s' if parameter=='motion.initial_velocity' else 'm/s2',frame='world',tolerance=1e-8))
    phase=dict(start=0,end=.1,max_sample_gap=.1,time_tolerance=1e-12);bindings={'cloth':{'object_ids':['cloth:0']}}
    rows=[vector_row(parameter,value,t) for t in (0,.1)]
    assert evaluate_predicate(check,rows,bindings,{},phase)[0]=='PASS'
    rows[0]['value']['minimum'][0]=-1;rows[0]['value']['maximum'][0]=1
    assert evaluate_predicate(check,rows,bindings,{},phase)[0]=='FAIL'


def test_initial_velocity_does_not_constrain_later_motion_or_accept_late_sample():
    req,intent,response,_=fixture();proposal,_=compile_draft(req,intent,response);check=proposal['scene_package']['checks'][4]
    phase=dict(start=0,end=1,max_sample_gap=.1,time_tolerance=1e-12);bindings={'cloth':{'object_ids':['cloth:0']}}
    rows=[vector_row('motion.initial_velocity',[0,0,0]),vector_row('motion.initial_velocity',[0,-9,0],1)]
    assert evaluate_predicate(check,rows,bindings,{},phase)[0]=='PASS'
    with pytest.raises(EvidenceUnavailable):evaluate_predicate(check,rows[1:],bindings,{},phase)
    rows[0]['state_epoch']='integrated'
    with pytest.raises(EvidenceUnavailable):evaluate_predicate(check,rows,bindings,{},phase)


def test_global_physical_fact_cannot_cover_only_one_role_in_a_larger_scene():
    from clothbenchagent.intent_compiler_v2 import coverage_issues
    facts=[dict(fact_id='g',field='physics.gravity',subject='scene',mandatory=True,domain='scene',phases=['formal'])]
    check=dict(mandatory=True,stage='formal',subjects=['first'],predicate_id='physics.vector_parameter')
    resolved={'scene_package':{'roles':{'first':{},'second':{}},'checks':[check]},'recipe':[]}
    trace=[dict(facts=['g'],target=['scene_package','checks',0,'parameters','expected'],rule='fact.value')]
    assert coverage_issues({'facts':facts},resolved,trace)
    check['subjects'].append('second')
    assert not coverage_issues({'facts':facts},resolved,trace)


def test_canonical_finite_names_map_explicitly_to_existing_exporter_contract():
    value=dict(subject='cloth',field='evidence.finite_fields',value=['body_forces','masses','positions','velocities'])
    assert derive('finite_field_names',[value])==['position','velocity','mass','body_force']


def test_effective_evidence_kind_cannot_silently_drop_required_vectors():
    req,intent,response,_=fixture()
    response['scene_package']['checks'][-1]['evidence_requirements']=['effective_parameter']
    original=copy.deepcopy(response)
    proposal,_=compile_draft(req,intent,response)
    check=proposal['scene_package']['checks'][-1]
    assert response==original
    assert set(check['evidence_requirements'])=={'effective_parameter','effective_vector'}
    receipts=proposal['scene_package']['intent_compilation']['input_dependency_lowering']
    assert any(r['check_id']==check['check_id'] and r['added']==['effective_vector'] for r in receipts)
    # Input wiring is not evidence. The unchanged native consumer still refuses
    # absent vector measurements; the compiler has not manufactured a PASS.
    with pytest.raises(EvidenceUnavailable):
        evaluate_predicate(check,[],{'cloth':{'object_ids':['cloth:0']}},{},proposal['scene_package']['phases']['loaded'])


def test_ipc_minimum_separation_offset_is_length_not_dimensionless():
    request,raw,row=ir_fixture()
    raw['facts'].append(row('native.ipc_offset',.002,'m'))
    normalized=normalize(request,raw)
    assert next(f for f in normalized['facts'] if f['field']=='native.ipc_offset')['unit']=='m'
    raw['facts'][-1][3]='1'
    with pytest.raises(ValueError):normalize(request,raw)


def test_old_canonical_unit_cannot_bypass_updated_field_contract():
    req,intent,response,_=fixture()
    intent['facts'][0]['unit']='obsolete_native_unit'
    with pytest.raises(ValueError,match='obsolete'):compile_draft(req,intent,response)
