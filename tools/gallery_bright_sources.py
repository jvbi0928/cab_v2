"""Source adapters for the unified bright still atlas; no geometry rewriting."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json,digest
from clothbenchagent.contracts.strict_io import load,loads,confined
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.render_cipc_gallery import native_frames as contact_frames,clamp_geometry,surface_groups,display_colors
from tools.render_s03_resolution import native_frames as central_frames
from tools.render_s04_release import native_frames as release_frames

PAIR=ROOT/'output/gallery_first_pair_mesh80_20261010_r01'
REGISTRY=ROOT/'output/experiment_handoff_20261008/source/experiment_execution_20261008/registry/scenario_candidates.csv'
PROFILE={'id':'bright-native-stills-v1','resolution_px':1600,'samples':64,
    'lighting_world_rgba':[.88,.91,.97,1],'lighting_world_strength':.65,
    'camera_background_rgba':[.96,.975,1.,1.],'camera_background_strength':5.,
    'background_scope':'Camera-ray-only brighter world; physical meshes, materials and non-camera world lighting unchanged.',
    'geometry_modifiers':[],'smooth_shading':False,'denoising':False,'interpolation':False,
    'hero_camera':'Fit the actual final sampled geometry only; sequence retains one trajectory-wide camera.'}


def freeze(root):
    root=Path(root).absolute(); root.relative_to(ROOT)
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)): raise ValueError('new nonredirected collection required')
    report_path=ROOT/'output/gallery_delivery_audit_20261010_004/report.json'; report=load(report_path)
    if report['status']!='COMPLETE_CHAIN_VERIFIED' or report['full_gallery_complete'] is not True:
        raise ValueError('completed prior S05-S24 gallery audit required')
    with REGISTRY.open(encoding='utf-8-sig',newline='') as stream: names={r['candidate_id']:r['name'] for r in csv.DictReader(stream)}
    entries=[{'candidate_id':'S01','adapter':'first_pair','study':str(PAIR),'case':'s01_mesh80'},
        {'candidate_id':'S02','adapter':'first_pair','study':str(PAIR),'case':'s02_inset_mesh80',
         'variant_label':'双角各一点，支撑先收拢再悬挂；另附原位两点版','static_case':'s02_static_mesh80'},
        {'candidate_id':'S03','adapter':'central','study':str(ROOT/'output/s03_resolution_study_20261009_r02'),'case':'s03_mesh_80'},
        {'candidate_id':'S04','adapter':'release','study':str(ROOT/'output/s04_release_mesh80_20261009_r02')}]
    for f in report['findings']:
        preview=Path(f['preview']).parent; manifest=load(preview/'render_manifest.json')
        if file_digest(preview/'render_manifest.json')!=f['render_manifest_sha256']: raise ValueError('accepted preview changed')
        entries.append({'candidate_id':f['candidate_id'],'adapter':'contact','study':f['study'],
            'previous_preview':str(preview),'previous_manifest_sha256':f['render_manifest_sha256'],
            'previous_video':str(preview/manifest['video']['path'])})
    for entry in entries:
        entry['name']=names[entry['candidate_id']]
        entry['native_plan_sha256']=file_digest(Path(entry['study'])/'plan.json')
    root.mkdir(parents=True)
    sources=('tools/gallery_bright_sources.py','tools/render_gallery_bright.py','tools/publish_gallery_bright.py',
        'tools/render_cipc_gallery.py','tools/render_s03_resolution.py','tools/render_s04_release.py')
    plan={'schema':'gallery-bright-stills-collection-v1','entries':entries,'profile':PROFILE,
        'previous_delivery_audit':{'path':str(report_path),'sha256':file_digest(report_path)},
        'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,
        'scope':'Native still-image presentation/refinement, not a new autonomous or scientific acceptance campaign.',
        'source_hashes':{str(ROOT/p):file_digest(ROOT/p) for p in sources}}
    immutable_json(root/'collection_plan.json',plan)
    for path,sha in plan['source_hashes'].items():
        dest=root/'implementation_snapshot'/Path(path).relative_to(ROOT); dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as stream: stream.write(Path(path).read_bytes())
        if file_digest(dest)!=sha: raise ValueError('presentation source changed during freeze')
    return plan


def verify_entry(entry):
    if file_digest(Path(entry['study'])/'plan.json')!=entry['native_plan_sha256']: raise ValueError('native source plan changed')
    if entry['adapter']=='contact' and file_digest(Path(entry['previous_preview'])/'render_manifest.json')!=entry['previous_manifest_sha256']:
        raise ValueError('accepted color/camera source changed')


def legacy_remeasurement(root,cid,script='tools/study_gallery_first_pair.py'):
    start=time.monotonic()
    command=[str(ROOT/'../anaconda3/bin/python3'),'-B',str(ROOT/script),'--root',str(root),'--audit',cid]
    if script.endswith('gallery_bright_sources.py'): command=[str(ROOT/'../anaconda3/bin/python3'),'-B',str(ROOT/script),'--audit-legacy',str(root),'--case',cid]
    result=subprocess.run(command,cwd=str(ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,timeout=900)
    if result.returncode!=0 or loads(result.stdout)['status']!='PASS': raise ValueError('independent native remeasurement failed: '+result.stderr[-2000:])
    return {'status':'PASS','wall_seconds':time.monotonic()-start,'wall_limit_seconds':900,'entry_sha256':file_digest(ROOT/script)}


def first_pair(root,cid):
    root=Path(root); plan=load(root/'plan.json'); case=next(c for c in plan['cases'] if c['id']==cid)
    result=load(root/cid/'result.json'); config=load(root/cid/'config.json')
    if (plan['schema_version']!='gallery-first-pair-refinement-v1' or result['status']!='PASS'
            or result['candidate_id']!=case['scene'] or case['segments']!=80 or
            plan['model_calls']!=0 or plan['formal_ready'] is not False or plan['agent_closed_loop_success'] is not False):
        raise ValueError('passing engineering refinement required')
    if digest(config)!=case['config_sha256'] or result['config_sha256']!=file_digest(root/cid/'config.json'):
        raise ValueError('refined configuration changed')
    for path,sha in result['artifacts'].items():
        if file_digest(confined(root/cid,path))!=sha: raise ValueError('refined native artifact changed')
    audited=legacy_remeasurement(root,cid)
    raw=root/cid/'execution/observations/observations.jsonl'; frames=[]; overlays=[]; previous=None; seq=0
    with raw.open() as stream:
        for i,line in enumerate(stream):
            row=loads(line)
            if row['run_id']!=cid or abs(row['time']-i*case['dt'])>1e-12: raise ValueError('refined native clock/identity mismatch')
            seq=validate_snapshot_clock(row['native_snapshot']['step'],row['time'],previous,seq); previous=row['time']
            frames.append((i,row['time'],surface_groups(row))); overlays.append(clamp_geometry(row))
    if len(frames)!=case['steps']+1: raise ValueError('incomplete refined native trajectory')
    return frames,{'source':str(raw),'source_sha256':file_digest(raw),'study_root':str(root),
        'plan_sha256':file_digest(root/'plan.json'),'result_path':str(root/cid/'result.json'),
        'result_sha256':file_digest(root/cid/'result.json'),'case':case,
        'native_clamp_overlays':overlays,'independent_remeasurement':audited}


def load_native(entry,static=False):
    verify_entry(entry); root=Path(entry['study']); cid=entry['candidate_id']
    if entry['adapter']=='contact':
        frames,source=contact_frames(root); old=load(Path(entry['previous_preview'])/'render_manifest.json')
        source['object_display_colors']=old.get('object_display_colors') or display_colors(source['spec'])
        source['color_mapping_basis']='Prior explicit per-object manifest' if 'object_display_colors' in old else 'Retained blue/warm gallery palette; early render manifests did not serialize per-object colors.'
        source['previous_camera']=old['camera']
        source['result_path']=str(root/'result.json'); return frames,source
    if entry['adapter']=='first_pair': frames,source=first_pair(root,entry['static_case'] if static else entry['case'])
    elif entry['adapter']=='central':
        audited=legacy_remeasurement(root,entry['case'],'tools/gallery_bright_sources.py')
        frames,source=central_frames(root,entry['case']); source.update(study_root=str(root),independent_remeasurement=audited,
            result_path=str(root/entry['case']/'result.json'))
    elif entry['adapter']=='release':
        frames,source=release_frames(root); source.update(study_root=str(root),result_path=str(root/'normal/result.json'))
    else: raise ValueError('unsupported native adapter')
    if 'native_clamp_overlays' not in source:
        with Path(source['source']).open() as stream: source['native_clamp_overlays']=[clamp_geometry(loads(line)) for line in stream]
    source['spec']={'candidate_id':cid,'name':entry['name'],'segments':80,'steps':len(frames)-1,'duration':frames[-1][1],
        'objects':[{'object_id':oid,'kind':'cloth','shape':'rectangle'} for oid,_,_ in frames[0][2]]}
    source['object_display_colors']={oid:[.045,.35,.48,1] for oid,_,_ in frames[0][2]}
    return frames,source


def sample_steps(cid,last):
    if cid=='S04': return [0,15,30,last]
    if cid=='S17': return [0,30,40,last]
    if cid=='S02': return [0,last//4,last//2,last]
    return [0,last//3,2*last//3,last]


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--freeze'); p.add_argument('--audit-legacy'); p.add_argument('--case'); a=p.parse_args()
    if a.freeze: freeze(a.freeze)
    elif a.audit_legacy:
        from tools.study_cipc_materials import measure
        root=Path(a.audit_legacy); plan=load(root/'plan.json')
        if plan.get('study_family')!='s03_resolution': raise ValueError('only registered legacy central-support audit')
        result=measure(root,next(c for c in plan['cases'] if c['id']==a.case),write=False)
        print(__import__('json').dumps({'status':'PASS','frames':result['frames']}))
    else: p.error('explicit operation required')
