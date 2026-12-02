"""Owner-controlled MSC replications and real-model single-fault repair trials.

Replications generate new assets and answers. Repair trials explicitly reuse
baseline assets and driver bytes; only planted config differs. No answer is
selected by a label, and the model cannot read this harness or fault manifests.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_verifier.session import SceneSession
from tools.run_msc_from_zero import provider
from tools.report_msc_from_zero import audit as audit_fresh

CASES={'repair_01':('ball','static'), 'repair_02':('layer_3','static'),
       'repair_03':('base','free_dynamics')}


def inventory(root):
    result={}
    for p in sorted(root.rglob('*')):
        if p.is_symlink(): raise ValueError('symlink in retained baseline')
        if p.is_file(): result[p.relative_to(root).as_posix()]=file_digest(p)
    return result


def plant(config,object_id,mode):
    changed=copy.deepcopy(config)
    indices=[i for i,o in enumerate(changed['objects']) if o['object_id']==object_id]
    if len(indices)!=1: raise ValueError('one unique planted subject required')
    index=indices[0]
    before=changed['objects'][index]['mode']
    if before==mode or mode not in ('static','free_dynamics'):
        raise ValueError('nontrivial known mode intervention required')
    changed['objects'][index]['mode']=mode
    return changed,{'pointer':'/objects/{}/mode'.format(index),'object_id':object_id,
                    'original_value':before,'planted_value':mode}


def relocate(value,old,new):
    if isinstance(value,dict): return {k:relocate(v,old,new) for k,v in value.items()}
    if isinstance(value,list): return [relocate(v,old,new) for v in value]
    return new if value==old else value


def prepare(root,baseline,fresh_runs=None,prior_study=None,skill_mode='on',user_message='可以'):
    if skill_mode not in ('on','off'):
        raise ValueError('explicit Skill on/off treatment required')
    proof=audit_fresh(baseline)
    if not proof['engineering_full_flow_success']:
        raise ValueError('actual accepted full-flow baseline required')
    original=load(baseline/'construction/construction_record.json')['candidate']
    config=load(original['input_files']['config']['path'])
    root.mkdir(parents=True,exist_ok=False)
    remaining, history = {}, {}
    for name in CASES:
        limit = {'max_calls': 4, 'max_seconds': 1800, 'solver_runs': 6, 'active_seconds': 6600}
        previous = Path(prior_study)/name/'result.json' if prior_study else None
        if previous is not None and previous.exists():
            old = load(previous)
            if old['status'] == 'ACCEPTED': raise ValueError('accepted trial cannot be silently repeated as a repair')
            proposal, execution = old['proposal_budget']['totals'], old['execution_budget']['totals']
            limit['max_calls'] -= proposal['calls']
            limit['max_seconds'] -= math.ceil(max(proposal['seconds'],old.get('agent_seconds',0)))
            limit['solver_runs'] -= execution['solver_runs']
            limit['active_seconds'] -= math.ceil(execution['active_seconds'])
            history[name] = {'result': str(previous), 'sha256': file_digest(previous),
                'proposal_totals': proposal, 'execution_totals': execution,
                'reason': 'new implementation after pre-model context rejection; old costs not refunded'}
        if min(limit.values()) <= 0: raise ValueError('prior work exhausted repair validation budget')
        remaining[name] = limit
    authority={'schema_version':'msc-reliability-study-v1','user_message':user_message,
        'approved_plan': 'predeclared replications and mode-fault trials; fixed treatment per study',
        'token_mode':'observe_only','skill_mode':skill_mode,'model':'gpt-5.6-sol','reasoning_effort':'xhigh',
        'baseline_root':str(baseline),'baseline_result_sha256':file_digest(baseline/'result.json'),
        'baseline_inventory':inventory(baseline),'fresh_runs':['fresh_01','fresh_02'] if fresh_runs is None else list(fresh_runs),
        'repair_runs':list(CASES),'physical_protocol_unchanged':True,
        'remaining_limits':remaining,'prior_failed_work':history,
        'failure_policy':'retain every attempt and failure; no reset or silently substituted answer',
        'scope':'small owner-known engineering reliability study; model not shown fault manifest; not a blind benchmark',
        'implementation':{str(p.relative_to(ROOT)):file_digest(p) for p in (Path(__file__).resolve(),ROOT/'tools/run_msc_from_zero.py')}}
    immutable_json(root/'study_plan.json',authority)
    immutable_json(root/'fresh_authorization.json',{'schema_version':'fresh-replication-authorization-v1',
        'user_message':'可以：执行两次从零复跑和三种真实模型故障修复。',
        'token_mode':'observe_only','skill_mode':skill_mode,'baseline_root':str(baseline),
        'baseline_result_sha256':file_digest(baseline/'result.json'),
        'output_roots':[str(root/name) for name in authority['fresh_runs']]})
    for name,(subject,mode) in CASES.items():
        folder=root/name
        (folder/'candidate').mkdir(parents=True)
        faulty,intervention=plant(config,subject,mode)
        immutable_json(folder/'candidate/config.json',faulty)
        immutable_json(folder/'initial_config.json',faulty)
        driver=folder/'candidate/driver.py'
        driver.write_bytes(Path(original['input_files']['driver']['path']).read_bytes())
        files=copy.deepcopy(original['input_files'])
        files['config']={'category':'config','path':str(folder/'candidate/config.json')}
        files['driver']={'category':'source','path':str(driver),'sha256':file_digest(driver)}
        old=Path(original['input_files']['driver']['path']).relative_to(ROOT).as_posix()
        new=driver.relative_to(ROOT).as_posix()
        mapping=relocate(original['mapping'],old,new)
        capabilities=relocate(original['capabilities'],old,new)
        total={'schema_version':'execution-budget-v1','root':str(folder/'execution_budget'),
            'task_id':name,'token_mode':'observe_only','limits':{
                'production_runs':0,'solver_runs':remaining[name]['solver_runs'],
                'proposal_calls':remaining[name]['max_calls'],'tool_calls':0,
                'tokens':600000,'active_seconds':remaining[name]['active_seconds']}}
        plan=copy.deepcopy(original['plan'])
        plan['execution_budget']=total
        # Same seven-field allowlist in all arms: it does not disclose which
        # object is faulty, nor make physics/threshold edits permissible.
        plan['repair_policy']={'allowed_json_fields':{'config':['/objects/{}/mode'.format(i) for i in range(7)]}}
        plan['execution_environment']['cohort']='msc_single_mode_fault_real_model'
        for stage in plan['stages'].values():
            stage['argv']=[files['driver']['path'] if v==original['input_files']['driver']['path'] else
                files['config']['path'] if v==original['input_files']['config']['path'] else v for v in stage['argv']]
            stage['cwd']=str(folder/'candidate')
        for filename,value in (('instance.json',load(baseline/'frozen_instance.json')),
                ('input_inventory.json',files),('mapping.json',mapping),('capabilities.json',capabilities),('plan.json',plan)):
            immutable_json(folder/filename,value)
        immutable_json(folder/'fault_manifest.json',dict(intervention,
            schema_version='owner-only-single-fault-v1',correct_config_digest=digest(config),
            initial_config_digest=digest(faulty),driver_bytes_unchanged=True,
            assets_reused=True,model_authored_initial_construction=False,
            checks_and_thresholds_changed=False,fault_metadata_delivered_to_model=False))
    print(json.dumps({'prepared':str(root),'fresh_runs':len(authority['fresh_runs']),'real_model_repair_trials':3}),flush=True)


def run_repair(root,name):
    if name not in CASES: raise ValueError('unknown predeclared repair trial')
    authority=load(root/'study_plan.json')
    baseline=Path(authority['baseline_root'])
    if inventory(baseline)!=authority['baseline_inventory']:
        raise ValueError('baseline changed before repair trial')
    folder=root/name
    if (folder/'result.json').exists() or (folder/'pipeline_error.json').exists():
        raise ValueError('trial already concluded; no silent retry')
    instance,files,mapping,capabilities,plan=[load(folder/n) for n in (
        'instance.json','input_inventory.json','mapping.json','capabilities.json','plan.json')]
    if instance!=load(baseline/'frozen_instance.json'):
        raise ValueError('frozen task changed')
    manifest=load(folder/'fault_manifest.json')
    if digest(load(files['config']['path']))!=manifest['initial_config_digest']:
        raise ValueError('predeclared faulty config changed')
    remaining=authority.get('remaining_limits',{}).get(name,{'max_calls':4,'max_seconds':1800})
    skill_mode=authority.get('skill_mode','on')
    if skill_mode not in ('on','off'): raise ValueError('invalid frozen treatment')
    campaign={'root':str(folder/'proposal_budget'),'campaign_id':name,'skill_mode':skill_mode,
        'token_mode':'observe_only','limits':{'max_calls':remaining['max_calls'],'max_seconds':remaining['max_seconds'],'max_tokens':600000},
        'execution_budget':plan['execution_budget']}
    access={'repository_root':str(ROOT),'file_ids':{
        'bridge_cipc_scene_driver.py':'source','bridge_native_cipc.py':'source','config':'config','driver':'source'},
        'max_file_bytes':256*1024,'max_total_bytes':768*1024}
    model=provider(folder,'repair',instance['instance_digest'],campaign,access,
        [ROOT/'clothbenchagent/capability_graph/adapter_check.py',ROOT/'clothbenchagent/capability_graph/operations.py'])
    try:
        session=SceneSession(folder/'session',instance,files,mapping,capabilities,plan,ROOT,skill_mode=skill_mode)
        result=session.run(model)
        summary={k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds',
            'solver_executions','solver_seconds','repair_attempts')}
        summary.update(scene_run_dir=str(session.root),
            experiment_type='real_model_repair_of_owner_planted_config; reused assets, not from-zero',
            proposal_budget=model.summary(),execution_budget=ExecutionBudget(plan['execution_budget']).summary())
        immutable_json(folder/'result.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')},ensure_ascii=False),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(folder/'pipeline_error.json',{'type':type(exc).__name__,'error':str(exc),
            'proposal_budget':model.summary(),'execution_budget':ExecutionBudget(plan['execution_budget']).summary()})
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','repair'))
    parser.add_argument('--root',required=True)
    parser.add_argument('--baseline')
    parser.add_argument('--case',choices=tuple(CASES))
    parser.add_argument('--skill',choices=('on','off'),default='on')
    args=parser.parse_args()
    root=Path(args.root).resolve()
    if args.action=='prepare':
        if not args.baseline: parser.error('--baseline required')
        return prepare(root,Path(args.baseline).resolve(),skill_mode=args.skill)
    if not args.case: parser.error('--case required')
    return run_repair(root,args.case)


if __name__=='__main__':
    sys.exit(main())
