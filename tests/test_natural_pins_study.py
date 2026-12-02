"""Owner-only fault/audit guards; no actual models are called."""
import copy
import json
import pytest

from tools.run_natural_pins_study import plant_wrong_edge
from tests.test_geometric_fixed import PINS


def fixture():
    config=dict(schema='cipc-world-shell-regions-v7',objects=[dict(object_id='other',mode='free_dynamics'),
        dict(object_id='arbitrary_model_identity',mode='dynamic_constraint',fixed_selector=dict(regions=PINS))])
    proposal=dict(mapping={'roles':{'random_role':{'object_ids':['arbitrary_model_identity']}}},
        files=dict(config=json.dumps(config)),type='construction')
    instance={'roles':{'random_role':dict(mode='dynamic_constraint',count=1)}}
    return proposal,instance


def test_wrong_edge_is_one_explicit_owner_change_not_a_new_model_answer():
    p,i=fixture();before=copy.deepcopy(p);altered,record=plant_wrong_edge(p,i)
    assert p==before and record['pointer']=='/objects/1/fixed_selector/regions'
    assert record['model_authored_fault'] is False and record['checks_changed'] is False
    original=json.loads(p['files']['config']);wrong=json.loads(altered['files']['config'])
    assert wrong['objects'][1]['fixed_selector']['regions']==[
        dict(minimum=[0,1],maximum=[0,1]),dict(minimum=[1,1],maximum=[1,1])]
    wrong['objects'][1]['fixed_selector']['regions']=record['before']
    assert wrong==original and altered['mapping']==p['mapping']


def test_fault_injector_refuses_to_fix_an_incorrect_model_candidate_first():
    p,i=fixture();c=json.loads(p['files']['config'])
    c['objects'][1]['fixed_selector']['regions']=[dict(minimum=[0,0],maximum=[1,0])]
    p['files']['config']=json.dumps(c)
    with pytest.raises(ValueError,match='original model'):plant_wrong_edge(p,i)
