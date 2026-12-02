"""One-worker bounded native/render queue for the remaining gallery cases.

S17 fine runs separately. This queue creates real new attempts, retains every
failure, and never labels engineering execution as an autonomous Agent trial.
"""
import argparse
import datetime
import os
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.study_cipc_gallery import freeze,execute,audit_inputs


def run(root):
    root=Path(root).absolute(); root.relative_to(ROOT); root.mkdir(parents=True,exist_ok=False)
    tasks=[(cid,20) for cid in ('S22','S19','S20','S24')]+[(cid,80) for cid in ('S18','S19','S20','S21','S22','S23','S24')]
    immutable_json(root/'authority.json',{'schema':'engineering-gallery-one-worker-queue-v1',
        'tasks':[{'candidate_id':c,'resolution':n} for c,n in tasks],
        'source_sha256':file_digest(__file__),'model_calls':0,'formal_ready':False,
        'concurrency':1,'startup_dependency':'S21 coarse is already running; await its terminal record to preserve two-solver total concurrency.',
        'note':'S17 fine is outside this queue. Visual review still required; no unattended success claim.'})
    prior=ROOT/'output/s21_contact_mesh20_20261010_r01/result.json'; deadline=time.monotonic()+3660
    while not prior.exists():
        if time.monotonic()>deadline: raise RuntimeError('prior S21 job has no terminal record; queue not started')
        time.sleep(5)
    results=[]
    def record(value):
        results.append(value); immutable_json(root/('event_%03d.json'%len(results)),value); print(value,flush=True)
    for cid,n in tasks:
        if (root/'PAUSE_AFTER_CURRENT').exists():
            record({'status':'PAUSED_BY_OWNER','before':cid,'resolution':n}); break
        stats=os.statvfs(str(ROOT)); free_bytes=stats.f_bavail*stats.f_frsize
        if free_bytes<5*1024**3:
            record({'status':'PAUSED_DISK_RESERVE','before':cid,'resolution':n,'free_bytes':free_bytes}); break
        study=ROOT/'output'/('%s_contact_mesh%d_20261010_r01'%(cid.lower(),n))
        if n==80:
            coarse=ROOT/'output'/('%s_contact_mesh20_20261010_r01'%cid.lower())/'result.json'
            if not coarse.is_file() or load(coarse)['status']!='PASS':
                record({'candidate_id':cid,'resolution':n,'status':'DEFERRED_COARSE_NOT_PASSED'}); continue
        try:
            if study.exists():
                if not (cid=='S22' and n==20 and (study/'plan.json').is_file() and not (study/'result.json').exists()):
                    raise ValueError('refusing to overwrite/relabel an existing attempt')
                plan=load(study/'plan.json'); audit_inputs(plan)
            else: plan=freeze(study,cid,n)
            native=execute(plan); entry={'candidate_id':cid,'resolution':n,'study':str(study),
                'native_status':native['status'],'result_sha256':file_digest(study/'result.json'),
                'model_calls':0,'status':'NATIVE_PASSED' if native['status']=='PASS' else 'NATIVE_FAILED'}
            if n==80 and native['status']=='PASS':
                preview=ROOT/'output'/('%s_gallery_preview_20261010_001'%cid.lower())
                if preview.exists(): raise ValueError('new preview directory required')
                log=root/(cid.lower()+'_render.log')
                argv=['/usr/local/bin/blender','--background','--factory-startup','--threads','4','--python-exit-code','1',
                    '--python',str(ROOT/'tools/render_cipc_gallery.py'),'--','--study',str(study),'--output',str(preview)]
                with log.open('xb') as stream:
                    process=subprocess.run(argv,cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=1800)
                entry.update(render_returncode=process.returncode,preview=str(preview),
                    status='RENDERED_AWAITING_VISUAL_REVIEW' if process.returncode==0 else 'RENDER_FAILED')
            record(entry)
        except Exception as exc:
            record({'candidate_id':cid,'resolution':n,'status':'ERROR_RETAINED','error':type(exc).__name__+': '+str(exc),'study':str(study)})
        subprocess.run([sys.executable,'-B','tools/gallery_campaign_status.py'],cwd=str(ROOT),check=True)
    immutable_json(root/'queue_result.json',{'events':results,'task_count':len(tasks),'model_calls':0,
        'formal_ready':False,'visual_acceptance_claimed':False,'source_sha256':file_digest(__file__)})
    return 0 if len(results)==len(tasks) and all(r['status'] in ('NATIVE_PASSED','RENDERED_AWAITING_VISUAL_REVIEW') for r in results) else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    if not a.execute: p.error('--execute required')
    sys.exit(run(a.root))
