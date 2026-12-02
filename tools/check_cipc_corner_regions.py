"""Fresh S02/S03 fixed-region fixtures and native controls, NOT Agent trials.

Recipes/configs here are explicitly owner-authored. Never expose them as an
accepted candidate to the proposal agent, or add these runs to its success rate.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.scene_production import SceneProduction
from clothbenchagent.native_cipc import snapshot_rows, validate_snapshot_clock
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable, PredicateUnsupported
from tools.run_cipc_gallery_pilot import PROTOCOLS, material
from tools.check_cipc_shell_bridge import measure


def fixture_recipe(request, intent, candidate_id='S02'):
    if candidate_id not in ('S02','S03'):
        raise ValueError('unsupported fixed-region fixture')
    ids = [r['requirement_id'] for r in intent['requirements']]
    def op(name, tool, params, parents):
        return {'operation_id':name,'tool_id':tool,'tool_version':'1.0','requirement_refs':ids,
                'depends_on':parents,'parameters':params}
    return {'type':'production_recipe','request_digest':digest(request),'recipe':[
        op('patch','create_cloth_patch',{'object_id':'cloth','task_role':'cloth','representation':'shell',
            'mechanical_role':'cloth','motion_mode':'dynamic_constraint','regions':{},
            'shape':'rectangle','size':[1,1],'segments':[20,20]},[]),
        op('place','compose_scene',{'objects':[{'object_id':'cloth',
            'matrix':([[1,0,0,0],[0,0,-1,1],[0,1,0,0],[0,0,0,1]] if candidate_id=='S02'
                      else [[1,0,0,0],[0,1,0,1],[0,0,1,0],[0,0,0,1]])}]},['patch']),
        op('export','validate_and_export',{'object_ids':['cloth'],'profile':'canonical-mesh-v1'},['place'])]}


def configurations(path, sha):
    def box(lo,hi):
        return {'minimum':lo,'maximum':hi,'coordinate_space':'native_normalized_component_bounds'}
    config=material()
    config.update(schema='cipc-world-shell-regions-v2',objects=[{'object_id':'cloth','path':str(path),
        'sha256':sha,'representation':'cloth','mode':'dynamic_constraint',
        'constraint_boxes':[box([0,.925,0],[.075,1,1]),box([.925,.925,0],[1,1,1])]}])
    results={'normal':config}
    for name in ('connecting_edge','missing_right','all_free','overlap'):
        value=copy.deepcopy(config); obj=value['objects'][0]
        if name=='connecting_edge': obj['constraint_boxes']=[box([0,.925,0],[1,1,1])]
        if name=='missing_right': obj['constraint_boxes'].pop()
        if name=='all_free': obj.update(mode='free_dynamics',constraint_boxes=[])
        if name=='overlap': obj['constraint_boxes'].append(copy.deepcopy(obj['constraint_boxes'][0]))
        results[name]=value
    return results


def central_configurations(path, sha):
    def box(lo,hi):
        return {'minimum':lo,'maximum':hi,'coordinate_space':'native_normalized_component_bounds'}
    config=material()
    config.update(schema='cipc-world-shell-regions-v1',objects=[{'object_id':'cloth','path':str(path),
        'sha256':sha,'representation':'cloth','mode':'dynamic_constraint',
        'constraint_box':box([.425,0,.425],[.575,1,.575])}])
    results={'normal':config}
    for name in ('all_fixed','wrong_edge','center_point_only','all_free'):
        value=copy.deepcopy(config); obj=value['objects'][0]
        if name=='all_fixed': obj.update(mode='static',constraint_box=None)
        if name=='wrong_edge': obj['constraint_box']=box([0,0,0],[0,1,1])
        if name=='center_point_only': obj['constraint_box']=box([.475,0,.475],[.525,1,.525])
        if name=='all_free': obj.update(mode='free_dynamics',constraint_box=None)
        results[name]=value
    return results


def read_observations(path, run_id, sha):
    observations=[]; previous=None; sequence=0; count=0
    with path.open() as stream:
        for line in stream:
            record=loads(line)
            if (record['run_id']!=run_id or record['schema_version']!='cipc-native-v1' or
                    record['coordinate_space']!='world' or record['length_unit']!='m' or
                    len(record['components'])!=1 or record['components'][0]['object_id']!='cloth' or
                    record['components'][0]['asset_sha256']!=sha):
                raise ValueError('native identity / asset mismatch')
            sequence=validate_snapshot_clock(record['native_snapshot']['step'],record['time'],previous,sequence)
            previous=record['time']; count+=1
            observations.extend(snapshot_rows(record['native_snapshot'],record['components'],record['time'],record['settings'],record['center_definition']))
    return observations,count


def evaluate_checks(package, observations, stages):
    results=[]
    for check in package['checks']:
        if check['stage'] not in stages: continue
        try:
            status,_,_=evaluate_predicate(check,observations,{'cloth':{'object_ids':['cloth']}},package['roles'],package['phases'][check['stage']])
            error=None
        except EvidenceUnavailable as exc: status,error='UNAVAILABLE',str(exc)
        except PredicateUnsupported as exc: status,error='UNSUPPORTED',str(exc)
        except (ValueError,KeyError,TypeError) as exc: status,error='ERROR',str(exc)
        results.append({'check_id':check['check_id'],'status':status,'error':error})
    return results


def run(root, repository, build, candidate_id='S02'):
    if candidate_id not in ('S02','S03'):
        raise ValueError('unsupported fixed-region fixture')
    root=Path(root).absolute(); repository=Path(repository).absolute(); build=Path(build).absolute()
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected engineering root required')
    root.relative_to(ROOT); root.mkdir(parents=True)
    request,package,intent=PROTOCOLS[candidate_id](root.name)
    selection_id=next(c['check_id'] for c in package['checks']
                      if c['stage']=='loaded' and c['predicate_id']=='boundary.selection')
    config_factory=configurations if candidate_id=='S02' else central_configurations
    for name,value in (('request.json',request),('owner_package.json',package),('owner_intent.json',intent)):
        immutable_json(root/name,value)
    immutable_json(root/'authority.json',{'candidate_id':candidate_id,'evidence_level':'owner_authored_native_integration_test',
        'agent_closed_loop_success':False,'model_calls':0,'formal_ready':False,'fresh_assets':True,
        'allowed_asset_ids':[],'controls_frozen_before_execution':list(config_factory('UNBOUND','UNBOUND'))+['missing_observation'],
        'code':{str(p.relative_to(ROOT)):file_digest(p) for p in (Path(__file__).resolve(),ROOT/'clothbenchagent/cipc_shell_driver.py',
            ROOT/'tools/run_cipc_gallery_pilot.py',ROOT/'tools/check_cipc_shell_bridge.py',ROOT/'clothbenchagent/native_cipc.py')}})
    recipe=fixture_recipe(request,intent,candidate_id); immutable_json(root/'owner_recipe.json',recipe)
    proposal=assemble_initial_recipe(request,package,intent,recipe)
    policy={'blender':'/usr/local/bin/blender','blender_version':'Blender 4.5.4 LTS','preview_fps':50,'allowed_asset_ids':[],
        'budgets':{'max_tool_calls':6,'max_wall_seconds':120,'max_memory_bytes':8*1024**3,'max_disk_bytes':64*1024**2,
                  'max_outputs':30,'max_asset_repairs':0,'max_retries':0,'max_agent_calls':0,'max_agent_tokens':0}}
    production=SceneProduction(root/'production',request,policy,{},root).run(proposal,intent)
    if production['status']!='PRODUCED':
        immutable_json(root/'result.json',{'status':'ERROR','reason':'fixture production failed','formal_ready':False,'agent_closed_loop_success':False})
        return 1
    asset=production['assets']['cloth']; path=root/'production'/asset['path']
    configs=config_factory(path,asset['sha256']); results=[]
    # All controls and expected outcomes precede native execution.
    for name,config in configs.items():
        case=root/name; case.mkdir(); immutable_json(case/'config.json',config)
    for name,config in configs.items():
        case=root/name; stage='formal' if name=='normal' else 'loaded'; run_id=root.name+'_'+name
        env=dict(os.environ,CBA_RUN_ID=run_id,CBA_STAGE=stage,CBA_OUTPUT_DIR=str(case/'execution'),PYTHONPATH=str(ROOT))
        command=['/home/gts/anaconda3/envs/IPC/bin/python3.10','-B','-m','clothbenchagent.cipc_shell_driver',
            '--config',str(case/'config.json'),'--repository',str(repository),'--build-directory',str(build)]
        started=time.monotonic()
        with (case/'stdout.txt').open('xb') as out,(case/'stderr.txt').open('xb') as err:
            try:
                child=subprocess.run(command,cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=300)
                execution={'argv':command,'exit_code':child.returncode,'timeout':False}
            except subprocess.TimeoutExpired: execution={'argv':command,'exit_code':None,'timeout':True}
        execution['wall_seconds']=time.monotonic()-started; immutable_json(case/'process.json',execution)
        record={'case':name,'expected':'PASS' if name=='normal' else 'REJECT','process':execution,
            'observed_frames':0,'checks':[],'control_passed':False}
        if name=='overlap':
            record['control_passed']=(execution['exit_code'] not in (0,None) and
                'nonempty, disjoint actual mesh vertices' in (case/'stderr.txt').read_text() and
                not (case/'execution/observations/observations.jsonl').exists())
            record['rejection_layer']='input_preflight'
        elif execution['exit_code']==0:
            raw=case/'execution/observations/observations.jsonl'
            obs,frames=read_observations(raw,run_id,asset['sha256'])
            record['observed_frames']=frames
            record['checks']=evaluate_checks(package,obs,['loaded','probe','formal'] if name=='normal' else ['loaded'])
            if name=='normal':
                with raw.open() as stream: record['measurements']=measure(stream,package,run_id,asset['sha256'])
                record['control_passed']=all(c['status']=='PASS' for c in record['checks']) and record['measurements']['passed']
                missing=evaluate_checks(package,[o for o in obs if o['kind']!='constraint'],['loaded'])
                record['missing_observation_control']={'kind':'posthoc_evidence_omission_not_native_run','checks':missing,
                    'passed':next(c for c in missing if c['check_id']==selection_id)['status']=='UNAVAILABLE'}
                record['control_passed']=record['control_passed'] and record['missing_observation_control']['passed']
            else:
                record['control_passed']=frames==1 and next(c for c in record['checks'] if c['check_id']==selection_id)['status']=='FAIL'
        record['artifacts']={str(p.relative_to(case)):file_digest(p) for p in sorted(case.rglob('*')) if p.is_file()}
        immutable_json(case/'result.json',record); results.append(record)
        print(json.dumps({'case':name,'control_passed':record['control_passed'],'exit_code':execution['exit_code']}),flush=True)
    result={'status':'PASS' if all(r['control_passed'] for r in results) else 'FAIL','candidate_id':candidate_id,
        'evidence_level':'owner_authored_native_integration_test','agent_closed_loop_success':False,'formal_ready':False,
        'model_calls':0,'controls':[{k:v for k,v in r.items() if k not in ('artifacts','process')} for r in results],
        'artifacts':{str(p.relative_to(root)):file_digest(p) for p in sorted(root.rglob('*')) if p.is_file()}}
    immutable_json(root/'result.json',result)
    return 0 if result['status']=='PASS' else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('root','repository','build-directory'): parser.add_argument('--'+name,required=True)
    parser.add_argument('--candidate',choices=('S02','S03'),default='S02')
    parser.add_argument('--execute',action='store_true'); args=parser.parse_args()
    if not args.execute: parser.error('--execute required for owner-authored native fault controls')
    return run(args.root,args.repository,args.build_directory,args.candidate)


if __name__=='__main__': sys.exit(main())
