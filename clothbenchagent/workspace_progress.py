"""Bounded live progress and owner-supervised cancellation, never acceptance."""
import re
import time
from .contracts.scene_package import digest,immutable_json,file_digest
from .contracts.strict_io import load


def job_folder(workspace,job):
    from .agent_workspace import safe_path
    if not isinstance(job,str) or not re.fullmatch(r'job_[0-9]{4,}',job):raise ValueError('known workspace job required')
    folder=safe_path(workspace.owner/'jobs',job)
    if not (folder/'spec.json').is_file():raise ValueError('missing job specification')
    return folder


def progress(workspace,job):
    folder=job_folder(workspace,job)
    if load(folder/'spec.json').get('kind')=='adapter_target':
        p=folder/'adapter/progress.json'
        if not p.exists():return dict(status='UNAVAILABLE',inner_iteration_metrics='unavailable',physics_verdict=None)
        row=load(p,max_bytes=8192)
        if (row.get('identity',{}).get('authority_digest')!=digest(workspace.authority) or
                row['identity'].get('spec_sha256')!=file_digest(folder/'spec.json')):
            raise ValueError('adapter progress identity mismatch')
        row=dict(row);row.pop('identity')
        row.update(seconds_since_update=max(0,time.monotonic()-row['updated_monotonic']),physics_verdict=None,
            scope='Last retained adapter native readback, not a claim that the current unfinished step has converged.',
            inner_iteration_metrics='unavailable while inside an unfinished native call',
            next_action_hint='Await the original job. No new response or slow wall time alone is not evidence of a stopped solver.')
        return row
    p=folder/'native/progress.json'
    if not p.exists():return dict(status='UNAVAILABLE',inner_iteration_metrics='unavailable',physics_verdict=None)
    row=load(p,max_bytes=8192);cfg=load(folder/'native_config.json')
    if row.get('identity')!=cfg['identity']:raise ValueError('native progress identity mismatch')
    if cfg['identity']['workspace_authority_digest']!=digest(workspace.authority):raise ValueError('progress belongs to another workspace')
    row=dict(row);row.pop('identity')
    now=time.monotonic()
    row['seconds_since_update']=max(0,now-row['updated_monotonic'])
    row['active_call_seconds']=max(0,now-row['call_started_monotonic']) if row['phase']=='REQUESTED' else 0
    row['scope']='trusted worker call/step progress; not convergence, not physical failure or success'
    row['inner_iteration_metrics']='unavailable; native log tail is diagnostic text, not a measured residual'
    row['solver_activity_scope']='Call progress only; use completed-state solver_activity for native counter/iterations. Process liveness or output frames do not prove integration.'
    if row['phase']=='SHORT_CHECK_WAIT':
        row['waiting_reason']='Declared short-run independent check; expected wall-clock pause, no physical time advancement'
        row['next_action_hint']='Await the existing independent check; do not cancel or restart the solver merely because this barrier is waiting.'
        return row
    row['next_action_hint']='If progress is unexpected, inspect evidence and decide whether to cancel_job; elapsed time alone is not a physics error.'
    return row


def request_cancel(workspace,job,reason,category=None,evidence=None):
    from .workspace_decisions import bounded_text
    reason=bounded_text(reason,'cancellation reason',2000);folder=job_folder(workspace,job)
    if (folder/'job_result.json').exists():return dict(job=job,status='ALREADY_TERMINAL',cancelled=False)
    # Resource ceilings and user stops are owner decisions, never categories
    # that a model can impersonate. Slow progress alone is not a stop policy.
    from .workflow_state import enabled
    references=[]
    if enabled(workspace):
        if category not in ('input_mismatch','execution_error'):
            raise ValueError('cancellation requires input_mismatch or execution_error; slowness alone is not evidence')
        if not isinstance(evidence,list) or not 1<=len(evidence)<=8:
            raise ValueError('cancellation requires 1..8 immutable source/evidence references')
        for ref in evidence:
            if not isinstance(ref,dict) or set(ref)!={'path','sha256'}:raise ValueError('cancellation evidence needs path and sha256')
            path=workspace.file(ref['path'])
            if path.relative_to(workspace.root).parts[0] not in ('source','evidence') or not path.is_file():
                raise ValueError('cancellation cannot cite mutable work or arbitrary host files')
            if file_digest(path)!=ref['sha256']:raise ValueError('cancellation evidence digest changed')
            references.append(dict(ref))
    from .workspace_continuity import protects,retain_concern
    if protects(workspace,folder):
        return retain_concern(workspace,folder,reason,category,references)
    p=folder/'cancel_request.json'
    if p.exists():
        prior=load(p)
        if enabled(workspace) and (prior['reason'],prior.get('category'),prior.get('evidence',[]))!=(reason,category,references):
            raise ValueError('cancellation already requested; cannot replace its reason or evidence')
    else:immutable_json(p,dict(job=job,authority_digest=digest(workspace.authority),reason=reason,
        category=category,evidence=references,justification_certified=False,
        completed_scope=progress(workspace,job),can_finish_normally='unknown',
        requested_by='internal_agent',requested_monotonic=time.monotonic(),scope='cancel only this supervised job; retain all evidence'))
    return dict(job=job,status='CANCELLATION_REQUESTED_NOT_YET_TERMINAL',cancelled=False,
        instruction='Await the existing terminal receipt; do not launch another job while outcome is unresolved.')


def check_cancel(workspace,folder):
    from .workspace_stop import monitor
    monitor(workspace)
    p=folder/'cancel_request.json'
    if p.exists():
        row=load(p,max_bytes=32768)
        if row['job']!=folder.name or row['authority_digest']!=digest(workspace.authority):raise ValueError('invalid cancellation binding')
        from .process_receipt import SupervisedStop
        raise SupervisedStop('AGENT_REQUESTED_CANCEL: '+row['reason'],'agent_requested_cancellation')
