"""Component mechanisms, not autonomous trials or physics certificates."""
import copy
import json
import os
from pathlib import Path
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench,invoke
from clothbenchagent.workspace_components import catalog,validate_request,freeze
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def test_geometry_installation_does_not_require_or_grant_a_legacy_solver(tmp_path,monkeypatch):
    import subprocess
    from types import SimpleNamespace
    from clothbenchagent.workspace_components import register
    from clothbenchagent import body_asset_package
    repo=tmp_path/'paper';repo.mkdir();python=tmp_path/'geometry-python';python.write_text('fixture')
    blender=tmp_path/'blender';blender.write_text('fixture')
    root=tmp_path/'geometry-env';root.mkdir()
    body=tmp_path/'body';body.write_text('fixture')
    package=dict(manifest=body,body=body,measurement_body=body,bundle=body,files={str(body):file_digest(body)})
    monkeypatch.setattr(body_asset_package,'load_package',lambda p:package)
    monkeypatch.setattr(subprocess,'run',lambda *a,**k:SimpleNamespace(stdout=json.dumps([str(root),str(root)])))
    value=dict(schema_version='garment-geometry-installation-v1',garmentcode_repository=str(repo),
        geometry_python=str(python),body_asset_package=str(body))
    path=tmp_path/'installation.json';path.write_text(json.dumps(value))
    config=register(dict(blender=str(blender),garment_runtime=str(path)))
    assert config['garment']['python']==str(python)
    assert not any(k.startswith('native') or k=='seam_reader' for k in config['garment'])
    value['native_build']='/unapproved/solver';path.write_text(json.dumps(value))
    with pytest.raises(ValueError):register(dict(blender=str(blender),garment_runtime=str(path)))


def primitive():
    return dict(output='work/cylinder',parameters=dict(shape='cylinder',geometry=dict(radius=.14,height=.7,segments=32),
        center=[.2,.4,-.1],rotation_degrees=[90,0,0]))


def test_component_discovery_does_not_claim_installation_or_dynamics(tmp_path):
    w=bench(tmp_path);r,c=invoke(w,'catalog',op='components')
    assert r['success'] and not any(o['available'] for o in c['operations'].values())
    assert 'separately registered' in c['garment_execution']
    c=catalog(dict(garment=None))
    assert c['operations']['mesh.primitive']['available'] and c['operations']['garment.compose']['available']
    assert not c['operations']['garment.pattern']['available']
    r,v=invoke(w,'absent',op='component_exec',component='mesh.primitive',request='work/request.json',seconds=1)
    assert not r['success'] and not w.jobs()


def test_component_specific_help_is_bounded_and_not_a_default_scene(tmp_path,monkeypatch):
    w=bench(tmp_path)
    r,c=invoke(w,'single-help',op='components',component='body.export')
    assert r['success'] and set(c['operations'])=={'body.export'}
    help=c['operations']['body.export']['request_help']
    assert help['required_fields']==['motion','steps'] and not help['shape_is_executable_example']
    w.authority['components']=dict(garment=None)
    monkeypatch.setattr('clothbenchagent.workspace_components.verify',lambda c:None)
    q=primitive();q['parameters'].pop('center');immutable_json(w.work/'bad.json',q)
    with pytest.raises(ValueError) as exc:freeze(w,'mesh.primitive','work/bad.json')
    assert 'center' in exc.value.tool_help['required_fields']
    assert 'center' not in exc.value.tool_help['actual_fields'] and not w.jobs()


def test_artifact_descriptor_types_are_visible_before_any_execution():
    from clothbenchagent.workspace_components import request_help
    from clothbenchagent.artifact_geometry import ARTIFACT_FIELDS,COORDINATE_FIELDS
    schema=request_help('asset.inspect')['parameter_contracts']['artifact']
    assert schema['type']=='object' and set(schema['required'])==ARTIFACT_FIELDS
    assert set(schema['properties']['coordinates']['required'])==COORDINATE_FIELDS
    assert schema['properties']['poses']['items']['properties']['time_s']['minimum']==0


def test_full_component_catalog_exposes_nested_types_without_a_second_help_call():
    from clothbenchagent.artifact_geometry import descriptor_contract
    result=catalog(dict(garment=None))
    ref=result['operations']['asset.inspect']['request_help']['parameter_contracts']['artifact']
    assert ref=={'type':'object','$ref':'#/shared_contracts/artifact_descriptor'}
    assert result['shared_contracts']['artifact_descriptor']==descriptor_contract()
    assert all('request_help' in op for op in result['operations'].values())
    assert len(json.dumps(result).encode())<64*1024


