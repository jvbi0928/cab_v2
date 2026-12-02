"""Owner-only continuation of retained checks and closure, never authoring/repair.

One immutable continuation can extend a checkpointed STOPPED outcome. The old
outcome remains authoritative history; neither model handoff nor physics pass
can be manufactured by recovering a postprocessing service.
"""
from copy import deepcopy
from pathlib import Path

from .contracts.scene_package import digest,file_digest
from .contracts.strict_io import load


RENDERABLE=('TARGET_EXECUTED_REVIEW_REQUIRED','TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED',
    'TARGET_EXECUTED_DIAGNOSTIC_EVIDENCE_INSUFFICIENT','TARGET_EXECUTED_AGENT_HANDOFF_INCOMPLETE')


def job_snapshot(workspace):
    if workspace.running():raise ValueError('unresolved jobs; no scene continuation')
    result={}
    for folder in workspace.jobs():
        paths=[folder/'spec.json',folder/'job_result.json']
        for name in ('candidate_sources.zip','native/stream_manifest.json','adapter/stream_manifest.json'):
            if (folder/name).exists():paths.append(folder/name)
        if folder.is_symlink() or any(p.is_symlink() for p in paths):raise ValueError('redirected job evidence')
        result[folder.name]={p.relative_to(folder).as_posix():file_digest(p) for p in paths}
    return result


def check_jobs(workspace):
    result=[]
    for folder in workspace.jobs():
        spec=load(folder/'spec.json')
        if spec.get('kind') in ('native','adapter_target') and (spec.get('parameter_probe') or
                (spec.get('mainline') or {}).get('role','target')=='target'):
            result.append(folder.name)
    return result


def checkpoint(workspace,requirements,job,service,delivery_required):
    from .workflow_state import enabled,state
    if job not in check_jobs(workspace):raise ValueError('checkpoint must refer to a target/probe check')
    return dict(schema_version='scene-postprocess-checkpoint-v1',kind='check',blocked_job=job,
        service_status=service['status'],requirements_digest=digest(requirements),
        authority_digest=digest(workspace.authority),jobs=job_snapshot(workspace),
        selected_target=state(workspace)['selected_target'] if enabled(workspace) else None,
        delivery_required=bool(delivery_required))


def original(workspace):
    root=workspace.root.parent
    paths=[root/'result.json',root/'requirements.json',workspace.owner/'scene_result.json']
    if any(p.is_symlink() for p in paths):raise ValueError('redirected scene outcome')
    result=load(paths[0]);req=load(paths[1]);report=load(paths[2])
    if (result.get('workspace_result_sha256')!=file_digest(paths[2]) or
            report.get('requirements_digest')!=digest(req) or result.get('status')!=report.get('status')):
        raise ValueError('scene result/requirements binding changed')
    return report,req,{str(p):file_digest(p) for p in paths}


def validate_checkpoint(workspace,report,req):
    from .workflow_state import enabled,state
    workspace.verify()
    point=report.get('postprocess_checkpoint') or {}
    if (report.get('status')!='STOPPED' or point.get('schema_version')!='scene-postprocess-checkpoint-v1' or
            point.get('kind')!='check' or point.get('service_status')=='SERVICE_COMPLETE'):
        raise ValueError('no explicit stopped check checkpoint; arbitrary failures cannot be resumed')
    if (point.get('authority_digest')!=digest(workspace.authority) or point.get('requirements_digest')!=digest(req) or
            point.get('jobs')!=job_snapshot(workspace) or point.get('blocked_job') not in check_jobs(workspace)):
        raise ValueError('scene checkpoint jobs/requirements/authority changed')
    if type(point.get('delivery_required')) is not bool:raise ValueError('checkpoint delivery policy missing')
    source=workspace.root/'source/task/requirements.json'
    if source.exists() and load(source)!=req:raise ValueError('source requirements differ from scene requirements')
    if enabled(workspace) and point['selected_target']!=state(workspace)['selected_target']:
        raise ValueError('mainline target changed since stopped checkpoint')
    return point


def target_summary(workspace,jobs,checks,handoff):
    """Shared with normal execution: latest target only; probes never replace it."""
    from .parameter_transfer import validation_status
    specs={job:load(workspace.owner/'jobs'/job/'spec.json') for job in jobs}
    probes=[checks[job] for job in jobs if specs[job].get('parameter_probe')]
    targets=[job for job in jobs if not specs[job].get('parameter_probe') and
        (specs[job].get('mainline') or {}).get('role','target')=='target']
    result=dict(status='TARGET_NOT_VERIFIED',parameter_probes=probes,
        diagnostic_jobs=[job for job in jobs if (specs[job].get('mainline') or {}).get('role')=='diagnostic'])
    if not targets:return result
    job=targets[-1];latest=checks[job]
    if latest.get('status')!='TARGET_BINDING_VERIFIED':return result
    diagnostic=latest.get('diagnostic_status','INSUFFICIENT_EVIDENCE')
    status={'REVIEW_REQUIRED':'TARGET_EXECUTED_REVIEW_REQUIRED',
        'NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS':'TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED'}.get(
            diagnostic,'TARGET_EXECUTED_DIAGNOSTIC_EVIDENCE_INSUFFICIENT')
    result.update(selected_job=job,parameter_validation=validation_status(workspace,job,latest,probes),
        status=status if handoff else 'TARGET_EXECUTED_AGENT_HANDOFF_INCOMPLETE')
    return result


