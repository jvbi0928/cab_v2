"""Explicit incremental integration revisions with inherited accounting.

This does not grant a target trial, silently resume a changed implementation,
or treat a new model thread as zero cost. Original receipts remain untouched.
"""
import fcntl
from pathlib import Path
import tempfile

from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json


def model_turn_charge(folder):
    """Proven prelaunch refusal is an attempt, not a model launch.

    Missing/ambiguous launch evidence stays charged; never refund unknown tails.
    """
    row=strict_io.load(Path(folder)/'result.json')
    if (row.get('model_started') is False and row.get('status')=='TOKEN_BUDGET_EXHAUSTED' and
            row.get('charged_seconds')==0 and not row.get('usage') and not row.get('unknown_token_reserve') and
            not any((Path(folder)/name).exists() for name in ('process_launch_reservation.json','model_process_identity.json','invocation.json','events.jsonl'))):
        return 0
    return 1


def accounting(root):
    from .agent_workspace import Workspace
    from .workflow_budget import process_identity
    w=Workspace(Path(root).absolute())
    if w.running():raise ValueError('settle parent jobs before creating a revision')
    cfg=strict_io.load(w.owner/'model_config.json')
    inherited=cfg.get('inherited_accounting',{})
    state_path=w.owner/'session_state.json'
    unstarted=not state_path.exists() and not state_path.is_symlink()
    if unstarted:
        # A prepare-only knowledge/environment handoff need not launch a model
        # just to create a thread. Never infer zero new usage after ANY activity
        # when its durable state is missing; that requires reconciliation.
        activity=('turns','tasks','tools','jobs','service_recovery')
        if any(p.exists() and any(p.iterdir()) for p in (w.owner/name for name in activity)):
            raise ValueError('missing durable session state after activity; reconcile before accounting')
        state=dict(usage=dict(inherited.get('usage',dict(input_tokens=0,output_tokens=0,
            total_tokens=0,cached_input_tokens=0))))
    else:state=strict_io.load(state_path)
    files={};seconds=inherited.get('charged_author_seconds',0.);unknown=inherited.get('unknown_token_reserve',0)
    turns=sorted((w.owner/'turns').iterdir())
    for folder in turns:
        if not (folder/'result.json').is_file():raise ValueError('unsettled parent model turn')
        row=strict_io.load(folder/'result.json')
        identity_path=folder/'client_identity.json'
        if identity_path.is_file():
            identity=strict_io.load(identity_path)
            if identity.get('pid') and process_identity(identity['pid'])==identity:
                raise ValueError('parent model client is still active')
        seconds+=max(0,row.get('charged_seconds',0)-row.get('owner_wait_seconds',0))
        unknown+=row.get('unknown_token_reserve',0)
    for p in (w.owner/'service_recovery').glob('retry_*.json'):seconds+=strict_io.load(p)['charged_seconds']
    patterns=['authority.json','model_config.json','session_state.json','turns/*/result.json',
        'turns/*/request.json','jobs/*/spec.json','jobs/*/job_result.json','tools/*/request.json','tools/*/result.json',
        'service_recovery/retry_*.json']
    for pattern in patterns:
        for path in w.owner.glob(pattern):
            strict_io.confined(w.owner,path.relative_to(w.owner).as_posix())
            files[path.relative_to(w.owner).as_posix()]=file_digest(path)
    jobs=w.jobs();tools=list((w.owner/'tools').iterdir())
    if any(not (p/'result.json').is_file() for p in tools):raise ValueError('parent tool call is unsettled')
    usage=state['usage']
    if usage.get('total_tokens',usage['input_tokens']+usage['output_tokens'])!=usage['input_tokens']+usage['output_tokens']:
        raise ValueError('parent cumulative token counters disagree')
    complete=inherited.get('usage_complete',True) and all(strict_io.load(p/'result.json').get('usage_complete',False) for p in turns)
    result=dict(parent=str(w.root),parent_files=files,parent_files_digest=digest(files),usage=usage,
        unknown_token_reserve=unknown,usage_complete=complete,charged_author_seconds=seconds,
        charged_model_turns=inherited.get('charged_model_turns',0)+sum(model_turn_charge(p) for p in turns),
        remaining_job_count=w.limits['max_jobs']-len(jobs),
        remaining_job_seconds=w.limits['max_total_job_seconds']-sum(strict_io.load(p/'job_result.json')['charged_seconds'] for p in jobs),
        remaining_tool_calls=w.limits['max_tool_calls']-len(tools),
        scope='Selected parent revision chain only; observed cumulative usage includes cached input, unknown tails stay reserved. Not a new cold trial or a claim to include unrelated historical experiments.')
    unpriced=inherited.get('unpriced_token_tail_turns',0)+sum(bool(strict_io.load(p/'result.json').get('unknown_token_tail_unbounded')) for p in turns)
    if unpriced or cfg.get('token_policy')=='metered_validation':result['unpriced_token_tail_turns']=unpriced
    if unstarted:result['model_state_origin']='unstarted_configuration_inherited_usage_only'
    return result


