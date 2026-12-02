"""S02 protocol and failure controls; synthetic tests are not native trials."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_scenario_tracks import config_fixture
from tests.test_shell_pilot_evidence import fixture, evaluate
from tests.test_cipc_pilot_authority import authorization
from clothbenchagent.cipc_shell_driver import validate_config, selected_regions, constraint_boxes
from clothbenchagent.contracts.scene_package import digest, validate_scene_package
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable
from tools.run_cipc_gallery_pilot import s01_protocol, s02_protocol, development_entry, token_authorization


def box(low, high):
    return {'minimum':low, 'maximum':high, 'coordinate_space':'native_normalized_component_bounds'}


def corners():
    return [box([0,.925,0],[.075,1,1]), box([.925,.925,0],[1,1,1])]


def test_s02_freezes_two_upper_patches_not_connecting_edge():
    request, package, intent = s02_protocol('test')
    geometry = next(c for c in package['checks'] if c['check_id']=='loaded_geometry')['parameters']['references'][0]
    expected = [0,1,19,20,21,22,40,41]
    assert selected_regions(geometry['vertices'], corners()) == [[0,1,21,22],[19,20,40,41]]
    assert len(package['checks']) == 29 and validate_scene_package(package)['definition_valid']
    assert intent['request_digest'] == digest(request) and intent['checks'] == package['checks']
    assert {r['requirement_id'] for r in package['requirements']} == {r['requirement_id'] for r in intent['requirements']}
    for c in package['checks']:
        if c['predicate_id'].startswith('boundary.'):
            assert c['parameters']['vertex_ids'] == expected and 10 not in expected
    assert all(v[2]==0 for v in geometry['vertices'])
    assert min(v[1] for v in geometry['vertices']) == .5 and max(v[1] for v in geometry['vertices']) == 1.5
    # Independent task objects; do not mutate historic S01 references.
    assert s01_protocol('test')[1]['package_id']=='s01_single_fixed_edge_development'
    assert 's01_development_protocol_20261008' not in json.dumps(package)


def v2_config(tmp_path):
    config = config_fixture(tmp_path)
    config['schema'] = 'cipc-world-shell-regions-v2'
    obj = config['objects'][0]; del obj['constraint_box']
    obj['constraint_boxes'] = [box([0,0,0],[0,1,0]), box([1,0,0],[1,1,0])]
    return config


@pytest.mark.parametrize('mode',['static','free_dynamics','dynamic_constraint'])
def test_v2_modes_and_legacy_v1_remain_explicit(tmp_path, mode):
    config = v2_config(tmp_path); obj = config['objects'][0]; obj['mode'] = mode
    if mode != 'dynamic_constraint': obj['constraint_boxes'] = []
    validate_config(config)
    assert len(constraint_boxes(config,obj)) == (2 if mode=='dynamic_constraint' else 0)
    validate_config(config_fixture(tmp_path))


@pytest.mark.parametrize('fault',['empty','null','too_many','overlap','collapsed_overlap','empty_selection','mixed_fields','bad_box','bad_mode','bad_space'])
def test_v2_unsafe_selections_fail_before_native_execution(tmp_path, fault):
    config = v2_config(tmp_path); obj = config['objects'][0]
    if fault=='empty': obj['constraint_boxes']=[]
    if fault=='null': obj['constraint_boxes']=None
    if fault=='too_many': obj['constraint_boxes']*=33
    if fault=='overlap': obj['constraint_boxes'][1]=copy.deepcopy(obj['constraint_boxes'][0])
    if fault=='collapsed_overlap': obj['constraint_boxes']=[box([0,0,0],[0,.2,0]),box([0,.8,0],[0,1,0])]
    if fault=='empty_selection': obj['constraint_boxes'][0]=box([.4,0,.4],[.6,1,.6])
    if fault=='mixed_fields': obj['constraint_box']=None
    if fault=='bad_box': obj['constraint_boxes'][0]['maximum'][0]=-1
    if fault=='bad_mode': obj['mode']='prescribed'
    if fault=='bad_space': obj['constraint_boxes'][0]['coordinate_space']='world'
    with pytest.raises(ValueError): validate_config(config)


@pytest.mark.parametrize('actual,expected',[
    ([0,1,19,20,21,22,40,41],'PASS'), (list(range(42)),'FAIL'),
    ([0,1,21,22],'FAIL'), ([], 'FAIL'), (list(range(441)), 'FAIL')])
def test_boundary_checker_rejects_over_and_under_constraint(actual,expected):
    _,package,_=s02_protocol('test')
    check=next(c for c in package['checks'] if c['check_id']=='loaded_fixed_corners')
    rows=[{'kind':'constraint','subjects':['cloth'],'time':0,'unit':'1',
        'value':{'vertex_ids':actual,'constraint_type':'dirichlet','complete':True}}]
    args=({'cloth':{'object_ids':['cloth']}},package['roles'],package['phases']['loaded'])
    assert evaluate_predicate(check,rows,*args)[0]==expected
    with pytest.raises(EvidenceUnavailable): evaluate_predicate(check,[],*args)


def test_raw_measurement_handles_two_regions_and_detects_wrong_upper_edge():
    _,rows=fixture(); _,package,_=s02_protocol('test')
    vertices=next(c for c in package['checks'] if c['check_id']=='loaded_geometry')['parameters']['references'][0]['vertices']
    fixed=[0,1,19,20,21,22,40,41]
    for step,row in enumerate(rows):
        raw=row['native_snapshot']
        for node in raw['nodes']:
            v=vertices[node['id']]; node['position']=[v[0],v[1]-(.01*step if node['id'] not in fixed else 0),v[2]]
        raw['constraints']=[[j,i]+vertices[i] for j,i in enumerate(fixed)]
        raw['constraint_motions']=[[0,4,0,0,0,0],[4,8,0,0,0,0]]
    result=evaluate(package,rows)
    assert result['passed'] and result['fixed_vertex_count']==8 and result['position_constraint_dofs']==24
    rows[0]['native_snapshot']['constraints'].append([8,10]+vertices[10])
    with pytest.raises(ValueError): evaluate(package,rows)


def test_new_scene_requires_its_own_explicit_budget_authority(tmp_path):
    root,path,value,_=authorization(tmp_path)
    with pytest.raises(ValueError): token_authorization(root,180000,None,'S02')
    with pytest.raises(ValueError): token_authorization(root,300000,path,'S02')
    value.update(schema_version='shell-development-budget-authorization-v2',candidate_id='S02')
    path.write_text(json.dumps(value))
    assert token_authorization(root,300000,path,'S02')['record']['candidate_id']=='S02'
    with pytest.raises(ValueError): token_authorization(root,300000,path,'S01')


@pytest.mark.parametrize('fault',[None,'heldout','gate','repository','digest','duplicate','unimplemented'])
def test_extension_cannot_enter_reserved_families(fault):
    entry={'candidate_id':'S02','split_proposal':'development','gallery_generation_gate':'DEVELOPMENT_ONLY','gallery_repository':'cipc'}
    if fault=='heldout': entry['split_proposal']='confirmatory_proposed'
    if fault=='gate': entry['gallery_generation_gate']='WAIT_FOR_COMPONENT_FREEZE'
    if fault=='repository': entry['gallery_repository']='other'
    plan={'candidates':[entry], 'next_development_case':'S01'}
    if fault=='duplicate': plan['candidates'].append(copy.deepcopy(entry))
    plan['plan_digest']=digest(plan)
    if fault=='digest': plan['next_development_case']='changed'
    if fault:
        with pytest.raises(ValueError): development_entry(plan,'S10' if fault=='unimplemented' else 'S02')
    else: assert development_entry(plan,'S02')==entry
