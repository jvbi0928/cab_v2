"""Synthetic contracts; no saved model answer is used as a new experiment."""
import copy
import pytest
from tests.test_text_scene_plan import fixture
from clothbenchagent import text_scene_plan as front
from clothbenchagent.contracts.strict_io import exact_fields


def v3():
    request,raw,policy=fixture();raw=copy.deepcopy(raw);raw['schema_version']='text-scene-plan-v3'
    for g in raw['groups']:
        g.update(fixed_regions=[],fixed_boxes=[]);g['placement']['pitch']=0
    return request,raw,policy


def test_empty_schema_fields_need_no_fabricated_user_quote():
    request,raw,policy=v3();plan,provenance=front.normalize(request,raw)
    assert all(set(g)=={'fixed_boxes','fixed_regions'} for g in provenance['structural_empty_selectors'].values())
    assert all('fixed_boxes' not in g for g in provenance['group_spans'].values())
    front.compile_plan(request,plan,policy)


def test_nonempty_selection_still_requires_exact_source_and_diagnostic_path():
    request,raw,policy=v3();g=raw['groups'][0]
    g.update(mode='dynamic_constraint',fixed_regions=[dict(minimum=[0,0],maximum=[0,1])])
    with pytest.raises(ValueError,match=r'missing=.*fixed_regions.*path=groups\[0\].sources'):
        front.normalize(request,raw)
    g['sources']['fixed_regions']='not in the input'
    with pytest.raises(ValueError,match='actual original text'):front.normalize(request,raw)
    g['sources']['fixed_regions']=request['original_text']
    plan,provenance=front.normalize(request,raw)
    assert any('fixed_regions' in p for p in provenance['group_spans'].values())


def test_explicit_clock_is_sourced_and_cannot_override_native_policy():
    request,raw,policy=v3();request['original_text']+=' Use 20 ms step and 20 ms output interval.'
    raw['time_unit']='ms';raw['duration']*=1000
    raw['requested_execution']=dict(dt=20,output_interval=20,sources=dict(dt='20 ms step',output_interval='20 ms output interval'))
    plan,provenance=front.normalize(request,raw)
    assert plan['requested_execution']==dict(dt=.02,output_interval=.02)
    assert set(provenance['execution_spans'])=={'dt','output_interval'}
    front.compile_plan(request,plan,policy)
    wrong=copy.deepcopy(plan);wrong['requested_execution']['dt']=.01
    with pytest.raises(ValueError,match='conflicts'):front.compile_plan(request,wrong,policy)


def test_clock_cannot_be_unsourced_or_unknown():
    request,raw,policy=v3();raw['requested_execution']=dict(dt=.02,sources={})
    with pytest.raises(ValueError,match='requested_execution.sources'):front.normalize(request,raw)
    raw['requested_execution']=dict(dt=.02,unexpected=1,sources={'dt':request['original_text']})
    with pytest.raises(ValueError,match='unexpected'):front.normalize(request,raw)


def test_diagnostics_identify_fields_not_secret_values():
    with pytest.raises(ValueError) as caught:
        exact_fields({'wrong':'SECRET_VALUE'}, {'expected'},context='groups[0].sources')
    error=str(caught.value)
    assert 'wrong' in error and 'expected' in error and 'groups[0].sources' in error
    assert 'SECRET_VALUE' not in error


def test_public_router_retains_structural_and_clock_contracts():
    from clothbenchagent.natural_workflows import contract
    request,_,policy=v3();c=contract(request,True,True,policy)
    assert c['ordinary_scene_execution_policy']['dt_seconds']==policy['dt']
    assert 'requested_execution' in c['optional_fields']
    assert c['conditional_group_source_fields']['fixed_boxes'].startswith('required when nonempty')
