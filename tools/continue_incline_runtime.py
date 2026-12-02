"""Preserve the failed model candidate; version the owner runtime, not physics.

No new model answer is substituted. Subsequent genuine config repair, if needed,
uses the remaining original budget. Runtime bootstrap is never called model repair.
"""
import argparse
import copy
import datetime
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.cipc_runtime_profile import configure
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_verifier.session import SceneSession
from tools.continue_shell_expansion import verify_batch,verify_old_ledgers,settled_rows,continuation_manifest,COPIED
from tools.archive_shell_expansion_sources import archive,verify_retained_plan
from tools.report_shell_expansion import audit_case,audit_scene,require
from tools.report_msc_reliability import token_usage
from tools.test_msc_real_model_reliability import inventory,relocate
from tools.audit_cipc_shell_trial import terminal_proposal
from tools.run_msc_from_zero import provider
from tools.run_cipc_gallery_pilot import construction_access,construction_docs

CASE='incline_slide'


def manifest():
    result=continuation_manifest()
    result['tools/continue_incline_runtime.py']=file_digest(__file__)
    for path in sorted((ROOT/'clothbenchagent').rglob('*.json')):
        result[path.relative_to(ROOT).as_posix()]=file_digest(path)
    return result


def carry_limits(old,root,runtime_failures=()):
    prior=load(old/'result.json'); authority=load(old/'authority.json')
    original=load(Path(authority['continuation_origin'])/'result.json')
    require(prior['status']=='ERROR' and prior['solver_executions']==1 and prior['repair_attempts']==0,
            'only the retained zero-step driver import failure is authorized')
    card=load(old/'construction/scene_run/run_card.json')
    require(card['repair_attempts']==0 and card['solver_executions']==1,'previous native work changed')
    totals=prior['execution_budget']['totals']; limits=copy.deepcopy(authority['execution_budget']['limits'])
    for key in limits:
        if key!='tokens': limits[key]-=math.ceil(totals[key]) if key=='active_seconds' else totals[key]
    original_budgets=load(old/'frozen_instance.json')['budgets']
    extra_solver_seconds=0.
    for failed in runtime_failures:
        previous=Path(failed); old_plan=verify_retained_plan(previous)
        require(old_plan['schema_version']=='shell-runtime-continuation-v1' and old_plan['prior_case']==str(old),
                'runtime failure belongs to another workflow')
        r=load(previous/'runs'/CASE/'result.json')
        require(r['status']=='ERROR' and r['agent_calls']==r['repair_attempts']==0 and r['solver_executions']==1,
                'only pre-physics owner runtime failures can be carried by this revision')
        path=previous/'runs'/CASE
        for name,key in (('execution_budget','work'),('proposal_budget','calls')):
            rows=settled_rows(path/name)
            require(rows==r[name][key],'runtime failure ledger changed')
            require({k:sum(row['charged'][k] for row in rows) for k in r[name]['totals']}==r[name]['totals'],
                    'runtime failure totals differ from durable work')
        require(r['proposal_budget']['totals']['tokens']==0,'runtime failure incurred unexpected model costs')
        records=list((path/'session/execution_records').glob('*.json'))
        require(len(records)==1,'runtime failure must contain exactly one loaded attempt')
        record=load(records[0]); output=Path(record['output_dir'])
        require(record['stage']=='loaded' and record.get('python_readiness',{}).get('status')=='ERROR' and
                record['returncode']!=0 and not (output/'child_result.json').exists() and
                r['solver_seconds']==record['wall_seconds'] and r['execution_budget']['totals']['solver_runs']==1,
                'runtime revision cannot hide physics work or change its costs')
        for key,spent in r['execution_budget']['totals'].items():
            if key!='tokens': limits[key]-=math.ceil(spent) if key=='active_seconds' else spent
        extra_solver_seconds+=r['solver_seconds']
    # Conservative combined leaf time ceiling also enforces remaining solver
    # seconds, without mutating the frozen task or pretending old work was free.
    limits['active_seconds']=min(limits['active_seconds'],math.floor(original_budgets['max_solver_seconds']-prior['solver_seconds']-extra_solver_seconds))
    campaign=copy.deepcopy(authority['campaign']); spent=prior['proposal_budget']['totals']
    campaign['limits']['max_calls']=min(campaign['limits']['max_calls']-spent['calls'],
        original_budgets['max_agent_calls']-original['agent_calls']-prior['agent_calls'])
    campaign['limits']['max_seconds']=min(math.floor(campaign['limits']['max_seconds']-spent['seconds']),
        math.floor(original_budgets['max_agent_seconds']-original['agent_seconds']-prior['agent_seconds']))
    limits['proposal_calls']=min(limits['proposal_calls'],campaign['limits']['max_calls'])
    require(all(v>=0 for v in limits.values()) and campaign['limits']['max_calls']>0 and
            campaign['limits']['max_seconds']>0 and limits['active_seconds']>0 and limits['solver_runs']>0,
            'no remaining authorized budget')
    total={'schema_version':'execution-budget-v1','root':str(root/'execution_budget'),
           'task_id':CASE+'_runtime','token_mode':'observe_only','limits':limits}
    campaign.update(root=str(root/'proposal_budget'),campaign_id=CASE+'_runtime',execution_budget=total,token_mode='observe_only')
    return total,campaign


