"""Prospective central-support protocol and controls, not native success evidence."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_shell_pilot_evidence import fixture, evaluate
from tests.test_cipc_pilot_authority import authorization
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.contracts.scene_package import digest, validate_scene_package
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable
from tools.run_cipc_gallery_pilot import (s01_protocol, s02_protocol, s03_protocol,
    development_entry, token_authorization, production_orientation)
from tools.check_cipc_corner_regions import central_configurations, fixture_recipe


FIXED = [198,199,200,219,220,221,240,241,242]


def test_s03_support_is_central_patch_not_an_edge_or_obstacle():
    previous = [s01_protocol('test'), s02_protocol('test')]
    request, package, intent = s03_protocol('test')
    geometry = next(c for c in package['checks'] if c['check_id']=='loaded_geometry')['parameters']['references'][0]
    box = central_configurations('unused','unused')['normal']['objects'][0]['constraint_box']
    assert selected_regions(geometry['vertices'], [box]) == [FIXED]
    assert len(package['checks']) == 29 and validate_scene_package(package)['definition_valid']
    assert intent['request_digest'] == digest(request) and intent['checks'] == package['checks']
    assert {r['requirement_id'] for r in package['requirements']} == {r['requirement_id'] for r in intent['requirements']}
    assert len(geometry['vertices']) == 441 and len(geometry['faces']) == 800
    assert all(v[1] == 1 for v in geometry['vertices'])
    for c in package['checks']:
        if c['predicate_id'].startswith('boundary.'):
            assert c['parameters']['vertex_ids'] == FIXED
    assert not (set(FIXED) & {i for i,v in enumerate(geometry['vertices']) if abs(v[0])==.5 or abs(v[2])==.5})
    assert previous == [s01_protocol('test'), s02_protocol('test')]
    assert 's01_development_protocol' not in json.dumps(package)
    assert 'horizontal' in production_orientation('S03') and 'vertical' in production_orientation('S02')
    recipe = fixture_recipe(request, intent, 'S03')
    assert recipe['recipe'][1]['parameters']['objects'][0]['matrix'] == [[1,0,0,0],[0,1,0,1],[0,0,1,0],[0,0,0,1]]


@pytest.mark.parametrize('actual,expected',[(FIXED,'PASS'), (list(range(441)),'FAIL'),
    ([j*21 for j in range(21)],'FAIL'), ([220],'FAIL'), ([], 'FAIL')])
def test_center_membership_rejects_whole_cloth_wrong_edge_and_under_selection(actual,expected):
    _,package,_ = s03_protocol('test')
    check = next(c for c in package['checks'] if c['check_id']=='loaded_fixed_center')
    rows = [{'kind':'constraint','subjects':['cloth'],'time':0,'unit':'1',
        'value':{'vertex_ids':actual,'constraint_type':'dirichlet','complete':True}}]
    args = ({'cloth':{'object_ids':['cloth']}},package['roles'],package['phases']['loaded'])
    assert evaluate_predicate(check,rows,*args)[0] == expected
    with pytest.raises(EvidenceUnavailable): evaluate_predicate(check,[],*args)


def test_central_native_controls_only_change_mode_or_selection():
    configs = central_configurations('/test.obj','not-a-file')
    assert list(configs) == ['normal','all_fixed','wrong_edge','center_point_only','all_free']
    common = []
    for config in configs.values():
        c = copy.deepcopy(config)
        c['objects'][0].pop('mode'); c['objects'][0].pop('constraint_box')
        common.append(c)
    assert all(c == common[0] for c in common)


def test_raw_measurement_uses_central_points_and_catches_drift():
    _,rows = fixture(); _,package,_ = s03_protocol('test')
    vertices = next(c for c in package['checks'] if c['check_id']=='loaded_geometry')['parameters']['references'][0]['vertices']
    for step,row in enumerate(rows):
        raw = row['native_snapshot']
        for node in raw['nodes']:
            v = vertices[node['id']]
            node['position'] = [v[0],v[1]-(.01*step if node['id'] not in FIXED else 0),v[2]]
        raw['constraints'] = [[j,i]+vertices[i] for j,i in enumerate(FIXED)]
        raw['constraint_motions'] = [[0,9,0,0,0,0]]
    result = evaluate(package,rows)
    assert result['passed'] and result['fixed_vertex_count']==9 and result['position_constraint_dofs']==27
    rows[-1]['native_snapshot']['nodes'][220]['position'][1] -= .001
    assert not evaluate(package,rows)['passed']


def test_s03_requires_candidate_bound_authority_and_cannot_enter_holdout(tmp_path):
    root,path,value,_ = authorization(tmp_path)
    with pytest.raises(ValueError): token_authorization(root,180000,None,'S03')
    value.update(schema_version='shell-development-budget-authorization-v2',candidate_id='S02')
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError): token_authorization(root,300000,path,'S03')
    value['candidate_id']='S03'; path.write_text(json.dumps(value))
    assert token_authorization(root,300000,path,'S03')['record']['candidate_id']=='S03'
    for split in ('development','transfer_reserved','confirmatory_proposed'):
        entry={'candidate_id':'S03','split_proposal':split,'gallery_generation_gate':'DEVELOPMENT_ONLY','gallery_repository':'cipc'}
        plan={'candidates':[entry]}; plan['plan_digest']=digest(plan)
        if split=='development': assert development_entry(plan,'S03') == entry
        else:
            with pytest.raises(ValueError): development_entry(plan,'S03')
