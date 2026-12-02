"""Owner short-prefix admission, immutable candidate freeze and shared repairs.

The candidate submits ONE complete driver. A trusted worker pauses at the
declared prefix; an independent owner check either permits that SAME live
simulation to continue or retains the failed prefix. No model-authored pass,
replacement long-run driver, restart-state reconstruction or scene ID lookup.
"""
from pathlib import Path

from .contracts.scene_package import digest,file_digest
from .contracts.strict_io import load,exact_fields
from .contracts.atomic_publication import write_bytes
from .contracts.strict_io import canonical

POLICY=dict(version='short-run-admission-v1',maximum_repairs=3,
    maximum_check_attempts=3,maximum_infrastructure_jobs=3,check_seconds=7200,
    check_memory_bytes=8*1024**3,check_file_bytes=128*1024**2,check_output_bytes=512*1024**2,
    scope='A verified initial prefix permits continuation, not whole-task acceptance')


def record(path,value):return write_bytes(path,canonical(value)+b'\n')


def enabled(workspace):return workspace.authority.get('short_run_policy')==POLICY


def validate_plan(value,requirements):
    from .workspace_proposal_contract import short_schema,validate_value
    # Missing task clocks are an owner configuration gap, not permission for
    # an unbounded horizon. Public help may describe an unconfigured tool.
    requirements['motion_frames' if requirements.get('schema_version')=='workspace-garment-requirements-v2' else 'steps']
    return validate_value(value,short_schema(requirements),'plan_short_run')


def plan(workspace,path):
    from .workspace_decisions import proposal
    if not enabled(workspace):raise ValueError('short-run admission is not registered in this frozen workspace')
    req=load(workspace.root/'source/task/requirements.json')
    from .workspace_clock import selected_requirements
    effective=selected_requirements(workspace,req)
    row=validate_plan(proposal(workspace,path),effective)
    value=dict(plan=row,requirements_digest=digest(req),authority_digest=digest(workspace.authority))
    if req.get('clock_contract'):
        from .workspace_decisions import selected_choice
        value['engineering_choice_digest']=digest(selected_choice(workspace))
    key=digest(value);name='short_'+key[:24]
    record(workspace.owner/'short_runs/plans'/(name+'.json'),value)
    operation='adapter_exec' if workspace.authority.get('adapter_target') else 'native_exec'
    return dict(short_run=name,plan=row,maximum_repairs=POLICY['maximum_repairs'],
        instruction='Submit the complete target using '+operation+'(short_run=this ID). The owner checks this prefix and automatically continues the SAME native state if it passes. No separate long-run driver or model polling.')


def attempts(workspace):
    from .workspace_preparation import retained
    preparation=retained(workspace)
    rows=list(preparation.get('prelaunch_target_attempts',[])) if preparation else []
    for folder in workspace.jobs():
        spec=load(folder/'spec.json')
        if not spec.get('short_run'):continue
        result=load(folder/'job_result.json') if (folder/'job_result.json').exists() else {}
        gate=folder/'short_gate/decision.json'
        decision=load(gate) if gate.exists() else {}
        infrastructure=(result.get('failure_scope')=='infrastructure' or decision.get('failure_scope')=='infrastructure')
        rows.append(dict(job=folder.name,status=result.get('status','RUNNING'),
            short_status=decision.get('status','PENDING'),counts_as_candidate=not infrastructure))
    return rows


def bind(workspace,identifier,kind,parameter_probe=None):
    from .workflow_state import state
    if not enabled(workspace):
        if identifier is not None:raise ValueError('short-run admission is not enabled')
        return None
    role=(state(workspace)['active_intent'] or {}).get('role')
    if kind not in ('native','adapter_target') or role!='target':
        if identifier is not None:raise ValueError('short admission belongs to the actual native target, not a diagnostic')
        return None
    if parameter_probe is not None:raise ValueError('parameter comparison is not short-run target admission')
    if not isinstance(identifier,str) or len(identifier)!=30 or not identifier.startswith('short_') or any(c not in '0123456789abcdef' for c in identifier[6:]):
        raise ValueError('target requires plan_short_run(path), then its execution operation with short_run=returned ID')
    path=workspace.owner/'short_runs/plans'/(identifier+'.json');value=load(path)
    req=load(workspace.root/'source/task/requirements.json')
    if (value['authority_digest']!=digest(workspace.authority) or value['requirements_digest']!=digest(req) or
            identifier!='short_'+digest(value)[:24]):raise ValueError('short-run plan identity changed')
    from .workspace_clock import selected_requirements
    validate_plan(value['plan'],selected_requirements(workspace,req))
    if req.get('clock_contract'):
        from .workspace_decisions import selected_choice
        if value.get('engineering_choice_digest')!=digest(selected_choice(workspace)):
            raise ValueError('parameters/clock changed after prefix plan; submit an updated plan before execution')
    prior=attempts(workspace)
    revision=None
    if any(not r.get('inherited') and (workspace.owner/'jobs'/r['job']/'short_gate/frozen_candidate.json').exists() for r in prior):
        from .workspace_candidate_revision import permission
        revision=permission(workspace)
        if not revision['allowed']:
            raise ValueError('short run already passed and candidate frozen; '+revision['reason'])
    if sum(not r['counts_as_candidate'] for r in prior)>=POLICY['maximum_infrastructure_jobs']:
        raise ValueError('short-run infrastructure retry allowance exhausted; preserve evidence and report the service blocker')
    used=sum(r['counts_as_candidate'] for r in prior)
    if used>=1+POLICY['maximum_repairs']:
        raise ValueError('short-run candidate/repair allowance exhausted: initial attempt plus three repairs; no new target')
    result=dict(value,plan_id=identifier,plan_sha256=file_digest(path),candidate_number=used+1)
    if revision is not None:result['revision_parent']=revision
    return result