def expected_candidate(old,root,total,plan,registered=None):
    candidate=copy.deepcopy(load(old/'construction/construction_record.json')['candidate'])
    files=copy.deepcopy(candidate['input_files'])
    if registered is None:
        policy=configure(load(old/'construction_policy.json'),Path(plan['repository']),Path(plan['build_directory']))
        files.update(policy['dependencies']); runtime=policy['plan']['python_runtime']
    else:
        # Re-auditing an older revision must not regenerate its registration
        # with today's helper. Bind extra sources to THAT frozen source manifest.
        for key,value in registered['input_files'].items():
            if key in files: continue
            if key=='runtime_sandbox':
                require(Path(value['path'])==Path('/usr/bin/bwrap').resolve() and file_digest(value['path'])==value['sha256'],
                        'runtime sandbox changed')
            else:
                relative=Path(value['path']).relative_to(ROOT).as_posix()
                require(value['category']=='source' and plan['source_files'].get(relative)==value['sha256'],
                        'runtime dependency not in frozen source manifest')
            files[key]=value
        runtime=registered['plan']['python_runtime']
    for key in ('config','driver'):
        previous=files[key]['path']; destination=str(root/'candidate'/Path(previous).name)
        for document in ('mapping','capabilities'):
            candidate[document]=relocate(candidate[document],previous,destination)
            candidate[document]=relocate(candidate[document],Path(previous).relative_to(ROOT).as_posix(),Path(destination).relative_to(ROOT).as_posix())
        candidate['plan']=relocate(candidate['plan'],previous,destination)
        candidate['plan']=relocate(candidate['plan'],str(Path(previous).parent),str(root/'candidate'))
        files[key]=dict(files[key],path=destination)
    candidate.update(input_files=files)
    candidate['plan']['execution_budget']=total
    candidate['plan']['python_runtime']=runtime
    return candidate


def verify(root,executing=False):
    plan=verify_retained_plan(root)
    require(plan['schema_version']=='shell-runtime-continuation-v1' and plan['user_message']=='可以' and
            plan['environment_bootstrap_is_model_repair'] is False,'wrong runtime continuation authority')
    old=Path(plan['prior_case']); previous=old.parents[1]
    verify_batch(previous)
    require(file_digest(previous/'batch_plan.json')==plan['prior_plan_sha256'] and inventory(old)==plan['prior_inventory'],
            'prior failure/candidate/cost evidence changed')
    if executing: require(plan['source_files']==manifest(),'runtime continuation code changed after freeze')
    prior=load(old/'result.json');verify_old_ledgers(old,prior)
    case=root/'runs'/CASE
    prior_runtime=plan.get('prior_runtime_failures',{})
    for path,history in prior_runtime.items():
        previous=Path(path)
        require(file_digest(previous/'batch_plan.json')==history['plan_sha256'] and
                inventory(previous/'runs'/CASE)==history['inventory'],'previous runtime failure changed')
    total,campaign=carry_limits(old,case,list(prior_runtime))
    require(total==plan['execution_budget'] and campaign==plan['campaign'],'remaining cost limits changed')
    for name in COPIED:
        require(file_digest(case/name)==file_digest(old/name),'frozen task or original asset evidence changed')
    registered=load(case/'candidate_origin.json')['candidate']
    candidate=expected_candidate(old,case,total,plan,None if executing else registered)
    require(registered==candidate,'candidate migration exceeded relocation/runtime scope')
    return plan


