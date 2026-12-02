"""Target use of a qualified Agent-authored adapter in the existing workflow.

No solver driver is implemented here. Short checks are owner callbacks between
session commands; passing resumes the same process/socket, not a replay. A
separate evidence format preserves candidate-reader provenance. Qualification
and physical acceptance are deliberately distinct.
"""
import hashlib
import time
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json
from .adapter_validation_registry import target_provider,provider


def admission(selection,request,requirements,environment):
    """Owner-only. Required capabilities are derived, never chosen by Agent."""
    from .adapter_reference_validation import archived_probe
    from .contracts.repository_profile import load_registered_repository_profile
    from .repository_onboarding import require_trial
    from .repository_validation_trial import selected,verify as trial_verify
    trial=selected(selection)
    if not trial:strict_io.exact_fields(selection,{'registry','profile_id','version','roots','activity_id','workspace','job'},{'task_scope'})
    probe=archived_probe(selection['workspace'],selection['job']);manifest=probe['manifest']
    if manifest['environment_identity']!=environment['identity']:raise ValueError('target environment differs from validated adapter')
    needed=target_provider(manifest).coverage(requirements)
    if trial:
        eligible=trial_verify(selection,request,environment)
    elif 'task_scope' in selection:
        from .repository_task_reuse import verify as verify_reuse
        eligible=verify_reuse(selection,request,needed['capabilities'])
    else:
        eligible=require_trial(selection['registry'],selection['profile_id'],selection['version'],selection['roots'],
            request,needed['capabilities'],digest(manifest),environment['identity'],selection['activity_id'])
    p=None if trial else load_registered_repository_profile(selection['registry'],selection['profile_id'],selection['version'],selection['roots'])
    environment_check=getattr(target_provider(manifest),'validate_environment',None)
    if callable(environment_check):environment_check(selection,environment)
    # Root selection plus exact profile data is frozen; no default registry or
    # subsequent mutable 'latest adapter' lookup can substitute a new candidate.
    result=dict(schema_version='adapter-target-authority-v1',selection=selection,
        original_request=request,requirements_digest=digest(requirements),profile_digest=digest(p),
        bundle_digest=digest(manifest),manifest=manifest,environment_identity=environment['identity'],
        probe_identity=probe['identity'],coverage=needed,validation_provider=provider(manifest),
        eligibility=eligible,target_execution_allowed=True,
        scene_accepted=False,adapter_registered=False,
        scope='This immutable NL target only; requires prefix admission, full checks and changed-task reuse before reusable registration.',
        unregistered_validation=trial)
    workflow=getattr(target_provider(manifest),'initialization_policy',None)
    if callable(workflow):result['initialization_policy']=workflow(requirements)
    return result


def install(workspace):
    """Copy qualified adapter bytes only. No prior meshes/target drivers/poses."""
    from .adapter_reference_validation import archived_probe
    a=workspace.authority['adapter_target'];s=a['selection']
    probe=archived_probe(s['workspace'],s['job'])
    if probe['identity']!=a['probe_identity'] or digest(probe['manifest'])!=a['bundle_digest']:
        raise ValueError('qualified adapter changed before handoff')
    base=workspace.owner/'adapter_candidates'/a['bundle_digest']
    original=Path(s['workspace'])/'owner/adapter_candidates'/a['bundle_digest']
    for name,sha in a['manifest']['files'].items():
        path=strict_io.confined(original/'files',name)
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('adapter bytes changed during handoff')
        dest=base/'files'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as out:out.write(data)
    immutable_json(base/'manifest.json',a['manifest'])
    immutable_json(base/'receipt.json',dict(schema_version='adapter-candidate-receipt-v1',
        bundle_digest=a['bundle_digest'],authority_digest=digest(workspace.authority),
        environment_identity=a['environment_identity'],adapter_id=a['manifest']['adapter_id'],version=a['manifest']['version'],
        author_origin='qualified_adapter_exact_byte_reuse',source_probe_identity=a['probe_identity'],
        state='DRAFT' if a.get('unregistered_validation') else 'TRIAL_ADMITTED',
        capability_states={c:'DRAFT' if a.get('unregistered_validation') else 'TRIAL_ADMITTED' for c in a['coverage']['capabilities']},
        validation_status='OWNER_AUTHORIZED_UNREGISTERED_VALIDATION' if a.get('unregistered_validation') else 'SCOPED_BASE_VALIDATION',scene_accepted=False))


