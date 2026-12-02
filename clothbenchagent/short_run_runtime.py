"""Trusted live-prefix barrier and independent admission checker.

The barrier occurs only at the predeclared end of the short segment. Ordinary
long-run monitoring never calls the model or interrupts healthy integration.
"""
import json
from pathlib import Path
import sys
import time

from .contracts.strict_io import load
from .contracts.scene_package import digest,file_digest
from .workspace_short_run import POLICY,record,reached


def worker_barrier(port,config,notify=None):
    binding=config.get('short_run')
    if binding is None or getattr(port,'short_admitted',False):return
    if not reached(binding['plan'],port.last):return
    from .native_state_journal import checkpoint
    root=Path(config['output']);head,_=checkpoint(root,config['identity'])
    record(root/'short_ready.json',dict(identity=config['identity'],short_run=binding,head=head))
    if notify is not None:notify('SHORT_CHECK_WAIT')
    deadline=time.monotonic()+binding['maximum_wait_seconds']
    decision=Path('/short-gate-control/decision.json')
    while not decision.exists():
        if time.monotonic()>deadline:raise RuntimeError('short checker did not return within the original job time allowance')
        time.sleep(.1)
    row=load(decision)
    if row.get('identity')!=config['identity'] or row.get('ready_sha256')!=file_digest(root/'short_ready.json'):
        raise ValueError('short admission decision refers to different native state')
    if row['status']!='SHORT_PASSED_CONTINUE_SAME_STATE':
        raise RuntimeError('short admission withheld: '+row['status']+'; retain the prefix and inspect owner checks')
    frozen=Path('/short-gate-control/frozen_candidate.json')
    if file_digest(frozen)!=row['freeze_sha256'] or load(frozen)['head']!=head:
        raise ValueError('short admission freeze differs from current native state')
    port.short_admitted=True
    if notify is not None:notify('SHORT_CHECK_RESUMED')


def waiting(workspace,job,head=None):
    """Private live evidence entry; never relax the terminal observation API."""
    from .native_workspace import verify_registration
    from .python_runtime import verified_readiness
    from .native_state_journal import checkpoint,verified_prefix
    folder=workspace.owner/'jobs'/job;native=folder/'native';spec=load(folder/'spec.json')
    workspace.verify();verify_registration(workspace.authority['native'])
    config=load(folder/'native_config.json');ready=load(native/'short_ready.json')
    expected=dict(spec['short_run'],maximum_wait_seconds=spec['seconds'])
    if config.get('short_run')!=expected or ready.get('short_run')!=expected or ready.get('identity')!=config['identity']:
        raise ValueError('short barrier differs from frozen candidate/plan')
    identity=config['identity']
    if (identity['workspace_authority_digest']!=digest(workspace.authority) or identity['run_id']!=job or
            identity['candidate_inventory_digest']!=digest(spec['input_inventory']) or
            identity['assets_digest']!=digest(spec['native_assets']) or
            identity['native_config_digest']!=digest(workspace.authority['native'])):
        raise ValueError('live short prefix has wrong input/runtime identity')
    if config.get('assets')!=spec['native_assets'] or config.get('auxiliary_assets',{})!=spec.get('auxiliary_assets',{}):
        raise ValueError('short worker assets differ from job freeze')
    current,binding=checkpoint(native,identity)
    if current!=ready['head'] or head is not None and current!=head or any(binding['source_coverage']['uncommitted_tail_bytes'].values()):
        raise ValueError('native prefix changed while waiting for short admission')
    runtime=load(native/'python_runtime_manifest.json');verified_readiness(native,runtime['profile'])
    if load(native/'worker_ready.json').get('identity')!=identity:raise ValueError('short worker readiness identity changed')
    last=None
    for state,raw in verified_prefix(native,identity,current):last=state
    if not reached(expected['plan'],last):raise ValueError('short barrier does not cover its declared horizon')
    return current


def check(workspace,job,output,seconds=POLICY['check_seconds']):
    """Invoke the existing independent checks on an explicitly limited scope."""
    from .native_state_journal import verified_retained_prefix
    from .workspace_decisions import effective_requirements
    from .native_target_observation import evaluate
    folder=workspace.owner/'jobs'/job;native=folder/'native';spec=load(folder/'spec.json')
    req=load(workspace.root/'source/task/requirements.json');head=waiting(workspace,job)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    def rows():return verified_retained_prefix(native,head['identity'],head)
    effective=effective_requirements(workspace,req,spec);first,raw=next(iter(rows()))
    garment=req.get('schema_version')=='workspace-garment-requirements-v2'
    if garment:
        from .workspace_garments import component_lineage,check_policy,validate_parameter_stream
        from .workspace_garment_audit import run
        validate_parameter_stream(effective,rows())
        lineage=component_lineage(workspace,req,dict(spec,_job=job),first)
        policy=check_policy(req,lineage['motion_assets'])
        policy['motion_assets']=policy['motion_assets'][:spec['short_run']['plan']['count']]
        audit=run(workspace,job,policy,output/'geometry',seconds=seconds,prefix_head=head)
        if audit['status']=='GARMENT_AUDIT_PROCESS_FAILED':raise OSError('short independent geometry service failed')
        passed=audit['status']=='GARMENT_DECLARED_CHECKS_VERIFIED'
        evidence=dict(audit=audit,asset_lineage=lineage,scope='Full initialization/static qualification plus the declared initial motion prefix')
    else:
        from .workspace_scene import checked_faces,reference_vertices,expected_supports
        effective=dict(effective,steps=head['completed_steps'],duration=head['last_time'])
        if req.get('objects'):
            from .workspace_objects import case
            candidate=case(effective,spec,first,raw)
        else:
            faces=checked_faces(req,first['positions'],first['triangles'])
            fixture={k:effective[k] for k in ('dt','steps','gravity','material','collision','native_parameters','stationary_tolerance_m')}
            fixture['case_id']='cloth'
            candidate=dict(fixture=fixture,expected=dict(vertices=reference_vertices(req),triangles=faces,fixed_ids=expected_supports(req)))
        audit=evaluate(candidate,native,head['identity'],output/'binding',prefix_head=head)
        passed=audit['status']=='PREFIX_BINDING_VERIFIED' and audit['diagnostic_status']=='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS'
        evidence=dict(audit=audit,scope='Declared initial integration prefix; later contact/motion/settling remains unverified')
    waiting(workspace,job,head)
    result=dict(status='SHORT_CHECK_PASSED' if passed else 'SHORT_CHECK_REJECTED',head=head,
        requirements_digest=digest(req),plan=spec['short_run'],evidence=evidence,
        whole_task_verified=False,scene_accepted=False,physics_certified=False)
    record(output/'report.json',result)
    return result


