"""Actual MSC boundary checks and completed-formal receipt recovery.

Explicit owner fault injection, no model calls and no changed acceptance rule.
Boundary cases use the existing audited translation/DBC fixture and its older
seven-generated-asset baseline. Recovery uses the new autonomous baseline.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest
from clothbenchagent.scene_verifier.session import SceneSession
import clothbenchagent.scene_verifier.session as session_module
from clothbenchagent.execution_budget import ExecutionBudget
from tools.test_msc_native_faults import prepare
from tools.test_msc_real_model_reliability import relocate,inventory


class InjectedInterruption(BaseException):
    pass


def recovery(root,baseline):
    root.mkdir(parents=True,exist_ok=False)
    history=inventory(baseline)
    candidate=load(baseline/'construction/construction_record.json')['candidate']
    files=copy.deepcopy(candidate['input_files'])
    for key in ('config','driver'):
        original=Path(files[key]['path'])
        target=root/'candidate'/original.name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(original.read_bytes())
        files[key]['path']=str(target)
        if 'sha256' in files[key]: files[key]['sha256']=file_digest(target)
    old=Path(candidate['input_files']['driver']['path']).relative_to(ROOT).as_posix()
    new=Path(files['driver']['path']).relative_to(ROOT).as_posix()
    mapping=relocate(candidate['mapping'],old,new)
    capabilities=relocate(candidate['capabilities'],old,new)
    plan=copy.deepcopy(candidate['plan'])
    plan['repair_policy']={'allowed_json_fields':{}}
    plan['execution_budget']={'schema_version':'execution-budget-v1','root':str(root/'total_budget'),
        'task_id':'msc-formal-receipt-recovery','limits':{'production_runs':0,'solver_runs':3,
            'proposal_calls':0,'tool_calls':0,'tokens':0,'active_seconds':4200}}
    for stage in plan['stages'].values():
        stage['argv']=[files['driver']['path'] if v==candidate['input_files']['driver']['path'] else
            files['config']['path'] if v==candidate['input_files']['config']['path'] else v for v in stage['argv']]
        stage['cwd']=str(root/'candidate')
    immutable_json(root/'protocol.json',{'scope':'real loaded/probe/formal recovery; reused assets/config, zero model calls',
        'interruption':'formal solver exited with receipt, before parent settlement/parsing',
        'expected_launches':3,'baseline':str(baseline),'baseline_inventory':history,
        'checks_changed':False,'checkpoint_claim':False})
    owner=SceneSession(root/'session',load(baseline/'frozen_instance.json'),files,mapping,capabilities,plan,ROOT,skill_mode='off')
    for stage in ('loaded','probe'):
        if not owner.evaluate_stage(stage)['summary']['stage_pass']: raise ValueError('baseline stage failed: '+stage)
    original=session_module._run_process
    completed=[]
    def crash(*args):
        result=original(*args)
        completed.append(result)
        raise InjectedInterruption()
    session_module._run_process=crash
    try:
        try: owner.evaluate_stage('formal')
        except InjectedInterruption: pass
    finally:
        session_module._run_process=original
    if len(completed)!=1 or completed[0]['returncode']!=0: raise ValueError('formal run failed before planned interruption')
    restored=SceneSession.resume(owner.root,reconcile_executions=True)
    result=restored.run()
    total=ExecutionBudget(plan['execution_budget']).summary()
    if (result['status']!='ACCEPTED' or result['solver_executions']!=3 or result['agent_calls']!=0 or
            total['totals']['solver_runs']!=3 or inventory(baseline)!=history):
        raise ValueError('recovery did not preserve accepted evidence, exact execution count or baseline')
    formal=[e for e in restored.executions if e['stage']=='formal']
    child=load(Path(formal[0]['output_dir'])/'child_result.json')
    if len(formal)!=1 or child['completed_steps']!=60: raise ValueError('formal repeated or incomplete')
    immutable_json(root/'report.json',{'status':'PASS','native_launches':3,'formal_steps':60,
        'model_calls':0,'result':result,'total_budget':total,'baseline_unchanged':True,
        'protocol_sha256':file_digest(root/'protocol.json'),
        'scope':'completed process receipt recovery; not solver checkpoint continuation or model crash recovery'})
    print('PASS: formal receipt recovered, 3 total launches, 60 formal steps, 0 model calls',flush=True)


def boundaries(root,baseline):
    root.mkdir(parents=True,exist_ok=False)
    prepare(root/'preparation_only',baseline)
    template=root/'preparation_only/ball_offset'
    good=load(root/'preparation_only/correct_config.reference.json')
    ball=next(o['object_id'] for o in good['base']['objects'] if o['representation']=='deformable')
    definitions={
        'nominal_full':{'pass':True,'full':True},
        'within_tolerance_full':{'pass':True,'full':True},
        'outside_tolerance':{'pass':False,'check':'loaded_stack_center_alignment'},
        'wrong_gravity':{'pass':False,'check':'loaded_gravity_y_min'},
        'wrong_friction':{'pass':False,'check':'loaded_uniform_friction_mu'},
        'extra_fixed_ball':{'pass':False,'check':'loaded_objects_and_modes'},
        'missing_base_pin':{'pass':False,'check':'loaded_objects_and_modes'},
        'missing_observation':{'pass':False,'missing_evidence':True},
        'bad_asset_digest':{'pass':False,'execution_error':True}}
    immutable_json(root/'protocol.json',{'definitions':definitions,'baseline':str(baseline),
        'scope':'unblinded native boundary tests; no automatic repair or model claim',
        'checks_and_thresholds_changed':False,'model_calls':0,'geometry_tolerance_m':1e-6})
    cases={}
    for name,expected in definitions.items():
        folder=root/name
        config=copy.deepcopy(good)
        if name=='within_tolerance_full': config['translations'][ball][0]=5e-7
        if name=='outside_tolerance': config['translations'][ball][0]=2e-6
        if name=='wrong_gravity': config['base']['gravity']=[0,9.81,0]
        if name=='wrong_friction': config['base']['mu']=.2
        if name=='extra_fixed_ball': config['fixed_object_ids'].append(ball)
        if name=='missing_base_pin': config['fixed_object_ids']=[]
        if name=='bad_asset_digest': config['base']['objects'][0]['sha256']='0'*64
        immutable_json(folder/'candidate/config.json',config)
        inputs,plan=load(template/'input_inventory.json'),load(template/'plan.json')
        inputs['config']['path']=str(folder/'candidate/config.json')
        plan['repair_policy']={'allowed_json_fields':{}}
        for stage in plan['stages'].values():
            stage['argv'][stage['argv'].index('--config')+1]=inputs['config']['path']
            stage['cwd']=str(folder/'candidate')
        if name=='missing_observation':
            for source in plan['stages']['loaded']['sources']: source['path']='deliberately_missing_observation.jsonl'
        owner=SceneSession(folder/'session',load(template/'instance.json'),inputs,
            load(template/'mapping.json'),load(template/'capabilities.json'),plan,ROOT,skill_mode='off')
        report=owner.evaluate_stage('loaded')
        by_id={c['check_id']:c for c in report['checks']}
        correct=report['summary']['stage_pass']==expected['pass']
        if expected.get('check'): correct=correct and by_id[expected['check']]['status']=='FAIL'
        if expected.get('missing_evidence'):
            correct=correct and not any(c['status']=='FAIL' for c in report['checks'])
        if expected.get('execution_error'): correct=correct and owner.executions[0]['returncode']!=0
        if expected.get('full') and correct:
            result=owner.run()
            correct=correct and result['status']=='ACCEPTED' and result['solver_executions']==3
        else:
            result=owner.finish('UNAVAILABLE','boundary check only; not a completed accepted simulation','loaded')
        cases[name]={'expectation_met':correct,'expected':expected,'loaded_summary':report['summary'],
            'failed_checks':[c['check_id'] for c in report['checks'] if c['status']=='FAIL'],
            'status':result['status'],'solver_executions':owner.solver_executions,'model_calls':owner.agent_calls,
            'loaded_report_digest':digest(report)}
        immutable_json(folder/'result.json',cases[name])
        print(name+': '+('expected' if correct else 'UNEXPECTED'),flush=True)
    result={'status':'PASS' if all(r['expectation_met'] for r in cases.values()) else 'FAIL',
        'cases':cases,'protocol_sha256':file_digest(root/'protocol.json')}
    immutable_json(root/'report.json',result)
    return 0 if result['status']=='PASS' else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('boundaries','recovery'))
    parser.add_argument('--root',required=True)
    parser.add_argument('--baseline',required=True)
    args=parser.parse_args()
    sys.exit(globals()[args.action](Path(args.root).resolve(),Path(args.baseline).resolve()))
