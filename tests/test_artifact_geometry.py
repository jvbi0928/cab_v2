"""Coordinate fixtures are geometry/tool tests, NOT autonomous cloth experiments."""
import copy
import os

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.artifact_geometry import execute,read,signature,IDENTITY
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_components import validate_request,catalog

POINTS=[[0.,0.,0.],[1.,0.,0.],[1.,1.,0.],[0.,1.,0.]]
FACES=[[0,1,2],[0,2,3]]
ROT=[[0,0,1],[0,1,0],[-1,0,0]]


def frame(unit='m',name='world'):
    return dict(frame_id=name,length_unit=unit,up_axis='+y',handedness='right',origin='declared origin')


def desc(mesh='work/mesh.obj',unit='m',paper=False):
    return dict(mesh=mesh,profile='cipc-unwelded-paper-obj-v1' if paper else 'obj-tri-v1',
        coordinates=frame(unit),material_reference='embedded_rest_m' if paper else 'none',poses=[],panel_mesh=None)


def write_mesh(path,points=POINTS,paper=False,faces=FACES):
    rows=['v '+' '.join(map(str,p)) for p in points]
    if paper:rows+=['vt %s %s'%(p[0],p[1]) for p in POINTS]+['vn 0 0 1']
    rows+=['f '+' '.join('%d/%d'%(i+1,i+1) if paper else str(i+1) for i in f) for f in faces]
    if paper:rows+=['stitch 0 1 2 0.5']
    path.write_text('\n'.join(rows)+'\n')


def run(tmp_path,name,p,out='out'):
    validate_request(name,dict(output='work/'+out,parameters=p))
    return execute(name,p,lambda k:tmp_path/k[5:],tmp_path/out)


def test_unknown_units_are_unknown_and_not_guessed_from_bounds(tmp_path):
    write_mesh(tmp_path/'mesh.obj');a=desc(unit=None)
    r=run(tmp_path,'asset.inspect',dict(artifact=a))
    assert r['vertices']==4 and r['boundary_edges']==4 and r['bounds_m'] is None
    assert r['edge_lengths']['max_m'] is None and r['unknowns']==['length_unit']
    assert not r['scene_accepted'] and not load(tmp_path/'out/geometry_report.json')['native_provenance_verified']
    with pytest.raises(ValueError,match='unknown'):
        run(tmp_path,'artifact.apply_transform',dict(artifact=a,rotation=IDENTITY,translation_m=[0,0,0],target_coordinates=frame()),'bad')


@pytest.mark.parametrize('mutation',[
    lambda a:a.update(mesh='/etc/passwd'),lambda a:a.update(mesh={}),
    lambda a:a.update(panel_mesh='work/panel.json'),lambda a:a.update(profile='guess'),
    lambda a:a.update(poses=[dict(mesh='work/mesh.obj',time_s=0)]),
    lambda a:a.update(poses=[dict(mesh='work/pose.obj',time_s=True)]),
    lambda a:a.update(poses=[dict(mesh='work/p1.obj',time_s=1),dict(mesh='work/p2.obj',time_s=1)]),
    lambda a:a['coordinates'].update(up_axis='auto'),
])
def test_coordinate_request_is_explicit_data_only(mutation):
    a=desc();mutation(a)
    with pytest.raises(ValueError):validate_request('asset.inspect',dict(output='work/out',parameters=dict(artifact=a)))


def test_alignment_uses_correspondences_and_verifies_every_pair(tmp_path):
    # A 90-degree rotation, metres to centimetres, and translation, no resizing.
    write_mesh(tmp_path/'mesh.obj')
    target=[[100*(p[2]+2),100*(p[1]+3),100*(-p[0]+4)] for p in POINTS]
    write_mesh(tmp_path/'target.obj',target)
    p=dict(source=desc(),target=desc('work/target.obj','cm'),anchor_pairs=[[i,i] for i in range(4)],max_error_m=1e-8)
    r=run(tmp_path,'assembly.propose_alignment',p)
    assert r['rotation']==ROT and r['translation_m']==[2,3,4]
    assert r['status']=='ANCHORS_WITHIN_DECLARED_TOLERANCE' and r['max_error_m']==0
    assert not r['fit_verified'] and not r['coordinates_modified']
    target[-1][1]+=10;write_mesh(tmp_path/'target.obj',target)
    r=run(tmp_path,'assembly.propose_alignment',p,'review')
    assert r['status']=='ANCHOR_RESIDUAL_REVIEW_REQUIRED' and r['max_error_m']==pytest.approx(.1)