def service(workspace,folder,spec,remaining_seconds):
    """Called by one owner supervisor thread, never by candidate code/model."""
    from .process_receipt import run_process
    from .agent_workspace import ROOT,inventory
    gate=folder/'short_gate';native=folder/'native'
    ready=native/'short_ready.json'
    if not ready.exists() or (gate/'decision.json').exists():return
    gate.mkdir(exist_ok=True)
    started=time.monotonic();outcome=None;report_path=None
    identity=load(folder/'native_config.json')['identity']
    for index in range(1,POLICY['maximum_check_attempts']+1):
        available=int(min(POLICY['check_seconds'],remaining_seconds-(time.monotonic()-started)))
        if available<1:break
        attempt=gate/('check_%04d'%index)
        if attempt.exists():raise ValueError('live short-check attempt may not be relaunched')
        attempt.mkdir();process=attempt/'process';process.mkdir()
        limits=dict(max_address_space_bytes=POLICY['check_memory_bytes'],max_file_bytes=POLICY['check_file_bytes'],max_cpu_seconds=available+10)
        argv=[sys.executable,'-I','-B',str(ROOT/'clothbenchagent/workspace_exec.py'),json.dumps(limits),
            sys.executable,'-B','-m','clothbenchagent.short_run_runtime',str(workspace.root),folder.name,str(attempt/'output'),str(available)]
        def monitor():
            total=0
            for path in attempt.rglob('*'):
                if path.is_symlink():raise ValueError('redirected short-check output')
                if path.is_file():total+=path.stat().st_size
                if total>POLICY['check_output_bytes']:raise ValueError('short-check output allowance exceeded')
        receipt=run_process(argv,ROOT,{'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'},available,process,monitor=monitor)
        record(attempt/'receipt.json',dict(process=receipt,model_calls=0,simulation_restarted=False,
            limits=limits,resource_scope='per-process limits and output polling, not aggregate process-tree RSS or disk hard quota'))
        report_path=attempt/'output/report.json'
        if receipt['returncode']==0 and not receipt['timed_out'] and not receipt.get('monitor_error') and report_path.exists():
            outcome=load(report_path);break
    decision=dict(identity=identity,ready_sha256=file_digest(ready),whole_task_verified=False,scene_accepted=False)
    if outcome is None:
        decision.update(status='SHORT_CHECK_INFRASTRUCTURE_BLOCKED',failure_scope='infrastructure')
    elif outcome['status']!='SHORT_CHECK_PASSED':
        decision.update(status='SHORT_CHECK_REJECTED',report=str(report_path.relative_to(gate)),report_sha256=file_digest(report_path))
    else:
        head=waiting(workspace,folder.name,outcome['head'])
        if inventory(folder/'candidate_inputs',workspace.limits)!=spec['input_inventory']:
            raise ValueError('short candidate snapshot changed before freeze')
        frozen=dict(spec_sha256=file_digest(folder/'spec.json'),authority_digest=digest(workspace.authority),
            candidate_sources_sha256=file_digest(folder/'candidate_sources.zip'),candidate_inventory_digest=digest(spec['input_inventory']),
            native_config_sha256=file_digest(folder/'native_config.json'),head=head,
            report=str(report_path.relative_to(gate)),report_sha256=file_digest(report_path),
            continuation='same process, same driver, same assets, same native state; no restart')
        record(gate/'frozen_candidate.json',frozen)
        decision.update(status='SHORT_PASSED_CONTINUE_SAME_STATE',freeze_sha256=file_digest(gate/'frozen_candidate.json'))
    record(gate/'decision.json',decision)


def main():
    from .agent_workspace import Workspace
    output=Path(sys.argv[3])
    try:check(Workspace(Path(sys.argv[1])),sys.argv[2],output,seconds=int(sys.argv[4]))
    except ValueError as exc:
        # A negative evidence/binding check is not retried as infrastructure.
        # This does not assert that the solver's physics is wrong.
        output.mkdir(parents=True,exist_ok=True)
        record(output/'report.json',dict(status='SHORT_EVIDENCE_UNAVAILABLE_OR_REJECTED',
            issues=[dict(error=type(exc).__name__+': '+str(exc))],whole_task_verified=False,scene_accepted=False))


if __name__=='__main__':main()
