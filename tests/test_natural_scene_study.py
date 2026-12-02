"""Synthetic regression tests only; no fabricated model/solver evidence."""
import copy
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_text_scene_plan import fixture
from tools.natural_scene_study import corpus,audit_semantics,plant_static_mode,evaluate
from clothbenchagent import text_scene_plan as front
from clothbenchagent.contracts.scene_package import immutable_json
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded


def case_fixture(index=0):
    case=corpus()[index]; e=case['expected'];text=case['text']
    _,_,policy=fixture();policy['cloth']['strain_limit']=1.0608
    groups=[]
    for i,h in enumerate([0]+e['heights']):
        groups.append(dict(label='cloth'+str(i),shape='rectangle',count=1,
            geometry=dict(size=e['cloth_size'],segments=e['base_segments' if i==0 else 'free_segments']),
            placement=dict(center=[0,h,0],step=[0,0,0],yaw=0 if i==0 else e['angles'][i-1],yaw_step=0),
            mode='static' if i==0 else 'free_dynamics',sources={k:text for k in ('shape','count','geometry','placement','mode')}))
    groups.append(dict(label='ball',shape='solid_sphere',count=1,geometry=dict(radius=e['sphere_radius'],nominal_spacing=e['sphere_spacing']),
        placement=dict(center=e['sphere_center'],step=[0,0,0],yaw=0,yaw_step=0),mode='free_dynamics',
        sources={k:text for k in ('shape','count','geometry','placement','mode')}))
    raw=dict(schema_version='text-scene-plan-v1',length_unit='m',time_unit='s',groups=groups,
        duration=e['duration'],gravity=e['gravity'],initial_velocity=e['initial_velocity'],closed_world=True,
        material_policy='native_engineering_defaults',material_source=text,
        global_sources={k:text for k in ('duration','gravity','initial_velocity','closed_world')},
        relations=[dict(kind='initial_alignment',groups=[g['label'] for g in groups],source=text),
                   dict(kind='contact',groups=['ball','cloth'+str(e['free_cloths'])],source=text)],unresolved=[])
    req=dict(schema_version='production-request-v1',request_id='synthetic',original_text=text,units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
    plan,_=front.normalize(req,raw);proposal=front.compile_plan(req,plan,policy)
    return case,plan,proposal['scene_package'],policy


@pytest.mark.parametrize('index',[0,1,2,3,4])
def test_independent_expectations_match_declared_test_cases(index):
    case,plan,pkg,policy=case_fixture(index)
    report=audit_semantics(plan,pkg,case['expected'],policy)
    assert report['passed'],report
    assert report['check_count']==(111 if index==2 else 147)


@pytest.mark.parametrize('bad',['missing_check','wrong_target','weakened_bound','wrong_rotation','wrong_count','wrong_material','missing_evidence','wrong_phase'])
def test_owner_oracle_detects_semantic_and_declaration_errors(bad):
    case,plan,pkg,policy=case_fixture()
    if bad=='missing_check':pkg['checks'].pop()
    elif bad=='wrong_target':
        c=next(c for c in pkg['checks'] if c['predicate_id']=='interaction.contact_occurrence');c['subjects']=[plan['groups'][0]['role']]
    elif bad=='weakened_bound':
        c=next(c for c in pkg['checks'] if c['predicate_id']=='physics.mesh_mass');c['parameters']['relative_tolerance']=1
    elif bad=='wrong_rotation':next(g for g in plan['groups'] if g['shape']=='rectangle')['placement']['yaw']+=2
    elif bad=='wrong_count':plan['groups'].pop()
    elif bad=='missing_evidence':next(c for c in pkg['checks'] if c['predicate_id']=='boundary.component_selection')['evidence_requirements']=['constraint']
    elif bad=='wrong_phase':pkg['checks'][0]['phase_ref']='formal'
    else:next(c for c in pkg['checks'] if c['predicate_id']=='physics.parameter_range')['parameters']['maximum']+=1
    assert not audit_semantics(plan,pkg,case['expected'],policy)['passed']


def test_semantic_fault_target_is_not_named_base_or_at_fixed_index():
    instance={'roles':{'strange_name':{'count':1,'representations':['cloth'],'mode':'static'}}}
    config={'objects':[{'object_id':'unrelated','mode':'free_dynamics','representation':'deformable'},
                       {'object_id':'runtime_random','mode':'static','representation':'cloth'}]}
    proposal=dict(type='construction',files=dict(config=json.dumps(config),driver='unchanged'),mapping={'roles':{'strange_name':{'object_ids':['runtime_random']}}})
    before=copy.deepcopy(proposal);altered,receipt=plant_static_mode(proposal,instance)
    assert proposal==before and altered['files']['driver']=='unchanged'
    assert receipt['pointer']=='/objects/1/mode' and receipt['model_authored_fault'] is False
    assert json.loads(altered['files']['config'])['objects'][1]['mode']=='free_dynamics'
    instance['roles']['second'] = instance['roles']['strange_name']
    with pytest.raises(ValueError):plant_static_mode(proposal,instance)


def test_shared_leaf_budget_does_not_reset_for_new_trial(tmp_path):
    spec=dict(schema_version='execution-budget-v1',root=str(tmp_path/'total'),task_id='batch',
        limits=dict(production_runs=0,solver_runs=0,proposal_calls=5,tool_calls=0,tokens=100,active_seconds=30))
    b=ExecutionBudget(spec)
    for name in ('one','two'):
        b.run('proposal',tmp_path/name,'call',{},5,lambda allocation: {},tokens=40,
            costs=lambda result:dict(tokens=40,token_usage_complete=True))
    assert ExecutionBudget(spec).summary()['totals']['tokens']==80
    with pytest.raises(WorkflowBudgetExceeded):
        b.run('proposal',tmp_path/'three','call',{},5,lambda allocation: {},tokens=40,minimum_tokens=40)


def test_boundary_service_error_is_not_counted_as_semantic_refusal(tmp_path):
    root=tmp_path/'trial';case=corpus()[-1]
    result=dict(status='STOPPED',stage='interpretation',error='service unavailable',
        proposal_budget={'totals':{'tokens':10,'calls':1}},trial_execution_delta=dict(tokens=10,production_runs=0,solver_runs=0))
    immutable_json(root/'result.json',result)
    assert not evaluate(root,case)['passed']


def test_boundary_requires_the_expected_semantic_gap(tmp_path):
    root=tmp_path/'trial';case=corpus()[-1]
    immutable_json(root/'result.json',dict(status='STOPPED',stage='interpretation',
        proposal_budget={'totals':{'tokens':10,'calls':1}},trial_execution_delta=dict(tokens=10,production_runs=0,solver_runs=0)))
    immutable_json(root/'authoring/calls/0/validation.json',dict(status='INVALID',error='unresolved semantic intent: garment sewing unsupported'))
    assert evaluate(root,case)['passed']
    assert not evaluate(root,corpus()[-2])['passed']


def test_corpus_is_complete_text_not_a_reference_to_baseline():
    cases=corpus()
    assert [c['case_id'] for c in cases]==['T01','T02','T03','T04','T05','N01','N02']
    assert '四张' in cases[2]['text'] and '三张' in cases[2]['text'] and '五张' not in cases[2]['text']
    assert '-15、-30、-45、-60、-75' in cases[3]['text']
    assert '1200毫秒' in cases[1]['text'] and cases[1]['expected']==cases[0]['expected']


def test_retest_preserves_cases_and_explicitly_revises_only_ambiguous_wording():
    from tools.run_natural_scene_study import retry_cases,retry_allocation
    previous={'cases':[dict(case_id=c['case_id'],passed=c['case_id'] in ('T01','T03','T04')) for c in corpus()]}
    cases=retry_cases(previous); original={c['case_id']:c for c in corpus()}
    assert [c['case_id'] for c in cases]==['N01','N02','T05','T02']
    for c in cases:
        assert c['expected']==original[c['case_id']]['expected']
        if c['case_id']!='T02':assert c['text']==original[c['case_id']]['text']
    assert '所有物体初始在水平方向中心重合' in cases[-1]['text']
    assert 'not an identical-input rerun' in cases[-1]['input_revision']
    stages,policy=retry_allocation(True)
    assert stages==['author_extract','author_review'] and policy['stages']['author_review']['reserve_after_tokens']==0
    previous['cases'][1]['passed']=True
    with pytest.raises(ValueError):retry_cases(previous)
