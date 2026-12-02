"""Task-bound auxiliary analysis without live work, native RPC, or owner access.

This is optional while one native job runs, not a reason to interrupt it. Its
receipts share ordinary job/time/tool budgets. Per-process ceilings do not imply
aggregate RSS isolation; the existing workspace resource scope is unchanged.
"""
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile
import zipfile

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from .process_receipt import run_process


def start(workspace, job, program, purpose, question, exit_condition, obligation_ids, seconds=10):
    from .workflow_state import enabled, state, _text, _append
    from .workspace_progress import job_folder
    from .agent_workspace import ROOT, inventory
    from .workflow_budget import process_identity
    if not enabled(workspace):raise ValueError('scratch analysis requires an explicit mainline')
    old=state(workspace);parent=job_folder(workspace,job);parent_spec=load(parent/'spec.json')
    if (workspace.running()!=[job] or parent_spec.get('kind')!='native' or
            old.get('finalization_reason') or old['stage']!='RUNNING' or old['active_intent'] is None or
            old['job_roles'].get(job) not in ('target','diagnostic')):
        raise ValueError('scratch analysis may only accompany the current single active native job; otherwise use a normal analysis intent')
    for name,value in [('purpose',purpose),('question',question),('exit_condition',exit_condition)]:_text(value,name)
    if (not isinstance(obligation_ids,list) or not 1<=len(obligation_ids)<=12 or
            any(not isinstance(v,str) for v in obligation_ids) or len(set(obligation_ids))!=len(obligation_ids) or
            not set(obligation_ids).issubset(old['active_intent']['obligation_ids'])):
        raise ValueError('analysis must bind obligations of the running intent, not a new goal')
    if not isinstance(program,str) or not program.strip() or len(program.encode())>65536:raise ValueError('bounded UTF-8 Python analysis program required')
    if type(seconds) is not int or not 1<=seconds<=min(30,workspace.limits['max_job_seconds']):raise ValueError('scratch analysis requires 1..30 seconds within the original job limit')
    jobs=workspace.jobs();previous=[p for p in jobs if load(p/'spec.json').get('analysis_parent')==job]
    if len(previous)>=4:raise ValueError('four bounded analyses already used for this running job; await its completion and return to the mainline')
    if len(jobs)>=workspace.limits['max_jobs']:raise ValueError('job count exhausted')
    spent=sum(load(p/'job_result.json')['charged_seconds'] if (p/'job_result.json').exists() else load(p/'spec.json')['seconds'] for p in jobs)
    if spent+seconds>workspace.limits['max_total_job_seconds']:raise ValueError('cumulative execution allowance exhausted')
    fingerprint=digest(dict(program=program,parent_spec=file_digest(parent/'spec.json')))
    if any(load(p/'spec.json')['execution_fingerprint']==fingerprint for p in previous):raise ValueError('identical scratch analysis already submitted; use its retained result')
    evidence=inventory(workspace.root/'evidence',workspace.limits)
    disk=min(8*1024**2,workspace.limits['max_work_bytes']-sum(r['bytes'] for r in evidence.values()))
    if disk<65536:raise ValueError('insufficient shared evidence allowance for scratch analysis')
    name='job_'+str(len(jobs)+1).zfill(4);folder=workspace.owner/'jobs'/name;folder.mkdir()
    (folder/'scratch').mkdir();(folder/'program.py').write_text(program)
    with zipfile.ZipFile(str(folder/'candidate_sources.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
        archive.write(str(folder/'program.py'),'analysis.py')
    binding=dict(task_id=old['task_id'],intent_id=old['active_intent']['intent_id'],role='analysis',
        obligation_ids=obligation_ids,purpose=purpose,question=question,exit_condition=exit_condition,
        related_job=job,relevance_certified=False,return_point='Original intent and running job remain unchanged; await that job after this bounded analysis.')
    spec=dict(kind='analysis',analysis_parent=job,mainline=binding,argv=['/usr/bin/python3','-B','/analysis.py'],
        seconds=seconds,authority_digest=digest(workspace.authority),input_inventory={},
        candidate_sources_sha256=file_digest(folder/'candidate_sources.zip'),program_sha256=file_digest(folder/'program.py'),
        execution_fingerprint=fingerprint,evidence_inventory=evidence,
        scratch_limits=dict(max_jobs=1,max_address_space_bytes=min(256*1024**2,workspace.limits['max_address_space_bytes']),
            max_work_bytes=disk,max_file_bytes=min(disk,workspace.limits['max_file_bytes']),max_work_files=min(128,workspace.limits['max_work_files'])))
    immutable_json(folder/'spec.json',spec)
    roles=dict(old['job_roles']);roles[name]='analysis'
    _append(workspace,dict(old,job_roles=roles),'auxiliary_analysis_registered',old)
    with (folder/'supervisor.log').open('xb') as out:
        p=subprocess.Popen([sys.executable,'-B',str(ROOT/'clothbenchagent/workspace_job.py'),str(workspace.root),name],
            cwd=str(ROOT),env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
    immutable_json(folder/'supervisor_identity.json',process_identity(p.pid) or dict(exited_before_identity=True))
    return dict(job=name,status='STARTED',role='analysis',related_job=job,mainline_unchanged=True,
        instruction='Await this bounded analysis, then the original native job. Candidate analysis is not independent acceptance evidence.')


def command(workspace,folder,spec):
    argv=['/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session']
    for path in ('/usr','/bin','/sbin','/lib','/lib64'):
        if Path(path).exists():argv+=['--ro-bind',path,path]
    argv+=['--proc','/proc','--dev','/dev','--tmpfs','/tmp','--dir','/etc',
        '--ro-bind',str(workspace.root/'source'),'/source',
        '--ro-bind',str(workspace.root/'evidence'),'/evidence',
        '--ro-bind',str(folder/'program.py'),'/analysis.py',
        '--bind',str(folder/'scratch'),'/scratch','--chdir','/scratch','--']+spec['argv']
    return argv


def run(workspace,folder,spec):
    from .agent_workspace import inventory
    from .workspace_progress import check_cancel
    if (spec['authority_digest']!=digest(workspace.authority) or
            file_digest(folder/'program.py')!=spec['program_sha256'] or
            file_digest(folder/'candidate_sources.zip')!=spec['candidate_sources_sha256']):
        raise ValueError('scratch authority or program changed')
    limits=spec['scratch_limits']
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    resource.setrlimit(resource.RLIMIT_AS,(limits['max_address_space_bytes'],)*2)
    resource.setrlimit(resource.RLIMIT_FSIZE,(limits['max_file_bytes'],)*2)
    resource.setrlimit(resource.RLIMIT_CPU,(spec['seconds']+2,)*2)
    process=folder/'process';process.mkdir()
    def monitor():
        check_cancel(workspace,folder);inventory(folder/'scratch',limits)
    status=run_process(command(workspace,folder,spec),folder/'scratch',
        {'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'},spec['seconds'],process,monitor=monitor)
    result=dict(status='COMPLETE' if status['returncode']==0 and not status['timed_out'] and not status.get('monitor_error') else 'PROCESS_FAILED',
        process=status,origin='candidate_readonly_analysis_not_native_evidence',scene_accepted=False,physics_certified=False,
        analysis_parent=spec['analysis_parent'],output_inventory=inventory(folder/'scratch',limits))
    workspace.verify()
    # The complete bounded scratch output is retained, even on program failure.
    # Publication never writes to work or to a native observation/check file.
    existing=inventory(workspace.root/'evidence',workspace.limits)
    target=workspace.root/'evidence'/('analysis_'+folder.name)
    with tempfile.TemporaryDirectory(prefix='analysis_export_',dir=str(workspace.owner)) as temporary:
        payload=Path(temporary)/'payload';shutil.copytree(str(folder/'scratch'),str(payload/'files'))
        immutable_json(payload/'manifest.json',dict(job=folder.name,spec_sha256=file_digest(folder/'spec.json'),
            result=result,scope='Candidate-authored bounded analysis only; never an independent task/physics check.'))
        exported=inventory(payload,workspace.limits)
        if sum(r['bytes'] for r in existing.values())+sum(r['bytes'] for r in exported.values())>workspace.limits['max_work_bytes'] or len(existing)+len(exported)>workspace.limits['max_work_files']:
            result['export_status']='UNAVAILABLE_SHARED_EVIDENCE_ALLOWANCE_EXHAUSTED'
        else:
            payload.rename(target);result.update(export_status='EXPORTED_CANDIDATE_ANALYSIS',report='evidence/'+target.name+'/manifest.json')
    return result
