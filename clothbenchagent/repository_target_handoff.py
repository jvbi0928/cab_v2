"""Owner handoff into the shared NL/asset/short-run/check/delivery workflow.

One successor owns the integration balance, including failed interpretation.
The old workspace and its usage are never rewritten. Additional grants are
explicit owner input, not model-selected and not counted as actual usage.
"""
import fcntl
import shutil
from pathlib import Path
from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json

ENV_FIELDS=('schema_version','repository_id','repository','python','python_prefix','files','module_roots','preloads','required_envelope')


def grant(value):
    strict_io.exact_fields(value,{'additional_tokens','additional_tool_calls','reason'})
    for name in ('additional_tokens','additional_tool_calls'):
        if type(value[name]) is not int or value[name]<0:raise ValueError('nonnegative explicit grant increment required')
    if not isinstance(value['reason'],str) or not 1<=len(value['reason'])<=2000:
        raise ValueError('owner authorization/reason required; no implicit budget reset')
    return value


def reserve(selection,root,extension,parser_tokens=1500000,budget_parent=None,authorization=None):
    from .agent_workspace import Workspace
    from .workspace_revision import accounting
    from .adapter_reference_validation import archived_probe
    from .validation_authorization import validate as validate_authorization,model_bounds
    if authorization is not None:authorization=validate_authorization(authorization)
    extension=grant(extension);root=Path(root).absolute();parent=Workspace(Path(budget_parent or selection['workspace']).absolute())
    if budget_parent is not None:
        from .repository_validation_trial import selected,verify as verify_trial
        if selected(selection):
            verify_trial(selection)
            validated=dict(parent_workspace=selection['accounting_parent'],validation_kind='unregistered_fullflow_validation')
        else:
            from .repository_task_reuse import verify as verify_reuse
            scope=strict_io.load(selection['task_scope']['path'])
            validated=verify_reuse(selection,scope['request'])
        if validated['parent_workspace']!=str(parent.root):raise ValueError('budget parent differs from explicit changed-task scope')
    if root!=root.resolve() or root==parent.root or parent.root in root.parents or root in parent.root.parents:
        raise ValueError('separate canonical target root required')
    if root.exists():raise ValueError('fresh target root required; recover existing handoff, never branch its budget')
    with (parent.owner/'session.lock').open('a+b') as lease:
        try:fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('integration model still active')
        with parent.lock():
            if (parent.owner/'revision_successor.json').exists():raise ValueError('integration balance already handed off')
            cost=accounting(parent.root);cfg=strict_io.load(parent.owner/'model_config.json')
            # The qualified adapter lives in the original integration probe;
            # a changed-task accounting parent contains target jobs instead.
            archived_probe(selection['workspace'],selection['job'])
            bounds=model_bounds(cfg,authorization);a=authorization or {}
            if bounds['max_tokens'] is None and extension['additional_tokens']:
                raise ValueError('metered validation has no finite additional token grant; use zero')
            total=None if bounds['max_tokens'] is None else bounds['max_tokens']+extension['additional_tokens']
            charged=cost['usage']['total_tokens']+cost['unknown_token_reserve']
            if parser_tokens<=0 or total is not None and total-charged<=parser_tokens:
                raise ValueError('insufficient shared token balance for interpretation and target; explicit extension required')
            if cost['remaining_tool_calls']+extension['additional_tool_calls']+a.get('additional_tool_calls',0)<=0:
                raise ValueError('shared tools exhausted; explicit extension required')
            if cost['charged_model_turns']>=bounds['max_turns'] or cost['charged_author_seconds']>=bounds['max_seconds']:
                raise ValueError('integration model-turn/time grant exhausted; owner must resolve before target launch')
            if min(cost['remaining_job_count']+a.get('additional_job_count',0),cost['remaining_job_seconds']+a.get('additional_job_seconds',0))<=0:
                raise ValueError('integration execution grant exhausted')
            extension=dict(extension,additional_tool_calls=extension['additional_tool_calls']+a.get('additional_tool_calls',0))
            root.mkdir(parents=True)
            row=dict(schema_version='repository-target-handoff-v1',selection=selection,
                inherited_accounting=cost,extension=extension,parser_token_reservation=parser_tokens,
                cumulative_token_ceiling=total,target_token_ceiling=None if total is None else total-parser_tokens,
                parser_reservation_is_not_usage=True,target_workspace=str(root/'workspace'),
                scope='Same integration lineage; exact adapter reused, fresh target assets, independent NL interpretation. Not a new cold trial.')
            if authorization is not None:row['validation_authorization']=authorization
            if total is None:row.update(parser_token_mode='observe_only',parser_nominal_limit_is_not_ceiling=True)
            if budget_parent is not None:
                mode=validated.get('validation_kind','changed_task')
                row.update(changed_task=mode=='changed_task',validation_kind=mode,adapter_provenance_workspace=selection['workspace'],
                    scope=mode+' validation in the same accounting lineage; exact qualified adapter and source-bound knowledge only. '
                    'Fresh target assets, no prior task/configuration/driver answer, no cost reset.')
            immutable_json(root/'handoff.json',row)
            immutable_json(parent.owner/'revision_successor.json',dict(child=str(root/'workspace'),parent_accounting_digest=digest(cost)))
    return row