@pytest.mark.parametrize('mutate',[
    lambda q:q.update(output='/tmp/a'),lambda q:q.update(output='work/../owner/a'),
    lambda q:q.update(output='work'),lambda q:q['parameters'].update(script='evil.py'),
    lambda q:q['parameters']['geometry'].update(radius=-.1),
    lambda q:q['parameters']['geometry'].update(segments=True),
    lambda q:q['parameters'].update(center=[0,0,float('nan')]),
    lambda q:q['parameters'].update(shape='arbitrary_python'),
])
def test_component_data_boundary_rejects_unsafe_or_ambiguous_requests(mutate):
    q=primitive();mutate(q)
    with pytest.raises(ValueError):validate_request('mesh.primitive',q)


def test_component_inputs_and_outputs_are_explicit_and_separate():
    q=dict(output='work/meshed',parameters=dict(pattern='work/pattern.json',spacing_m=.01,floor_y_m=-.75))
    assert validate_request('garment.mesh',q)==['work/pattern.json']
    for change in (dict(pattern='/etc/passwd'),dict(pattern='work/meshed/pattern.json'),dict(spacing_m=.02)):
        bad=copy.deepcopy(q);bad['parameters'].update(change)
        with pytest.raises(ValueError):validate_request('garment.mesh',bad)
    with pytest.raises(ValueError):validate_request('body.export',dict(output='work/body',parameters=dict(motion='walk',steps=80)))
    q=dict(output='work/placed',parameters=dict(panel_mesh='work/panel.json',stage='work/stage.obj',body='work/body.obj',
        body_transform=dict(translation=[0,0,0],scale=[1,1,1],rotation_center=[0,0,0],rotation_axis=[1,0,0],angle_degrees=-90),
        clearance_m=.008,search_policy='rigid-paper-initial-clearance-v8'))
    assert len(validate_request('garment.place',q))==3
    q['parameters']['body_transform']['scale']=[1,0,1]
    with pytest.raises(ValueError):validate_request('garment.place',q)


def test_component_request_does_not_overwrite_existing_outputs(tmp_path,monkeypatch):
    w=bench(tmp_path);w.authority['components']=dict(garment=None)
    monkeypatch.setattr('clothbenchagent.workspace_components.verify',lambda c:None)
    (w.work/'q.json').write_text(json.dumps(primitive()));(w.work/'cylinder').mkdir()
    with pytest.raises(ValueError,match='fresh component output'):freeze(w,'mesh.primitive','work/q.json')
    assert (w.work/'cylinder').is_dir()


def test_inline_component_request_has_same_validation_without_form_file(tmp_path,monkeypatch):
    from clothbenchagent.contracts.scene_package import digest
    w=bench(tmp_path);w.authority['components']=dict(garment=None)
    monkeypatch.setattr('clothbenchagent.workspace_components.verify',lambda c:None)
    q=primitive();bound=freeze(w,'mesh.primitive',q)
    assert bound['request_path'] is None and bound['request_sha256']==digest(q)
    assert bound['request_encoding']=='inline-canonical-json-v1'
    q['parameters']['center'][0]=123
    assert bound['request']['parameters']['center'][0]==.2
    assert not list(w.work.iterdir()) and not w.jobs()
    q=primitive();q['parameters']['geometry']['radius']=-1
    with pytest.raises(ValueError):freeze(w,'mesh.primitive',q)