def status(workspace):
    if not enabled(workspace):return dict(enabled=False)
    rows=attempts(workspace);used=sum(r['counts_as_candidate'] for r in rows)
    from .workspace_candidate_revision import permission
    revision=permission(workspace)
    return dict(enabled=True,maximum_repairs=POLICY['maximum_repairs'],candidate_attempts=rows,
        postfreeze_revision=revision,
        remaining_candidate_attempts=max(0,1+POLICY['maximum_repairs']-used),
        remaining_infrastructure_jobs=max(0,POLICY['maximum_infrastructure_jobs']-sum(not r['counts_as_candidate'] for r in rows)),
        scope='The first submitted candidate is not a repair. Input-rejected, failed and no-op resubmissions consume attempts. Infrastructure errors are separate; changing plan/files never resets this ledger.')


def feedback(workspace,job):
    folder=workspace.owner/'jobs'/job;spec=load(folder/'spec.json')
    if not spec.get('short_run'):return None
    gate=folder/'short_gate';path=gate/'decision.json'
    if not path.exists():return dict(status='SHORT_HORIZON_NOT_REACHED',plan=spec['short_run']['plan'],scene_accepted=False)
    decision=load(path);value=dict(status=decision['status'],plan=spec['short_run']['plan'],
        candidate_number=spec['short_run']['candidate_number'],scene_accepted=False,whole_task_verified=False,
        failure_scope=decision.get('failure_scope'),repair_budget=status(workspace))
    report=decision.get('report')
    if decision['status']=='SHORT_PASSED_CONTINUE_SAME_STATE':report=load(gate/'frozen_candidate.json')['report']
    if report:
        from .agent_workspace import safe_path
        source=safe_path(gate,report);data=load(source,max_bytes=2*1024**2)
        target=workspace.root/'evidence'/job/'short_run/report.json'
        record(target,data)
        audit=data.get('evidence',{}).get('audit',{})
        value.update(report=target.relative_to(workspace.root).as_posix(),report_sha256=file_digest(target),
            issues=(data.get('issues',[])+audit.get('issues',[]))[:12],
            flags=audit.get('flags',[])[:12],missing_evidence=audit.get('missing_evidence',[])[:12],
            instruction='Read the retained short report; fix the actual candidate problem, not the frozen task or check thresholds. A passing prefix automatically continues without another driver or launch.')
    return value


def reached(plan,state):
    if state is None:return False
    if plan['axis']=='integration_steps':return state['sequence']==plan['count']
    return state.get('phase')=='motion' and state.get('phase_step')==plan['count']


def verify_freeze(workspace,job):
    """Final checking revalidates admission, not just presence of a JSON file."""
    folder=workspace.owner/'jobs'/job;spec=load(folder/'spec.json')
    if spec.get('kind')=='adapter_target':
        from .adapter_target import verify_freeze as adapter_freeze
        return adapter_freeze(workspace,job)
    if not enabled(workspace):return None
    if (spec.get('mainline') or {}).get('role')!='target':return None
    if not spec.get('short_run'):raise ValueError('target bypassed short-run admission')
    gate=folder/'short_gate';decision=load(gate/'decision.json');frozen=load(gate/'frozen_candidate.json')
    if decision.get('status')!='SHORT_PASSED_CONTINUE_SAME_STATE' or decision.get('freeze_sha256')!=file_digest(gate/'frozen_candidate.json'):
        raise ValueError('target has no verified short-run freeze')
    ready=load(folder/'native/short_ready.json')
    if (decision.get('ready_sha256')!=file_digest(folder/'native/short_ready.json') or
            ready.get('head')!=frozen['head'] or decision.get('identity')!=frozen['head']['identity']):
        raise ValueError('short admission/native checkpoint binding changed')
    expected=dict(spec_sha256=file_digest(folder/'spec.json'),authority_digest=digest(workspace.authority),
        candidate_sources_sha256=file_digest(folder/'candidate_sources.zip'),
        candidate_inventory_digest=digest(spec['input_inventory']),native_config_sha256=file_digest(folder/'native_config.json'))
    if any(frozen.get(k)!=v for k,v in expected.items()):raise ValueError('short/long candidate configuration changed')
    if frozen['report_sha256']!=file_digest(gate/frozen['report']):raise ValueError('short check report changed')
    report=load(gate/frozen['report'])
    if (report.get('status')!='SHORT_CHECK_PASSED' or report.get('head')!=frozen['head'] or
            report.get('plan')!=spec['short_run'] or report.get('requirements_digest')!=spec['short_run']['requirements_digest']):
        raise ValueError('short freeze does not bind a passing check and its exact prefix')
    from .native_state_journal import verified_retained_prefix
    for _ in verified_retained_prefix(folder/'native',frozen['head']['identity'],frozen['head']):pass
    from .agent_workspace import inventory
    if inventory(folder/'candidate_inputs',workspace.limits)!=spec['input_inventory']:
        raise ValueError('frozen candidate input snapshot changed')
    return dict(status=decision['status'],candidate_number=spec['short_run']['candidate_number'],
        freeze_sha256=file_digest(gate/'frozen_candidate.json'),prefix_states=frozen['head']['state_count'],
        continuation='same native process and continuous state; no restart or substituted driver',whole_task_verified=False)
