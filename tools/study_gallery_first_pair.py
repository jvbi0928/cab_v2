"""Refine accepted S01/S02 engineering fixtures, preserving physical conditions.

S02 retains BOTH the original stationary two-pin version and the explicitly
labelled inward-moving two-pin variant. No material tuning or solver swap.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined
from tools.study_cipc_materials import refined_mesh,measure

FIXTURES=(('s01_mesh80','S01','material_study_20261009_r01','s01_baseline'),
    ('s02_static_mesh80','S02','s02_boundary_study_20261009_r01','s02_static_pins2'),
    ('s02_inset_mesh80','S02','s02_boundary_study_20261009_r01','s02_inset_pins2'))


def refined_case(case,config,n=80):
    if n!=80: raise ValueError('only the requested 80x80 refinement is registered')
    case=copy.deepcopy(case); config=copy.deepcopy(config)
    case.update(segments=n,vertex_count=(n+1)**2,triangle_count=2*n*n)
    if case['scene']=='S02':
        # Preserve two positional pins, not the coarse mesh selector area.
        pad=.5/n
        boxes=[{'minimum':[0,1-pad,0],'maximum':[pad,1,1],
                'coordinate_space':'native_normalized_component_bounds'},
               {'minimum':[1-pad,1-pad,0],'maximum':[1,1,1],
                'coordinate_space':'native_normalized_component_bounds'}]
        config['objects'][0]['constraint_boxes']=boxes
        case.update(constraint_boxes=copy.deepcopy(boxes),expected_fixed_regions=[[0],[n]],
            support_variant='pins2',support_scope='Exactly one material vertex at each upper corner, not a finite-area clamp.')
    elif case['scene']=='S01':
        case['expected_fixed_regions']=[[j*(n+1) for j in range(n+1)]]
    else: raise ValueError('only S01/S02 accepted fixtures may be refined')
    return case,config


def audit_inputs(plan):
    for path,sha in plan['source_hashes'].items():
        if file_digest(path)!=sha: raise ValueError('implementation changed during execution')
    for record in plan['bound_files']:
        if file_digest(record['path'])!=record['sha256']: raise ValueError('bound original fixture/binary changed')
    for case in plan['cases']:
        config=load(Path(plan['root'])/case['id']/'config.json')
        if digest(config)!=case['config_sha256'] or file_digest(config['objects'][0]['path'])!=config['objects'][0]['sha256']:
            raise ValueError('refined mesh/config changed')


def freeze(root):
    root=Path(root).absolute(); root.relative_to(ROOT)
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)): raise ValueError('new nonredirected study root required')
    root.mkdir(parents=True); cases=[]; bound=[]; repository=None; build=None
    for cid,scene,batch,previous_id in FIXTURES:
        prior=ROOT/'output'/batch; prior_plan=load(prior/'plan.json'); summary=load(prior/'summary.json')
        entry=next(r for r in summary['results'] if r['id']==previous_id)
        result_path=prior/previous_id/'result.json'; result=load(result_path)
        if (summary['plan_sha256']!=file_digest(prior/'plan.json') or entry['result_sha256']!=file_digest(result_path)
                or result['status']!='PASS' or summary['model_calls']!=0 or summary['formal_ready'] is not False):
            raise ValueError('passing, hash-bound engineering predecessor required')
        old_config_path=prior/previous_id/'config.json'; original=load(old_config_path)
        if file_digest(old_config_path)!=result['config_sha256']: raise ValueError('original config changed')
        old=next(c for c in prior_plan['cases'] if c['id']==previous_id)
        if digest(original)!=old['config_sha256'] or old['scene']!=scene: raise ValueError('original physical case differs')
        if repository is not None and (repository,build)!=(prior_plan['repository'],prior_plan['build']):
            raise ValueError('unexpected different native solver fixtures')
        repository,build=prior_plan['repository'],prior_plan['build']
        obj=original['objects'][0]; mesh=read_mesh(obj['path'],'obj-tri-v1')
        if mesh['sha256']!=obj['sha256'] or len(mesh['vertices'])!=441: raise ValueError('original coarse mesh changed')
        case,config=refined_case(old,original); case.update(id=cid,predecessor_case=previous_id,predecessor_root=str(prior))
        folder=root/cid; folder.mkdir(); refined_mesh(mesh,folder/'cloth.obj',80)
        config['objects'][0].update(path=str(folder/'cloth.obj'),sha256=file_digest(folder/'cloth.obj'))
        actual=read_mesh(folder/'cloth.obj','obj-tri-v1')
        boxes=config['objects'][0].get('constraint_boxes',[config['objects'][0].get('constraint_box')])
        case['fixed_regions']=selected_regions(actual['vertices'],boxes)
        if case['fixed_regions']!=case['expected_fixed_regions'] or len(actual['faces'])!=12800:
            raise ValueError('refinement changed declared support identity or mesh')
        case['config_sha256']=digest(config); immutable_json(folder/'config.json',config); cases.append(case)
        for path in (prior/'plan.json',prior/'summary.json',result_path,old_config_path,Path(obj['path'])):
            bound.append({'path':str(path),'sha256':file_digest(path)})
    binaries=list(Path(build).glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('one unchanged predecessor native binary required')
    bound.append({'path':str(binaries[0]),'sha256':file_digest(binaries[0])})
    sources=('tools/study_gallery_first_pair.py','tools/study_cipc_materials.py',
        'clothbenchagent/cipc_shell_driver.py','clothbenchagent/native_cipc.py','clothbenchagent/asset_formats.py')
    plan={'schema_version':'gallery-first-pair-refinement-v1','root':str(root),'cases':cases,
        'repository':repository,'build':build,'python':'/home/gts/anaconda3/envs/IPC/bin/python3.10',
        'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,
        'authority':'User requested S01-S24 organized brighter images and refinement of first four scenes.',
        'scope':'Only pre-simulation discretization and its support selectors change. Same materials, gravity, solver, dt, duration and support paths.',
        'limits':{'seconds_per_case':7200,'address_space_bytes':8*1024**3,'output_bytes':1536*1024**2,'disk_reserve_bytes':1536*1024**2},
        'bound_files':bound,'source_hashes':{str(ROOT/p):file_digest(ROOT/p) for p in sources}}
    for path,sha in plan['source_hashes'].items():
        destination=root/'implementation_snapshot'/Path(path).relative_to(ROOT); destination.parent.mkdir(parents=True,exist_ok=True)
        with destination.open('xb') as stream: stream.write(Path(path).read_bytes())
        if file_digest(destination)!=sha: raise ValueError('source changed while freezing')
    immutable_json(root/'plan.json',plan); audit_inputs(plan); return plan


def child(root,cid):
    from clothbenchagent.cipc_shell_driver import run
    root=Path(root); plan=load(root/'plan.json'); audit_inputs(plan)
    case=next(c for c in plan['cases'] if c['id']==cid); limits=plan['limits']
    resource.setrlimit(resource.RLIMIT_AS,(limits['address_space_bytes'],)*2)
    resource.setrlimit(resource.RLIMIT_FSIZE,(limits['output_bytes'],)*2); resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    run(load(root/cid/'config.json'),plan['repository'],plan['build'],root/cid/'execution',case['steps'],
        development_motion=case.get('motion'),development_output_bytes=limits['output_bytes'])


def execute(plan):
    root=Path(plan['root']); results=[]
    for case in plan['cases']:
        audit_inputs(plan); usage=os.statvfs(str(ROOT))
        if usage.f_bavail*usage.f_frsize<plan['limits']['disk_reserve_bytes']+plan['limits']['output_bytes']:
            raise ValueError('insufficient disk reserve for next native case')
        folder=root/case['id']; started=time.monotonic()
        result={'id':case['id'],'candidate_id':case['scene'],'status':'ERROR','config_sha256':file_digest(folder/'config.json')}
        env=dict(os.environ,CBA_RUN_ID=case['id'],CBA_STAGE='material_study',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',PYTHONPATH=str(ROOT))
        with (folder/'stdout.txt').open('xb') as out,(folder/'stderr.txt').open('xb') as err:
            try:
                proc=subprocess.run([plan['python'],'-B',str(Path(__file__).resolve()),'--root',str(root),'--child',case['id']],
                    cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=plan['limits']['seconds_per_case'])
                result['returncode']=proc.returncode
                if proc.returncode==0: result.update(measurement=measure(root,case),status='PASS')
            except (ValueError,KeyError,OSError,subprocess.TimeoutExpired) as exc:
                result['error']=type(exc).__name__+': '+str(exc)
        audit_inputs(plan); result['wall_seconds_including_measurement']=time.monotonic()-started
        result['artifacts']={p.relative_to(folder).as_posix():file_digest(p) for p in sorted(folder.rglob('*')) if p.is_file()}
        immutable_json(folder/'result.json',result)
        results.append({'id':case['id'],'status':result['status'],'result_sha256':file_digest(folder/'result.json')})
        print(json.dumps({k:result.get(k) for k in ('id','status','error','wall_seconds_including_measurement')}),flush=True)
    summary={'status':'PASS' if all(r['status']=='PASS' for r in results) else 'INCOMPLETE',
        'plan_sha256':file_digest(root/'plan.json'),'results':results,'model_calls':0,'formal_ready':False,'agent_closed_loop_success':False}
    immutable_json(root/'summary.json',summary); return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--execute',action='store_true')
    p.add_argument('--child'); p.add_argument('--audit'); args=p.parse_args()
    if args.child: child(args.root,args.child)
    elif args.audit:
        plan=load(Path(args.root)/'plan.json'); case=next(c for c in plan['cases'] if c['id']==args.audit)
        checked=measure(args.root,case,write=False); print(json.dumps({'status':'PASS','frames':checked['frames']}))
    elif args.execute: sys.exit(0 if execute(freeze(args.root))['status']=='PASS' else 1)
    else: p.error('--execute, --child or --audit required')