def validate(workspace,value,verify_assets=True):
    from .repository_adapter_protocol import validate_probe
    from .repository_adapter_bundle import retained
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'adapter_exec',value)
    a=workspace.authority.get('adapter_target')
    if not a:raise ValueError('no immutable qualified-adapter target authority')
    req=strict_io.load(workspace.root/'source/task/requirements.json')
    if digest(req)!=a['requirements_digest']:raise ValueError('target requirements changed')
    if value['bundle_digest']!=a['bundle_digest']:raise ValueError('target cannot replace the qualified adapter; return to repository adaptation')
    manifest,_=retained(workspace,value['bundle_digest'],executable=True)
    if target_provider(manifest).coverage(req)!=a['coverage']:raise ValueError('independent target coverage changed')
    if 'initialization_plan' in value:
        validator=getattr(target_provider(manifest),'validate_initialization_plan',None)
        if not callable(validator):raise ValueError('target observer does not cover initialization interventions')
        validator(value['initialization_plan'],value['task']['configuration'])
        from .initialization_relaxation import verify_sources
        verify_sources(workspace,value['initialization_plan'])
    if verify_assets:validate_probe(workspace,value,operation='adapter_exec')
    if 'schedule' in value:
        from .adapter_schedule import validate as validate_schedule
        validate_schedule(value['schedule'])
        validator=getattr(target_provider(manifest),'validate_schedule',None)
        if not callable(validator):raise ValueError('target observation provider does not cover bounded stages')
        validator(req,value)
        return value
    if req.get('clock_contract'):
        from .workspace_clock import schedule
        sizes=value['step_sizes']
        if not sizes:raise ValueError('complete target schedule required')
        effective=schedule(req['duration'],sizes[0],sizes[0])
        for name,wanted in req['clock_contract']['user_values'].items():
            if effective[name]!=wanted:raise ValueError('target changed explicit user clock')
    else:effective=req
    if value['step_sizes']!=[effective['dt']]*effective['steps']:
        raise ValueError('target must submit the complete independently requested schedule, not a diagnostic prefix')
    return value


def _identity(workspace,folder,spec):
    _verify_inputs(folder,spec)
    req=strict_io.load(workspace.root/'source/task/requirements.json')
    if req.get('mapping_review_required'):
        mapping=spec.get('adapter_mapping')
        notes=list((workspace.owner/'decisions').glob('decision_*.json'))
        matched=[p for p in notes if mapping and file_digest(p)==mapping['decision_sha256']]
        if len(matched)!=1 or strict_io.load(matched[0]).get('mapping')!=mapping['record']:
            raise ValueError('retained source-linked target mapping is missing or changed')
        from .repository_adapter_protocol import object_assets
        if {v['asset']:v['sha256'] for v in mapping['record']['assets']}!={p:v['sha256'] for p,v in object_assets(spec['adapter_target']['task']).items()}:
            raise ValueError('mapping does not bind target assets')
    return dict(authority_digest=digest(workspace.authority),spec_sha256=file_digest(folder/'spec.json'),
        bundle_digest=spec['adapter_target']['bundle_digest'],
        environment_identity=workspace.authority['repository_environment']['identity'],
        task_sha256=file_digest(folder/'inputs/task.json'),
        candidate_sources_sha256=file_digest(folder/'candidate_sources.zip'),
        requirements_digest=digest(strict_io.load(workspace.root/'source/task/requirements.json')))


