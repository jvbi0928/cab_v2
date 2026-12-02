"""Finish the four remaining fine gallery cases after the safe budget boundary."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.study_cipc_gallery import freeze,execute


def run(root):
    root=Path(root).absolute(); root.relative_to(ROOT); root.mkdir(parents=True,exist_ok=False)
    tasks=[('S21',7200),('S22',7200),('S23',None),('S24',3600)]
    reason='Prospective engineering resource allowance: actual fine contact scene S19 required 2358 s and multilayer S17 exceeded 7200 s; allow longer execution without changing physical time, geometry, material, checks or memory/disk caps.'
    immutable_json(root/'authority.json',{'schema':'engineering-final-gallery-queue-v1',
        'tasks':[{'candidate_id':c,'resolution':80,'explicit_wall_seconds':seconds} for c,seconds in tasks],
        'source_sha256':file_digest(__file__),'prior_queue':'output/gallery_remaining_queue_20261010_001/queue_result.json',
        'concurrency':1,'separate_run':'S17 fine r02 runs independently; two-solvers total maximum.',
        'model_calls':0,'formal_ready':False,'wall_budget_reason':reason})
    results=[]
    for cid,seconds in tasks:
        stats=os.statvfs(str(ROOT)); free=stats.f_bavail*stats.f_frsize
        if free<5*1024**3:
            results.append({'candidate_id':cid,'status':'PAUSED_DISK_RESERVE','free_bytes':free}); break
        study=ROOT/'output'/('%s_contact_mesh80_20261010_r01'%cid.lower())
        entry={'candidate_id':cid,'study':str(study),'resolution':80,'model_calls':0}
        try:
            coarse=ROOT/'output'/('%s_contact_mesh20_20261010_r01'%cid.lower())/'result.json'
            if load(coarse)['status']!='PASS': raise ValueError('coarse native run must already have passed')
            if study.exists(): raise ValueError('refusing to overwrite an existing attempt')
            plan=freeze(study,cid,80,seconds,reason if seconds is not None else None)
            native=execute(plan)
            entry.update(native_status=native['status'],result_sha256=file_digest(study/'result.json'),
                status='NATIVE_PASSED' if native['status']=='PASS' else 'NATIVE_FAILED')
            if native['status']=='PASS':
                preview=ROOT/'output'/('%s_gallery_preview_20261010_001'%cid.lower())
                if preview.exists(): raise ValueError('new preview root required')
                with (root/(cid.lower()+'_render.log')).open('xb') as stream:
                    process=subprocess.run(['/usr/local/bin/blender','--background','--factory-startup','--threads','4',
                        '--python-exit-code','1','--python',str(ROOT/'tools/render_cipc_gallery.py'),'--',
                        '--study',str(study),'--output',str(preview)],cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=1800)
                entry.update(render_returncode=process.returncode,preview=str(preview),
                    status='RENDERED_AWAITING_VISUAL_REVIEW' if process.returncode==0 else 'RENDER_FAILED')
        except Exception as exc:
            entry.update(status='ERROR_RETAINED',error=type(exc).__name__+': '+str(exc))
        results.append(entry); immutable_json(root/('event_%03d.json'%len(results)),entry); print(entry,flush=True)
        subprocess.run([sys.executable,'-B','tools/gallery_campaign_status.py'],cwd=str(ROOT),check=True)
    immutable_json(root/'queue_result.json',{'events':results,'model_calls':0,'formal_ready':False,
        'visual_acceptance_claimed':False,'source_sha256':file_digest(__file__)})
    return 0 if len(results)==len(tasks) and all(r['status']=='RENDERED_AWAITING_VISUAL_REVIEW' for r in results) else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--execute',action='store_true'); a=p.parse_args()
    if not a.execute: p.error('--execute required')
    sys.exit(run(a.root))