def prepare(root,prior_batch,runtime_failures=()):
    require(not root.exists() and root==root.resolve(),'new nonredirected runtime revision root required')
    root.relative_to(ROOT);prior_plan=verify_batch(prior_batch)
    old=prior_batch/'runs'/CASE;proof=audit_case(prior_batch,CASE)
    require(proof['status']=='ERROR' and not proof['success'] and proof['authorship']['verified'], 'audited failed model candidate required')
    execution=proof['executions'][0]; record=load(execution['record_path']); output=Path(record['output_dir'])
    require(record['stage']=='loaded' and record['returncode']==1 and not record['timed_out'] and
            (output/'stderr.txt').read_text().strip().endswith("ModuleNotFoundError: No module named 'clothbenchagent'") and
            not (output/'child_result.json').exists(),'not the authorized module-import startup failure')
    require(shutil.disk_usage(ROOT).free>=5*1024**3,'insufficient disk reserve')
    require(len(set(runtime_failures))==len(runtime_failures),'duplicate failure debit')
    # Require the chain's previously declared failures too; no skipped charges.
    for previous in runtime_failures:
        declared=load(Path(previous)/'batch_plan.json').get('prior_runtime_failures',{})
        require(set(declared).issubset(set(map(str,runtime_failures))),'runtime failure history cannot be skipped')
    case=root/'runs'/CASE;total,campaign=carry_limits(old,case,runtime_failures)
    plan={'schema_version':'shell-runtime-continuation-v1','root':str(root),'cases':[CASE],
        'prior_case':str(old),'prior_plan_sha256':file_digest(prior_batch/'batch_plan.json'),'prior_inventory':inventory(old),
        'prior_audit':proof,'source_files':manifest(),'protocol_files':{},'repository':prior_plan['repository'],
        'build_directory':prior_plan['build_directory'],'binary_sha256':prior_plan['binary_sha256'],
        'execution_budget':total,'campaign':campaign,'user_message':'可以','skill_mode':'off','token_mode':'observe_only',
        'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'environment_bootstrap_is_model_repair':False,'scope':'Owner runtime correction; original model candidate bytes, original physics and cumulative costs retained.'}
    plan['prior_runtime_failures']={str(p):{'plan_sha256':file_digest(Path(p)/'batch_plan.json'),
        'inventory':inventory(Path(p)/'runs'/CASE)} for p in runtime_failures}
    (case/'candidate').mkdir(parents=True)
    for name in COPIED:
        shutil.copyfile(str(old/name),str(case/name)); plan['protocol_files'][str((case/name).relative_to(root))]=file_digest(case/name)
    original=load(old/'construction/construction_record.json')['candidate']
    for key in ('config','driver'):
        source=Path(original['input_files'][key]['path'])
        shutil.copyfile(str(source),str(case/'candidate'/source.name))
    candidate=expected_candidate(old,case,total,plan)
    immutable_json(case/'candidate_origin.json',{'candidate':candidate,'original_record':str(old/'construction/construction_record.json'),
        'original_record_sha256':file_digest(old/'construction/construction_record.json'),
        'initial_files':{k:file_digest(candidate['input_files'][k]['path']) for k in ('config','driver')},
        'model_candidate_reused':True,'new_model_construction_calls':0,'owner_change':'runtime registration and candidate output relocation only'})
    plan['protocol_files'][str((case/'candidate_origin.json').relative_to(root))]=file_digest(case/'candidate_origin.json')
    immutable_json(root/'batch_plan.json',plan);archive(root);verify(root,executing=True)
    return plan


def verify_candidate(root,old,scene,raw):
    origin=load(root/'candidate_origin.json'); candidate=origin['candidate']
    original=load(old/'construction/construction_record.json')['candidate']
    texts={k:Path(original['input_files'][k]['path']).read_text() for k in ('config','driver')}
    require(all(file_digest(original['input_files'][k]['path'])==origin['initial_files'][k] for k in texts), 'reused model candidate changed')
    applied=0
    for path in sorted((scene/'events').glob('*.json')):
        event=load(path)
        if event['event']=='repair_attempt_started':require(event['details']['proposal'] in raw,'repair was not authored by model')
        if event['event']!='repair_applied':continue
        patch=load(scene/'repairs'/('attempt_'+str(event['details']['attempt_id'])+'.json'))
        require(patch['proposal_digest'] in {digest(p) for p in raw},'applied repair lacks original model response')
        for change in patch['changes']:
            key=change['file_id']
            require(key=='config' and change['path']==candidate['input_files'][key]['path'] and change['before']==texts[key],
                    'repair changed outside registered config chain')
            texts[key]=change['after']
        applied+=1
    require(all(Path(candidate['input_files'][k]['path']).read_bytes()==v.encode() for k,v in texts.items()),
            'candidate changed outside original model response and applied patches')
    require(load(scene/'mapping_plan.json')==candidate['mapping'] and load(scene/'capabilities.json')==candidate['capabilities'],
            'mapping/capabilities changed beyond recorded path relocation')
    return {'verified':True,'applied_model_patches':applied,'retained_model_construction':True,'owner_runtime_fix_not_model_repair':True}


def audit(root):
    plan=verify(root);case=root/'runs'/CASE;old=Path(plan['prior_case']);result=load(case/'result.json')
    usage=token_usage(case)
    require(usage['total_tokens']==result['proposal_budget']['totals']['tokens']==result['execution_budget']['totals']['tokens'], 'new cost ledgers differ')
    require(len(usage['calls'])==result['proposal_budget']['totals']['calls'],'new model call count differs')
    usage['exact_total_tokens']=usage['total_tokens'] if usage['complete'] else None
    scene=case/'session';raw=[terminal_proposal(p.parent)[0] for p in case.glob('*_ledger/call_*/output/proposal.json')]
    authorship=verify_candidate(case,old,scene,raw)
    produced=load(Path(load(old/'result.json')['production_root'])/'production_result.json')
    row={'case_id':CASE,'status':result['status'],'reason':result['reason'],'tokens':usage,'success':False,
         'solver_executions':result['solver_executions'],'formal_ready':False,'new_assets_generated':0,
         'runtime_change_is_model_repair':False,'execution_totals':result['execution_budget']['totals']}
    row=audit_scene(root,case,scene,row,produced,raw,[],authorship)
    previous=plan['prior_audit']['cumulative_usage']
    row['cumulative_usage']={'observed_total_tokens':previous['observed_total_tokens']+usage['total_tokens'],
        'accounted_tokens':previous['accounted_tokens']+result['execution_budget']['totals']['tokens'],
        'exact_total_tokens':None,'usage_complete':False,'prior_model_calls':previous['prior_calls']+previous['new_calls'],
        'new_model_calls':len(usage['calls'])}
    value={'schema_version':'shell-expansion-audit-v1','batch_plan_sha256':file_digest(root/'batch_plan.json'),
        'cases':[row],'all_cases_successful':row['success'],'total_tokens':usage['total_tokens'],
        'usage_complete':usage['complete'],'scope':plan['scope']}
    immutable_json(root/'expansion_audit.json',value)
    print(json.dumps({'success':row['success'],'status':row['status'],'new_tokens':usage['total_tokens']}),flush=True)
    return value


def run(root):
    plan=verify(root,executing=True);case=root/'runs'/CASE
    require(not (case/'session').exists() and not (case/'result.json').exists(),'runtime revision already attempted; no implicit retry')
    instance=load(case/'frozen_instance.json');candidate=load(case/'candidate_origin.json')['candidate']
    model=provider(case,'repair',instance['instance_digest'],plan['campaign'],construction_access(),construction_docs(case))
    owner=SceneSession(case/'session',instance,candidate['input_files'],candidate['mapping'],candidate['capabilities'],
        candidate['plan'],ROOT,skill_mode='off')
    result=owner.run(model)
    summary={k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds','solver_executions','solver_seconds','repair_attempts')}
    summary.update(proposal_budget=model.summary(),execution_budget=ExecutionBudget(plan['execution_budget']).summary(),
        original_model_candidate_retained=True,owner_runtime_fix_not_model_repair=True)
    immutable_json(case/'result.json',summary);verify(root,executing=True)
    return audit(root)['all_cases_successful']


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('validate','prepare','run','audit'))
    p.add_argument('--root');p.add_argument('--prior-batch');p.add_argument('--prior-runtime',action='append',default=[])
    p.add_argument('--execute',action='store_true');args=p.parse_args()
    if args.action=='validate':
        folder=ROOT/'output/python_runtime_validation_20261104'
        index=len(list(folder.glob('isolation_*.xml')))+1
        return subprocess.call([sys.executable,'-B','-m','pytest','-q','tests/test_python_runtime.py','--tb=short',
            '--junitxml='+str(folder/('isolation_%03d.xml'%index))],cwd=str(ROOT),env=dict(os.environ,CBA_RUN_ISOLATION_TESTS='1'))
    if not args.root:p.error('--root required')
    root=Path(args.root).absolute()
    if args.action=='prepare':
        if not args.prior_batch:p.error('--prior-batch required')
        prepare(root,Path(args.prior_batch).absolute(),[Path(p).absolute() for p in args.prior_runtime]);return 0
    if args.action=='audit':return 0 if audit(root)['all_cases_successful'] else 1
    if not args.execute:p.error('--execute required for native work and any model repair')
    return 0 if run(root) else 1


if __name__=='__main__':sys.exit(main())