def prepare(root,request,requirements,sources,components,limits=None):
    from .agent_workspace import create,Workspace
    from .workspace_session import configure
    from .workspace_revision import accounting,verify
    from .repository_knowledge_transfer import snapshot as repository_snapshot
    root=Path(root).absolute();h=strict_io.load(root/'handoff.json');s=h['selection']
    cost=h['inherited_accounting'];parent=Workspace(Path(cost['parent']).absolute())
    if accounting(parent.root)!=cost:raise ValueError('parent changed after target handoff')
    from .repository_interpretation_recovery import verify_ownership
    verify_ownership(root,cost)
    cfg=strict_io.load(parent.owner/'model_config.json')
    bounds=dict(limits or {})
    authorization=h.get('validation_authorization') or {}
    bounds.update(max_jobs=cost['remaining_job_count']+authorization.get('additional_job_count',0),
        max_tool_calls=cost['remaining_tool_calls']+h['extension']['additional_tool_calls'],
        max_total_job_seconds=int(cost['remaining_job_seconds']+authorization.get('additional_job_seconds',0)))
    task=root/'task_sources';task.mkdir()
    immutable_json(task/'requirements.json',requirements)
    immutable_json(task/'knowledge_task.json',dict(schema_version='knowledge-task-v1',query=request))
    sources=dict(sources,task=str(task))
    preparation=None
    if h.get('preparation_digest'):
        from .workspace_preparation import verify_bindings,GUIDANCE
        preparation=strict_io.load(root/'preparation_sources/manifest.json')
        if (digest(preparation)!=h['preparation_digest'] or preparation['parent']!=str(parent.root) or
                preparation['requirements_digest']!=digest(requirements)):
            raise ValueError('preparation handoff differs from original task or parent')
        verify_bindings(preparation)
        if 'preparation' in sources:raise ValueError('preparation source alias is owner-reserved')
        sources['preparation']=str(root/'preparation_sources')
    asset_instruction=(GUIDANCE if preparation else
        'The owner supplies only the exact qualified repository adapter, source evidence and generic asset tools, not old target assets/configuration. '
        'Use components and tool_help to generate fresh assets. ')
    prompt=request+'\n\n'+(
        'Read source/task/requirements.json and source/adaptation/PROTOCOL.md. This is the actual integration target, not another API probe. '
        +asset_instruction+' Reuse source-valid repository facts in the working briefing; investigate only task-relevant gaps in native examples. '
        'An exact input schema is not a parameter recommendation. Select justified parameters, commit_parameters and record mapping evidence. '
        'Retain useful newly established source-linked repository claims with remember_repository, not a scene-specific recipe. '
        'Missing optional notes do not block a normal solve or justify unrelated probes. '
        'Use adapter_status/tool_help(adapter_exec) for the qualified bundle and task contract. Do not reauthor that adapter or substitute native_exec. '
        'Read native_api.task_contract for exact object roles and source/qualified_adapter/files/ for the selected adapter implementation when semantics are unclear; '
        'configuration_schema alone does not define object role names. Do not guess aliases from another solver or legacy protocol example. '
        'Prepare an adapter task using the assets generated for this original task and your source-derived native configuration. '
        'Declare a target workflow_plan and plan_short_run, then adapter_exec with the complete requested schedule. '
        'The owner checks at the prefix, freezes configuration and continues the same process without a second launch. '
        'Use await_job; diagnose or observation_query after completion. Do not poll idle loops or cancel normal solves. '
        'Retain failures; initial attempt plus at most three repairs. No task/threshold changes, unrelated old-asset reuse or scenario-name shortcuts. '
        'Checking/delivery failures require service recovery, never simulation replay. Missing capability goes back to repository adaptation, not a hidden legacy port.')
    if requirements.get('clock_contract'):
        prompt+=' The original duration is immutable. Choose unspecified dt from actual repository sources, include clock in commit_parameters, then plan_short_run. A contact-required prefix is a minimum: the owner continues until required sampled contact plus a subsequent solve, without a new model command. '
    if requirements.get('schema_version')=='workspace-garment-requirements-v2':
        prompt+=(' Submit adapter-session-v3 schedule, not step_sizes: ordered initialization/static/motion stages. '
            'Initialization and static completion are verified_condition; motion is count. Choose bounded initialization '
            'dt/min_steps/max_steps using source/knowledge and your asset state. Copy initialization/static bounds consistently '
            'into the adapter configuration. Static dt is the requested dt, min_steps=static_seconds/dt, '
            'max_steps=(static_seconds+checking_policy.maximum_settling_seconds)/dt. There is no second qualification window. '
            'Motion min_steps=max_steps=motion_frames with the requested dt. Initialization must close seams and reach '
            'full committed forces before static; the owner verifies actual arrays, geometry and the continuous static window. '
            'Short-run count uses motion_frames, not total initialization steps. Leave an actual motion tail after short acceptance. '
            'Use only fresh garment component meshes and hash-bound registered body/ordered pose exports; include every pose as '
            'an auxiliary task asset, not an extra object. Mapping evidence lists the loaded objects only. '
            'Optional native residual/convergence are UNKNOWN here; do not write fictitious witnesses or use a legacy port. ')
        prompt+=(' New garment targets require initialization_plan on adapter_exec. Read its exact contract in native_api/tool_help. '
            'Explicitly choose source-supported natural decay or a covered native initialization-only intervention; '
            'bind its withdrawal step to the actual adapter controls, not just prose. Retain completed pre-intervention '
            'motion before any reset. A closed seam alone is not a settled state. Withdraw extra interventions and '
            'reach a safe, quiet, full-load endpoint before the ONE requested continuous static window; '
            'never zero velocity in static/motion or remove the target physical damping. '
            'Do not repeat an ineffective no-dissipation strategy without analyzing the retained pre-reset motion. '
            'The plan does not waive intersection checks or guarantee that dissipation cures contact failures. ')
    from .repository_validation_trial import selected as unregistered_trial
    if unregistered_trial(s):
        prompt+=' This is explicitly authorized END-TO-END VALIDATION of an UNREGISTERED adapter. Do not claim formal adapter qualification. Deferred reference-comparison findings remain warnings; keep the target mainline and all independent checks. '
    w=create(root/'workspace',prompt,sources,limits=bounds,
        repository_environment={k:parent.authority['repository_environment'][k] for k in ENV_FIELDS},
        components=components,mainline=True,short_run_admission=True,
        knowledge_mode=parent.authority.get('knowledge_mode','engineering'),
        knowledge_snapshot=parent.owner/'knowledge_snapshot.json' if parent.authority.get('knowledge_snapshot') else None,
        repository_knowledge=repository_snapshot(parent),
        parameter_contract=requirements.get('parameter_contract'),
        adapter_target=dict(selection=s,original_request=request))
    settlement=root/'parser_settlement.json'
    target_ceiling=h['target_token_ceiling']
    bindings={}
    if settlement.exists():
        from .repository_target_recovery import verify_settlement
        settled=verify_settlement(settlement)
        target_ceiling=None if h['cumulative_token_ceiling'] is None else h['cumulative_token_ceiling']-settled['charged_tokens']
        bindings=dict(settled['bindings'],**{str(settlement):file_digest(settlement)})
    if preparation:
        from .workspace_preparation import restore
        restore(w,preparation)
        bindings.update(preparation['bindings'])
        bindings[str(root/'preparation_sources/manifest.json')]=file_digest(root/'preparation_sources/manifest.json')
    revision=dict(schema_version='workspace-target-handoff-v1',inherited_accounting=cost,
        handoff_sha256=file_digest(root/'handoff.json'),extension=h['extension'],validation_authorization=h.get('validation_authorization'),
        same_model_thread=False,scope=h['scope'],external_bindings=bindings)
    if h.get('interpretation_parent'):revision['interpretation_handoff']=str(root)
    immutable_json(w.owner/'revision.json',revision)
    from .validation_authorization import model_bounds
    model_limits=model_bounds(cfg,h.get('validation_authorization'))
    model_limits['max_tokens']=target_ceiling
    if target_ceiling is not None:model_limits['tokens_per_turn']=min(cfg['tokens_per_turn'],target_ceiling)
    configure(w,model=cfg['model'],effort=cfg['reasoning_effort'],
        cli=cfg['cli'],auth_file=cfg['auth_file'],inherited_accounting=cost,**model_limits)
    verify(w)
    return w


