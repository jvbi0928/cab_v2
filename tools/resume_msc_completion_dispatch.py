"""Explicit adoption of orphaned pilot children; never reruns started trials.

For the observed outer-controller SIGTERM only. A finished pipeline is audited
before adding a missing dispatch receipt. Unknown shell exit codes stay null.
The original frozen model/native runner and per-trial budgets are unchanged.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workflow_budget import process_identity
from tools.msc_completion_study import verify_lock,trial_folder,run_one
from tools.report_msc_from_zero import audit as audit_fresh
from tools.report_msc_reliability import audit_repair,token_usage


def prove_adoption(folder):
    recorded=load(folder/'process.json')
    launch=load(folder/'launch.json')
    if process_identity(launch['controller_pid']) is not None:
        raise ValueError('old controller PID is present; do not start a second writer')
    identity=process_identity(recorded['pid'])
    if identity is not None:
        # Original dispatch stored a timestamp, not boot/start-tick identity.
        # Bind the still-live child by kernel start time AND exact argv before
        # persisting its stronger identity. Never trust a recycled PID alone.
        boot=next(int(line.split()[1]) for line in Path('/proc/stat').read_text().splitlines() if line.startswith('btime '))
        started=boot+int(identity['start_ticks'])/os.sysconf('SC_CLK_TCK')
        if abs(started-recorded['started_at'])>3:
            raise ValueError('possible recycled child PID')
        argv=Path('/proc/{}/cmdline'.format(recorded['pid'])).read_bytes().decode().rstrip('\0').split('\0')
        if argv!=launch['argv']: raise ValueError('child command differs from original dispatch')
    return {'recorded_child':recorded,'verified_identity':identity,
        'launch_sha256':file_digest(folder/'launch.json'),'process_sha256':file_digest(folder/'process.json'),
        'observed_at':time.time(),'old_controller_absent':True,
        'action':'wait for the existing child, then audit; never launch it again'}


def adopt(root,row,baseline):
    folder=root/'dispatch'/row['id']
    adoption=folder/'adoption.json'
    if not adoption.exists(): immutable_json(adoption,prove_adoption(folder))
    evidence=load(adoption)
    if (evidence['launch_sha256']!=file_digest(folder/'launch.json') or
            evidence['process_sha256']!=file_digest(folder/'process.json')):
        raise ValueError('adoption inputs changed')
    identity=evidence['verified_identity']
    deadline=time.monotonic()+15000
    while identity is not None and process_identity(identity['pid'])==identity:
        # A zombie has ended but has not yet been reaped by its adopter.
        fields=Path('/proc/{}/stat'.format(identity['pid'])).read_text().rsplit(')',1)[1].split()
        if fields[0]=='Z': break
        if time.monotonic()>=deadline: raise RuntimeError('adopted child unresolved; retain budget and stop')
        time.sleep(2)
    trial=trial_folder(root,row)
    terminal=trial/'result.json'
    if not terminal.exists():
        terminal=trial/'pipeline_error.json'
    if not terminal.exists(): raise ValueError('stopped child lacks terminal evidence; no invented receipt')
    result=load(terminal)
    proof=None
    if result.get('status')=='ACCEPTED':
        proof=audit_fresh(trial) if row['kind']=='fresh' else audit_repair(trial,baseline)
        success=proof['engineering_full_flow_success'] if row['kind']=='fresh' else proof['real_model_repair_succeeded']
        if not success: raise ValueError('accepted terminal did not survive independent audit')
    usage=token_usage(trial)
    observed=time.time()
    receipt={'id':row['id'],'returncode':None,'shell_exit_code_observed':False,
        'wall_seconds':max(0,observed-evidence['recorded_child']['started_at']),
        'time_basis':'conservative launch-to-observed-stopped upper bound, includes adoption delay; not precise process duration',
        'log_sha256':file_digest(folder/'stdout.log'),'finished_at':observed,
        'reconciled':True,'pipeline_terminal':str(terminal),'pipeline_terminal_sha256':file_digest(terminal),
        'pipeline_status':result.get('status','ERROR'),'audit_success':bool(proof),
        'tokens':usage,'extra_model_calls':0,'extra_solver_executions':0,
        'adoption_sha256':file_digest(adoption)}
    immutable_json(folder/'receipt.json',receipt)
    print(json.dumps({'adopted':row['id'],'pipeline_status':receipt['pipeline_status'],
        'shell_returncode':None,'extra_model_calls':0,'extra_solver_executions':0}),flush=True)
    return receipt


def run(root):
    plan=verify_lock(root)
    config=root/'fresh_on_01/construction_provider/codex_config.json'
    proxies=load(config)['proxy_environment']
    allowed={'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY','http_proxy','https_proxy','all_proxy','no_proxy'}
    if set(proxies)-allowed: raise ValueError('unexpected inherited environment')
    os.environ.update(proxies)
    with (root/'adopting_controller.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        amendment=root/'dispatch_recovery.json'
        if not amendment.exists():
            immutable_json(amendment,{'scope':'outer controller loss, no trial restart or budget reset',
                'observed_controller_exit':143,'cause':'SIGTERM reported by exec; sender/cause unknown',
                'recovery_script_sha256':file_digest(__file__),'proxy_source_sha256':file_digest(config),
                'unchanged':['model','Skill','checker','trial definitions','budget limits','original execution runner'],
                'concurrency':2,'shell_exit_code_policy':'orphan exit code remains unknown, never inferred from ACCEPTED'})
        def execute(row):
            folder=root/'dispatch'/row['id']
            if folder.exists() and not (folder/'receipt.json').exists():
                return adopt(root,row,Path(plan['baseline']))
            return run_one(root,row)
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(execute,plan['trials']))
        print(json.dumps({'all_dispatched':len(results),'adopted':sum(bool(r.get('reconciled')) for r in results)}),flush=True)
    return 0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True)
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute: parser.error('explicit --execute required to continue the unchanged trial plan')
    sys.exit(run(Path(args.root).resolve()))