def _verify_inputs(folder,spec):
    from copy import deepcopy
    expected=deepcopy(spec['adapter_target']['task'])
    for name,item in expected['assets'].items():
        relative='assets/'+name+Path(item['path']).suffix
        item['path']='/inputs/'+relative
        if file_digest(strict_io.confined(folder/'inputs',relative))!=item['sha256']:
            raise ValueError('frozen target asset changed')
    if strict_io.load(folder/'inputs/task.json')!=expected:
        raise ValueError('frozen target task differs from submitted configuration')


class TargetGate:
    def __init__(self,workspace,folder,spec,manifest,task):
        self.workspace,self.folder,self.spec=workspace,folder,spec
        validate(workspace,spec['adapter_target'])
        self.inspector=target_provider(manifest).Inspector(workspace,folder,spec,manifest,task)
        if 'schedule' in spec['adapter_target'] and any(not callable(getattr(self.inspector,name,None)) for name in ('stage_ready','short_ready')):
            raise ValueError('staged target requires independent transition and short-prefix checkers')
        self.root=folder/'adapter';self.root.mkdir()
        self.streams={n:(self.root/n).open('xb') for n in ('states.jsonl','raw_states.jsonl','metrics.jsonl','exports.jsonl')}
        self.hashes={n:hashlib.sha256() for n in self.streams};self.sizes={n:0 for n in self.streams}
        self.identity=_identity(workspace,folder,spec);self.closed=False

    def consume(self,row):
        state,raw,metric=self.inspector.consume(row)
        for name,value in [('states.jsonl',state),('raw_states.jsonl',raw),('metrics.jsonl',metric),('exports.jsonl',row)]:
            data=strict_io.canonical(value)+b'\n'
            self.streams[name].write(data);self.streams[name].flush()
            self.hashes[name].update(data);self.sizes[name]+=len(data)
        from .codex_monitor import write
        write(self.root/'progress.json',dict(identity=self.identity,phase='RESPONSE_RETAINED',
            sequence=state['sequence'],physical_time_s=state['time'],
            process_integrator_calls=state.get('process_integrator_calls'),updated_monotonic=time.monotonic(),
            observation_origin='qualified_candidate_reader_not_unforgeable_native_channel'))
        # The additional normalized evidence has an explicit independent quota.
        if sum(self.sizes.values())>self.workspace.limits['max_work_bytes']:
            raise ValueError('normalized target evidence exceeds byte grant')
        gate=self.folder/'short_gate'
        if (gate/'frozen_candidate.json').exists():return
        minimum=self.spec['short_run']['plan']['count']
        from .adapter_schedule import maximum_steps
        ready=(self.inspector.short_ready(row['seq'],minimum,maximum_steps(self.spec['adapter_target']))
            if hasattr(self.inspector,'short_ready') else row['seq']==minimum)
        if not ready:return
        gate=self.folder/'short_gate';gate.mkdir()
        summary=self.inspector.summary(row['seq']+1)
        # Suspicious motion or missing optional residuals are review flags,
        # not permission to interrupt an otherwise verified native solve.
        passed=summary['status']=='TARGET_BINDING_VERIFIED'
        prefix={n:dict(bytes=self.sizes[n],sha256=self.hashes[n].hexdigest()) for n in self.streams}
        report=dict(status='SHORT_CHECK_PASSED' if passed else 'SHORT_CHECK_REJECTED',
            requirements_digest=self.identity['requirements_digest'],plan=self.spec['short_run'],
            identity=self.identity,prefix=prefix,evidence=dict(audit=summary),whole_task_verified=False,scene_accepted=False)
        immutable_json(gate/'report.json',report)
        decision=dict(status='SHORT_PASSED_CONTINUE_SAME_STATE' if passed else 'SHORT_CHECK_REJECTED',
            report='report.json',failure_scope=None if passed else 'candidate',scene_accepted=False)
        if passed:
            frozen=dict(identity=self.identity,prefix=prefix,completed_steps=row['seq'],report='report.json',
                report_sha256=file_digest(gate/'report.json'),
                continuation='same session socket/process; subsequent consumed state independently checked by provider')
            immutable_json(gate/'frozen_candidate.json',frozen)
            decision['freeze_sha256']=file_digest(gate/'frozen_candidate.json')
        immutable_json(gate/'decision.json',decision)
        if not passed:raise ValueError('short target check rejected; retained prefix, no long-run command sent')

    def close(self):
        if not self.closed:
            for stream in self.streams.values():stream.close()
            self.closed=True

    def finish(self,process,complete,error,comparison):
        self.close()
        frozen=(self.folder/'short_gate/frozen_candidate.json').is_file()
        complete=complete and frozen
        manifest=dict(schema_version='adapter-target-stream-v1',identity=self.identity,
            state_count=self.inspector.count,protocol_completed=complete,
            observer_origin='qualified_candidate_reader_not_unforgeable_native_channel',
            files={n:dict(bytes=(self.root/n).stat().st_size,sha256=file_digest(self.root/n)) for n in self.streams})
        if 'schedule' in self.spec['adapter_target']:
            manifest['schedule_receipt_sha256']=file_digest(self.folder/'schedule_receipt.json')
        immutable_json(self.root/'stream_manifest.json',manifest)
        report=dict(status='COMPLETE' if complete else 'PROCESS_FAILED',process=process,adapter_error=error,
            stream_manifest_sha256=file_digest(self.root/'stream_manifest.json'),input_correspondence=comparison,
            scene_accepted=False,physics_certified=False,origin=manifest['observer_origin'])
        if 'schedule' in self.spec['adapter_target']:
            schedule=strict_io.load(self.folder/'schedule_receipt.json')
            terminal=schedule.get('terminal_outcome')
            if terminal is not None:
                report.update(status='STAGE_REQUIREMENT_FAILED' if terminal['status']=='VERIFIED_FAILURE'
                    else 'STAGE_EVIDENCE_UNAVAILABLE',stage_outcome=terminal,
                    failure_scope='candidate' if terminal['status']=='VERIFIED_FAILURE' else 'evidence_verification',
                    termination_origin='owner_completed_observation_not_native_crash',
                    candidate_violation_established=terminal['status']=='VERIFIED_FAILURE')
        immutable_json(self.folder/'adapter_validation.json',report)
        return report


