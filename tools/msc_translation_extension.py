"""Separately registered on/off world-translation repair pilot.

Owner-audited legacy translation adapter, NOT model-authored new capability
declarations. Existing generated assets reused. No fault label/reference
config/harness is delivered to the real model. All 21 translation coordinates
are equally writable in both arms; checker and material/time policy unchanged.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.skill_handoff import _changed_json_fields
from clothbenchagent.execution_budget import ExecutionBudget
from tools.test_msc_native_faults import prepare
from tools.run_msc_from_zero import provider
from tools.report_msc_reliability import token_usage
from tools.test_msc_real_model_reliability import inventory


def setup(root,baseline):
    if root.exists(): raise ValueError('new extension directory required')
    root.mkdir(parents=True)
    prepare(root/'owner_preparation',baseline)
    original=root/'owner_preparation/ball_offset'
    correct=load(root/'owner_preparation/correct_config.reference.json')
    wrong=load(original/'initial_config.json')
    fields=['/translations/{}/{}'.format(oid,axis) for oid in correct['translations'] for axis in range(3)]
    immutable_json(root/'protocol.json',{'schema_version':'msc-translation-pilot-v1',
        'user_direction':'可以，做吧：扩大 MSC 检查和修复覆盖，并进行 Skill 对照。',
        'baseline':str(baseline),'baseline_inventory':inventory(baseline),'arms':['on','off'],
        'scope':'two separate real-model translation repairs, not fresh builds or blind benchmark',
        'capability_authorship':'owner source-audited existing legacy translation fixture; not model-created bindings',
        'checks_changed':False,'allowed_fields':fields,'token_mode':'observe_only',
        'model':'gpt-5.6-sol','reasoning_effort':'xhigh','expected_initial_check':'loaded_stack_center_alignment',
        'code_sha256':file_digest(__file__),'correct_config_sha256':file_digest(root/'owner_preparation/correct_config.reference.json')})
    for arm in ('on','off'):
        folder=root/('arm_'+arm)
        immutable_json(folder/'candidate/config.json',wrong)
        immutable_json(folder/'initial_config.json',wrong)
        files=load(original/'input_inventory.json')
        files.pop('fault_harness',None)
        files['config']={'category':'config','path':str(folder/'candidate/config.json')}
        plan=load(original/'plan.json')
        plan['repair_policy']={'allowed_json_fields':{'config':fields}}
        plan['execution_budget']={'schema_version':'execution-budget-v1','root':str(folder/'execution_budget'),
            'task_id':folder.name,'token_mode':'observe_only','limits':{'production_runs':0,'solver_runs':6,
                'proposal_calls':4,'tool_calls':0,'tokens':600000,'active_seconds':6600}}
        for stage in plan['stages'].values():
            stage['argv'][stage['argv'].index('--config')+1]=files['config']['path']
            stage['cwd']=str(folder/'candidate')
        for name,value in (('input_inventory.json',files),('plan.json',plan),
                ('instance.json',load(original/'instance.json')),('mapping.json',load(original/'mapping.json')),
                ('capabilities.json',load(original/'capabilities.json'))):
            immutable_json(folder/name,value)
    print('Prepared separate translation pilot: 2 arms, existing assets, owner-bound adapter, real-model proposals only',flush=True)


def run(root,arm):
    protocol=load(root/'protocol.json')
    if file_digest(__file__)!=protocol['code_sha256'] or inventory(Path(protocol['baseline']))!=protocol['baseline_inventory']:
        raise ValueError('extension source or baseline changed')
    folder=root/('arm_'+arm)
    if (folder/'session').exists() or (folder/'result.json').exists(): raise ValueError('do not restart an existing trial')
    instance,files,mapping,capabilities,plan=[load(folder/name) for name in (
        'instance.json','input_inventory.json','mapping.json','capabilities.json','plan.json')]
    access={'repository_root':str(ROOT),'file_ids':{'config':'config','driver':'source',
        'bridge_native_cipc.py':'source'},'max_file_bytes':256*1024,'max_total_bytes':768*1024}
    campaign={'root':str(folder/'proposal_budget'),'campaign_id':folder.name,'skill_mode':arm,
        'token_mode':'observe_only','limits':{'max_calls':4,'max_seconds':1800,'max_tokens':600000},
        'execution_budget':plan['execution_budget']}
    model=provider(folder,'repair',instance['instance_digest'],campaign,access,
        [ROOT/'clothbenchagent/capability_graph/adapter_check.py'])
    try:
        owner=SceneSession(folder/'session',instance,files,mapping,capabilities,plan,ROOT,skill_mode=arm)
        result=owner.run(model)
        summary={k:result[k] for k in ('status','reason','agent_calls','repair_attempts','solver_executions')}
        summary.update(proposal_budget=model.summary(),execution_budget=ExecutionBudget(plan['execution_budget']).summary())
        immutable_json(folder/'result.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if not k.endswith('budget')}),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(folder/'pipeline_error.json',{'error':str(exc),'type':type(exc).__name__,
            'proposal_budget':model.summary(),'execution_budget':ExecutionBudget(plan['execution_budget']).summary()})
        raise


def audit(root):
    protocol=load(root/'protocol.json')
    if inventory(Path(protocol['baseline']))!=protocol['baseline_inventory']: raise ValueError('baseline changed')
    reference=root/'owner_preparation/correct_config.reference.json'
    if file_digest(reference)!=protocol['correct_config_sha256']: raise ValueError('owner reference changed')
    correct=load(reference)
    rows={}
    for arm in protocol['arms']:
        folder=root/('arm_'+arm)
        terminal=folder/'result.json'
        result=load(terminal) if terminal.exists() else load(folder/'pipeline_error.json')
        usage=token_usage(folder)
        initial=load(folder/'initial_config.json')
        current=load(folder/'candidate/config.json')
        scene=folder/'session'
        reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
        events=[load(p) for p in sorted((scene/'events').glob('*.json'))]
        proposals=[load(p) for p in sorted(folder.glob('repair_ledger/call_*/output/proposal.json'))]
        reconstruction=copy.deepcopy(initial)
        applied=[]
        for event in events:
            if event['event']!='repair_applied': continue
            patch=load(scene/'repairs'/('attempt_'+str(event['details']['attempt_id'])+'.json'))
            if patch['proposal_digest'] not in {digest(p) for p in proposals}: raise ValueError('non-model patch')
            for change in patch['changes']:
                if change['file_id']!='config' or json.loads(change['before'])!=reconstruction:
                    raise ValueError('patch chain changed')
                reconstruction=json.loads(change['after']); applied.append(change['after'])
        if reconstruction!=current or (applied and (folder/'candidate/config.json').read_text()!=applied[-1]):
            raise ValueError('candidate changed outside original model patch chain')
        changed=['/'+'/'.join(parts) for parts in _changed_json_fields(initial,current)]
        if not set(changed).issubset(protocol['allowed_fields']): raise ValueError('out-of-scope repair')
        for path in folder.glob('repair_ledger/call_*/inputs/manifest.json'):
            if set(load(path)['files'])-{'config','driver','bridge_native_cipc.py'}:
                raise ValueError('owner-only fault data delivered')
        executions=[]
        for path in (scene/'execution_records').glob('*.json'):
            record=load(path)
            for name,metadata in record['artifacts'].items():
                if file_digest(Path(record['output_dir'])/name)!=metadata['sha256']: raise ValueError('raw output changed')
            child=load(Path(record['output_dir'])/'child_result.json')
            executions.append({'stage':record['stage'],'returncode':record['returncode'],
                'steps':child['completed_steps'],'actual_time':child['actual_time'],'inputs_unchanged':record['inputs_unchanged']})
        card=load(scene/'run_card.json') if (scene/'run_card.json').exists() else {}
        if card: RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
        detected=bool(reports and any(c['check_id']==protocol['expected_initial_check'] and c['status']=='FAIL' for c in reports[0]['checks']))
        full=any(e['stage']=='formal' and e['steps']==60 and abs(e['actual_time']-1.2)<1e-9 and e['returncode']==0 for e in executions)
        success=bool(result.get('status')==card.get('status')=='ACCEPTED' and current==correct and applied and detected and full)
        rows[arm]={'status':result.get('status','ERROR'),'reason':result.get('reason',result.get('error')),
            'success':success,'detected':detected,'changed_fields':changed,'model_calls':len(proposals),
            'repair_attempts':card.get('repair_attempts'),'executions':executions,'tokens':usage,
            'mandatory_status_counts':reports[-1]['summary']['mandatory_status_counts'] if reports else {}}
    result={'schema_version':'msc-translation-pilot-report-v1','cases':rows,
        'total_tokens':sum(r['tokens']['total_tokens'] for r in rows.values()),
        'tokens_complete':all(r['tokens']['complete'] for r in rows.values()),'scope':protocol['scope'],
        'capability_authorship':protocol['capability_authorship'],'baseline_unchanged':True}
    immutable_json(root/'report.json',result)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('setup','run','report'))
    parser.add_argument('--root',required=True)
    parser.add_argument('--baseline',default=str(ROOT/'output/msc_all_generated_20260928'))
    parser.add_argument('--skill',choices=('on','off'))
    args=parser.parse_args(); root=Path(args.root).resolve()
    if args.action=='setup': setup(root,Path(args.baseline).resolve())
    elif args.action=='report': audit(root)
    else:
        if not args.skill: parser.error('--skill required')
        sys.exit(run(root,args.skill))
