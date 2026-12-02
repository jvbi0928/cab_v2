"""Bounded author handoff and owner factual closure, never simulation acceptance."""
import json
from .contracts.scene_package import digest,file_digest,immutable_json
from .contracts.strict_io import load


def policy(workspace):
    return (workspace.authority.get('mainline_policy') or {}).get('finalization',{})


def tool_status(workspace):
    used=len(list((workspace.owner/'tools').iterdir()))
    reserve=policy(workspace).get('reserved_tool_calls',0)
    limit=workspace.limits['max_tool_calls']
    return dict(used=used,total_limit=limit,reserved_for_handoff=reserve,
        exploration_remaining=max(0,limit-reserve-used),total_remaining=max(0,limit-used))


def attach_control(workspace,result):
    """Make the impending phase/budget boundary visible on ordinary tool replies.

    Read-only inspection is useful and remains available. It must not silently
    spend the entire handoff reserve while only workflow_status exposes it.
    This is guidance inside the existing hard grant, not new authority or a
    guarantee that an uncooperative model will finish a handoff.
    """
    if not policy(workspace):return result
    status=tool_status(workspace)
    if status['total_remaining']>max(4,2*status['reserved_for_handoff']):return result
    from .workflow_state import state,begin_finalization
    if status['exploration_remaining']==0:
        begin_finalization(workspace,'tool exploration allocation exhausted; reserved handoff only')
    current=state(workspace)
    instruction=('Tool grant exhausted. Make no further tool calls. Give a factual final response with retained results and gaps; no acceptance claim.'
        if status['total_remaining']==0 else
        'Only handoff reserve remains. Avoid further inventory browsing or field-by-field inspection. Await any existing job, use already returned facts, write work/handoff.md with unverified points, and finish. Do not start new experiments.'
        if current.get('finalization_reason') else
        'Approaching the original tool ceiling. Prioritize the current essential probe and factual handoff. Group needed data queries; do not spend the final handoff allowance on optional exploration.')
    advisory=dict(owner_workflow_control=dict(tool_budget=status,finalization_reason=current.get('finalization_reason'),
        instruction=instruction,scene_accepted=False,budget_extended=False))
    return dict(result,contentItems=list(result['contentItems'])+[dict(type='inputText',text=json.dumps(advisory))])


def delivered_check(workspace,job,report_sha256):
    """Delivery, not a claim that the model understood or resolved a warning."""
    for folder in (workspace.owner/'tools').iterdir():
        try:request=load(folder/'request.json',max_bytes=512*1024).get('arguments',{})
        except (ValueError,OSError):continue
        if not isinstance(request,dict):continue
        if request.get('job')!=job or request.get('op') not in ('checks','await_job','poll'):continue
        path=folder/'result.json'
        if not path.exists():continue
        try:result=load(path,max_bytes=512*1024)
        except (ValueError,OSError):continue
        if result.get('success') is not True:continue
        for item in result.get('contentItems',[]):
            if item.get('type')!='inputText':continue
            try:value=json.loads(item['text'])
            except (TypeError,ValueError):continue
            if not isinstance(value,dict):continue
            check=value.get('checks',value)
            if isinstance(check,dict) and check.get('job')==job and check.get('report_sha256')==report_sha256:return True
    return False