def verify_freeze(workspace,job):
    from .adapter_schedule import maximum_steps
    folder=workspace.owner/'jobs'/job;spec=strict_io.load(folder/'spec.json');gate=folder/'short_gate'
    decision=strict_io.load(gate/'decision.json');frozen=strict_io.load(gate/'frozen_candidate.json')
    if (decision['status']!='SHORT_PASSED_CONTINUE_SAME_STATE' or
            decision['freeze_sha256']!=file_digest(gate/'frozen_candidate.json') or
            frozen['identity']!=_identity(workspace,folder,spec) or
            frozen['report_sha256']!=file_digest(gate/frozen['report'])):
        raise ValueError('target short/long identity or freeze changed')
    report=strict_io.load(gate/frozen['report'])
    if (report['status']!='SHORT_CHECK_PASSED' or report['plan']!=spec['short_run'] or
            report['identity']!=frozen['identity'] or report['prefix']!=frozen['prefix'] or
            not spec['short_run']['plan']['count']<=frozen['completed_steps']<=maximum_steps(spec['adapter_target'])):
        raise ValueError('short check does not bind this exact prefix')
    for name,info in frozen['prefix'].items():
        sha=hashlib.sha256();remaining=info['bytes']
        with (folder/'adapter'/name).open('rb') as src:
            while remaining:
                data=src.read(min(1024**2,remaining))
                if not data:raise ValueError('short prefix was truncated')
                sha.update(data);remaining-=len(data)
        if sha.hexdigest()!=info['sha256']:raise ValueError('short prefix changed during long run')
    return dict(status=decision['status'],candidate_number=spec['short_run']['candidate_number'],
        freeze_sha256=file_digest(gate/'frozen_candidate.json'),prefix_states=frozen['completed_steps']+1,
        continuation=frozen['continuation'],whole_task_verified=False)