def test_collinear_alignment_and_out_of_range_anchors_rejected(tmp_path):
    points=[[0,0,0],[1,0,0],[2,0,0],[0,1,0]]
    write_mesh(tmp_path/'mesh.obj',points,faces=[[0,1,3],[1,2,3]])
    p=dict(source=desc(),target=desc(),anchor_pairs=[[i,i] for i in range(3)],max_error_m=.001)
    with pytest.raises(ValueError,match='collinear'):run(tmp_path,'assembly.propose_alignment',p)
    p['anchor_pairs'][-1]=[20,2]
    with pytest.raises(ValueError,match='outside'):run(tmp_path,'assembly.propose_alignment',p)


@pytest.mark.parametrize('rotation',[
    [[2,0,0],[0,2,0],[0,0,2]],[[-1,0,0],[0,1,0],[0,0,1]],[[1,.1,0],[0,1,0],[0,0,1]],
])
def test_physical_resize_shear_and_reflection_are_not_rigid_placement(rotation):
    with pytest.raises(ValueError,match='proper rigid'):
        validate_request('artifact.apply_transform',dict(output='work/out',parameters=dict(
            artifact=desc(),rotation=rotation,translation_m=[0,0,0],target_coordinates=frame())))


def test_paper_transform_preserves_rest_seams_all_poses_and_provenance(tmp_path):
    write_mesh(tmp_path/'mesh.obj',paper=True)
    write_mesh(tmp_path/'pose.obj',[[x,y,z+.1] for x,y,z in POINTS],paper=True)
    a=desc(paper=True);a.update(panel_mesh='work/panel.json',poses=[dict(mesh='work/pose.obj',time_s=.25)])
    panel=dict(schema='material-panel-mesh-v1',rest_units='m',placement_units='m',placed=POINTS,
        rest=[p[:2] for p in POINTS],faces=FACES,constraints=[[0,1,2,.5]],
        panels=[dict(name='test',audit=dict(original=True))],initial_panel_translations_m={'test':[0,0,0]})
    immutable_json(tmp_path/'panel.json',panel)
    before={n:file_digest(tmp_path/n) for n in ('mesh.obj','pose.obj','panel.json')}
    r=run(tmp_path,'artifact.apply_transform',dict(artifact=a,rotation=ROT,translation_m=[2,3,4],target_coordinates=frame()))
    m=read(tmp_path/'out/mesh.obj',a['profile']);pose=read(tmp_path/'out/pose_0000.obj',a['profile'])
    assert m['vertices']==[[2,3,4],[2,3,3],[2,4,3],[2,4,4]]
    assert pose['vertices'][0]==[2.1,3,4] and 'vn 1 0 0' in (tmp_path/'out/mesh.obj').read_text()
    assert signature(m)==signature(read(tmp_path/'mesh.obj',a['profile']))
    p=load(tmp_path/'out/panel_mesh.json')
    assert p['rest']==panel['rest'] and p['placed']==m['vertices'] and p['constraints']==panel['constraints']
    assert p['panels'][0]['historical_audits']==[dict(original=True)] and 'audit' not in p['panels'][0]
    manifest=load(tmp_path/'out/artifact.json')
    assert manifest['artifact']['poses']==[dict(mesh='pose_0000.obj',time_s=.25)]
    assert r['same_transform_for_all_poses'] and not r['scene_accepted']
    assert before=={n:file_digest(tmp_path/n) for n in before}
    # The resulting companion remains usable by the next coordinate operation.
    b=copy.deepcopy(manifest['artifact'])
    b['mesh']='work/out/'+b['mesh'];b['panel_mesh']='work/out/'+b['panel_mesh']
    for item in b['poses']:item['mesh']='work/out/'+item['mesh']
    run(tmp_path,'asset.inspect',dict(artifact=b),'inspect_after')


def test_pose_topology_and_companion_mismatch_are_not_silently_accepted(tmp_path):
    write_mesh(tmp_path/'mesh.obj');write_mesh(tmp_path/'pose.obj',faces=[[0,1,3],[1,2,3]])
    a=desc();a['poses']=[dict(mesh='work/pose.obj',time_s=0)]
    with pytest.raises(ValueError,match='pose topology'):run(tmp_path,'asset.inspect',dict(artifact=a))
    write_mesh(tmp_path/'paper.obj',paper=True);a=desc('work/paper.obj',paper=True);a['panel_mesh']='work/panel.json'
    immutable_json(tmp_path/'panel.json',dict(schema='material-panel-mesh-v1',placed=POINTS,rest=[],faces=FACES))
    with pytest.raises(ValueError,match='companion'):run(tmp_path,'asset.inspect',dict(artifact=a))


