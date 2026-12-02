"""Engineering feasibility probe with an explicitly hand-authored fixture.

NOT a model/autonomy success. Produces new assets; none may be reused by the
subsequent NL-only trial. This checks contact reachability and native stability.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.scene_production import SceneProduction
from clothbenchagent.text_scene_runtime import engineering_policy
from clothbenchagent import text_scene_plan as front
from tests.test_natural_garment import garment_reading,BOXES


def run(root):
    if root.exists() or root!=root.resolve(): raise ValueError('new canonical probe directory required')
    root.relative_to(ROOT);root.mkdir(parents=True)
    repo=Path('/home/gts/benchmark/projects/Codim-IPC-main'); build=ROOT/'output/cipc_native_20260924_CQ3UqC/build'
    request,raw,_=garment_reading();policy=engineering_policy(repo);plan,_=front.normalize(request,raw)
    proposal=front.compile_plan(request,plan,policy)
    immutable_json(root/'engineering_fixture.json',dict(scope='Hand-authored feasibility test, not model interpretation or autonomous evidence',request=request,reading=raw,plan=plan,policy=policy))
    production=root/'production'
    pp=dict(blender='/usr/local/bin/blender',blender_version='Blender 4.5.4 LTS',preview_fps=50,allowed_asset_ids=[],
        budgets=dict(max_tool_calls=34,max_wall_seconds=240,max_memory_bytes=8*1024**3,max_disk_bytes=256*1024**2,
                     max_outputs=200,max_asset_repairs=0,max_retries=0,max_agent_calls=0,max_agent_tokens=0))
    result=SceneProduction(production,request,pp).run(proposal,front.independent_audit(request,proposal,'synthetic feasibility fixture, not blind model reading'))
    if result['status']!='PRODUCED': raise ValueError('probe production failed: '+str(result.get('error',result.get('errors'))))
    cfg={k:policy[k] for k in ('gravity',) if k in policy}
    cfg.update({k:policy[k] for k in ('dt','mu','cloth','ipc_thickness','ipc_offset')})
    cfg.update(schema='cipc-world-shell-regions-v8',gravity=plan['gravity'],objects=[])
    for o in front.objects(plan):
        asset=result['assets'][o['object_id']]
        cfg['objects'].append(dict(object_id=o['object_id'],path=str(production/asset['path']),sha256=asset['sha256'],
            representation='rigid_surface' if o['shape']=='rounded_box' else 'cloth',mode=o['mode'],
            fixed_selector=dict(coordinate_space='world_initial_meters',boxes=BOXES,tolerance_m=1e-6) if o['mode']=='dynamic_constraint' else None))
    immutable_json(root/'config.json',cfg); config_sha=file_digest(root/'config.json'); out=root/'native_run';out.mkdir()
    env=dict(os.environ,CBA_RUN_ID=root.name,CBA_STAGE='formal',CBA_OUTPUT_DIR=str(out),PYTHONPATH=str(ROOT),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    start=time.monotonic()
    with (root/'native.log').open('x') as log:
        process=subprocess.run(['/home/gts/anaconda3/envs/IPC/bin/python','-B','-m','clothbenchagent.cipc_shell_driver',
            '--config',str(root/'config.json'),'--repository',str(repo),'--build-directory',str(build),'--formal-steps','60'],
            cwd=str(ROOT),env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1800)
    execution=dict(run_id=root.name,stage='formal',output_dir=str(out),returncode=process.returncode,timed_out=False,
        inputs_unchanged=file_digest(root/'config.json')==config_sha and all(file_digest(o['path'])==o['sha256'] for o in cfg['objects']),
        wall_seconds=time.monotonic()-start,artifacts={p.relative_to(out).as_posix():dict(sha256=file_digest(p),bytes=p.stat().st_size) for p in out.rglob('*') if p.is_file()})
    immutable_json(root/'execution.json',execution)
    if process.returncode: raise ValueError('native probe failed; retain log')
    contacts=[];frames=0;initial=None;drift=0;fixed=[]
    with (out/'observations/observations.jsonl').open() as stream:
        for line in stream:
            row=json.loads(line);frames+=1; nodes={n['id']:n['position'] for n in row['native_snapshot']['nodes']}
            if initial is None:initial=nodes;fixed=[int(c[1]) for c in row['native_snapshot']['constraints']]
            drift=max(drift,max(abs(nodes[i][k]-initial[i][k]) for i in fixed for k in range(3)))
            contacts.extend(dict(time=row['time'],count=o['value']) for o in row['observations'] if o['kind']=='contact' and o['metric']=='ipc_final_constraint_count' and o['value']>0)
    summary=dict(scope='engineering feasibility only; no model calls, no autonomous claim',completed_samples=frames,
        native_seconds=execution['wall_seconds'],max_fixed_drift_m=drift,first_contact=contacts[0] if contacts else None,
        contact_samples=len(contacts),maximum_contact_count=max([r['count'] for r in contacts]+[0]),
        passed=frames==61 and drift<=1e-10 and bool(contacts))
    immutable_json(root/'summary.json',summary);print(json.dumps(summary),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);a=p.parse_args();run(Path(a.root).absolute())
