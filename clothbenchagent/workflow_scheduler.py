"""Owner-side waiting for an existing job; model idling is owned by Session."""
import fcntl
import sys
import time

from .contracts.strict_io import load
from .contracts.scene_package import immutable_json,digest,file_digest
from .codex_monitor import write
from .workspace_progress import job_folder


def publish_terminal(workspace,job):
    """Durable inbox: receipt first, then event. Recovery can recreate a lost event."""
    from .workflow_state import enabled
    if not enabled(workspace):return None
    folder=job_folder(workspace,job);receipt=folder/'job_result.json'
    if not receipt.is_file():raise ValueError('terminal event requires the existing job receipt')
    event=dict(job=job,authority_digest=digest(workspace.authority),
        receipt_sha256=file_digest(receipt),spec_sha256=file_digest(folder/'spec.json'))
    path=folder/'terminal_event.json'
    with workspace.lock():
        if path.exists():
            if load(path)!=event:raise ValueError('terminal event binding changed')
        else:immutable_json(path,event)
    return path


def consume_terminal(workspace,job):
    """One independently checked terminal event, even if no model is connected."""
    event=publish_terminal(workspace,job)
    if event is None:return None
    from .workspace_stop import requested
    stop=requested(workspace)
    if stop:
        return dict(stop,job=job,checks=None,model_calls=0,event_sha256=file_digest(event))
    folder=job_folder(workspace,job)
    with workspace.lock():
        workspace.verify()
        from .workflow_state import execution_settled
        execution_settled(workspace,job)
        saved=folder/'terminal_processed.json'
        if saved.exists():
            row=load(saved)
            if row['event_sha256']!=file_digest(event):raise ValueError('processed event changed')
            previous=row
        else:previous=None
    # Heavy postprocessing has its own durable lease. Do not hold the workspace
    # mutex while waiting: progress/read-only access must remain possible.
    started=time.monotonic()
    feedback=settled_checks(workspace,job)
    if feedback and feedback.get('service_state') not in (None,'SERVICE_COMPLETE'):
        return dict(job=job,status='CHECKS_PENDING_OR_FAILED',checks=feedback,model_calls=0,scene_accepted=False)
    if previous:return previous
    with workspace.lock():
        if saved.exists():return load(saved)
        row=dict(job=job,event_sha256=file_digest(event),status='PROCESSED',
            checks=feedback,elapsed_seconds=time.monotonic()-started,model_calls=0,
            scene_accepted=False)
        immutable_json(saved,row)
        return row


def supervise_terminal(workspace,job):
    """Called after simulation receipt publication, with a separate bounded check worker.

    A failed check service never replaces the simulation receipt. Its durable
    event is left pending and can be consumed on owner recovery.
    """
    event=publish_terminal(workspace,job)
    if event is None:return
    from .workspace_stop import requested
    if requested(workspace):return  # Receipt/event preserved; no new checker.
    from .workspace_postprocess import enabled
    if enabled(workspace):
        # The service supervisor is detached from this simulation supervisor.
        # A caller disconnect rejoins it, never starts the simulation again.
        row=consume_terminal(workspace,job)
        folder=job_folder(workspace,job);log=folder/'terminal_service';log.mkdir(exist_ok=True)
        path=log/'receipt.json'
        if not path.exists():immutable_json(path,dict(category='independent_check_service',
            completed=row['status']=='PROCESSED',event_sha256=file_digest(event),
            model_calls=0,scene_accepted=False,service=row))
        return
    from .process_receipt import run_process
    from .agent_workspace import ROOT
    folder=job_folder(workspace,job)
    log=folder/'terminal_service';log.mkdir()
    limit=(workspace.authority['mainline_policy'].get('finalization') or {}).get('independent_check_seconds',120)
    receipt=run_process([sys.executable,'-B','-m','clothbenchagent.workflow_scheduler',str(workspace.root),job],
        ROOT,{'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'},limit,log)
    immutable_json(log/'receipt.json',dict(process=receipt,category='independent_check_service',
        seconds_limit=limit,event_sha256=file_digest(event),
        completed=(folder/'terminal_processed.json').exists(),model_calls=0,scene_accepted=False))