def run_public(args):
    """Alternative adapter selection in the SAME public NL entry and services."""
    from .agent_workspace import Workspace
    from .workspace_scene import interpret,requirements,workspace_policy,execute
    from .model_provider_factory import provider
    from .workspace_components import register,sources as component_sources
    from .contracts.repository_profile import load_registered_repository_profile
    from .repository_environment import verify as verify_environment
    root=args.output.absolute();selection=strict_io.load(args.adapter_selection)
    request=args.text.read_text()
    if not request.strip() or len(request)>10000:raise ValueError('bounded original NL required')
    reuse=None
    if 'task_scope' in selection:
        from .repository_task_reuse import verify as verify_reuse
        reuse=verify_reuse(selection,request)
    from .repository_validation_trial import selected as is_validation_trial,verify as verify_trial
    validation_trial=is_validation_trial(selection)
    if validation_trial:verify_trial(selection,request)
    parent=Workspace(Path(selection['accounting_parent'] if validation_trial else reuse['parent_workspace'] if reuse else selection['workspace']).absolute())
    if args.knowledge or args.repository_profile or args.knowledge_snapshot or args.reference_library or args.knowledge_mode=='paper':
        raise ValueError('adapter target inherits its pinned integration knowledge; additional library/profile imports need an explicit new handoff policy, not silently ignored flags')
    for supplied,key in ((args.repository,'repository'),(args.python,'python')):
        if supplied is not None and str(Path(supplied).resolve())!=parent.authority['repository_environment'][key]:
            raise ValueError('target cannot change its qualified runtime '+key)
    if args.build is not None or args.resource_envelope is not None:
        raise ValueError('qualified adapter inherits exact runtime/build/resource identity; no target-time replacement')
    verify_environment(parent.authority['repository_environment'])
    q={}
    if not validation_trial:
        profile=load_registered_repository_profile(selection['registry'],selection['profile_id'],selection['version'],selection['roots'])
        q=profile.get('adapter_qualification') or {}
        if q.get('trial') is None:raise ValueError('no integration-scoped trial admission')
        art=profile['artifacts'][q['trial']['request_artifact_id']]
        if not reuse and strict_io.confined(Path(selection['roots'][art['root']]),art['path']).read_text()!=request:
            raise ValueError('original NL differs from scoped admission')
    from .repository_onboarding import require_trial
    from .adapter_reference_validation import archived_probe
    probe=archived_probe(selection['workspace'],selection['job'])
    if not reuse and not validation_trial:
        require_trial(selection['registry'],selection['profile_id'],selection['version'],selection['roots'],request,
            q['trial']['capabilities'],digest(probe['manifest']),parent.authority['repository_environment']['identity'],selection['activity_id'])
    if args.prepare_only:
        return dict(status='PREPARED_NO_MODEL_OR_SIMULATION',capability_states=q.get('capability_states',{'adapter':'DRAFT'}),
            target_requirements_coverage='NOT_YET_ASSESSED',scene_accepted=False)
    if not root.parent.is_dir() or shutil.disk_usage(root.parent).free<32*1024**3:
        raise ValueError('need an existing output parent with >=32 GiB free; no model or handoff started')
    available=next(int(r.split()[1])*1024 for r in Path('/proc/meminfo').read_text().splitlines() if r.startswith('MemAvailable:'))
    if available<16*1024**3:raise ValueError('need >=16 GiB available host memory before model/target launch')
    if args.integration_extension is None:raise ValueError('explicit integration-extension JSON required; zero increment is allowed if balance suffices')
    extension=strict_io.load(args.integration_extension)
    authorization=strict_io.load(args.validation_authorization) if getattr(args,'validation_authorization',None) else None
    # Installation is checked before reserving the lineage or interpreting NL.
    # Asset capability is not solver capability; admission still checks the
    # independently interpreted target against its observation provider.
    component_spec=strict_io.load(args.component_installation) if args.component_installation else dict(blender='/usr/local/bin/blender')
    components=register(component_spec)
    h=reserve(selection,root,extension,budget_parent=parent.root if reuse or validation_trial else None,authorization=authorization)
    readers=[];summary=None;w=None;stage='text_interpretation'
    try:
        policy=workspace_policy();policy.update(short_run_admission=True,mapping_review_required=True,execution_backend='qualified_adapter')
        policy['wearable_component_enabled']=bool(components.get('garment'))
        if 'cipc-passive-readback-v1' in probe['manifest']['execution'].get('observations',{}).values():
            policy.update(mixed_shell_volume=True,agent_clock_selection=True)
        req_input=dict(schema_version='production-request-v1',request_id=root.name,original_text=request,
            units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
        immutable_json(root/'request.json',req_input);immutable_json(root/'engineering_policy.json',policy)
        campaign=dict(root=str(root/'interpretation_budget'),campaign_id=root.name,skill_mode='off',
            limits=dict(max_calls=6,max_seconds=5400,max_tokens=h['parser_token_reservation']))
        if h.get('parser_token_mode')=='observe_only':campaign['token_mode']='observe_only'
        framework=Path(__file__).resolve().parents[1]
        access=dict(repository_root=str(framework),file_ids={'driver':'source'},max_file_bytes=4096,max_total_bytes=4096)
        readers=[provider(root,s,digest(req_input),campaign,access,[],300000) for s in ('author_extract','author_review')]
        plan=interpret(root,req_input,policy,readers);req=requirements(plan,policy)
        immutable_json(root/'requirements.json',req)
        from .repository_target_recovery import settle_parser
        immutable_json(root/'parser_settlement.json',settle_parser(root))
        # Reuse read-only repository sources, never previous task/revision files.
        excluded={'task','runtime','adaptation','revision','preparation','components','knowledge','geometry_reference','qualified_adapter'}
        sources={p.name:str(p) for p in (parent.root/'source').iterdir() if p.is_dir() and p.name not in excluded}
        sources.update(component_sources(components))
        stage='immutable_target_handoff'
        w=prepare(root,request,req,sources,component_spec,limits=dict(max_job_seconds=args.native_seconds,
            max_work_bytes=12*1024**3,max_file_bytes=256*1024**2,max_address_space_bytes=16*1024**3))
        stage='target_authoring_execution'
        summary=execute(w,req,seconds=args.model_seconds,delivery_required=args.render)
        summary={k:v for k,v in summary.items() if k!='attempts'}
        summary['workspace_result_sha256']=file_digest(w.owner/'scene_result.json')
    except Exception as exc:
        summary=dict(status='STOPPED',stage=stage,error=type(exc).__name__+': '+str(exc),scene_accepted=False)
    finally:
        if summary is None:summary=dict(status='INTERRUPTED',stage=stage,scene_accepted=False)
        summary['inherited_integration_usage']=h['inherited_accounting']['usage']
        summary['inherited_unknown_token_reserve']=h['inherited_accounting']['unknown_token_reserve']
        summary['explicit_extension']=extension
        summary['interpretation_budget']=readers[0].summary() if readers else None
        summary['scope']='Qualified Agent adapter in shared NL/assets/short-run/check/delivery services; not yet heterogeneous generality evidence.'
        if validation_trial:
            summary['scope']='Owner-authorized unregistered adapter in the same NL/assets/short-run/check/delivery services. Full-flow outcome does not waive deferred qualification findings.'
            summary['adapter_qualification']=verify_trial(selection,request)
        immutable_json(root/'result.json',summary)
    from .workspace_scene_recovery import RENDERABLE
    if w is not None and args.render and summary['status'] in RENDERABLE:
        from .workspace_postprocess import deliver
        summary=dict(summary,delivery=deliver(root))
    return summary
