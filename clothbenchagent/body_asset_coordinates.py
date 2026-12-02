"""Coordinate facts of the registered human asset, not garment placement rules.

The registration is hash pinned by body_asset_package. The relation below is
checked against actual frame zero. Other bodies need their own measured or
declared relation; these numbers are never general alignment defaults.
"""
import copy
from pathlib import Path
import shutil

from .contracts.scene_package import file_digest,immutable_json
from .contracts.strict_io import load
from .artifact_geometry import IDENTITY,transformed_points,write_transform
from .cipc_garment_assets import read_native_obj,max_error

ROTATION=[[1,0,0],[0,0,1],[0,-1,0]]
TRANSLATION=[0,.75,0]


def measurement_mapping():
    return dict(rotation=copy.deepcopy(ROTATION),translation_m=list(TRANSLATION),
        source_length_unit='m',target_length_unit='m',source_up_axis='+z',target_up_axis='+y',
        source_frame='registered_measurement_body_raw',target_frame='registered_body_measurement',
        formula='target_m = rotation @ source_m + translation_m',
        scope='Actual transform of this hash-pinned measurement recipe, not a universal body alignment or native loading prescription')


def frame(name):
    if name not in ('body_source','motion_source','measurement'):raise ValueError('registered human frame required')
    return dict(frame_id='default_adult_v1.'+name,length_unit='m',up_axis='+z' if name=='body_source' else '+y',
        handedness='right',origin='Hash-pinned human asset '+name+' origin; see body_assets coordinate relations')


def coordinate_facts(package):
    bundle=load(package['bundle']);body=read_native_obj(package['body'])
    first=bundle['sequences']['Rumba_Dancing'][0]['derived']
    pose=read_native_obj(first['path'])
    if file_digest(first['path'])!=first['sha256'] or body['faces']!=pose['faces']:
        raise ValueError('body/pose frame-zero source or topology changed')
    converted=transformed_points(body['vertices'],ROTATION,TRANSLATION,'m','m')
    error=max_error(converted,pose['vertices'])
    if error>2e-6:raise ValueError('registered body-to-motion coordinate relation is not supported by actual frame zero')
    return dict(schema_version='registered-human-coordinates-v1',
        frames={k:frame(k) for k in ('body_source','motion_source','measurement')},
        relations=[dict(source='body_source',target='measurement',rotation=copy.deepcopy(ROTATION),translation_m=list(TRANSLATION)),
            dict(source='motion_source',target='measurement',rotation=copy.deepcopy(IDENTITY),translation_m=[0,0,0])],
        frame_zero_max_coordinate_error_m=error,frame_zero_tolerance_m=2e-6,
        evidence=dict(body_sha256=file_digest(package['body']),measurement_body_sha256=file_digest(package['measurement_body']),
            pose_zero_sha256=first['sha256'],package_sha256=file_digest(package['manifest'])),
        measurement_mapping=measurement_mapping(),
        scope='Registered data coordinate relation, not solver mapping, body fit, anatomical inference or scene acceptance')


def export(package,p,out):
    """Backward-compatible raw copy or explicit shared measurement coordinates."""
    from .workspace_components import validate_request
    validate_request('body.export',dict(output='work/body_export',parameters=p))
    out=Path(out);facts=coordinate_facts(package);bundle=load(package['bundle']);out.mkdir()
    selected=p.get('coordinate_frame','source');dt=p.get('pose_interval_s');poses=[]
    if selected=='measurement':
        original=read_native_obj(package['body'])
        points=transformed_points(original['vertices'],ROTATION,TRANSLATION,'m','m')
        write_transform(package['body'],out/'body.obj','obj-tri-v1',points,ROTATION)
    else:
        shutil.copyfile(str(package['body']),str(out/'body.obj'))
        if file_digest(out/'body.obj')!=facts['evidence']['body_sha256']:raise ValueError('source body changed during export')
    rows=bundle['sequences']['Rumba_Dancing'][:p['steps']] if p['motion'] else []
    if rows:(out/'poses').mkdir()
    for i,row in enumerate(rows):
        dest=out/'poses'/('%04d.obj'%i);shutil.copyfile(row['derived']['path'],str(dest))
        if file_digest(dest)!=row['derived']['sha256']:raise ValueError('source motion changed during export')
        poses.append(dict(source_frame=row['source_frame'],path=dest.relative_to(out).as_posix(),sha256=file_digest(dest)))
    artifact=None
    if selected=='measurement' and (not poses or dt is not None):
        artifact=dict(mesh='body.obj',profile='obj-tri-v1',coordinates=frame('measurement'),material_reference='none',panel_mesh=None,
            poses=[dict(mesh=row['path'],time_s=i*dt) for i,row in enumerate(poses)])
        immutable_json(out/'artifact.json',dict(schema_version='coordinate-artifact-v1',artifact=artifact,
            path_base='this manifest directory',declared_coordinates=False,
            coordinate_authority='hash-pinned registered source relation verified against frame zero',
            pose_time_scope='Caller-declared pose spacing, not a native integration clock',
            source_package_sha256=file_digest(package['manifest']),scene_accepted=False))
    summary=dict(body_profile='default_adult_v1',motion=p['motion'],poses=len(poses),assets_reused=True,
        generated_body=False,source_package_sha256=file_digest(package['manifest']),coordinate_frame=selected,
        shared_body_pose_frame=selected=='measurement',artifact_manifest='artifact.json' if artifact else None,
        descriptor_unavailable_reason=None if artifact else 'Raw body and pose frames differ, or pose spacing is undeclared; read coordinate relations before transforming')
    immutable_json(out/'body_assets.json',dict(summary,body=dict(path='body.obj',sha256=file_digest(out/'body.obj')),
        sequence=poses,attribution=package['record']['attribution'],coordinate_facts=facts,
        body_frame=frame('measurement' if selected=='measurement' else 'body_source'),
        motion_frame=frame('measurement' if selected=='measurement' else 'motion_source'),
        pose_interval_s=dt,pose_time_scope='Source-pose indexing only; requested integration duration remains a separate task requirement',
        applied_body_transform=dict(rotation=ROTATION if selected=='measurement' else IDENTITY,
            translation_m=TRANSLATION if selected=='measurement' else [0,0,0]),
        applied_pose_transform=dict(rotation=IDENTITY,translation_m=[0,0,0]),
        coordinate_scope='Explicit per-source coordinate conversion; no anatomy, scale, topology, source ordering or motion deformation changes'))
    return summary
