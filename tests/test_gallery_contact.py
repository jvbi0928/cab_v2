"""Synthetic gallery protocol/adapter controls, not native simulation claims."""
import copy
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_observations import native_fixture
from clothbenchagent.native_cipc import snapshot_rows
from clothbenchagent.cipc_shell_driver import validate_config
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.production_planner import assemble_initial_recipe
from tools.study_cipc_gallery import specifications,protocol,recipe_for,audit_asset_geometry
from clothbenchagent.production_blender import cloth


def test_static_rigid_surface_retains_distinct_identity_in_native_triangle_storage():
    raw,components,settings=native_fixture(); components[0]['representation']='rigid_surface'
    rows=snapshot_rows(raw,components,0.,settings,'bbox_center')
    state=next(r['value'] for r in rows if r['kind']=='object_state' and r['subjects']==['shell:0'])
    assert state=={'present':True,'mode':'static','representation':'rigid_surface'}
    geometry=next(r['value'] for r in rows if r['kind']=='mesh_topology' and r['subjects']==['shell:0'])
    assert geometry['faces']==[[0,1,2]] and geometry['tets']==[]


def test_free_elastic_shell_cannot_be_relabelled_as_rigid_surface():
    raw,components,settings=native_fixture(); components[1]['representation']='rigid_surface'
    with pytest.raises(ValueError,match='complete native kinematic'): snapshot_rows(raw,components,0.,settings,'bbox_center')


@pytest.mark.parametrize('cid',['S05','S06','S07','S08'])
def test_registered_production_and_independent_scene_protocol(cid):
    spec=specifications(cid,80); request,package,intent=protocol(spec,'synthetic')
    assemble_initial_recipe(request,package,intent,recipe_for(spec,request))
    assert spec['objects'][0]['segments']==[80,80]
    assert package['roles']['cloth']['mode']=='free_dynamics'
    assert package['phases']['formal']['start']==.02  # no invented contact zero at load
    assert len(spec['contact_pairs'])==(2 if cid=='S07' else 1)
    for body in spec['objects'][1:]: assert package['roles'][body['object_id']]['representations']==['rigid_surface']


@pytest.mark.parametrize('fault',[None,'scale','axis','topology'])
def test_independent_cloth_geometry_rejects_producer_errors(fault):
    obj=specifications('S05',20)['objects'][0]; vertices,faces=cloth(obj)
    mesh={'vertices':[[x,y+1,z] for x,y,z in vertices],'faces':faces}
    if fault=='scale': mesh['vertices'][0][0]*=2
    if fault=='axis': mesh['vertices'][1][1]+=.1
    if fault=='topology': mesh['faces'][0].reverse()
    if fault:
        with pytest.raises(ValueError): audit_asset_geometry(mesh,obj)
    else: audit_asset_geometry(mesh,obj)


@pytest.mark.parametrize('schema,mode,good',[('cipc-world-shell-regions-v4','static',True),
    ('cipc-world-shell-regions-v4','free_dynamics',False),('cipc-world-shell-regions-v2','static',False)])
def test_rigid_surface_api_is_explicitly_versioned(tmp_path,schema,mode,good):
    from tools.run_cipc_gallery_pilot import material
    mesh=tmp_path/'sphere_stub.obj'; mesh.write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
    config=material(); config.update(schema=schema,objects=[{'object_id':'body','path':str(mesh),
        'sha256':file_digest(mesh),'representation':'rigid_surface','mode':mode,'constraint_boxes':[]}])
    if good: validate_config(config)
    else:
        with pytest.raises(ValueError): validate_config(config)


@pytest.mark.parametrize('fault',[None,'sharp_box','hole','radius'])
def test_rounded_geometry_is_checked_independently(fault):
    from clothbenchagent.rounded_box import generate_rounded_box
    obj=specifications('S08',80)['objects'][1]
    vertices,faces=generate_rounded_box(obj['size'],obj['rounding_radius'],obj['rounding_segments'])
    if fault=='sharp_box': vertices[0]=[-.325,-.06,-.325]
    if fault=='hole': faces.pop()
    if fault=='radius': vertices[5][0]+=.01
    mesh={'vertices':[[x,y+.5,z] for x,y,z in vertices],'faces':faces}
    if fault:
        with pytest.raises(ValueError): audit_asset_geometry(mesh,obj)
    else: audit_asset_geometry(mesh,obj)


def test_rounded_tool_cannot_be_requested_under_legacy_version():
    from clothbenchagent.scene_production import validate_proposal
    spec=specifications('S08',80); request,package,intent=protocol(spec,'rounded-version')
    proposal=assemble_initial_recipe(request,package,intent,recipe_for(spec,request))
    next(op for op in proposal['recipe'] if op['operation_id']=='make_table')['tool_version']='1.0'
    with pytest.raises(ValueError): validate_proposal(request,proposal)


@pytest.mark.parametrize('cid',['S09','S10','S11','S12','S13','S14','S15','S16','S19','S20','S24'])
def test_extended_protocol_freezes_exact_clamp_membership_and_pair_coverage(cid):
    spec=specifications(cid,80); request,package,intent=protocol(spec,'extended')
    assemble_initial_recipe(request,package,intent,recipe_for(spec,request))
    for check in package['checks']:
        if check['predicate_id']=='boundary.selection':
            # S10/S11 have two distinct edges; all others one edge.
            assert len(check['parameters']['vertex_ids'])==(162 if cid in ('S10','S11') else 81)
    if cid=='S15':
        ids={c['check_id'] for c in package['checks']}
        assert 'formal_pair_coverage_cloth_upper_rail' in ids
        assert 'formal_contact_cloth_upper_rail' not in ids
