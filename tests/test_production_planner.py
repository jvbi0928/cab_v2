import copy
from pathlib import Path

import pytest

from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.production_planner import assemble_initial_recipe
from tests.test_scene_package_pipeline import tmp_path


def fixtures():
    root = Path(__file__).resolve().parents[1]/'output/msc_all_generated_20260928'
    if not (root/'production_proposal.json').exists():
        pytest.skip('local immutable old fixture used for unit validation only, not model inference')
    request, package, intent, old = [load(root/name) for name in (
        'request.json','owner_package.json','owner_intent.json','production_proposal.json')]
    return request, package, intent, {'type':'production_recipe','request_digest':digest(request),'recipe':old['recipe']}


def test_initial_recipe_assembly_preserves_model_recipe_and_owner_checks():
    request, package, intent, response = fixtures()
    original = copy.deepcopy([request, package, intent, response])
    result = assemble_initial_recipe(request,package,intent,response)
    assert result['recipe'] == response['recipe']
    assert result['scene_package'] == package
    assert [request, package, intent, response] == original
    for before, after in zip(intent['requirements'], result['requirements']):
        assert all(after[key] == value for key, value in before.items())
        assert after['implementation_refs'] and after['verification_refs']


@pytest.mark.parametrize('case',['checks','identity','extra','bad_tool'])
def test_initial_planner_rejects_check_authoring_or_invalid_recipe(case):
    request,package,intent,response=fixtures()
    if case=='checks': intent['checks']=[]
    elif case=='identity': response['request_digest']='wrong'
    elif case=='extra': response['scene_package']=package
    else: response['recipe'][0]['tool_id']='shell'
    with pytest.raises(ValueError):
        assemble_initial_recipe(request,package,intent,response)


def test_requirements_link_actual_consumers_not_an_unlabelled_export():
    request,package,intent,response=fixtures()
    response['recipe'][-1]['requirement_refs']=response['recipe'][-1]['requirement_refs'][:1]
    result=assemble_initial_recipe(request,package,intent,response)
    export=response['recipe'][-1]['operation_id']
    for requirement in result['requirements']:
        if requirement['requirement_id'] not in response['recipe'][-1]['requirement_refs']:
            assert export not in requirement['implementation_refs']
        assert requirement['implementation_refs']


def test_owner_only_preparation_does_not_make_candidate_recipe(tmp_path):
    from tools.prepare_msc_closed_loop import prepare
    prepare(tmp_path/'new', tmp_path, tmp_path, 'generated', author_recipe=False)
    assert not (tmp_path/'new/production_proposal.json').exists()
    assert load(tmp_path/'new/asset_registry.json') == {}
    assert load(tmp_path/'new/asset_generation_plan.json')['recipe_authored'] is False
    assert len(load(tmp_path/'new/owner_package.json')['checks']) == 52
