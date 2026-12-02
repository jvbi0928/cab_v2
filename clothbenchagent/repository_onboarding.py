"""Owner scheduling and capability-scoped admission in the EXISTING registry.

An Agent final message is not a prerequisite for auditing a settled candidate.
Conversely an audit cannot change the model's failed/incomplete phase result.
This owner activity has a separate explicit validation grant, zero model calls,
and carries the entire integration lineage cost instead of restarting it.
"""
import fcntl
import time
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json


def policy(seconds, request=None, capabilities=None):
    if type(seconds) is not int or not 60<=seconds<=7200:
        raise ValueError('owner validation grant must be 60..7200 seconds')
    if request is not None and (not isinstance(request,str) or not request.strip() or len(request.encode('utf-8'))>65536):
        raise ValueError('bounded nonempty trial natural language required')
    if request is None and capabilities or request is not None and not capabilities:
        raise ValueError('trial request and explicit owner capability scope are inseparable')
    if capabilities is not None and (not isinstance(capabilities,list) or any(not isinstance(v,str) or not v for v in capabilities) or len(set(capabilities))!=len(capabilities)):
        raise ValueError('unique capability IDs required')
    return dict(schema_version='repository-onboarding-policy-v1',validation_seconds=seconds,
        request=request,capabilities=sorted(capabilities or []),model_calls_allowed=0,
        target_execution_allowed=False)


def select_probe(workspace):
    """No silent fallback to an older candidate after a failed newer revision."""
    from .repository_adapter_bundle import retained
    jobs=workspace.jobs()
    probes=[p for p in jobs if strict_io.load(p/'spec.json').get('kind')=='adapter_probe']
    if not probes:raise ValueError('no retained adapter protocol probe')
    folder=probes[-1];spec=strict_io.load(folder/'spec.json')
    if not (folder/'job_result.json').is_file() or strict_io.load(folder/'job_result.json')['status']!='COMPLETE':
        raise ValueError('latest adapter probe is not complete; no fallback to an older success')
    key=spec['adapter_probe']['bundle_digest'];retained(workspace,key,executable=True)
    # No filesystem timestamp/order heuristic. An unprobed submission makes
    # automatic selection ambiguous; the owner may explicitly select a job.
    probed={strict_io.load(p/'spec.json')['adapter_probe']['bundle_digest'] for p in probes}
    for p in (workspace.owner/'adapter_candidates').glob('*/receipt.json'):
        if p.parent.name not in probed:
            raise ValueError('unprobed candidate exists; explicit probe selection required')
    return folder.name


def _artifact(path, root, base, basis='native_run'):
    return dict(root=root,path=Path(path).relative_to(base).as_posix(),sha256=file_digest(path),
        media_type='application/json',basis=basis,claim_scope='Owner finite independent adapter validation; not target acceptance.')


def publish_profile(output, probe, report, activity, selected):
    from .contracts.repository_profile import register_repository_profile
    output=Path(output);env=probe['environment'];repository=Path(env['repository'])
    records={Path(p).relative_to(repository).as_posix():sha for p,sha in env['files'].items() if repository in Path(p).parents}
    if not records:raise ValueError('environment has no repository runtime source inventory')
    immutable_json(output/'source_manifest.json',dict(files=records))
    source_refs={}
    for i,ref in enumerate(probe['manifest']['source_refs']):
        lines=(Path(probe['root'])/ref['path']).read_text().splitlines()
        index=next((n for n in range(ref['start']-1,ref['end']) if lines[n].strip()),None)
        if index is None:raise ValueError('empty native source reference')
        source_refs['native_'+str(i)]=dict(root='history',path=ref['path'],sha256=ref['sha256'],
            symbol=lines[index].strip(),line=index+1,context='Source evidence cited by internally authored adapter.',basis='native_verified')
    artifacts=dict(manifest=_artifact(output/'source_manifest.json','activity',output,'build'),
        base_validation=_artifact(output/'base/report.json','activity',output))
    caps=report['decision']['capabilities'];trial=None
    if selected['request'] is not None:
        if not set(selected['capabilities'])<=set(caps):
            raise ValueError('trial requests unvalidated capabilities: '+str(sorted(set(selected['capabilities'])-set(caps))))
        request=output/'trial_request.txt';request.write_text(selected['request'])
        artifacts['trial_request']=_artifact(request,'activity',output,'source_audit')
        artifacts['trial_request']['media_type']='text/plain'
        artifacts['trial_request']['claim_scope']='Owner-supplied natural-language trial request; not native execution evidence.'
        trial=dict(activity_id=activity,request_artifact_id='trial_request',capabilities=selected['capabilities'],
            scope='this_integration_target_only_not_reusable_registration')
    states={v['id']:('TRIAL_ADMITTED' if trial and v['id'] in trial['capabilities'] else 'BASE_VALIDATED' if v['id'] in caps else 'DRAFT')
        for v in probe['manifest']['capabilities']}
    qualification=dict(schema_version='adapter-qualification-v1',bundle_digest=report['bundle_digest'],
        environment_identity=report['environment_identity'],validation_artifact_id='base_validation',
        capability_states=states,trial=trial,limitations=report['limitations'])
    readiness=dict(status='partial',validated_scope='Finite single-shell base suite only. Target and changed-task reuse remain pending.',
        source_refs=list(source_refs),validation_artifact_ids=['base_validation'],gaps=['remaining_validation'])
    owner_plan=strict_io.load(output/'onboarding_plan.json')
    version='0.3.0' if owner_plan.get('reassessment_from') else '0.2.0' if owner_plan.get('extension_from') else '0.1.0'
    profile=dict(schema_version='repository-profile-v1',profile_id='adapter_'+report['bundle_digest'][:16],profile_version=version,
        definition_status='confirmed',repository=dict(repository_id=env['repository_id'],display_name=env['repository_id'],
            source_root='repository',version_identity=dict(kind='source_manifest',value=strict_io.content_hash(records),
                scope='Explicit environment runtime files inside repository; not a whole-tree identity.',dirty_state='not_available',
                file_count=len(records),manifest_artifact_id='manifest',records_key='files',path_mode='repository_relative',
                limitations=['Full execution environment is separately bound by environment_identity.']),
            source_refs=list(source_refs),limitations=report['limitations']),
        source_refs=source_refs,artifacts=artifacts,builds={},interfaces={},native_examples={},metrics={},observers={},
        readiness={axis:dict(readiness) for axis in ('capability','adaptation','observation')},
        gaps=dict(remaining_validation=dict(area='validation',status='open',description='Target E2E and unchanged-adapter second-task reuse not completed.',
            blocking_for=['reusable adapter registration'],source_refs=list(source_refs),artifact_refs=['base_validation'])),
        adapter_qualification=qualification)
    roots=dict(repository=str(repository),history=probe['root'],activity=str(output))
    immutable_json(output/'profile_roots.json',roots)
    return register_repository_profile(profile,output/'profiles',roots)


