"""Post-run display repair only: preserve failed delivery and native evidence."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.run_natural_scene import frozen
from tools.deliver_natural_scene import source,delivery_path,verify_delivery
from tools.observe_natural_scene import report,utc


def run(root,name):
    root=Path(root).resolve();trial=root/'trial';out=delivery_path(trial,name)
    if out.exists():raise ValueError('fresh display revision required; preserve failed output')
    old=load(root/'observer_result.json');authority=load(trial/'authority.json')
    frozen(authority['source_files']);info=source(trial)
    if info['raw_sha256']!=old['formal']['raw_sha256']:raise ValueError('native evidence changed')
    revision='observer_'+name
    if (root/(revision+'.json')).exists():raise ValueError('immutable display revision already exists')
    sources=[Path(__file__),ROOT/'tools/deliver_natural_scene.py',ROOT/'tools/observe_natural_scene.py']
    with zipfile.ZipFile(str(root/(revision+'_sources.zip')),'x',zipfile.ZIP_DEFLATED) as z:
        for p in sources:z.write(str(p),p.name)
    immutable_json(root/(revision+'_started.json'),dict(started_at=utc(),
        source_files={str(p):file_digest(p) for p in sources},raw_sha256=info['raw_sha256'],
        prior_observer_result_sha256=file_digest(root/'observer_result.json'),
        prior_render_log_sha256=file_digest(root/'render.log'),
        scope='display-only repair; zero model, production or native solver calls'))
    result=dict(old,delivery='NOT_DELIVERED',delivery_relative='trial/'+name+'/index.html',
        prior_delivery_issue='首轮渲染因原生物体名与计划名不同而失败；旧 observer_result.json 的 DELIVERED 是零退出码造成的误报。旧日志和结果保留，此页为补充交付核验，不改写仿真。',
        prior_observer_result_sha256=file_digest(root/'observer_result.json'),
        quality_disposition='NOT_ACCEPTED_FOR_DYNAMICS',
        quality_basis='Unexplained abrupt motion arrest reproduced; no physical acceptance granted',
        display_revision_only=True,additional_model_calls=0,additional_solver_runs=0)
    try:
        with (root/(name+'.render.log')).open('x') as log:
            p=subprocess.run(['/usr/local/bin/blender','-b','-t','2','--python-exit-code','1','--python',str(ROOT/'tools/deliver_natural_scene.py'),
                '--','--root',str(trial),'--output-name',name],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=10800)
        if p.returncode:raise ValueError('Blender failed with exit code '+str(p.returncode))
        manifest=verify_delivery(trial,name)
        frozen(authority['source_files'])
        result.update(delivery='DELIVERED',delivery_manifest_sha256=file_digest(out/'manifest.json'),
            verified_frame_count=manifest['native_frames'])
    except Exception as exc:result['delivery_error']=type(exc).__name__+': '+str(exc)
    result['display_revision_finished_at']=utc()
    immutable_json(root/(revision+'.json'),result)
    report(root,result,filename='index_'+name+'.html',summary_file=revision+'.json')
    print(json.dumps(dict(delivery=result['delivery'],page=str(root/('index_'+name+'.html')))),flush=True)
    return 0 if result['delivery']=='DELIVERED' else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path)
    p.add_argument('--name',required=True);a=p.parse_args();sys.exit(run(a.root,a.name))
