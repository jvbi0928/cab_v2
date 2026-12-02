"""Verify gallery evidence/file chains without making new physics claims."""
import argparse
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined
from tools.gallery_campaign_status import refresh


def verify(entry):
    approved=[p for p in entry['previews'] if p['fine_resolution'] and p['visual_review_accepted']]
    if not approved: return {'candidate_id':entry['candidate_id'],'status':'PENDING_FINE_REVIEW','campaign_state':entry['state']}
    preview=Path(approved[-1]['path']).parent; manifest=load(preview/'render_manifest.json')
    provenance=manifest['provenance']; study=Path(provenance['study_root']); study.relative_to(ROOT)
    plan=load(study/'plan.json'); result=load(study/'result.json'); review=load(preview/'visual_review.json')
    cid=entry['candidate_id']
    if (any(r['candidate_id']!=cid for r in (manifest,plan,result,review)) or result['status']!='PASS' or
            plan['spec']['segments']!=80 or review['verdict']!='ACCEPTED_SAMPLED_VISUAL_REVIEW' or
            review['manifest_sha256']!=file_digest(preview/'render_manifest.json') or
            provenance['plan_sha256']!=file_digest(study/'plan.json') or
            result['plan_sha256']!=provenance['plan_sha256'] or
            provenance['result_sha256']!=file_digest(study/'result.json')):
        raise ValueError('candidate, fine-resolution, review or native result chain differs')
    if any(r['model_calls']!=0 or r['agent_closed_loop_success'] is not False or r['formal_ready'] is not False for r in (plan,result,manifest)):
        raise ValueError('engineering output incorrectly labelled as model/autonomous/formal evidence')
    if manifest['geometry_modifiers'] or manifest['smooth_shading'] is not False or manifest['video']['interpolation'] is not False:
        raise ValueError('unregistered render geometry/interpolation transformation')
    verified_bytes=0
    for name,sha in result['artifacts'].items():
        path=confined(study,name)
        if file_digest(path)!=sha: raise ValueError('native experiment artifact changed: '+name)
        verified_bytes+=path.stat().st_size
    for path,sha in plan['source_hashes'].items():
        relative=Path(path).relative_to(ROOT).as_posix()
        snapshot=confined(study,'implementation_snapshot/'+relative)
        if file_digest(snapshot)!=sha: raise ValueError('frozen implementation snapshot differs: '+relative)
    expected={f['step']:f for f in manifest['frames']}
    if sorted(expected)!=list(range(plan['spec']['steps']+1)) or len(expected)!=len(manifest['frames']):
        raise ValueError('rendered frame inventory incomplete or ambiguous')
    for step,frame in expected.items():
        path=confined(preview,frame['path'])
        if abs(frame['time_s']-step*plan['spec']['dt'])>1e-12 or file_digest(path)!=frame['sha256']:
            raise ValueError('native image bytes/time differ')
        verified_bytes+=path.stat().st_size
    for frame in review['reviewed_frames']:
        if frame!=expected[frame['step']]: raise ValueError('visual review refers to a different native image')
    video=confined(preview,manifest['video']['path'])
    if file_digest(video)!=manifest['video']['sha256'] or file_digest(preview/'index.html')!=manifest['index_sha256']:
        raise ValueError('published movie/page changed')
    if file_digest(provenance['source'])!=provenance['source_sha256']:
        raise ValueError('rendered raw trajectory changed')
    if plan['spec'].get('garment_assets'):
        license_record=provenance['retained_asset_license']
        if file_digest(confined(preview,license_record['path']))!=license_record['sha256']:
            raise ValueError('garment research license copy changed')
    child_path=study/'execution/child_result.json'
    native_seconds=None
    if child_path.exists():
        if result['artifacts'].get('execution/child_result.json')!=file_digest(child_path):
            raise ValueError('native timing record is not bound by the verified result')
        native_seconds=load(child_path).get('simulation_seconds_including_observation_and_export')
        if native_seconds is not None and (type(native_seconds) not in (int,float) or not math.isfinite(native_seconds) or native_seconds<0):
            raise ValueError('invalid native timing scalar')
    return {'candidate_id':cid,'status':'VERIFIED_CHAIN','preview':str(preview/'index.html'),'study':str(study),
        'frame_count':len(expected),'attempt_wall_seconds_including_measurement':result['wall_seconds'],
        'native_seconds_including_observation_and_export':native_seconds,
        'timing_scope':'Attempt time includes child startup and post-run measurement; native loop time includes observation/export. Neither is a pure solver benchmark.',
        'result_sha256':file_digest(study/'result.json'),'render_manifest_sha256':file_digest(preview/'render_manifest.json'),
        'visual_review_sha256':file_digest(preview/'visual_review.json'),'verified_bytes':verified_bytes,
        'actual_fresh_asset_policy':plan.get('asset_scope','fresh procedural assets'),
        'model_calls':0,'formal_ready':False,'scope':'File/source/frame identity and prior review chain, not an independent physical ground truth.'}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True); a=p.parse_args()
    output=Path(a.output).absolute(); output.relative_to(ROOT); output.mkdir(parents=True,exist_ok=False)
    entries=refresh(ROOT/'output/cipc_gallery_campaign_20261009_001'); findings=[]
    for entry in entries:
        if not 5<=int(entry['candidate_id'][1:])<=24: continue
        try: finding=verify(entry)
        except Exception as exc: finding={'candidate_id':entry['candidate_id'],'status':'CHAIN_ERROR','error':type(exc).__name__+': '+str(exc)}
        findings.append(finding); print(finding['candidate_id']+' '+finding['status'],flush=True)
    complete=all(f['status']=='VERIFIED_CHAIN' for f in findings) and len(findings)==20
    errors=any(f['status']=='CHAIN_ERROR' for f in findings)
    immutable_json(output/'report.json',{'status':'CHAIN_ERROR' if errors else 'COMPLETE_CHAIN_VERIFIED' if complete else 'PARTIAL_CHAIN_VERIFIED',
        'scope':'S05-S24 owner engineering gallery; no autonomous Agent or paper acceptance claim',
        'findings':findings,'source_sha256':file_digest(__file__),'full_gallery_complete':complete,'model_calls':0,'formal_ready':False})
    return 1 if errors else 0


if __name__=='__main__': sys.exit(main())