def verify_profile_qualification(profile, roots):
    from .adapter_base_validation import verify
    q=profile['adapter_qualification'];art=profile['artifacts'][q['validation_artifact_id']]
    path=strict_io.confined(Path(roots[art['root']]),art['path'])
    if file_digest(path)!=art['sha256']:raise ValueError('qualification artifact changed')
    report=verify(path.parent)
    if report['decision']['state']!='BASE_VALIDATED':raise ValueError('base validation did not pass')
    if q['bundle_digest']!=report['bundle_digest'] or q['environment_identity']!=report['environment_identity']:
        raise ValueError('qualified adapter/environment identity differs')
    known=set(report['decision']['capabilities'])|set(report['decision']['unqualified_capabilities'])
    if set(q['capability_states'])!=known:raise ValueError('capability inventory differs')
    for name,state in q['capability_states'].items():
        if (state!='DRAFT')!=(name in report['decision']['capabilities']):
            raise ValueError('unvalidated capability promotion or qualified capability hidden')
    trial=q['trial']
    if trial is not None:
        # The request and capability scope were owner-frozen before validation,
        # not selected after the results or supplied by a candidate PASS string.
        plan=strict_io.load(path.parent.parent/'onboarding_plan.json')
        if digest(plan)!=trial['activity_id'] or plan['policy']['capabilities']!=trial['capabilities']:
            raise ValueError('trial is not bound to its owner integration activity')
        request_art=profile['artifacts'][trial['request_artifact_id']]
        request_path=strict_io.confined(Path(roots[request_art['root']]),request_art['path'])
        if request_path.read_text()!=plan['policy']['request']:raise ValueError('trial request differs')