def recovery_value(workspace):
    """Recompute the immutable view from evidence; no processes can start here."""
    from .workspace_scene import retained_check
    from .workspace_postprocess import published_check
    report,req,bindings=original(workspace);validate_checkpoint(workspace,report,req)
    checks={}
    for job in check_jobs(workspace):
        checks[job]=retained_check(workspace,req,job)
        path=workspace.owner/'scene_checks'/job/'scene_check.json'
        bindings[str(path)]=file_digest(path)
        if (workspace.owner/'postprocess'/('check_'+job)).exists():
            bindings.update(published_check(workspace,job,req))
    jobs=[p.name for p in workspace.jobs() if load(p/'spec.json').get('kind') in ('native','adapter_target')]
    actual=deepcopy(report)
    for key in ('selected_job','parameter_validation'):actual.pop(key,None)
    actual.update(target_summary(workspace,jobs,checks,report.get('internal_task_complete') is True))
    actual['original_stop']=dict(status=report['status'],error=actual.pop('error',None))
    # These checks occurred AFTER the author task. Do not insert them into its
    # transcript or pretend the author reviewed evidence unavailable at handoff.
    actual.update(postprocess_checks=list(checks.values()),scene_accepted=False,physics_certified=False,
        author_reviewed_recovered_checks=False)
    return dict(schema_version='workspace-scene-recovery-v1',authority_digest=digest(workspace.authority),
        bindings=bindings,report=actual,model_calls=0,simulation_restarted=False,
        scene_accepted=False,physics_certified=False)


def resolve(workspace):
    """Single, verified outcome view used by closure, delivery and rendering."""
    report,req,bindings=original(workspace)
    path=workspace.owner/'scene_recovery.json'
    if path.exists():
        if path.is_symlink():raise ValueError('redirected scene recovery')
        saved=load(path,max_bytes=16*1024**2)
        if saved!=recovery_value(workspace):raise ValueError('scene recovery evidence changed')
        report=saved['report'];bindings.update(saved['bindings']);bindings[str(path)]=file_digest(path)
    return report,req,bindings


def continue_scene(root,retry=False,wait=True,seconds=None):
    """Resume retained owner work only, with the original per-service budgets."""
    from .agent_workspace import Workspace
    from .workspace_postprocess import run,deliver,active,lease,record
    from .workspace_finalization import close_report
    from .workflow_scheduler import consume_terminal
    root=Path(root).resolve();workspace=Workspace(root/'workspace')
    report,req,_=original(workspace);point=validate_checkpoint(workspace,report,req)
    path=workspace.owner/'scene_recovery.json'
    # Separate from the author mutex: readers/progress are not blocked while
    # checks run; parallel recovery callers join the same immutable publication.
    with lease(workspace.owner/'scene_recovery.lock'):
        if not path.exists():
            for job in check_jobs(workspace):
                check=workspace.owner/'scene_checks'/job/'scene_check.json'
                service=workspace.owner/'postprocess'/('check_'+job)
                if not check.exists() or service.exists():
                    outcome=run(workspace,'check',job,req,retry=retry,wait=wait,seconds=seconds)
                    if outcome['status']!='SERVICE_COMPLETE':
                        with workspace.lock():closure=close_report(workspace,point['delivery_required'])
                        return dict(status='SCENE_RECOVERY_PENDING',service=outcome,completion=closure,
                            model_calls=0,simulation_restarted=False,scene_accepted=False)
                consume_terminal(workspace,job)
            if active(workspace):
                return dict(status='SCENE_RECOVERY_PENDING',unresolved_postprocess=active(workspace),
                    model_calls=0,simulation_restarted=False,scene_accepted=False)
            with workspace.lock():record(path,recovery_value(workspace))
        actual,_,_=resolve(workspace)
    # A recovered negative check closes a negative report; it does not trigger
    # an unrequested author retry or select an older successful simulation.
    service=None
    if point['delivery_required'] and actual['status'] in RENDERABLE:
        service=deliver(root,retry=retry,wait=wait,seconds=seconds)
        delivery=service['delivery']
    else:delivery=None
    with workspace.lock():closure=close_report(workspace,point['delivery_required'],delivery)
    pending=service is not None and service['status']!='SERVICE_COMPLETE'
    return dict(status='SCENE_RECOVERY_PENDING' if pending else 'SCENE_RECOVERY_COMPLETE',
        scene_status=actual['status'],selected_job=actual.get('selected_job'),
        recovery_report=str(path),recovery_sha256=file_digest(path),completion=closure,delivery_service=service,
        model_calls=0,simulation_restarted=False,scene_accepted=False,physics_certified=False)