def verify(workspace):
    path=workspace.owner/'revision.json'
    if not path.is_file():return {}
    row=strict_io.load(path)
    for name,sha in row.get('external_bindings',{}).items():
        if Path(name).is_symlink() or file_digest(name)!=sha:raise ValueError('revision external settlement evidence changed')
    expected=row['inherited_accounting'];current=accounting(expected['parent'])
    claim=strict_io.load(Path(expected['parent'])/'owner/revision_successor.json')
    if row.get('interpretation_handoff'):
        from .repository_interpretation_recovery import verify_ownership
        root=Path(row['interpretation_handoff'])
        if root/'workspace'!=workspace.root or file_digest(root/'handoff.json')!=row.get('handoff_sha256'):
            raise ValueError('interpretation recovery workspace identity changed')
        verify_ownership(root,expected)
    elif claim!=dict(child=str(workspace.root),parent_accounting_digest=digest(expected)):
        raise ValueError('revision does not own the unique parent budget handoff')
    if current!=expected:raise ValueError('parent revision changed after handoff; no budget or evidence reset permitted')
    return expected


def prepare(parent,job,destination,request,sources,environment,limits,knowledge_mode,onboarding=None,adapter_source=None,
            components=None,experiment_authorization=None,validation_authorization=None,knowledge_snapshot=None):
    from .agent_workspace import Workspace
    parent=Path(parent).resolve();destination=Path(destination).resolve()
    w=Workspace(parent)
    # Same locks as cooperating session/tool owners. Retain the claim even if
    # preparation fails: silently creating another child would double-spend.
    with (w.owner/'session.lock').open('a+b') as lease:
        try:fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('parent model session still owns the workspace')
        try:
            with w.lock():
                if (w.owner/'revision_successor.json').exists():
                    raise ValueError('parent already handed off to a revision; never branch its budget')
                return _prepare(parent,job,destination,request,sources,environment,limits,knowledge_mode,onboarding,adapter_source,
                    components,experiment_authorization,validation_authorization,knowledge_snapshot)
        finally:fcntl.flock(lease.fileno(),fcntl.LOCK_UN)