def test_vtk_conversion_changes_numeric_units_not_physical_dimensions(tmp_path):
    from clothbenchagent.production_blender import write_vtk
    write_vtk(tmp_path/'tet.vtk',[[0,0,0],[100,0,0],[0,100,0],[0,0,100]],[[0,1,2,3]])
    a=desc('work/tet.vtk','cm');a['profile']='vtk-legacy-ascii-tet4-v1'
    run(tmp_path,'artifact.apply_transform',dict(artifact=a,rotation=IDENTITY,translation_m=[1,2,3],target_coordinates=frame()))
    out=read(tmp_path/'out/mesh.vtk',a['profile'])
    assert out['vertices']==[[1,2,3],[2,2,3],[1,3,3],[1,2,4]]
    assert out['tets']==[[0,1,2,3]] and out['stats']['volume']==pytest.approx(1/6)


def test_initial_bounds_and_declared_constraints_never_prove_fit(tmp_path):
    write_mesh(tmp_path/'mesh.obj');a=desc();b=desc();b['coordinates']=frame('m','other_frame')
    p=dict(objects=[dict(object_id='a',artifact=a),dict(object_id='b',artifact=b)],constraints=[dict(object_id='a',vertex_ids=[0,1])])
    r=run(tmp_path,'scene.inspect_initial',p)
    assert r['relations'][0]['status']=='UNAVAILABLE_COORDINATE_RELATION'
    assert not r['native_state_verified'] and r['constraints'][0]['count']==2
    b['coordinates']=frame();r=run(tmp_path,'scene.inspect_initial',p,'same')
    assert r['relations'][0]['aabb_overlap'] and r['relations'][0]['surface_clearance_m'] is None
    p['constraints'][0]['vertex_ids']=[100]
    with pytest.raises(ValueError,match='constraint index'):run(tmp_path,'scene.inspect_initial',p,'bad')


def test_new_system_tools_do_not_claim_an_uninstalled_human_package():
    c=catalog(dict(garment=None))['operations']
    assert all(c[name]['available'] for name in ('asset.inspect','scene.inspect_initial','assembly.propose_alignment','artifact.apply_transform'))
    assert not c['body.export']['available']


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='real isolated geometry tools; not an autonomous simulation')
def test_real_isolated_coordinate_components_roundtrip(tmp_path):
    from clothbenchagent.agent_workspace import create
    from tests.test_workspace_components import call
    w=create(tmp_path/'tools','External geometry integration fixture, NOT an autonomous scene.',
        components=dict(blender='/usr/local/bin/blender'))
    write_mesh(w.work/'mesh.obj');a=desc()
    r=call(w,'inspect','asset.inspect',dict(output='work/measure',parameters=dict(artifact=a)),20)
    assert r['component_result']['summary']['vertices']==4
    from tests.test_agent_workspace import invoke
    result,snapshot=invoke(w,'retained-input',op='input_snapshot',job='job_0001',paths=['work/mesh.obj','work/inspect.json'])
    assert result['success'],snapshot
    assert snapshot['files']['work/mesh.obj']['origin']=='frozen_component_input'
    assert snapshot['files']['work/inspect.json']['origin']=='candidate_source_archive'
    assert file_digest(w.root/snapshot['files']['work/mesh.obj']['path'])==file_digest(w.work/'mesh.obj')
    p=dict(artifact=a,rotation=ROT,translation_m=[2,3,4],target_coordinates=frame('cm'))
    call(w,'transform','artifact.apply_transform',dict(output='work/transformed',parameters=p),20)
    a2=desc('work/transformed/mesh.obj','cm')
    p=dict(source=a,target=a2,anchor_pairs=[[i,i] for i in range(4)],max_error_m=1e-8)
    call(w,'align','assembly.propose_alignment',dict(output='work/alignment',parameters=p),20)
    assert load(w.work/'alignment/geometry_report.json')['translation_m']==[2,3,4]
    p=dict(objects=[dict(object_id='source',artifact=a),dict(object_id='target',artifact=a2)],constraints=[])
    call(w,'scene','scene.inspect_initial',dict(output='work/initial',parameters=p),20)
    assert not load(w.work/'initial/geometry_report.json')['native_state_verified']
    w.verify()
