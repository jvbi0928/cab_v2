import pytest
import os
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.mesh_refinement import refine_shell
from clothbenchagent.asset_formats import inspect_mesh


def test_shared_geometry_edge_and_separate_uv_seam():
    mesh={'vertices':[[0,0,0],[1,0,0],[1,1,0],[0,1,0]],'faces':[[0,1,2],[0,2,3]],'tets':[],
        'texcoords':[[0,0],[1,0],[1,1],[2,0],[3,1],[2,1]],'face_uv':[[0,1,2],[3,4,5]]}
    result=refine_shell(mesh,1); audit=inspect_mesh(result,'shell')
    assert result['vertices'][:4]==mesh['vertices'] and result['texcoords'][:6]==mesh['texcoords']
    assert audit['vertex_count']==9 and audit['triangle_count']==8 and audit['components']==1
    assert audit['boundary_edges']==8 and len(result['texcoords'])==12
    assert result['vertices'].count([.5,.5,0])==1
    assert result==refine_shell(mesh,1)


def test_coincident_but_unsewn_panels_are_never_welded():
    mesh={'vertices':[[0,0,0],[1,0,0],[0,1,0]]*2,'faces':[[0,1,2],[3,4,5]],'tets':[],
        'texcoords':[],'face_uv':[]}
    result=refine_shell(mesh,2)
    assert inspect_mesh(result,'shell')['components']==2
    assert result['vertices'][:6]==mesh['vertices']


@pytest.mark.parametrize('level',[-1,4,True,1.5])
def test_refinement_budget_is_explicit(level):
    with pytest.raises(ValueError): refine_shell({},level)


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='real Blender requires opt-in')
def test_registered_garment_refinement_exports_real_fine_mesh(tmp_path):
    from pathlib import Path
    from tests.test_scene_production import authoring_fixture
    from clothbenchagent.asset_formats import read_mesh
    from clothbenchagent.contracts.scene_package import file_digest
    from clothbenchagent.scene_production import SceneProduction
    repo=Path('/home/gts/benchmark/projects/arcsim-0.3.1')
    if not (repo/'meshes/tshirt.obj').is_file(): pytest.skip('licensed local garment not installed')
    request,proposal,audit,policy=authoring_fixture(); operation=proposal['recipe'][0]
    operation.update(tool_id='instantiate_garment',tool_version='1.1',parameters={
        'object_id':'cloth','task_role':'cloth','representation':'shell','mechanical_role':'garment',
        'motion_mode':'free_dynamics','regions':{},'initialized':True,'asset_ref':'shirt','refinement_levels':2})
    source=read_mesh(repo/'meshes/tshirt.obj','obj-tri-v1'); refined=refine_shell(source,2)
    policy['allowed_asset_ids']=['shirt']; audit['asset_assertions']=[]
    registry={'shirt':{'path':'meshes/tshirt.obj','sha256':file_digest(repo/'meshes/tshirt.obj'),
        'profile':'obj-tri-v1','initialized':True,'license':{'identifier':'LicenseRef-ARCSim-Research',
            'source':'LICENSE + README Simulation meshes','source_sha256':file_digest(repo/'LICENSE'),
            'use_permitted':True,'scope':'local noncommercial research test, not public redistribution'}}}
    result=SceneProduction(tmp_path/'production',request,policy,registry,repo).run(proposal,audit)
    assert result['status']=='PRODUCED',result
    actual=read_mesh(tmp_path/'production/artifacts/cloth.obj','obj-tri-v1')
    assert len(actual['vertices'])==len(refined['vertices'])>4000
    assert actual['faces']==refined['faces'] and actual['face_uv']==refined['face_uv']
    assert actual['texcoords']==refined['texcoords']
    assert inspect_mesh(actual,'shell')['components']==1