def _bound_stream(workspace,job,diagnostic_prefix=False):
    """Check immutable execution identity and every sealed projection file."""
    from .repository_adapter_bundle import retained
    folder=workspace.owner/'jobs'/job;spec=strict_io.load(folder/'spec.json');root=folder/'adapter'
    validate(workspace,spec['adapter_target'],verify_assets=False)
    if not diagnostic_prefix:verify_freeze(workspace,job)
    manifest=strict_io.load(root/'stream_manifest.json')
    terminal=strict_io.load(folder/'job_result.json')
    if ((not diagnostic_prefix and terminal.get('status')!='COMPLETE') or terminal.get('stream_manifest_sha256')!=file_digest(root/'stream_manifest.json') or
            manifest['identity']!=_identity(workspace,folder,spec) or (not diagnostic_prefix and not manifest['protocol_completed']) or
            manifest['observer_origin']!='qualified_candidate_reader_not_unforgeable_native_channel' or
            set(manifest['files'])!={'states.jsonl','raw_states.jsonl','metrics.jsonl','exports.jsonl'}):
        raise ValueError('target has no complete bound adapter stream')
    for name,info in manifest['files'].items():
        path=strict_io.confined(root,name)
        if path.stat().st_size!=info['bytes'] or file_digest(path)!=info['sha256']:raise ValueError('target stream changed')
    if 'schedule' in spec['adapter_target']:
        receipt=folder/'schedule_receipt.json'
        if manifest.get('schedule_receipt_sha256')!=file_digest(receipt):raise ValueError('bounded schedule receipt changed')
        progress=strict_io.load(receipt)
        if progress.get('schedule')!=spec['adapter_target']['schedule']:
            raise ValueError('bounded schedule identity changed')
        if not diagnostic_prefix and (not progress.get('closed') or progress.get('failed') or
                not progress.get('all_stages_completed') or progress.get('total_steps')+1!=manifest['state_count']):
            raise ValueError('bounded schedule did not finish all required stages')
    bundle,_=retained(workspace,spec['adapter_target']['bundle_digest'],executable=True)
    return folder,spec,root,manifest,bundle


def _retained_row(folder,row,count):
    saved=strict_io.load(folder/'snapshots'/('%04d.json'%count))
    if row!=saved:raise ValueError('target projection differs from retained protocol response')
    for item in list(row['objects'].values())+list(row.get('observations',{}).values()):
        path=strict_io.confined(folder/'snapshots',item['retained_path'])
        if file_digest(path)!=item['sha256'] or path.stat().st_size!=item['bytes']:
            raise ValueError('retained target export/readback changed')


def verify_checked_identity(workspace,job,check):
    """Reuse an OWNER semantic verdict only for its exact sealed evidence.

    No cross-call cache or inference of success: hash every projection and raw
    snapshot again, but do not recompute geometry/physics already checked. Old
    reports without a sealed-manifest binding must use full semantic replay.
    """
    from .native_target_observation import lines
    folder,spec,root,manifest,_=_bound_stream(workspace,job)
    if (check.get('status')!='TARGET_BINDING_VERIFIED' or check.get('job')!=job or
            check.get('requirements_digest')!=manifest['identity']['requirements_digest'] or
            check.get('stream_manifest_sha256')!=file_digest(root/'stream_manifest.json') or
            check.get('state_stream_sha256')!=manifest['files']['states.jsonl']['sha256'] or
            check.get('short_admission')!=verify_freeze(workspace,job)):
        raise ValueError('owner check does not bind this exact retained target')
    count=0
    for row in lines(root/'exports.jsonl'):
        _retained_row(folder,row,count);count+=1
    if count!=manifest['state_count'] or ('schedule' not in spec['adapter_target'] and count!=len(spec['adapter_target']['step_sizes'])+1):
        raise ValueError('checked target snapshot coverage changed')
    return dict(state_stream_sha256=manifest['files']['states.jsonl']['sha256'],
        stream_manifest_sha256=check['stream_manifest_sha256'],verification='exact_checked_evidence_identity')


