"""Isolated registered operations. No historical scene/garment inputs accepted."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.sewn_garment_plan import BODY_PROFILE,BODY_SHA,fields_for


def measure(body_path,repository,output,lower_body=False):
    import numpy as np
    import yaml
    from clothbenchagent.cipc_garment_assets import read_native_obj
    from clothbenchagent.garment_geometry import plane_loops,section_summary
    if file_digest(body_path)!=BODY_SHA: raise ValueError('body does not match registered landmark profile')
    source=read_native_obj(body_path);raw=np.asarray(source['vertices'])
    from clothbenchagent.body_asset_coordinates import measurement_mapping
    coordinate_mapping=measurement_mapping()
    v=raw.dot(np.asarray(coordinate_mapping['rotation']).T)+np.asarray(coordinate_mapping['translation_m'])
    f=np.asarray(source['faces']);sections={}
    for name,level in BODY_PROFILE['section_levels_m'].items():
        loops=plane_loops(v,f,1,level)
        if len(loops)!=1: raise ValueError('ambiguous body section: '+name)
        sections[name]=dict(level_m=level,**section_summary(loops[0]))
    base=yaml.safe_load((repository/'assets/bodies/mean_all.yaml').read_text())['body']
    height=100*(v[:,1].max()-v[:,1].min());scale=height/base['height']
    angles={'arm_pose_angle','shoulder_incl','hip_inclination'}
    body={k:float(x if k in angles else x*scale) for k,x in base.items()}
    provenance={k:'height-scaled upstream preset; NOT measured' for k in body}
    def assign(k,value,why): body[k]=float(value);provenance[k]=why
    assign('height',height,'native mesh bounding height')
    for k in ('bust','waist','hips'): assign(k,100*sections[k]['perimeter_m'],'mesh section at declared '+k+' plane')
    neck=sections['neck'];assign('neck_w',100*(neck['maximum_m'][0]-neck['minimum_m'][0]),'mesh neck section X extent')
    shoulder=BODY_PROFILE['shoulder_neck_y_m'];waist=sections['waist']['level_m']
    assign('head_l',height-100*shoulder,'declared shoulder-neck landmark, not inferred')
    assign('waist_line',100*(shoulder-waist),'declared shoulder-neck to waist')
    assign('hips_line',100*(waist-sections['hips']['level_m']),'declared waist to hips')
    assign('bust_line',100*(shoulder-sections['bust']['level_m']),'projected depth, not tape-over-bust')
    assign('vert_bust_line',body['bust_line'],'same projected depth')
    assign('back_width',body['bust']*.5,'provisional equal front/back allocation')
    assign('waist_back_width',body['waist']*.5,'provisional equal front/back allocation')
    for k,value in BODY_PROFILE['declared_measurements_cm'].items(): assign(k,value,'registered declared landmark measurement; NOT automatic')
    for k,value in BODY_PROFILE['declared_angles_deg'].items(): assign(k,value,'registered declared angle; NOT automatic')
    lower=None
    if lower_body:
        from clothbenchagent.lower_body_measurements import lower_body_sections
        # Explicit wm2-only search bracket, bound by BODY_SHA above.
        lower=lower_body_sections(v,f,sections['hips']['level_m'],(.700314159,.780314159))
        for k in ('leg_circ','crotch_hip_diff'):
            assign(k,lower[k+'_cm'],'per-run lower-body section proxy; see lower_body_sections')
        assign('hip_back_width',body['hips']*.5,'provisional equal front/back allocation; NOT measured arc')
    with (output/'body_measurements.yaml').open('x') as stream: yaml.safe_dump({'body':body},stream)
    result=dict(profile=BODY_PROFILE,body_sha256=file_digest(body_path),measurements=body,
        provenance=provenance,sections=sections,body_measurements_sha256=file_digest(output/'body_measurements.yaml'),
        scope='per-run mesh section computation with explicit registered landmarks and estimated missing fields',
        coordinate_mapping=coordinate_mapping,measurement_length_unit='cm',measurement_angle_unit='degrees')
    if lower is not None:result['lower_body_sections']=lower
    immutable_json(output/'body_profile_receipt.json',result)


def produce(request_path):
    from tools.generate_garmentcode_patterns import generate
    from tools.mesh_garmentcode_panels import mesh
    q=json.loads(request_path.read_text());out=Path(q['output']);cfg=q['runtime'];params=q['binding']['parameters']
    if 'items' in params:
        from clothbenchagent.sewn_catalog_production import produce as produce_catalog
        return produce_catalog(request_path)
    if out.exists() or out!=out.resolve(): raise ValueError('fresh canonical production output required')
    out.mkdir(parents=True);repository=Path(cfg['garmentcode_repository'])
    measure(q['body'],repository,out)
    style=params['garment_style'];fields_for(style)
    generate(repository,out/'patterns',[style],out/'body_measurements.yaml',params['design_overrides'])
    pattern=out/'patterns'/style/'pattern.json';names=json.loads(pattern.read_text())['pattern']['panels']
    if any(not name.startswith(('left_','right_')) for name in names):
        raise ValueError('registered bilateral placement cannot identify panel roles')
    placement=BODY_PROFILE['preliminary_panel_translation_m']
    shifts={name:[placement['bilateral_separation']*(1 if name.startswith('left_') else -1),placement['raise_y'],0.] for name in names}
    immutable_json(out/'initial_placement.json',shifts)
    mesh(repository,pattern,out/'mesh',params['nominal_spacing_m']*100,placement_path=out/'initial_placement.json')
    receipt=dict(schema_version='registered-paper-production-v1',request_sha256=file_digest(request_path),
        newly_generated=True,reused_garment=False,source_garment_assets=[],
        parameters=params,artifacts={p.relative_to(out).as_posix():file_digest(p) for p in out.rglob('*') if p.is_file()},
        scope='freshly computed measurements, parameterized patterns and unwelded paper; not simulated yet')
    immutable_json(out/'production_receipt.json',receipt)


def load_initial(request_path):
    from clothbenchagent.cipc_garment_initialization import CIPCInitializationAdapter
    from clothbenchagent.garment_initialization import policy
    q=json.loads(request_path.read_text());out=Path(q['output'])
    if out.exists() or out!=out.resolve(): raise ValueError('fresh native load output required')
    out.mkdir(parents=True);q['policy']=policy();os.environ['CIPC_OUTPUT_FOLDER']=str(out/'native')
    adapter=CIPCInitializationAdapter(q)
    immutable_json(out/'snapshot.json',adapter.snapshot())
    immutable_json(out/'load_receipt.json',dict(integrated_steps=0,request_sha256=file_digest(request_path),
        snapshot_sha256=file_digest(out/'snapshot.json'),binding_sha256=file_digest(out/'initial_binding.json')))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('operation',choices=['produce','load','place'])
    p.add_argument('request');a=p.parse_args();path=Path(a.request).resolve()
    if a.operation=='produce':produce(path)
    elif a.operation=='load':load_initial(path)
    else:
        from tools.prepare_garment_placement import prepare
        q=json.loads(path.read_text())
        prepare(q['panel_mesh'],q['initial_native'],q['reference_request'],q['output'],q['clearance'],q.get('initialization_policy'))


if __name__=='__main__': main()
