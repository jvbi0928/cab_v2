"""Durable exploratory job supervisor; never runs model code in the owner."""
import os
from pathlib import Path
import resource
import stat
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import Workspace,inventory
from clothbenchagent.contracts.scene_package import digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.process_receipt import run_process


def sandbox_command(workspace,spec,work_readonly=False,input_root=None):
    # Installed bubblewrap predates --clearenv. run_process supplies an exact
    # clean environment; do not fall back to inheriting the host environment.
    command=['/usr/bin/bwrap','--unshare-all','--die-with-parent','--new-session']
    for path in ('/usr','/bin','/sbin','/lib','/lib64'):
        if Path(path).exists():command+=['--ro-bind',path,path]
    command+=['--proc','/proc','--dev','/dev','--tmpfs','/tmp','--dir','/etc',
        '--ro-bind',str(workspace.root/'source'),'/source','--ro-bind' if work_readonly else '--bind',str(input_root or workspace.work),'/work',
        '--chdir','/work','--setenv','PATH','/usr/bin:/bin','--setenv','LANG','C.UTF-8',
        '--setenv','PYTHONDONTWRITEBYTECODE','1','--']+spec['argv']
    if (workspace.root/'evidence').is_dir():
        command[1:1]=['--ro-bind',str(workspace.root/'evidence'),'/evidence']
    return command


def check_work_limits(workspace,extra=None):
    total=count=0
    for root in [workspace.work]+([extra] if extra is not None else []):
        for folder,dirs,files in os.walk(str(root),followlinks=False):
            for name in dirs+files:
                try:s=(Path(folder)/name).lstat()
                except FileNotFoundError:continue
                if not (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)):raise ValueError('special or redirected candidate file')
                if stat.S_ISREG(s.st_mode):
                    total+=s.st_size;count+=1
                    if s.st_size>workspace.limits['max_file_bytes'] or total>workspace.limits['max_work_bytes'] or count>workspace.limits['max_work_files']:
                        raise ValueError('workspace polling resource limit exceeded')


def main(root,job):
    workspace=Workspace(root);folder=workspace.owner/'jobs'/job
    # Only the owner launches this module with a journal-generated directory.
    if folder.resolve().parent!=workspace.owner/'jobs' or folder.is_symlink():raise ValueError('invalid job path')
    spec=load(folder/'spec.json');start=time.monotonic();result=None
    def monitor():
        from clothbenchagent.workspace_progress import check_cancel
        check_cancel(workspace,folder);check_work_limits(workspace)
    try:
        from clothbenchagent.workspace_stop import guard
        guard(workspace)
        workspace.verify()
        if spec.get('kind')=='analysis':
            from clothbenchagent.workspace_scratch import run
            result=run(workspace,folder,spec)
            return
        if spec['authority_digest']!=digest(workspace.authority) or inventory(workspace.work,workspace.limits)!=spec['input_inventory']:
            raise ValueError('job authority or candidate changed before execution')
        if spec.get('kind')=='native':
            from clothbenchagent.native_workspace import run
            result=run(workspace,folder,spec)
            return
        if spec.get('kind')=='native_exploratory':
            from clothbenchagent.native_workspace import run_exploratory
            result=run_exploratory(workspace,folder,spec)
            return
        if spec.get('kind')=='repository_experiment':
            from clothbenchagent.repository_environment import run
            result=run(workspace,folder,spec)
            return
        if spec.get('kind') in ('adapter_probe','adapter_target'):
            from clothbenchagent.repository_adapter_runtime import run
            result=run(workspace,folder,spec)
            return
        limits=workspace.limits
        resource.setrlimit(resource.RLIMIT_CORE,(0,0))
        # The supervisor and sandbox descendants inherit these per-process
        # ceilings. They are NOT cgroup RSS or aggregate process-tree quotas.
        resource.setrlimit(resource.RLIMIT_AS,(limits['max_address_space_bytes'],)*2)
        resource.setrlimit(resource.RLIMIT_FSIZE,(limits['max_file_bytes'],)*2)
        resource.setrlimit(resource.RLIMIT_CPU,(spec['seconds']+10,)*2)
        if spec.get('kind')=='component':
            # Components have their own fixed worker, not candidate argv.
            from clothbenchagent.workspace_components import run
            result=run(workspace,folder,spec)
            workspace.verify()
            return
        command=sandbox_command(workspace,spec);process=folder/'process';process.mkdir()
        status=run_process(command,workspace.work,{'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},spec['seconds'],process,
            monitor=monitor)
        after=inventory(workspace.work,workspace.limits)
        workspace.verify()
        result=dict(status='COMPLETE' if status['returncode']==0 and not status['timed_out'] and not status.get('monitor_error') else 'PROCESS_FAILED',
            process=status,output_inventory=after,scene_accepted=False,origin='exploratory_candidate_process')
    except Exception as exc:
        from clothbenchagent.local_ipc import InfrastructureUnavailable
        result=dict(status='SUPERVISOR_ERROR',error=type(exc).__name__+': '+str(exc),scene_accepted=False)
        if isinstance(exc,InfrastructureUnavailable):
            started=(folder/'process/process_invocation.json').exists()
            result.update(failure_scope='infrastructure',infrastructure_code=exc.code,
                infrastructure_errno=exc.os_errno,
                candidate_execution_started=True if started else False if exc.before_execution else None,
                retry_rule='Owner may recover eligible pre-candidate startup faults within the frozen same-job policy. A terminal infrastructure failure is not permission to repair/replay the scene driver.')
    finally:
        if result is None:result=dict(status='SUPERVISOR_INTERRUPTED',scene_accepted=False)
        from clothbenchagent.workspace_stop import requested
        owner_stop=requested(workspace)
        if owner_stop:
            result['owner_stop']=owner_stop
            if result.get('status')!='COMPLETE':
                result.update(status='CANCELLED',failure_scope='explicit_user_stop')
        recovery=folder/'native_startup_recovery/summary.json'
        if recovery.exists():result['startup_recovery']=load(recovery)
        if (folder/'cancel_request.json').exists():
            result['cancellation_request']=load(folder/'cancel_request.json')
            # Cancellation is a procedural outcome, not a physical failure.
            if result.get('status')!='COMPLETE' and not owner_stop:
                result.update(status='CANCELLED',failure_scope='agent_requested_cancellation')
        result['charged_seconds']=time.monotonic()-start if result.get('process') else spec['seconds']
        result['supervisor_elapsed_seconds']=time.monotonic()-start
        result['charged_seconds_basis']='measured_supervisor_wall' if result.get('process') else 'conservative_job_reservation_not_measured_runtime'
        immutable_json(folder/'job_result.json',result)
        # The model may already have disconnected or exhausted its tools.
        # Native completion itself schedules checks; it is not a physics pass.
        if workspace.authority.get('mainline_policy'):
            try:
                from clothbenchagent.workflow_scheduler import supervise_terminal
                supervise_terminal(workspace,job)
            except Exception as exc:
                immutable_json(folder/'terminal_service_error.json',dict(
                    error=type(exc).__name__+': '+str(exc),job=job,
                    scope='check/finalization infrastructure only; original job result unchanged',scene_accepted=False))


if __name__=='__main__':main(sys.argv[1],sys.argv[2])