def observations(workspace,job,diagnostic_prefix=False):
    """Verify retained raw bytes and reproduce the projection, never trust echo."""
    from itertools import zip_longest
    from .native_target_observation import lines
    folder,spec,root,manifest,bundle=_bound_stream(workspace,job,diagnostic_prefix)
    inspector=target_provider(bundle).Inspector(workspace,folder,spec,bundle,strict_io.load(folder/'inputs/task.json'))
    from .adapter_schedule import Schedule,stage_ready
    saved_schedule=strict_io.load(folder/'schedule_receipt.json') if 'schedule' in spec['adapter_target'] else None
    outcome_policy=saved_schedule.get('outcome_policy') if saved_schedule else None
    if outcome_policy not in (None,'owner-stage-outcome-v1','owner-stage-outcome-v2'):
        raise ValueError('unknown retained stage outcome policy')
    # Historical exhaustion receipts are immutable: replay their original
    # policy rather than manufacture a new terminal outcome after the fact.
    schedule=Schedule(spec['adapter_target']['schedule'],
        terminal_on_exhaustion=outcome_policy=='owner-stage-outcome-v2') if saved_schedule else None
    count=0
    for row,state,raw,metric in zip_longest(*(lines(root/n) for n in ('exports.jsonl','states.jsonl','raw_states.jsonl','metrics.jsonl'))):
        if any(v is None for v in (row,state,raw,metric)):raise ValueError('target stream coverage differs')
        _retained_row(folder,row,count)
        actual=inspector.consume(row)
        if schedule:
            command=row.get('command')
            if command!=schedule.command():raise ValueError('retained target changed bounded stage command')
            try:schedule.observe(command,stage_ready(schedule,command,inspector,legacy=outcome_policy is None))
            except ValueError:
                # Exhaustion is a retained failure, never a successful trajectory.
                if not diagnostic_prefix or not schedule.failed:raise
        # Wall-clock metadata records WHEN a diagnostic was computed, not a
        # native quantity. Its stored bytes remain protected by the manifest,
        # but recomputing it later must not manufacture an evidence failure.
        from .motion_diagnostics import replay_metric
        for label,computed,saved in zip(('state','raw','metric'),actual,(state,raw,metric)):
            if label=='metric':computed,saved=replay_metric(computed),replay_metric(saved)
            if computed!=saved:
                path=_difference_path(computed,saved)
                raise ValueError('target normalized data differ from retained raw readback: state '+str(count)+' '+label+path)
        count+=1;yield state,raw
    if count!=manifest['state_count'] or (schedule is None and not diagnostic_prefix and count!=len(spec['adapter_target']['step_sizes'])+1):
        raise ValueError('target did not cover full requested trajectory')
    if schedule:
        saved=dict(saved_schedule)
        saved.pop('outcome_policy',None)
        if saved.get('closed'):
            if schedule.command()['op']!='close':raise ValueError('bounded schedule closed before required stages')
            schedule.observe(schedule.command())
        if schedule.receipt()!=saved:raise ValueError('stage transitions differ from independently replayed observations')
    # Normal readers ignore a generator return value. The checker consumes it
    # to avoid decoding/hashing every large native snapshot a second time.
    return inspector.summary(count)


