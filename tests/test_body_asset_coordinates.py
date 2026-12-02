"""Coordinate and provenance tests, not autonomous garment success evidence."""
import copy
import os

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_body_asset_package import source
from clothbenchagent import body_asset_package
from clothbenchagent.body_asset_coordinates import export,coordinate_facts,frame
from clothbenchagent.cipc_garment_assets import read_native_obj,max_error
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_components import validate_request
from clothbenchagent.workspace_garments import body_motion_origin
from clothbenchagent.artifact_geometry import IDENTITY


def package(tmp_path,monkeypatch):
    original,repo,_=source(tmp_path,monkeypatch)
    body_asset_package.install(original/'body_motion_bundle.json',repo,tmp_path/'package')
    return body_asset_package.load_package(tmp_path/'package/manifest.json')


def test_raw_export_preserves_bytes_and_exposes_body_pose_frame_difference(tmp_path,monkeypatch):
    p=package(tmp_path,monkeypatch);before=dict(p['files'])
    out=tmp_path/'raw';r=export(p,dict(motion='dance_v1',steps=2),out)
    assert file_digest(out/'body.obj')==file_digest(p['body'])
    assert not r['shared_body_pose_frame'] and r['artifact_manifest'] is None
    facts=load(out/'body_assets.json')['coordinate_facts']
    assert facts['frame_zero_max_coordinate_error_m']==0
    assert facts['frames']['body_source']['up_axis']=='+z'
    assert facts['frames']['motion_source']['up_axis']=='+y'
    assert not (out/'artifact.json').exists()
    assert all(file_digest(path)==sha for path,sha in before.items())


def test_shared_export_gives_actual_consistent_body_all_pose_descriptor_and_no_retarget(tmp_path,monkeypatch):
    p=package(tmp_path,monkeypatch);out=tmp_path/'aligned'
    r=export(p,dict(motion='dance_v1',steps=2,coordinate_frame='measurement',pose_interval_s=.04),out)
    assert r['shared_body_pose_frame'] and r['assets_reused'] and not r['generated_body']
    body=read_native_obj(out/'body.obj');first=read_native_obj(out/'poses/0000.obj')
    assert body['vertices']==first['vertices'] and body['faces']==first['faces']
    original=load(p['bundle'])['sequences']['Rumba_Dancing']
    for i in range(2):assert file_digest(out/'poses'/('%04d.obj'%i))==original[i]['derived']['sha256']
    a=load(out/'artifact.json')['artifact']
    assert a['coordinates']==frame('measurement') and [x['time_s'] for x in a['poses']]==[0.,.04]
    assert a['mesh']=='body.obj' and a['material_reference']=='none'


def test_frame_zero_is_measured_not_just_reported_by_receipt(tmp_path,monkeypatch):
    p=package(tmp_path,monkeypatch)
    monkeypatch.setattr('clothbenchagent.body_asset_coordinates.TRANSLATION',[0,.8,0])
    with pytest.raises(ValueError,match='actual frame zero'):coordinate_facts(p)
    assert not (tmp_path/'out').exists()


@pytest.mark.parametrize('fields',[{'coordinate_frame':'guess'},{'pose_interval_s':0},{'pose_interval_s':True},
    {'pose_interval_s':float('inf')},{'coordinate_frame':None}])
def test_body_export_unsupported_frame_or_time_is_not_silently_defaulted(fields):
    p=dict(motion='dance_v1',steps=2);p.update(fields)
    with pytest.raises(ValueError):validate_request('body.export',dict(output='work/body',parameters=p))


def lineage_fixture(tmp_path):
    parent=tmp_path/'parent.obj';parent.write_text('SYNTHETIC BODY IDENTITY')
    bundle=immutable_json(tmp_path/'bundle.json',{'sequences':{'Rumba_Dancing':[
        {'derived':{'sha256':'pose0'}},{'derived':{'sha256':'pose1'}}]}})
    package={'body':parent,'bundle':bundle};req=dict(motion='dance_v1',motion_frames=2,dt=.04)
    body= dict(component='body.export',request=dict(request=dict(output='work/body',parameters=dict(
        motion='dance_v1',steps=2,coordinate_frame='measurement',pose_interval_s=.04))))
    a=dict(mesh='work/body/body.obj',profile='obj-tri-v1',coordinates=frame('measurement'),material_reference='none',panel_mesh=None,
        poses=[dict(mesh='work/body/poses/%04d.obj'%i,time_s=i*.04) for i in range(2)])
    transformed=dict(component='artifact.apply_transform',request=dict(request=dict(output='work/moved',parameters=dict(
        artifact=a,rotation=IDENTITY,translation_m=[1,2,3],target_coordinates=dict(frame('measurement'),frame_id='placed'))),
        inputs={'work/body/body.obj':{'sha256':'base'},'work/body/poses/0000.obj':{'sha256':'pose0'},'work/body/poses/0001.obj':{'sha256':'pose1'}}))
    records={('work/body/body.obj','base'):body,('work/moved/mesh.obj','moved'):transformed}
    for i in range(2):
        records[('work/body/poses/%04d.obj'%i,'pose%d'%i)]=body
        records[('work/moved/pose_%04d.obj'%i,'moved%d'%i)]=transformed
    def producer(path,sha,allowed):
        if (path,sha) not in records or records[path,sha]['component'] not in allowed:raise ValueError('unregistered body or pose')
        return records[path,sha]
    poses={'work/moved/pose_%04d.obj'%i:{'sha256':'moved%d'%i} for i in range(2)}
    return package,req,records,producer,poses


