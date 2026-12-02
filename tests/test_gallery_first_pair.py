import copy
from pathlib import Path
import pytest
from tools.study_gallery_first_pair import refined_case
from tools.study_cipc_materials import boundary_variants,refined_mesh
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.asset_formats import read_mesh


@pytest.fixture
def tmp_path(tmpdir):
    return Path(str(tmpdir))


def test_refinement_keeps_two_pins_and_motion_without_expanding_clamp():
    original=next(c for c in boundary_variants() if c['id']=='s02_inset_pins2')
    config={'dt':.01,'gravity':[0,-9.81,0],'cloth':{'youngs_modulus':8210},'objects':[{'constraint_boxes':original['constraint_boxes']}]}
    before=copy.deepcopy((original,config)); case,new=refined_case(original,config)
    points=[[i/80-.5,1.-j/80,0] for j in range(81) for i in range(81)]
    assert selected_regions(points,new['objects'][0]['constraint_boxes'])==[[0],[80]]
    assert case['motion']==original['motion'] and case['duration']==original['duration']
    assert new['cloth']==config['cloth'] and new['gravity']==config['gravity'] and new['dt']==config['dt']
    assert (original,config)==before


def test_s01_refinement_retains_full_fixed_edge(tmp_path):
    old={'vertices':[[i/20-.5,1.,j/20-.5] for j in range(21) for i in range(21)]}
    path=tmp_path/'fine.obj'; refined_mesh(old,path,80); mesh=read_mesh(path,'obj-tri-v1')
    box={'minimum':[0,0,0],'maximum':[0,1,1],'coordinate_space':'native_normalized_component_bounds'}
    case,config=refined_case({'scene':'S01','dt':.02,'duration':2.},{'objects':[{'constraint_box':box}]})
    assert selected_regions(mesh['vertices'],[config['objects'][0]['constraint_box']])==case['expected_fixed_regions']
    assert len(mesh['vertices'])==6561 and len(mesh['faces'])==12800
    assert len(case['expected_fixed_regions'][0])==81


def test_unknown_refinement_rejected():
    with pytest.raises(ValueError): refined_case({'scene':'S03'},{'objects':[{}]})
    with pytest.raises(ValueError): refined_case({'scene':'S01'},{'objects':[{}]},40)
