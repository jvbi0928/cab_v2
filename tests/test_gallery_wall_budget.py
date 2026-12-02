import copy
import pytest
from tools.study_cipc_gallery import prospective_wall_budget,specifications,protocol


def test_wall_extension_does_not_change_physics_or_caller_input():
    original=specifications('S17',80); saved=copy.deepcopy(original)
    updated=prospective_wall_budget(original,21600,'Prior native attempt timed out after 7200 s at 45 completed steps; retain original failure.')
    assert original==saved
    assert updated['limits']['solver_seconds']==21600
    assert updated['resource_budget_override']['baseline_solver_seconds']==7200
    updated.pop('resource_budget_override'); updated['limits']['solver_seconds']=7200
    assert updated==saved


def test_default_unchanged_and_extended_budget_reaches_owner_contract():
    original=specifications('S17',80)
    assert prospective_wall_budget(original)==original
    extended=prospective_wall_budget(original,21600,'Explicit prospective engineering time budget.')
    _,package,_=protocol(extended,'budget_test')
    assert package['budgets']['max_solver_seconds']==21600
    assert extended['steps']==60 and extended['dt']==.02 and extended['duration']==1.2


@pytest.mark.parametrize('seconds,reason',[(True,'why'),(7200,'why'),(1,'why'),(86401,'why'),(7201.5,'why'),
    (21600,None),(21600,''),(21600,' '),(21600,'x'*2001),(None,'why')])
def test_invalid_or_ambiguous_extension_rejected(seconds,reason):
    with pytest.raises(ValueError): prospective_wall_budget(specifications('S17',80),seconds,reason)