def test_surface_audit_inputs_are_explicit_not_code_or_native_claims():
    q=dict(output='work/geometry',parameters=dict(surface='work/cloth.obj',obstacles=['work/body.obj'],
        seam_reference=None,seam_tolerance_m=.002))
    assert validate_request('mesh.surface_audit',q)==['work/body.obj','work/cloth.obj']
    for change in (dict(obstacles=['/etc/passwd']),dict(obstacles=['work/body.obj']*2),
                   dict(seam_tolerance_m=.1),dict(seam_tolerance_m=float('nan')),
                   dict(seam_reference='work/geometry/alias.obj')):
        bad=copy.deepcopy(q);bad['parameters'].update(change)
        with pytest.raises(ValueError):validate_request('mesh.surface_audit',bad)


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='actual isolated CGAL component, no model or simulation')
def test_real_surface_diagnostic_reports_intersections_without_accepting_scene(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.strict_io import load
    w=create(tmp_path/'surface_audit','Synthetic intersecting triangles, NOT native simulation.',
        components=dict(blender='/usr/local/bin/blender',
            garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json'))
    (w.work/'cloth.obj').write_text('v -1 0 -1\nv 1 0 -1\nv 0 0 1\nv 0 -1 -.5\nv 0 1 -.5\nv 0 0 .5\nf 1 2 3\nf 4 5 6\n')
    q=dict(output='work/audit',parameters=dict(surface='work/cloth.obj',obstacles=[],seam_reference=None,seam_tolerance_m=.002))
    result=call(w,'audit_request','mesh.surface_audit',q,60)
    r=load(w.work/'audit/geometry.json')
    assert r['geometry']['nonadjacent_cloth_intersections']==1
    assert r['geometry']['body_triangle_intersections']==0 and r['geometry']['examples']
    assert not r['native_provenance_verified'] and not result['scene_accepted']
    # Same-topology seam references cannot be substituted from another mesh.
    (w.work/'bad_paper.obj').write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n')
    q['parameters']['seam_reference']='work/bad_paper.obj';q['output']='work/rejected_audit'
    (w.work/'bad_request.json').write_text(json.dumps(q))
    r,start=invoke(w,'bad_audit',op='component_exec',component='mesh.surface_audit',request='work/bad_request.json',seconds=60)
    assert r['success']
    for _ in range(65):
        done=w.poll(start['job'],0,1)
        if done['status']!='RUNNING':break
    assert done['result']['status']=='PROCESS_FAILED'
    assert not (w.owner/'jobs'/start['job']/'component_receipt.json').exists()


def call(w,name,component,q,seconds=180):
    (w.work/(name+'.json')).write_text(json.dumps(q))
    r,start=invoke(w,name,op='component_exec',component=component,request='work/'+name+'.json',seconds=seconds)
    assert r['success'],start
    job=start['job'];deadline=time.monotonic()+seconds+30
    while time.monotonic()<deadline:
        row=w.poll(job,0,1)
        if row['status']!='RUNNING':break
    assert row['result']['status']=='COMPLETE',json.dumps(row,ensure_ascii=False)
    assert not row['result']['scene_accepted'] and row['result']['origin']=='registered_asset_component_not_simulation'
    assert (w.owner/'jobs'/job/'component_receipt.json').is_file()
    return row['result']


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='opt-in real isolated Blender and garment components, no model')
def test_real_existing_components_in_same_workspace(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.asset_formats import read_mesh,inspect_mesh
    from clothbenchagent.cipc_garment_assets import read_native_obj
    from clothbenchagent.contracts.strict_io import load
    cfg=dict(blender='/usr/local/bin/blender',garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json')
    w=create(tmp_path/'components','External component integration test, NOT autonomous.',components=cfg,
        limits=dict(max_jobs=10,max_job_seconds=300,max_total_job_seconds=1800,max_address_space_bytes=8*1024**3,
            max_file_bytes=256*1024**2,max_work_bytes=2*1024**3))
    before=dict(w.authority['components']['files'])
    r=call(w,'cylinder_request','mesh.primitive',primitive())
    mesh=read_mesh(w.work/'cylinder/mesh.obj','obj-tri-v1');s=inspect_mesh(mesh,'rigid_surface')
    assert s['components']==1 and s['boundary_edges']==0 and len(mesh['vertices'])==64
    assert abs(s['bounds']['max'][2]-.25)<1e-6 and abs(s['bounds']['min'][2]+.45)<1e-6
    call(w,'measure_request','body.measure',dict(output='work/measure',parameters=dict(lower_body=True)))
    measurements=w.work/'measure/body_measurements.yaml';measurement_sha=file_digest(measurements)
    call(w,'shirt_request','garment.pattern',dict(output='work/shirt',parameters=dict(style='tshirt',
        design_overrides={'shirt.width':1.08,'shirt.length':1.02,'sleeve.length':.3},body_measurements='work/measure/body_measurements.yaml')))
    call(w,'pants_request','garment.pattern',dict(output='work/pants',parameters=dict(style='straight_pants',
        design_overrides={'pants.length':.5},body_measurements='work/measure/body_measurements.yaml')))
    items=[dict(id='top',style='tshirt',design_overrides={}),dict(id='bottom',style='straight_pants',design_overrides={})]
    call(w,'compose_request','garment.compose',dict(output='work/outfit',parameters=dict(items=items,
        patterns=dict(top='work/shirt/tshirt/pattern.json',bottom='work/pants/straight_pants/pattern.json'))))
    r=call(w,'mesh_request','garment.mesh',dict(output='work/outfit_mesh',parameters=dict(pattern='work/outfit/pattern.json',spacing_m=.01,floor_y_m=-.75)),300)
    parsed=read_native_obj(w.work/'outfit_mesh/stage.obj',True);paper=load(w.work/'outfit_mesh/panel_mesh.json')
    from clothbenchagent.garment_outfit import mesh_garment_owners
    owners=mesh_garment_owners(paper)
    assert set(owners['vertex_owners'])=={'top','bottom'} and parsed['uv'] and parsed['stitches']
    assert paper['garment_composition']['inter_garment_stitches']==0 and file_digest(measurements)==measurement_sha
    mapping=load(w.work/'measure/body_profile_receipt.json')['coordinate_mapping']
    assert mapping['source_up_axis']=='+z' and mapping['target_up_axis']=='+y'
    assert mapping['translation_m']==[0,.75,0]
    # Exercise the new coordinate tool on actual generated curved paper, not
    # just hand-written triangles. No target driver/fit is supplied by this test.
    from tests.test_artifact_geometry import desc,frame,ROT
    artifact=desc('work/outfit_mesh/stage.obj',paper=True)
    artifact['panel_mesh']='work/outfit_mesh/panel_mesh.json'
    call(w,'coordinate_request','artifact.apply_transform',dict(output='work/transformed_paper',parameters=dict(
        artifact=artifact,rotation=ROT,translation_m=[.1,0,0],target_coordinates=frame())),60)
    transformed=read_native_obj(w.work/'transformed_paper/mesh.obj',True)
    assert transformed['uv']==parsed['uv'] and transformed['faces']==parsed['faces'] and transformed['stitches']==parsed['stitches']
    from clothbenchagent.workspace_garments import paper_mesh_origin
    def producer(path,sha,allowed):
        for folder in reversed(w.jobs()):
            receipt=load(folder/'component_receipt.json')
            if receipt['component'] in allowed and receipt['artifacts'].get(path[5:],{}).get('sha256')==sha:
                return receipt
        raise ValueError('missing actual component receipt')
    original,chain=paper_mesh_origin('work/transformed_paper/mesh.obj',file_digest(w.work/'transformed_paper/mesh.obj'),producer)
    assert original['component']=='garment.mesh' and len(chain)==1
    r=call(w,'body_request','body.export',dict(output='work/human',parameters=dict(motion='dance_v1',steps=2)))
    assert r['component_result']['summary']['assets_reused'] and r['component_result']['summary']['poses']==2
    assert all(file_digest(path)==sha for path,sha in before.items())
    w.verify()


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='opt-in real geometric component, no model or simulation')
def test_real_paper_placement_is_geometry_not_fabricated_native_evidence(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.cipc_garment_assets import read_native_obj
    w=create(tmp_path/'placement','External component fixture only.',components=dict(blender='/usr/local/bin/blender',
        garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json'))
    v=[[-.2,1,0],[0,1,0],[0,1,.2],[-.2,1,.2],[.002,1,0],[.202,1,0],[.202,1,.2],[.002,1,.2]]
    rest=[[p[0],p[2]] for p in v];faces=[[0,1,2],[0,2,3],[4,5,6],[4,6,7]];seams=[[1,4,7,0.],[2,4,7,1.]]
    panels=[dict(name='panel'+str(i),vertex_start=4*i,vertex_count=4,face_start=2*i,face_count=2,
        boundary_chains=[[4*i+j,4*i+(j+1)%4] for j in range(4)]) for i in range(2)]
    immutable_json(w.work/'panel.json',dict(placed=v,rest=rest,faces=faces,constraints=seams,panels=panels))
    lines=['v '+' '.join(map(str,p)) for p in v]+['vt '+' '.join(map(str,p)) for p in rest]
    lines+=['f '+' '.join('%d/%d'%(j+1,j+1) for j in f) for f in faces]
    lines+=['stitch '+' '.join(map(str,s)) for s in seams]
    (w.work/'stage.obj').write_text('\n'.join(lines)+'\n')
    (w.work/'body.obj').write_text('v 2 0 0\nv 2.2 0 0\nv 2 .2 0\nv 2 0 .2\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n')
    q=dict(output='work/placed',parameters=dict(panel_mesh='work/panel.json',stage='work/stage.obj',body='work/body.obj',
        body_transform=dict(translation=[0,0,0],scale=[1,1,1],rotation_center=[0,0,0],rotation_axis=[1,0,0],angle_degrees=0),
        clearance_m=.008,search_policy='rigid-paper-initial-clearance-v8'))
    result=call(w,'placement_request','garment.place',q,seconds=120)
    receipt=load(w.work/'placed/placement_receipt.json')
    assert 'NOT native readback' in receipt['placement_basis']
    assert not receipt['simulated'] and receipt['integrated_steps']==0
    assert receipt['rest_topology_seams_unchanged'] and receipt['inputs_unchanged']
    actual=read_native_obj(w.work/'placed/stage.obj',True);original=read_native_obj(w.work/'stage.obj',True)
    assert all(actual[k]==original[k] for k in ('uv','faces','stitches'))
