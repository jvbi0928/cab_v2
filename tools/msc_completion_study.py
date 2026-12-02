"""Owner-only MSC pilot: six independent fresh trials and six paired repairs.

Never delivered to models. No overwriting/restarting a launched trial. run
requires --execute. Frozen code, all denominators and raw failures retained.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.skill_runtime import skill_identity
from tools.build_handoff_evidence import code_lock
from tools.report_msc_from_zero import audit as audit_fresh
from tools.report_msc_reliability import audit_repair, token_usage
from tools.test_msc_real_model_reliability import prepare, CASES, inventory


def definitions():
    rows = []
    for index in range(1,4):
        for arm in (('on','off') if index % 2 else ('off','on')):
            rows.append({'id':'fresh_{}_{:02d}'.format(arm,index),'kind':'fresh','skill':arm})
    for index,case in enumerate(CASES):
        for arm in (('on','off') if index % 2 == 0 else ('off','on')):
            rows.append({'id':'fault_{}_{}'.format(arm,case),'kind':'fault','skill':arm,'fault_case':case})
    return rows


def verify_lock(root):
    plan = load(root/'study_plan.json')
    current=code_lock(ROOT)['files']
    if any(current.get(name)!=value for name,value in plan['code_lock']['files'].items()):
        raise ValueError('code changed after freeze; retain trials and declare a new cohort')
    if inventory(Path(plan['baseline'])) != plan['baseline_inventory']:
        raise ValueError('retained baseline changed')
    return plan


def setup(root,baseline):
    if root.exists(): raise ValueError('new output directory required')
    if not audit_fresh(baseline)['engineering_full_flow_success']: raise ValueError('audited baseline required')
    root.mkdir(parents=True)
    lock=code_lock(ROOT)
    for arm in ('on','off'):
        prepare(root/('faults_'+arm),baseline,fresh_runs=[],skill_mode=arm,
                user_message='可以，做吧：MSC 复跑、故障与正常对照、Skill 消融和交付收尾。')
        immutable_json(root/('fresh_authorization_'+arm+'.json'),{
            'schema_version':'fresh-replication-authorization-v1','token_mode':'observe_only',
            'user_message':'可以，做吧：执行 MSC 收尾计划，沿用先完成全流程、统计实际 token 的规则。',
            'skill_mode':arm,'baseline_root':str(baseline),
            'baseline_result_sha256':file_digest(baseline/'result.json'),
            'output_roots':[str(root/r['id']) for r in definitions() if r['kind']=='fresh' and r['skill']==arm]})
    plan={'schema_version':'msc-completion-pilot-v1','trials':definitions(),
        'baseline':str(baseline),'baseline_inventory':inventory(baseline),'code_lock':lock,
        'skill_identity':skill_identity(),'model':'gpt-5.6-sol','reasoning_effort':'xhigh',
        'token_mode':'observe_only','max_parallel_trials':2,
        'fresh_policy':'new recipe, seven new assets, new construction; reuse configured code/environment only',
        'fault_policy':'same model-authored baseline and faults in both arms; owner labels invisible to models',
        'fixed_controls':['physical protocol','checker','model','reasoning effort','budget rules','approved sources'],
        'scope':'small MSC pilot; no statistical superiority, cross-repository or physical-truth claim',
        'failure_policy':'all predeclared trials remain in denominator; no silent retries',
        'resource_boundary':'at most two trials; existing process limits, not verified per-tree cgroup quota'}
    immutable_json(root/'study_plan.json',plan)
    immutable_json(root/'code_lock.json',lock)
    with tarfile.open(str(root/'implementation_snapshot.tar.gz'),'x:gz') as archive:
        for name in lock['files']:
            archive.add(str(ROOT/name),arcname=name,recursive=False)
        for name in ('README.md','docs/production_recipe_api.md','docs/implementation/msc_interface_repair_20260929.md'):
            archive.add(str(ROOT/name),arcname=name,recursive=False)
    print(json.dumps({'prepared':str(root),'fresh_trials':6,'fault_trials':6}),flush=True)


def trial_folder(root,row):
    return root/row['id'] if row['kind']=='fresh' else root/('faults_'+row['skill'])/row['fault_case']


def command(root,row):
    if row['kind']=='fresh':
        return [sys.executable,str(ROOT/'tools/run_msc_from_zero.py'),'--output',str(trial_folder(root,row)),
            '--skill',row['skill'],'--token-mode','observe_only','--budget-amendment',
            str(root/('fresh_authorization_'+row['skill']+'.json'))]
    return [sys.executable,str(ROOT/'tools/test_msc_real_model_reliability.py'),'repair',
        '--root',str(root/('faults_'+row['skill'])),'--case',row['fault_case']]


def run_one(root,row):
    verify_lock(root)
    folder=root/'dispatch'/row['id']
    receipt=folder/'receipt.json'
    if receipt.exists():
        saved=load(receipt)
        if saved['log_sha256']!=file_digest(folder/'stdout.log'): raise ValueError('dispatch output changed')
        return saved
    if folder.exists(): raise ValueError('unfinished dispatch requires reconciliation: '+row['id'])
    folder.mkdir(parents=True)
    argv=command(root,row)
    immutable_json(folder/'launch.json',{'argv':argv,'trial':row,'started_at':time.time(),
        'controller_pid':os.getpid(),'restart_policy':'no implicit rerun after unknown interruption'})
    started=time.monotonic()
    with (folder/'stdout.log').open('xb') as stream:
        child=subprocess.Popen(argv,cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        immutable_json(folder/'process.json',{'pid':child.pid,'started_at':time.time()})
        try:
            rc=child.wait(timeout=15000)
        except BaseException:
            os.killpg(child.pid,signal.SIGTERM)
            try: child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid,signal.SIGKILL)
                child.wait()
            raise
    record={'id':row['id'],'returncode':rc,'wall_seconds':time.monotonic()-started,
            'log_sha256':file_digest(folder/'stdout.log'),'finished_at':time.time()}
    immutable_json(receipt,record)
    print(json.dumps(record),flush=True)
    return record


def run(root,group,workers):
    plan=verify_lock(root)
    if not 1 <= workers <= plan['max_parallel_trials']: raise ValueError('one or two workers required')
    rows=[r for r in plan['trials'] if group=='all' or r['kind']==group]
    with ThreadPoolExecutor(max_workers=workers) as executor:
        results=list(executor.map(lambda row:run_one(root,row),rows))
    return 0 if all(r['returncode']==0 for r in results) else 1


def treatment_evidence(folder,arm):
    calls=[]
    for path in sorted(folder.glob('*_ledger/call_*/owner_context.json')):
        ctx=load(path)
        if ctx.get('skill_mode')!=arm: raise ValueError('mixed Skill treatment')
        if arm=='off' and (ctx.get('skill') or ctx.get('procedures')): raise ValueError('Skill in off context')
        if arm=='off' and (path.parent/'skill').exists(): raise ValueError('Skill exported in off arm')
        calls.append({'path':str(path),'sha256':file_digest(path),'skill_mode':arm})
    return calls


def report(root):
    plan=verify_lock(root)
    rows=[]
    for definition in plan['trials']:
        folder=trial_folder(root,definition)
        terminal,error=folder/'result.json',folder/'pipeline_error.json'
        outcome=load(terminal) if terminal.exists() else load(error) if error.exists() else {}
        row=dict(definition,status=outcome.get('status','ERROR' if error.exists() else 'NOT_RUN'),
            reason=outcome.get('reason',outcome.get('error')),tokens=token_usage(folder),success=False)
        row['treatment_evidence']=treatment_evidence(folder,definition['skill'])
        dispatch=root/'dispatch'/definition['id']/'receipt.json'
        if dispatch.exists():
            row['dispatch']=load(dispatch)
            if not outcome:
                row['status']='DISPATCH_FAILED'
                row['reason']='launched process ended without pipeline terminal record; see dispatch log'
                if not row['tokens']['calls']: row['tokens']['complete']=False
        if definition['kind']=='fresh' and row['status']=='ACCEPTED':
            if load(folder/'owner_package.json')!=load(Path(plan['baseline'])/'owner_package.json'):
                raise ValueError('fresh arm changed physical/check protocol')
            row['proof']=audit_fresh(folder)
            row['success']=row['proof']['engineering_full_flow_success']
        elif definition['kind']=='fault' and terminal.exists() and (folder/'session/run_card.json').exists():
            row['proof']=audit_repair(folder,Path(plan['baseline']))
            row['success']=row['proof']['real_model_repair_succeeded']
        row['repair_attempts']=outcome.get('repair_attempts')
        row['solver_executions']=outcome.get('solver_executions')
        rows.append(row)
    summaries={}
    for kind in ('fresh','fault'):
        for arm in ('on','off'):
            selected=[r for r in rows if r['kind']==kind and r['skill']==arm]
            summaries[kind+'_'+arm]={'planned':len(selected),'successful':sum(r['success'] for r in selected),
                'not_run':sum(r['status']=='NOT_RUN' for r in selected),
                'total_tokens':sum(r['tokens']['total_tokens'] for r in selected),
                'usage_complete':all(r['tokens']['complete'] for r in selected),
                'wall_seconds':sum(r.get('dispatch',{}).get('wall_seconds',0) for r in selected)}
    result={'schema_version':'msc-completion-pilot-report-v1','summary':summaries,'trials':rows,
        'all_trials_concluded':all((root/'dispatch'/r['id']/'receipt.json').exists() for r in plan['trials']),
        'total_tokens':sum(r['tokens']['total_tokens'] for r in rows),
        'tokens_complete':all(r['tokens']['complete'] for r in rows),'scope':plan['scope'],
        'baseline_unchanged':True,'code_lock_digest':plan['code_lock']['digest']}
    path=root/('study_report_{:03d}.json'.format(len(list(root.glob('study_report_*.json')))+1))
    immutable_json(path,result)
    print(json.dumps({'report':str(path),'summary':summaries,'total_tokens':result['total_tokens']},ensure_ascii=False))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('setup','run','report'))
    parser.add_argument('--root',required=True)
    parser.add_argument('--baseline',default=str(ROOT/'output/msc_interface_repair_20260929_r01/fresh_01'))
    parser.add_argument('--group',choices=('all','fresh','fault'),default='all')
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    root=Path(args.root).resolve()
    if args.action=='setup': setup(root,Path(args.baseline).resolve())
    elif args.action=='run':
        if not args.execute: parser.error('real execution requires --execute')
        return run(root,args.group,args.workers)
    else: report(root)
    return 0


if __name__=='__main__': sys.exit(main())
