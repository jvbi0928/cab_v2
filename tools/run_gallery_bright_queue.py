"""Sequential bounded renderer queue. Rendering never auto-accepts visual quality."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load


def run(collection,output):
    collection=Path(collection).absolute(); output=Path(output).absolute()
    collection.relative_to(ROOT); output.relative_to(ROOT); output.mkdir(parents=True,exist_ok=False)
    tasks=[('S%02d'%i,False) for i in list(range(5,25))+list(range(1,5))]+[('S02',True)]
    immutable_json(output/'authority.json',{'collection':str(collection),
        'collection_plan_sha256':file_digest(collection/'collection_plan.json'),'tasks':tasks,
        'concurrency':1,'wall_seconds_per_render':1800,'source_sha256':file_digest(__file__),
        'model_calls':0,'formal_ready':False,'visual_review_automatic':False})
    entries=[]
    for cid,static in tasks:
        name=cid+('_static' if static else ''); stats=os.statvfs(str(ROOT))
        if stats.f_bavail*stats.f_frsize<768*1024**2:
            entries.append({'candidate_id':cid,'status':'PAUSED_DISK_RESERVE'}); break
        argv=['/usr/local/bin/blender','--background','--factory-startup','--threads','4','--python-exit-code','1',
            '--python',str(ROOT/'tools/render_gallery_bright.py'),'--','--collection',str(collection),'--candidate',cid]
        if static: argv.append('--static')
        record={'candidate_id':cid,'variant':'static_companion' if static else 'main'}
        try:
            with (output/(name+'.log')).open('xb') as stream:
                proc=subprocess.run(argv,cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=1800)
            record.update(returncode=proc.returncode,status='RENDERED_AWAITING_REVIEW' if proc.returncode==0 else 'RENDER_ERROR')
            if proc.returncode==0: record['manifest_sha256']=file_digest(collection/name/'render_manifest.json')
        except (OSError,subprocess.TimeoutExpired) as exc: record.update(status='ERROR_RETAINED',error=type(exc).__name__+': '+str(exc))
        immutable_json(output/('%03d_%s.json'%(len(entries)+1,name)),record); entries.append(record); print(json.dumps(record),flush=True)
    result={'status':'ALL_RENDERED_AWAITING_REVIEW' if len(entries)==25 and all(e['status']=='RENDERED_AWAITING_REVIEW' for e in entries) else 'INCOMPLETE',
        'entries':entries,'model_calls':0,'formal_ready':False,'automatic_visual_acceptance':False}
    immutable_json(output/'queue_result.json',result); return 0 if result['status']=='ALL_RENDERED_AWAITING_REVIEW' else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--collection',required=True); p.add_argument('--output',required=True); a=p.parse_args()
    sys.exit(run(a.collection,a.output))
