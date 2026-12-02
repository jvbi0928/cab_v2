import os
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tools.study_cipc_gallery import specifications,protocol,recipe_for,audit_asset_geometry
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.scene_production import SceneProduction,validate_proposal
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.contracts.scene_package import file_digest


@pytest.mark.parametrize('cid',['S18','S21','S22','S23'])
def test_registered_extension_proposals_validate(cid):
    spec=specifications(cid,20); request,package,intent=protocol(spec,'extension_test')
    validate_proposal(request,assemble_initial_recipe(request,package,intent,recipe_for(spec,request)))


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='real Blender opt-in')
@pytest.mark.parametrize('cid',['S18','S21','S22','S23'])
def test_real_generated_assets_and_motion_sidecars(cid,tmp_path):
    spec=specifications(cid,20); request,package,intent=protocol(spec,'extension_test')
    proposal=assemble_initial_recipe(request,package,intent,recipe_for(spec,request))
    registry=spec.get('garment_assets',{})
    from tools.gallery_garment_specs import ARCSIM
    root=tmp_path/cid
    policy={'blender':'/usr/local/bin/blender','blender_version':'Blender 4.5.4 LTS','preview_fps':50,
        'allowed_asset_ids':list(registry),'budgets':{'max_tool_calls':len(proposal['recipe']),
        'max_wall_seconds':180,'max_memory_bytes':8*1024**3,'max_disk_bytes':128*1024**2,
        'max_outputs':100,'max_asset_repairs':0,'max_retries':0,'max_agent_calls':0,'max_agent_tokens':0}}
    result=SceneProduction(root/'production',request,policy,registry,ARCSIM if registry else root).run(proposal,intent)
    assert result['status']=='PRODUCED',result
    config=dict(spec['material'],schema='cipc-world-shell-regions-v6' if cid in ('S18','S23') else 'cipc-world-shell-regions-v4',objects=[])
    for obj in spec['objects']:
        path=root/'production'/result['assets'][obj['object_id']]['path']; mesh=read_mesh(path,'obj-tri-v1')
        audit_asset_geometry(mesh,obj)
        config['objects'].append({'object_id':obj['object_id'],'path':str(path),'sha256':file_digest(path),
            'representation':obj['kind'],'mode':obj['mode'],'constraint_boxes':[]})
    from clothbenchagent.cipc_shell_driver import validate_config
    validate_config(config)
    if cid in ('S18','S23'):
        from tools.gallery_body_motion import runtime_sequence
        sequence=runtime_sequence(root,spec,config)
        assert len(sequence['frames'])==61 and sequence['frames'][0]!=sequence['frames'][-1]
        if cid=='S23':
            assert result['assets']['arm']['motion']['format_profile']=='fixed-topology-npz-v1'
    if cid in ('S21','S22'):
        assert result['assets']['cloth']['geometry']['components']==1