def _prepare(parent,job,destination,request,sources,environment,limits,knowledge_mode,onboarding=None,adapter_source=None,
             components=None,experiment_authorization=None,validation_authorization=None,knowledge_snapshot=None):
    from .adapter_reference_validation import archived_probe
    from .agent_workspace import create,Workspace
    from .repository_knowledge_transfer import snapshot as repository_snapshot
    from .workspace_session import configure
    parent=Path(parent).absolute();destination=Path(destination).absolute()
    if destination==parent or parent in destination.parents or destination in parent.parents:
        raise ValueError('revision must be a separate workspace, not overwrite/nest the parent')
    # A completed target may own the cumulative budget while its adapter was
    # authored earlier. Never interpret a target job as an integration probe,
    # or restart accounting from the older adapter author's workspace.
    adapter_source=Path(adapter_source).resolve() if adapter_source is not None else parent
    evidence=archived_probe(adapter_source,job);cost=accounting(parent)
    cfg=strict_io.load(parent/'owner/model_config.json')
    from .validation_authorization import model_bounds,validate as validate_grant
    grant=validate_grant(validation_authorization) if validation_authorization is not None else None
    model_limits=model_bounds(cfg,grant)
    if experiment_authorization is not None:
        from .repository_experiment import validate_authorization
        validate_authorization(experiment_authorization)
        if onboarding is not None:raise ValueError('experiment is not automatic onboarding validation')
    previous=Workspace(parent)
    same_knowledge_mode=previous.authority.get('knowledge_mode','engineering')==knowledge_mode
    repository_knowledge=repository_snapshot(previous) if same_knowledge_mode else None
    selected_snapshot=previous.owner/'knowledge_snapshot.json' if same_knowledge_mode and previous.authority.get('knowledge_snapshot') else None
    knowledge_revision=None
    if knowledge_snapshot is not None:
        if knowledge_mode!='engineering':raise ValueError('explicit knowledge revision requires engineering mode')
        from .experience.store import read_snapshot
        from .agent_workspace import canonical_directory
        selected_snapshot=canonical_directory(Path(knowledge_snapshot).absolute())
        snapshot=read_snapshot(selected_snapshot)
        knowledge_revision=dict(previous=previous.authority.get('knowledge_snapshot'),
            selected_path=str(selected_snapshot),selected_sha256=file_digest(selected_snapshot),
            snapshot_id=snapshot['snapshot_id'],scope='Owner-selected maintained knowledge, not autonomous learning or target answers')
    if model_limits['max_tokens'] is not None and cost['usage']['input_tokens']+cost['usage']['output_tokens']+cost['unknown_token_reserve']>=model_limits['max_tokens']:
        raise ValueError('original integration token grant, including unknown tails, is exhausted')
    bounds=dict(limits)
    bounds.update(max_jobs=cost['remaining_job_count'],max_tool_calls=cost['remaining_tool_calls'],
        max_total_job_seconds=int(cost['remaining_job_seconds']))
    if grant:
        bounds['max_jobs']+=grant['additional_job_count']
        bounds['max_tool_calls']+=grant['additional_tool_calls']
        bounds['max_total_job_seconds']+=grant['additional_job_seconds']
    if min(bounds['max_jobs'],bounds['max_tool_calls'],bounds['max_total_job_seconds'])<=0:
        raise ValueError('original integration execution/tool grant exhausted')
    if destination.exists():raise ValueError('revision destination already exists')
    immutable_json(parent/'owner/revision_successor.json',dict(child=str(destination),parent_accounting_digest=digest(cost)))
    manifest=evidence['manifest'];key=digest(manifest)
    with tempfile.TemporaryDirectory(prefix='cba_revision_sources_') as temp:
        seed=Path(temp);immutable_json(seed/'manifest.json',manifest)
        immutable_json(seed/'provenance.json',dict(parent=str(parent),adapter_source=str(adapter_source),job=job,bundle_digest=key,
            environment_transition=dict(previous=manifest['environment_identity'],requested=environment),
            origin='Exact previously internal-authored candidate; new revision requires its own submission and tests',
            candidate_answers_changed_by_owner=False,experiment_design='incremental_revision_not_cold'))
        for name in ('notes.md','handoff.md'):
            path=adapter_source/'work'/name
            if path.is_file() and not path.is_symlink() and path.stat().st_size<=65536:
                (seed/name).write_bytes(path.read_bytes())
        sources=dict(sources)
        if 'revision' in sources:raise ValueError('revision source alias is owner-reserved')
        sources['revision']=str(seed)
        w=create(destination,request,sources,repository_environment=environment,mainline=True,
            limits=bounds,knowledge_mode=knowledge_mode,onboarding=onboarding,
            components=components,experiment_authorization=experiment_authorization,
            repository_knowledge=repository_knowledge,
            knowledge_snapshot=selected_snapshot)
    if knowledge_revision is not None:
        if strict_io.load(w.owner/'knowledge_snapshot.json')['snapshot_id']!=knowledge_revision['snapshot_id']:
            raise ValueError('selected knowledge changed during revision preparation')
        knowledge_revision['frozen_sha256']=w.authority['knowledge_snapshot']['sha256']
    for name,sha in manifest['files'].items():
        data=(adapter_source/'owner/adapter_candidates'/key/'files'/name).read_bytes()
        import hashlib
        if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('parent candidate changed during revision seed')
        target=strict_io.confined(w.root,name,must_exist=False);target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    origin=dict(schema_version='workspace-integration-revision-v1',parent_bundle_digest=key,parent_probe_identity=evidence['identity'],
        inherited_accounting=cost,environment_changed=manifest['environment_identity']!=w.authority['repository_environment']['identity'],
        same_model_thread=False,context_restoration='source/revision notes, manifest, provenance plus exact candidate working files',
        repository_knowledge_continuity='SOURCE_BOUND_REFERENCES_RETAINED' if same_knowledge_mode else 'EXCLUDED_BY_EXPLICIT_KNOWLEDGE_MODE_CHANGE',
        scope='Explicit new implementation/environment revision; not target trial, all-history ledger, or zero-modification reuse.')
    if adapter_source!=parent:
        origin['adapter_source']=str(adapter_source)
        origin['candidate_seed_scope']='Exact adapter files and adapter notes only; no previous target assets, configuration, jobs or trajectory'
    if grant is not None:origin['validation_authorization']=grant
    if knowledge_revision is not None:origin['knowledge_revision']=knowledge_revision
    if experiment_authorization is not None:
        origin['experiment_authorization']=experiment_authorization
        origin['scope']='Explicit unqualified repository experiment; prior accounting retained, no registration or independent target acceptance.'
    immutable_json(w.owner/'revision.json',origin)
    configure(w,model=cfg['model'],effort=cfg['reasoning_effort'],cli=cfg['cli'],auth_file=cfg['auth_file'],
        inherited_accounting=cost,**model_limits)
    verify(w)
    return w