def authoring_stop_reason(workspace, task,checked_target=None):
    """A settled handoff is terminal for exploration, even without a target.

    The owner may still await/check/render retained jobs. This is not a scene
    pass and does not grant another model turn or candidate submission.
    """
    turns=task.get('turns') or []
    if turns and turns[-1].get('phase')=='finalization':
        return 'reserved finalization turn settled; no further author task'
    if workspace.authority.get('mainline_policy'):
        from .workflow_state import state
        current=state(workspace)
        if current.get('finalization_reason'):return current['finalization_reason']
        if current['stage'] in ('CLOSED','BLOCKED','PAUSED'):
            return 'owner mainline '+current['stage']+'; no automatic author restart'
        # Candidate submissions and outer model tasks are separate ledgers.
        # A settled author may spend all repairs in ONE task. More outer tasks
        # cannot repair that failed target and must not silently reset its grant.
        if task.get('status')=='AGENT_TASK_COMPLETE' and checked_target is None and not workspace.running():
            from .workspace_short_run import enabled,attempts,POLICY
            if enabled(workspace):
                rows=attempts(workspace)
                exhausted=sum(r['counts_as_candidate'] for r in rows)>=1+POLICY['maximum_repairs']
                path=workspace.owner/'scene_checks'/str(current['selected_target'])/'scene_check.json'
                if exhausted and path.exists():
                    check=load(path,max_bytes=16*1024**2)
                    if (check.get('job')==current['selected_target'] and
                            check.get('status')=='BINDING_REJECTED' and
                            check.get('failure_scope')=='candidate' and
                            check.get('candidate_violation_established') is True):
                        return 'Short-run candidate/repair allowance exhausted after independently checked candidate failure; retain evidence and close without another author task.'
        if (workspace.authority['mainline_policy'].get('checked_handoff_ends_authoring') and
                task.get('status')=='AGENT_TASK_COMPLETE' and checked_target is not None and
                checked_target==current['selected_target'] and current['stage']=='PACKAGING' and
                current['active_intent'] is None and not workspace.running()):
            path=workspace.owner/'scene_checks'/checked_target/'scene_check.json'
            handoff=workspace.work/'handoff.md'
            if path.exists() and handoff.exists() and not handoff.is_symlink() and 0<handoff.stat().st_size<=64*1024:
                check=load(path,max_bytes=16*1024**2)
                if (check.get('job')==checked_target and check.get('status')=='TARGET_BINDING_VERIFIED' and
                        delivered_check(workspace,checked_target,file_digest(path))):
                    return 'Checked target report delivered and author handoff settled; preserve all diagnostic limitations and proceed to owner delivery, not another automatic review.'
    return None


def guard(workspace,arguments):
    """Reserve is inside, never in addition to, the original tool grant."""
    if not policy(workspace):return
    from .workflow_state import begin_finalization,state
    if tool_status(workspace)['exploration_remaining']==0:
        begin_finalization(workspace,'tool exploration allocation exhausted; reserved handoff only')
    current=state(workspace)
    failures=sorted((workspace.owner/'infrastructure_failures').glob('check_*.json'))
    if failures and not current.get('finalization_reason'):
        for path in failures:
            row=load(path)
            if row.get('authority_digest')!=digest(workspace.authority) or row.get('failure_scope')!='infrastructure':
                raise ValueError('owner infrastructure failure binding changed')
        begin_finalization(workspace,'Owner check-storage infrastructure unavailable; retain the completed simulation and hand off the blocker. Candidate edits cannot repair owner storage.')
        current=state(workspace)
    if current['stage']=='CLOSED':raise ValueError('task is closed; no further author operations')
    if not current.get('finalization_reason'):return
    op=arguments.get('op') if isinstance(arguments,dict) else None
    allowed=('read','json_read','tool_help','list','search','image','checks','observe','observation_query','diagnostic_capabilities','native_api',
             'poll','await_job','input_snapshot','workflow_status','workflow_return','cancel_job',
             'repository_environment','adapter_status')
    if op in allowed:return
    if op=='write' and arguments.get('path') in ('work/handoff.md','work/mainline_return.json'):return
    raise ValueError('handoff reserve: read evidence, await existing jobs, or write work/handoff.md; no new exploration')


def enforce_tool_ceiling(workspace):
    """Raised outside normal tool feedback so an exhausted handoff cannot loop."""
    from .workflow_state import enabled,state
    if not enabled(workspace):return
    value=state(workspace);ceiling=value.get('finalization_tool_ceiling')
    if ceiling is not None and len(list((workspace.owner/'tools').iterdir()))>=ceiling:
        raise ValueError('finalization tool reserve exhausted; owner must close with retained facts and unmet obligations')