def test_body_and_all_poses_trace_through_one_rigid_transform(tmp_path):
    package,req,records,producer,poses=lineage_fixture(tmp_path)
    r=body_motion_origin('work/moved/mesh.obj','moved',poses,req,producer,package)
    assert len(r['placement_chain'])==1 and r['placement_chain'][0]['motion_poses']==2
    assert r['registered_pose_paths']==['work/body/poses/0000.obj','work/body/poses/0001.obj']


@pytest.mark.parametrize('fault',['missing_pose','other_pose','pose_as_body','order','retimed','wrong_frame','raw_mix','cyclic','different_producer','units'])
def test_transform_does_not_authorize_missing_changed_or_differently_transformed_motion(tmp_path,fault):
    package,req,records,producer,poses=lineage_fixture(tmp_path)
    r=records['work/moved/mesh.obj','moved'];p=r['request']['request']['parameters']
    path='work/moved/mesh.obj';sha='moved'
    if fault=='missing_pose':poses.pop('work/moved/pose_0001.obj')
    elif fault=='other_pose':poses['work/moved/pose_0001.obj']['sha256']='wrong'
    elif fault=='pose_as_body':path='work/moved/pose_0000.obj';sha='moved0'
    elif fault=='order':p['artifact']['poses'].reverse()
    elif fault=='retimed':p['artifact']['poses'][1]['time_s']=.08
    elif fault=='wrong_frame':p['artifact']['coordinates']['frame_id']='not-measurement'
    elif fault=='raw_mix':records['work/body/body.obj','base']['request']['request']['parameters']['coordinate_frame']='source'
    elif fault=='cyclic':
        p['artifact']['mesh']=path;r['request']['inputs'][path]={'sha256':sha}
    elif fault=='different_producer':records['work/moved/pose_0001.obj','moved1']=dict(r,other_operation=True)
    elif fault=='units':p['target_coordinates']['length_unit']='cm'
    with pytest.raises((ValueError,KeyError)):body_motion_origin(path,sha,poses,req,producer,package)


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='actual isolated default-body export and rigid transform; no model or solver')
def test_real_body_coordinate_export_and_all_pose_transform_lineage(tmp_path):
    from clothbenchagent.agent_workspace import create
    from tests.test_workspace_components import call
    w=create(tmp_path/'body_coordinates','EXTERNAL human coordinate tool integration, not autonomous.',
        components=dict(blender='/usr/local/bin/blender',garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json'))
    params=dict(motion='dance_v1',steps=2,coordinate_frame='measurement',pose_interval_s=.04)
    call(w,'body_request','body.export',dict(output='work/body',parameters=params))
    body=read_native_obj(w.work/'body/body.obj');pose=read_native_obj(w.work/'body/poses/0000.obj')
    assert max_error(body['vertices'],pose['vertices'])<=2e-6
    a=load(w.work/'body/artifact.json')['artifact'];a['mesh']='work/body/'+a['mesh']
    for item in a['poses']:item['mesh']='work/body/'+item['mesh']
    rot=[[0,0,1],[0,1,0],[-1,0,0]]
    call(w,'transform_request','artifact.apply_transform',dict(output='work/moved',parameters=dict(
        artifact=a,rotation=rot,translation_m=[1,2,3],target_coordinates=dict(frame('measurement'),frame_id='world'))))
    after=read_native_obj(w.work/'moved/mesh.obj');after_pose=read_native_obj(w.work/'moved/pose_0000.obj')
    assert max_error(after['vertices'],after_pose['vertices'])<=2e-6
    assert after['faces']==body['faces'] and len(w.jobs())==2
    receipts=[load(f/'component_receipt.json') for f in w.jobs()]
    def producer(path,sha,allowed):
        rows=[r for r in receipts if r['component'] in allowed and r['artifacts'].get(path[5:],{}).get('sha256')==sha]
        if not rows:raise ValueError('no matching frozen producer')
        return rows[-1]
    poses={'work/moved/pose_%04d.obj'%i:{'sha256':file_digest(w.work/'moved'/('pose_%04d.obj'%i))} for i in range(2)}
    cfg=w.authority['components']['garment'];p=body_asset_package.load_package(cfg['body_package'])
    r=body_motion_origin('work/moved/mesh.obj',file_digest(w.work/'moved/mesh.obj'),poses,
        dict(motion='dance_v1',motion_frames=2,dt=.04),producer,p)
    assert r['placement_chain'][0]['motion_poses']==2
    # All source poses, not just frame zero, undergo exactly the same transform.
    second=read_native_obj(w.work/'body/poses/0001.obj')['vertices']
    changed=read_native_obj(w.work/'moved/pose_0001.obj')['vertices']
    assert max_error([[z+1,y+2,-x+3] for x,y,z in second],changed)<1e-12