def settled_checks(workspace, job,wait=True,retry=False):
    """Consume a terminal event, retain checks, and never pick a diagnostic as target."""
    from .workflow_state import enabled
    from .workspace_stop import requested
    stop=requested(workspace)
    if stop:return dict(stop,service_state='SERVICE_CANCELLED_USER')
    if not enabled(workspace):return None
    folder=job_folder(workspace,job)
    if not (folder/'job_result.json').exists():return None
    spec=load(folder/'spec.json');role=(spec.get('mainline') or {}).get('role')
    req_path=workspace.root/'source/task/requirements.json'
    if spec.get('kind') not in ('native','adapter_target') or role!='target' or not req_path.is_file():return None
    if spec.get('short_run'):
        from .workspace_short_run import feedback
        short=feedback(workspace,job)
        if short['status']!='SHORT_PASSED_CONTINUE_SAME_STATE':
            return dict(status='SHORT_RUN_NOT_ADMITTED',short_run=short,scene_accepted=False,physics_certified=False)
    from .workspace_scene import check_job,retained_check
    from .workspace_evidence import check_feedback
    from .workspace_postprocess import enabled,run
    if enabled(workspace):
        req=load(req_path)
        service=workspace.owner/'postprocess'/('check_'+job)
        path=workspace.owner/'scene_checks'/job/'scene_check.json'
        # Preserve checks made by an explicit legacy/direct caller. Never adopt
        # a half-created directory as a completed check.
        if path.exists() and not service.exists():
            retained_check(workspace,req,job);return check_feedback(workspace,job)
        try:outcome=run(workspace,'check',job,req,wait=wait,retry=retry)
        except OSError as exc:
            # Filesystem/permission/capacity failures are owner infrastructure,
            # not a reason to change the candidate or relaunch the simulation.
            from .contracts.atomic_publication import write_bytes
            from .contracts.strict_io import canonical
            path=workspace.owner/'infrastructure_failures'/('check_'+job+'.json')
            failure=dict(job=job,authority_digest=digest(workspace.authority),failure_scope='infrastructure',
                service='check_'+job,error=type(exc).__name__+': '+str(exc),scene_accepted=False)
            if not path.exists():write_bytes(path,canonical(failure)+b'\n')
            retained=load(path)
            if retained.get('job')!=job or retained.get('authority_digest')!=digest(workspace.authority):
                raise ValueError('retained infrastructure error binding changed')
            return dict(status='CHECK_SERVICE_UNAVAILABLE',service_state='SERVICE_STORAGE_UNAVAILABLE',
                failure_scope='infrastructure',job=job,service='check_'+job,error=failure['error'],
                scene_accepted=False,physics_certified=False,
                instruction='Owner storage requires repair. Keep the completed simulation; do not change assets/materials/drivers or restart integration. Hand off the infrastructure blocker. A bounded handoff reserve now applies.')
        if outcome['status']=='SERVICE_COMPLETE':
            retained_check(workspace,req,job)
            return dict(check_feedback(workspace,job),service_state='SERVICE_COMPLETE',service=outcome['service'])
        from .process_receipt import bounded_tail
        tail=''
        if outcome.get('attempt'):
            tail=bounded_tail(service/outcome['attempt']/'process/stderr.txt',2000)
        return dict(status='CHECK_SERVICE_UNAVAILABLE',service_state=outcome['status'],service=outcome.get('service'),
            attempt=outcome.get('attempt'),process=outcome.get('process'),error=outcome.get('error'),
            diagnostic_tail=tail,diagnostic_scope='owner service text, not physics evidence',
            scene_accepted=False,physics_certified=False,
            instruction='Retained simulation is unchanged. Use await_job to join; checks(job,retry=True) explicitly retries a settled failed check within its retained allowance. Never rerun the simulation merely to repair checking infrastructure.')
    # Concurrent supervisor/controller readers share one check publication.
    with (workspace.owner/'scene_checks.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX)
        try:
            path=workspace.owner/'scene_checks'/job/'scene_check.json';req=load(req_path)
            if path.exists():retained_check(workspace,req,job)
            else:
                start=time.monotonic()
                check_job(workspace,req,job,path.parent)
                immutable_json(path.parent/'execution_cost.json',dict(
                    elapsed_seconds=time.monotonic()-start,category='independent_check',model_calls=0))
            return check_feedback(workspace,job)
        finally:fcntl.flock(lock.fileno(),fcntl.LOCK_UN)


def await_job(workspace, job):
    folder=job_folder(workspace,job);spec=load(folder/'spec.json')
    checkpoint=folder/'wait_state.json';previous=load(checkpoint) if checkpoint.exists() else None
    started=previous['started_monotonic'] if previous else time.monotonic()
    offset=previous.get('offset',0) if previous else 0
    deadline=started+spec['seconds']+60
    iterations=previous.get('supervisor_polls',0) if previous else 0
    while True:
        remaining=max(0,deadline-time.monotonic())
        # Round the final fractional second upward: avoid a busy-spin near the
        # owner deadline. This remains bounded to one second per poll.
        row=workspace.poll(job,offset,1 if remaining>0 else 0,until='terminal')
        offset=row['next_offset'];iterations+=1
        write(checkpoint,dict(job=job,started_monotonic=started,offset=offset,
            supervisor_polls=iterations,status=row['status'],updated_monotonic=time.monotonic(),
            scope='Owner wait bookkeeping, not a model request or physics observation'))
        if row['status']!='RUNNING':break
        if time.monotonic()>=deadline:
            row=dict(row,status='WAIT_DEADLINE_UNRESOLVED',
                instruction='Existing job remains registered; do not launch a duplicate or claim simulation failure.')
            break
    if row['status']=='FINISHED':
        from .workflow_state import enabled
        if enabled(workspace):
            processed=consume_terminal(workspace,job)
            row['checks']=processed['checks']
    row['wait_scope']='Owner joined the original job; model-idle handoff is recorded separately by the session transport. Logs and costs remain retained.'
    return row


if __name__=='__main__':
    from pathlib import Path
    from .agent_workspace import Workspace
    consume_terminal(Workspace(Path(sys.argv[1])),sys.argv[2])