def _difference_path(a,b,path='',depth=0):
    """Bounded location only; never dump meshes into an Agent's context."""
    if depth>=24:return path[:512]
    if isinstance(a,dict) and isinstance(b,dict):
        for key in sorted(set(a)|set(b)):
            p=path+'/'+str(key).replace('~','~0').replace('/','~1')
            if key not in a or key not in b:return p[:512]
            if a[key]!=b[key]:return _difference_path(a[key],b[key],p,depth+1)
    elif isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):
        if len(a)!=len(b):return (path+'/length')[:512]
        for index,(x,y) in enumerate(zip(a,b)):
            if x!=y:return _difference_path(x,y,path+'/'+str(index),depth+1)
    return path[:512] or '/'


def check_job(workspace,req,job,output):
    from .repository_adapter_bundle import retained
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    folder=workspace.owner/'jobs'/job;spec=strict_io.load(folder/'spec.json')
    terminal=strict_io.load(folder/'job_result.json')
    if terminal.get('candidate_execution_started') is False:
        from .workspace_prelaunch import retained_submission
        before=retained_submission(folder)
        report=dict(status='BINDING_REJECTED' if before['counts_as_candidate'] else 'EVIDENCE_UNAVAILABLE_OR_REJECTED',
            failure_scope='candidate' if before['counts_as_candidate'] else 'infrastructure',
            issues=[dict(error=terminal.get('error','prelaunch validation failed'))],candidate_execution_started=False,
            candidate_violation_established=before['counts_as_candidate'],job=job,requirements_digest=digest(req),
            scene_accepted=False,physics_certified=False,prelaunch=before)
        immutable_json(output/'scene_check.json',report)
        return report
    try:
        stage_failure=terminal.get('status') in ('STAGE_REQUIREMENT_FAILED','STAGE_EVIDENCE_UNAVAILABLE')
        reader=observations(workspace,job,diagnostic_prefix=stage_failure)
        while True:
            try:next(reader)
            except StopIteration as done:
                report=done.value;break
        if stage_failure:
            # Only independently replayed state/schedule can establish this
            # failure. A copied job status or adapter self-report is not enough.
            schedule=strict_io.load(folder/'schedule_receipt.json')
            decision=schedule.get('terminal_outcome')
            if not decision or terminal.get('stage_outcome')!=decision:
                raise ValueError('terminal stage outcome differs from replayed receipt')
            failed=decision['status']=='VERIFIED_FAILURE'
            report.update(status='BINDING_REJECTED' if failed else 'EVIDENCE_UNAVAILABLE_OR_REJECTED',
                failure_scope='candidate' if failed else 'evidence_verification',
                candidate_violation_established=failed,stage_outcome=decision,
                short_admission=None,trajectory_complete=False,
                next_action='Repair under the existing shared candidate allowance; retain this prefix.' if failed else
                    'Review the required observation provider; this is not evidence of a physical failure.')
        else:
            if report['status']=='BINDING_REJECTED':report['failure_scope']='candidate'
            report['short_admission']=verify_freeze(workspace,job)
        report.update(state_stream_sha256=file_digest(folder/'adapter/states.jsonl'),
            stream_manifest_sha256=file_digest(folder/'adapter/stream_manifest.json'))
    except (ValueError,OSError,KeyError,IndexError,TypeError) as exc:
        report=dict(status='EVIDENCE_UNAVAILABLE_OR_REJECTED',issues=[dict(error=type(exc).__name__+': '+str(exc))],
            failure_scope='evidence_verification',candidate_violation_established=False,
            next_action='Retain the completed solver output. Review/recover the evidence checker; this exception alone does not authorize changing the scene or rerunning the solver.',
            scene_accepted=False,physics_certified=False)
    report.update(job=job,requirements_digest=digest(req))
    immutable_json(output/'scene_check.json',report)
    return report
