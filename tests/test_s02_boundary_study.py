"""Region-only S02 adjustments; no solver or model calls in these unit tests."""
import copy
import pytest

from clothbenchagent.cipc_shell_driver import selected_regions
from tools.study_cipc_materials import boundary_variants, variants


def test_boundary_cases_select_exact_declared_nodes():
    vertices = [[i/20-.5,1.5-j/20,0.] for j in range(21) for i in range(21)]
    cases = boundary_variants()
    assert len(cases)==len({c['id'] for c in cases})==6
    for case in cases:
        groups = selected_regions(vertices,case['constraint_boxes'])
        assert groups == case['expected_fixed_regions']
        assert groups[0][0]==0 and groups[1][-1] in (20,41)
        assert not set(groups[0]).intersection(groups[1])
        assert 10 not in groups[0]+groups[1]  # do not clamp the intervening edge
    assert [sum(map(len,c['expected_fixed_regions'])) for c in cases]==[8,4,2,8,4,2]


def test_only_support_area_changes_within_each_comparison_row():
    cases=boundary_variants()
    varying={'id','constraint_boxes','expected_fixed_regions','support_variant'}
    for group in (cases[:3],cases[3:]):
        stable=[{k:v for k,v in c.items() if k not in varying} for c in group]
        assert stable[0]==stable[1]==stable[2]
    assert all('motion' not in c for c in cases[:3])
    for c in cases[3:]:
        assert c['dt']==.01 and c['motion']['steps']*c['dt']==.5
        assert c['motion']['velocities'][0][0]*.5==pytest.approx(.075)


def test_preserves_original_material_experiments_and_independent_definitions():
    before=copy.deepcopy(variants())
    cases=boundary_variants(); cases[0]['constraint_boxes'][0]['minimum'][0]=.1
    assert variants()==before and len(before)==11
    assert boundary_variants()[0]['constraint_boxes'][0]['minimum'][0]==0