def advance(root, output, selected, job=None, extension_from=None, reassessment_from=None):
    """One bounded owner activity; duplicate calls read the result, never rerun."""
    from .agent_workspace import Workspace
    from .workspace_revision import accounting
    from .adapter_reference_validation import archived_probe
    from .adapter_base_validation import run, verify, extend, reassess
    if extension_from is not None and reassessment_from is not None:raise ValueError('choose new validation or retained-evidence reassessment, not both')
    w=Workspace(Path(root).absolute()); output=Path(output).absolute()
    selected=policy(selected['validation_seconds'],selected['request'],selected['capabilities'] or None)
    if w.authority.get('repository_onboarding') is not None and w.authority['repository_onboarding']!=selected:
        raise ValueError('cannot override the frozen owner onboarding policy')
    if output!=output.resolve() or output==w.root or w.root in output.parents or output in w.root.parents:
        raise ValueError('owner activity must be a separate nonredirected directory')
    with (w.owner/'session.lock').open('a+b') as lock:
        try:fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('integration model still active')
        cost=accounting(w.root)
        key=job or select_probe(w);probe=archived_probe(w.root,key)
        extension=None
        if extension_from is not None or reassessment_from is not None:
            prior=Path(extension_from if extension_from is not None else reassessment_from).absolute();base=verify(prior)
            if base['bundle_digest']!=digest(probe['manifest']) or base['environment_identity']!=probe['environment']['identity']:
                raise ValueError('capability extension cannot replace adapter/environment')
            extension=dict(path=str(prior),report_sha256=file_digest(prior/'report.json'))
        plan=dict(schema_version='repository-onboarding-plan-v1',workspace=str(w.root),job=key,
            archived_identity=probe['identity'],bundle_digest=digest(probe['manifest']),policy=selected,
            inherited_integration_accounting=cost,validator_sha256=file_digest(__file__))
        if extension is not None:plan['reassessment_from' if reassessment_from is not None else 'extension_from']=extension
        suffix=('_reassessment_' if reassessment_from is not None else '_extension_')+extension['report_sha256'] if extension else ''
        claim=w.owner/'base_validation_claims'/(digest(probe['manifest'])+suffix+'.json')
        expected=dict(output=str(output),activity_id=digest(plan))
        if claim.exists():
            if strict_io.load(claim)!=expected:raise ValueError('candidate already has an owner validation activity; no budget-reset replay')
            if not (output/'result.json').is_file():raise ValueError('owner validation unresolved; inspect retained processes, do not relaunch')
            result=strict_io.load(output/'result.json')
            if result['status'] in ('BASE_VALIDATED','TRIAL_ADMITTED'):verify(output/'base')
            return result
        if output.exists():raise ValueError('fresh owner activity output required')
        output.mkdir(parents=True)
        immutable_json(output/'onboarding_plan.json',plan);immutable_json(claim,expected)
        start=time.monotonic();launches=[0]
        def checkpoint(reservation):
            if time.monotonic()-start+reservation>selected['validation_seconds']:
                raise ValueError('owner validation wall-time grant exhausted before next launch')
            if launches[0]>=32:raise ValueError('owner validation process count exhausted')
            launches[0]+=1
        try:
            if reassessment_from is not None:
                report=reassess(w.root,key,output/'base',checkpoint,extension['path'])
            elif extension is not None:
                report=extend(w.root,key,output/'base',checkpoint,extension['path'],selected['capabilities'])
            else:
                report=run(w.root,key,output/'base',checkpoint)
            profile=None;status=report['decision']['state']
            missing=sorted(set(selected['capabilities'])-set(report['decision']['capabilities']))
            if status=='BASE_VALIDATED':
                scope=policy(selected['validation_seconds']) if missing else selected
                profile=publish_profile(output,probe,report,digest(plan),scope)
                if selected['request'] is not None and not missing:status='TRIAL_ADMITTED'
            result=dict(status=status,profile=profile,base_decision=report['decision'],unvalidated_trial_capabilities=missing)
        except Exception as exc:
            result=dict(status='OWNER_VALIDATION_INCOMPLETE',error=type(exc).__name__+': '+str(exc))
        result.update(schema_version='repository-onboarding-result-v1',activity_id=digest(plan),
            inherited_integration_accounting=cost,owner_validation_seconds=time.monotonic()-start,
            launch_reservations=launches[0],model_invocations=0,scene_accepted=False,adapter_registered=False,
            target_execution_allowed=False,
            target_requirements_coverage='NOT_ASSESSED_BY_BASE_SUITE',
            target_child_handoff='NOT_STARTED_REQUIRES_IMMUTABLE_CHILD',scope='Automatic base validation and scoped trial eligibility; not target execution.')
        immutable_json(output/'result.json',result)
        return result


def require_trial(registry, profile_id, version, roots, request, required_capabilities,
                  bundle_digest, environment_identity, activity_id):
    """Owner handoff gate; scoped eligibility, NOT a target acceptance result."""
    from .contracts.repository_profile import load_registered_repository_profile
    profile=load_registered_repository_profile(registry,profile_id,version,roots)
    q=profile.get('adapter_qualification')
    if q is None or q['trial'] is None:raise ValueError('no integration-scoped trial admission')
    if q['bundle_digest']!=bundle_digest or q['environment_identity']!=environment_identity:
        raise ValueError('trial adapter/environment identity mismatch')
    trial=q['trial']
    if trial['activity_id']!=activity_id:raise ValueError('trial belongs to another integration activity')
    art=profile['artifacts'][trial['request_artifact_id']]
    path=strict_io.confined(Path(roots[art['root']]),art['path'])
    if path.read_text()!=request:raise ValueError('trial request differs; not a reusable registration')
    if not required_capabilities or not set(required_capabilities)<=set(trial['capabilities']):
        raise ValueError('target requires capabilities outside this trial admission')
    return dict(activity_id=activity_id,bundle_digest=bundle_digest,environment_identity=environment_identity,
        request_sha256=file_digest(path),capabilities=trial['capabilities'],state='TRIAL_ADMITTED',
        scene_accepted=False,adapter_registered=False,target_execution_allowed=False,
        remaining_gate='Independent public-NL requirements coverage and immutable target-child authority; a caller-selected capability subset cannot authorize a target.')