def close_report(workspace,delivery_required=False,delivery=None):
    """Aggregate immutable receipts independently of the author's remaining tools.

    Report closure and agent handoff are independent. A closed incomplete report
    is not a completed autonomous task, much less proof of physical correctness.
    """
    from .workflow_state import enabled,state,record_completion
    if not enabled(workspace):return None
    report_path=workspace.owner/'scene_result.json';report=load(report_path)
    from .workspace_stop import requested
    owner_stop=requested(workspace)
    recovery=workspace.owner/'scene_recovery.json'
    if recovery.exists() and not owner_stop:
        from .workspace_scene_recovery import resolve
        report,_,_=resolve(workspace)
    current=state(workspace);target=current['selected_target']
    selected=report.get('selected_job')
    if selected and selected!=target:raise ValueError('reported target differs from owner mainline selection')
    active=workspace.running()
    from .workspace_postprocess import active as active_postprocess
    services=active_postprocess(workspace)
    check_path=workspace.owner/'scene_checks'/str(target)/'scene_check.json'
    check=load(check_path) if check_path.exists() else {}
    if check and check.get('job')!=target:raise ValueError('check job identity mismatch')
    handoff=bool(report.get('internal_task_complete'))
    delivery_status=(delivery or {}).get('status','PENDING' if delivery_required and selected else
        'UNAVAILABLE_NO_VERIFIED_TARGET' if delivery_required else 'NOT_REQUESTED')
    if owner_stop and delivery_status!='DELIVERED_UNCERTIFIED_EVIDENCE':delivery_status='CANCELLED_BY_USER'
    pending=[]
    if active:pending.append('unresolved_jobs')
    if services:pending.append('unresolved_postprocess')
    resume_required=report.get('status')=='STOPPED' and bool(report.get('postprocess_checkpoint'))
    if resume_required:pending.append('scene_postprocess_resume')
    if not handoff:pending.append('agent_handoff')
    if check.get('status')!='TARGET_BINDING_VERIFIED':pending.append('target_binding')
    if delivery_required and delivery_status!='DELIVERED_UNCERTIFIED_EVIDENCE':pending.append('playback_delivery')
    if owner_stop:
        stage='PAUSED' if active or services else 'CLOSED'
        action='Explicit user stop: settle original process/usage receipts only. No automatic model, simulation, checks or rendering; retain evidence for owner review.'
    elif active:stage='PAUSED';action='Resolve existing job receipts; do not launch duplicates.'
    elif services:
        stage='PACKAGING' if delivery_status=='PENDING' else 'PAUSED'
        action='Rejoin existing owner postprocessing; do not restart the simulation or declare delivery complete.'
    elif report.get('status')=='INFRASTRUCTURE_BLOCKED':stage='BLOCKED';action='Repair the reported infrastructure before a new authorized trial.'
    elif resume_required:stage='PAUSED';action='Resume the checkpointed owner checks and closure; do not restart the model or simulation.'
    elif delivery_status=='PENDING':stage='PACKAGING';action='Owner renders and verifies retained native states; no author exploration.'
    else:stage='CLOSED';action='Review the recorded outcome and unmet obligations; closure is not acceptance.'
    value=dict(schema_version='workspace-completion-v1',task_id=current['task_id'],
        selected_target=target,scene_result_sha256=file_digest(report_path),
        check_sha256=file_digest(check_path) if check else None,
        target_status=check.get('status','UNAVAILABLE'),diagnostic_status=check.get('diagnostic_status','UNAVAILABLE'),
        agent_handoff_complete=handoff,delivery_status=delivery_status,delivery=delivery,
        active_or_unresolved_jobs=active,active_or_unresolved_postprocess=services,unmet_obligations=pending,stage=stage,next_action=action,
        scene_accepted=False,physics_certified=False)
    if owner_stop:value['owner_stop']=owner_stop
    from .workspace_continuity import summary
    value['execution_concerns']=summary(workspace)
    if recovery.exists():value['scene_recovery_sha256']=file_digest(recovery)
    folder=workspace.owner/'completion';folder.mkdir(exist_ok=True)
    path=folder/(digest(value)+'.json')
    if not path.exists():immutable_json(path,value)
    record_completion(workspace,dict(value,report='owner/completion/'+path.name),stage)
    return value
