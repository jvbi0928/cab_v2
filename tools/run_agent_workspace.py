"""Internal coding workbench; does not grant scene/physics acceptance."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent.workspace_session import configure,Session


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--request',type=Path)
    p.add_argument('--source',action='append',default=[],help='explicit read-only source snapshot alias=/absolute/directory')
    p.add_argument('--component-installation',type=Path,help='Explicit owner asset-tool installation JSON, available to repository adaptation as well as target workspaces; not a solver/runtime override')
    p.add_argument('--repository-environment',type=Path,
        help='Owner-selected environment JSON; permits isolated repository experiments without a prewritten adapter, NOT scene acceptance')
    p.add_argument('--cipc-upstream-environment',action='store_true',
        help='Use the verified pristine upstream installation as an experimentation environment, without an RPC port or full-state requirement')
    p.add_argument('--cipc-observed-environment',action='store_true',
        help='Explicitly select the verified read-only shell observation build and its native headers; not a pristine binary or a registered adapter')
    p.add_argument('--revision-parent',type=Path,help='Settled parent integration workspace; restores exact candidate/notes and inherits accounting, not a cold trial')
    p.add_argument('--revision-job',help='Completed parent adapter probe used as immutable revision source')
    p.add_argument('--revision-adapter-source',type=Path,help='If the budget parent is a later target, select the original adapter probe workspace separately; does not reset costs or import target assets')
    p.add_argument('--validation-authorization',type=Path,help='Explicit owner metered-validation continuation; all historical accounting is preserved')
    p.add_argument('--revision-knowledge-snapshot',type=Path,help='Explicit maintained engineering snapshot for a new revision; old records and source-bound notes remain preserved')
    p.add_argument('--resume-message',type=Path)
    p.add_argument('--seconds',type=int,default=600)
    p.add_argument('--tokens',type=int,help='Explicit integration allowance required with a repository environment; legacy coding default 750000')
    p.add_argument('--tokens-per-turn',type=int,help='Explicit per-turn integration allowance required; legacy coding default 300000. Both remain cumulative grants, not expected usage.')
    p.add_argument('--job-seconds',type=int,default=180,help='Explicit per-experiment wall-time allowance')
    p.add_argument('--job-memory-mib',type=int,default=2048,help='Per-process address-space ceiling, not a tree RSS hard quota')
    p.add_argument('--knowledge-mode',choices=('engineering','cold'),default='engineering',
        help='Cold excludes historical reference import; general methods and source/tool documentation remain available')
    p.add_argument('--prepare-only',action='store_true',help='Create workspace and bind existing model configuration; no model call')
    p.add_argument('--mainline',action='store_true',help='Explicitly enable mainline/cooperative handoff for a fresh generic coding workspace, even without a repository environment; never migrates old workspaces')
    p.add_argument('--validation-seconds',type=int,help='Explicit additional owner-only validation ceiling; no model budget increase')
    p.add_argument('--trial-request',type=Path,help='Natural language for this integration trial only; does not launch a target')
    p.add_argument('--trial-capability',action='append',default=[],help='Owner trial scope; must independently pass the base suite')
    p.add_argument('--reconcile',action='store_true',help='Only settle a lost client after verifying recorded processes are dead; no model/job restart')
    a=p.parse_args()
    if a.mainline and (a.resume_message or a.reconcile or a.revision_parent):
        p.error('--mainline selects policy only for a fresh workspace; existing policies cannot be changed on resume')
    if a.component_installation and (a.resume_message or a.reconcile):
        p.error('resume/reconcile cannot change the frozen component installation')
    from clothbenchagent.workspace_session import validate_turn_seconds
    try:validate_turn_seconds(a.seconds)
    except ValueError as exc:p.error(str(exc))
    onboarding=None
    if a.validation_seconds is not None:
        from clothbenchagent.repository_onboarding import policy
        onboarding=policy(a.validation_seconds,a.trial_request.read_text() if a.trial_request else None,a.trial_capability or None)
    elif a.trial_request or a.trial_capability:p.error('trial scope requires --validation-seconds')
    if onboarding and (a.resume_message or a.reconcile):p.error('resume cannot change the frozen owner validation policy')
    if sum(bool(v) for v in (a.repository_environment,a.cipc_upstream_environment,a.cipc_observed_environment))>1:
        p.error('choose one explicit repository environment')
    if bool(a.revision_parent)!=bool(a.revision_job):p.error('revision requires both parent and job')
    if a.revision_adapter_source and not a.revision_parent:p.error('adapter source requires a revision budget parent')
    if a.revision_knowledge_snapshot and not a.revision_parent:p.error('knowledge revision requires a revision budget parent')
    if a.revision_parent and (a.tokens is not None or a.tokens_per_turn is not None):
        p.error('revision inherits original model grants; do not reset them with --tokens')
    if (a.repository_environment or a.cipc_upstream_environment or a.cipc_observed_environment) and not a.revision_parent and (a.tokens is None or a.tokens_per_turn is None):
        p.error('first-time repository integration requires explicit --tokens and --tokens-per-turn; do not silently apply the small legacy coding allowance')
    if a.tokens is None:a.tokens=750000
    if a.tokens_per_turn is None:a.tokens_per_turn=300000
    if a.reconcile:
        if a.request or a.source or a.prepare_only or a.resume_message or a.repository_environment or a.cipc_upstream_environment or a.cipc_observed_environment or a.revision_parent:p.error('reconciliation is a separate owner operation')
        print(json.dumps(Session(a.output).reconcile(),ensure_ascii=False));return 0
    if a.resume_message:
        if a.request or a.source or a.prepare_only or a.repository_environment or a.cipc_upstream_environment or a.cipc_observed_environment or a.revision_parent:p.error('resume only the existing frozen workspace')
        result=Session(a.output).run_task(a.resume_message.read_text(),a.seconds)
    else:
        if a.request is None:p.error('--request is required for a fresh workspace')
        sources={}
        for item in a.source:
            if '=' not in item:p.error('source syntax alias=/absolute/directory')
            alias,path=item.split('=',1)
            if alias in sources:p.error('duplicate source alias')
            sources[alias]=path
        from clothbenchagent.contracts.strict_io import load
        components=load(a.component_installation) if a.component_installation else None
        if components is not None:
            from clothbenchagent.workspace_components import register,sources as component_sources
            extra=component_sources(register(components))
            if set(extra).intersection(sources):p.error('component source aliases are owner-reserved')
            sources.update(extra)
        environment=load(a.repository_environment) if a.repository_environment else None
        if a.cipc_upstream_environment or a.cipc_observed_environment:
            from clothbenchagent.cipc_solver_policy import experimentation_environment
            environment=experimentation_environment('full_state' if a.cipc_observed_environment else 'native_driver')
            repository=Path(environment['repository'])
            # Only original source text and runtime files, not legacy ports,
            # old target drivers/assets or observation implementations.
            if not sources:
                sources={'drivers':str(repository/'Python/Drivers'),'library':str(repository/'Library')}
                from clothbenchagent.cipc_solver_policy import installation
                from clothbenchagent.repository_reference import example_sources
                sources.update(example_sources(repository,installation()['reference']))
            if a.cipc_observed_environment:
                from clothbenchagent.cipc_solver_policy import runtime_installation
                build=Path(runtime_installation('full_state')['build'])
                sources['observer']=str(Path(load(build/'build_manifest.json')['include_overlay']))
                sources['observation_contract']=str(ROOT/'docs/native_readback_contracts')
        limits=dict(max_job_seconds=a.job_seconds,max_address_space_bytes=a.job_memory_mib*1024**2)
        if a.revision_parent:
            if environment is None:p.error('revision needs an explicit authorized repository environment')
            from clothbenchagent.workspace_revision import prepare
            workspace=prepare(a.revision_parent,a.revision_job,a.output,a.request.read_text(),sources,environment,limits,a.knowledge_mode,onboarding,
                adapter_source=a.revision_adapter_source,components=components,
                validation_authorization=load(a.validation_authorization) if a.validation_authorization else None,
                knowledge_snapshot=a.revision_knowledge_snapshot)
        else:
            workspace=create(a.output,a.request.read_text(),sources,
                repository_environment=environment,components=components,mainline=a.mainline or environment is not None,limits=limits,knowledge_mode=a.knowledge_mode,onboarding=onboarding)
            configure(workspace,max_tokens=a.tokens,tokens_per_turn=a.tokens_per_turn)
        if a.prepare_only:result=dict(status='WORKSPACE_PREPARED_NO_MODEL',scene_accepted=False)
        else:result=Session(a.output).run_task(seconds=a.seconds)
    workspace=Workspace(a.output)
    if workspace.authority.get('repository_environment') and not a.prepare_only:
        from clothbenchagent.repository_adapter_bundle import stage_result
        from clothbenchagent.contracts.scene_package import digest,immutable_json
        stage=stage_result(workspace,result)
        record=workspace.owner/'onboarding_stage_results';record.mkdir(exist_ok=True)
        path=record/(digest(result)+'.json')
        result=dict(result,repository_onboarding=stage)
        if workspace.authority.get('repository_onboarding'):
            from clothbenchagent.repository_onboarding import advance
            try:
                owner=advance(workspace.root,workspace.root.parent/(workspace.root.name+'_validation'),
                    workspace.authority['repository_onboarding'])
            except (ValueError,OSError) as exc:
                owner=dict(status='OWNER_VALIDATION_NOT_STARTED',error=str(exc),scene_accepted=False)
            result['owner_validation']=owner
            # Do not rewrite AGENT_STAGE_INCOMPLETE into AGENT_TASK_COMPLETE.
            stage['independent_validation']=owner['status']
        if not path.exists():immutable_json(path,stage)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return 0 if stage['status']=='DRAFT_RETAINED_NOT_VALIDATED' else 2
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if result['status'] in ('AGENT_TASK_COMPLETE','WORKSPACE_PREPARED_NO_MODEL') else 2


if __name__=='__main__':sys.exit(main())
