"""Owner-brokered coding tools. Candidate programs never receive owner files.

This is an exploratory programming workspace, not a native-state verifier.
Subprocess output is always candidate evidence, never simulation acceptance.
"""
import base64
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import time
import zipfile

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from .codex_monitor import write
from .workflow_budget import process_identity
from .repository_investigation import TEXT_SUFFIXES, PRUNED, SENSITIVE_NAMES

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LIMITS = dict(max_jobs=30, max_job_seconds=180, max_total_job_seconds=1800,
    max_address_space_bytes=2*1024**3, max_file_bytes=32*1024**2,
    max_work_bytes=256*1024**2, max_work_files=4096, max_tool_calls=200)


def canonical_directory(path):
    p=Path(path)
    if not p.is_absolute() or p != p.resolve() or any(x.is_symlink() for x in (p,)+tuple(p.parents)):
        raise ValueError('canonical nonredirected directory required')
    return p


def relative_path(value):
    if not isinstance(value,str) or not value or len(value)>512 or '\\' in value or '\x00' in value:
        raise ValueError('bounded relative path required')
    p=PurePosixPath(value)
    if p.is_absolute() or '..' in p.parts or value != p.as_posix():
        raise ValueError('path traversal or noncanonical relative path')
    return p


def safe_path(root,value,exists=True):
    p=Path(root)/str(relative_path(value))
    if any(x.is_symlink() for x in (p,)+tuple(p.parents)) or p.resolve()!=p:
        raise ValueError('redirected path rejected')
    if exists and not p.exists():raise ValueError('missing workspace path')
    if p.exists() and not (p.is_file() or p.is_dir()):raise ValueError('special workspace file rejected')
    return p


def inventory(root, limits):
    rows={};total=0
    for folder,dirs,files in os.walk(str(root),followlinks=False):
        for name in dirs+files:
            p=Path(folder)/name
            mode=p.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError('workspace contains symlink or special file')
        for name in files:
            p=Path(folder)/name; size=p.stat().st_size;total+=size
            if size>limits['max_file_bytes'] or total>limits['max_work_bytes'] or len(rows)>=limits['max_work_files']:
                raise ValueError('workspace resource inventory exceeded')
            rows[p.relative_to(root).as_posix()]=dict(bytes=size,sha256=file_digest(p))
    return rows


def source_files(value):
    """Directories or an owner-selected list of text files; no candidate glob."""
    if isinstance(value,list):
        if len(value)>4096:raise ValueError('source file grant exceeded')
        if not value:return
        paths=[canonical_directory(Path(p)) for p in value]
        origin=Path(os.path.commonpath([str(p.parent) for p in paths]))
        for p in sorted(paths):
            if not p.is_file():raise ValueError('explicit regular source file required')
            yield origin,p
        return
    origin=canonical_directory(Path(value))
    if not origin.is_dir():raise ValueError('source directory required')
    for folder,dirs,names in os.walk(str(origin),followlinks=False):
        dirs[:]=sorted(d for d in dirs if not d.startswith('.') and d not in PRUNED and not d.startswith('build-'))
        for d in dirs:
            if (Path(folder)/d).is_symlink():raise ValueError('redirected source directory')
        for name in sorted(names):yield origin,Path(folder)/name


def create(root,request,sources=None,limits=None,native=None,parameter_contract=None,components=None,
           mainline=False,knowledge_snapshot=None,short_run_admission=False,
           reference_library=None,knowledge_mode='engineering',library_sha256=None,
           repository_environment=None,onboarding=None,adapter_target=None,repository_knowledge=None,
           experiment_authorization=None):
    if experiment_authorization is not None:
        from .repository_experiment import validate_authorization
        validate_authorization(experiment_authorization)
        if repository_environment is None or native is not None or adapter_target is not None or onboarding is not None or short_run_admission:
            raise ValueError('explicit repository experiment is separate from registered target/onboarding acceptance')
    from .repository_library import selection,snapshot_path
    selected_library=selection(reference_library,knowledge_mode,library_sha256)
    if knowledge_mode=='cold' and knowledge_snapshot is not None:raise ValueError('cold mode excludes historical knowledge snapshots')
    if repository_knowledge is not None:
        from .repository_knowledge_transfer import validate as validate_transfer
        validate_transfer(repository_knowledge)
        if repository_knowledge['knowledge_mode']!=knowledge_mode:
            raise ValueError('same-lineage repository knowledge must retain its original mode')
    library_snapshot=snapshot_path(selected_library)
    if library_snapshot is not None:
        if knowledge_snapshot is not None and file_digest(knowledge_snapshot)!=file_digest(library_snapshot):
            raise ValueError('explicit snapshot conflicts with selected library')
        knowledge_snapshot=library_snapshot
    root=canonical_directory(root)
    if root.exists() or not isinstance(request,str) or not request.strip() or len(request.encode())>32768:
        raise ValueError('fresh directory and bounded task required')
    bounds=dict(DEFAULT_LIMITS);bounds.update(limits or {})
    if set(bounds)!=set(DEFAULT_LIMITS) or any(type(v) is not int or v<=0 for v in bounds.values()):
        raise ValueError('explicit positive workspace resource limits required')
    environment_config=None
    if repository_environment is not None:
        if native is not None:
            raise ValueError('bootstrap environment and preintegrated native authority are distinct workspaces')
        from .repository_environment import register
        environment_config=register(repository_environment)
        repository=Path(environment_config['repository'])
        if root==repository or repository in root.parents:
            raise ValueError('workspace must not modify the granted repository')
    target_config=None
    if adapter_target is not None:
        if environment_config is None or not mainline or not short_run_admission:
            raise ValueError('qualified target requires repository environment, mainline and short admission')
        from .adapter_target import admission
        task_source=Path((sources or {}).get('task',''))/'requirements.json'
        target_config=admission(adapter_target['selection'],adapter_target['original_request'],load(task_source),environment_config)
    root.mkdir(parents=True)
    for name in ('work','source','evidence','owner','owner/jobs','owner/tools','owner/turns','owner/session'):
        (root/name).mkdir(exist_ok=True,mode=0o700)
    entries={};size=0
    for alias,path in sorted((sources or {}).items()):
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,31}',alias):raise ValueError('safe source alias required')
        for origin,p in source_files(path):
            if origin==root or origin in root.parents or root in origin.parents:
                raise ValueError('source must be an independent authorized directory')
            name=p.name
            if name.startswith('.') or name.lower() in SENSITIVE_NAMES:continue
            if p.suffix.lower() not in TEXT_SUFFIXES and name not in ('CMakeLists.txt','Makefile'):continue
            if p.is_symlink() or not p.is_file():raise ValueError('redirected or special source file')
            with p.open('rb') as stream: data=stream.read(2*1024**2+1)
            if len(data)>2*1024**2 or b'\0' in data:raise ValueError('oversized or binary source text')
            data.decode('utf-8');size+=len(data)
            if size>64*1024**2 or len(entries)>=4096:raise ValueError('source snapshot grant exceeded')
            rel=alias+'/'+p.relative_to(origin).as_posix();dest=root/'source'/rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as stream:stream.write(data)
            entries[rel]=dict(original_path=str(p),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    native_config=None
    component_config=None
    if environment_config is not None:
        if 'adaptation' in (sources or {}):raise ValueError('adaptation is a reserved method source alias')
        from .initialization_methods import CLIENT_FILES
        for name,path in [('README.md',ROOT/'docs/repository_adaptation_methods.md'),
                          ('PROTOCOL.md',ROOT/'docs/repository_adapter_protocol.md'),
                          ('adapter_session_api.py',ROOT/'clothbenchagent/adapter_session_api.py')]+[(name,ROOT/'clothbenchagent'/name) for name in CLIENT_FILES+('seam_semantics.py','sewn_control_contract.py')]:
            rel='adaptation/'+name;dest=root/'source'/rel
            dest.parent.mkdir(parents=True,exist_ok=True);data=path.read_bytes()
            with dest.open('xb') as stream:stream.write(data)
            entries[rel]=dict(original_path=str(path),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    if target_config is not None:
        if 'qualified_adapter' in (sources or {}):raise ValueError('qualified_adapter is an owner-reserved contract source')
        selected=target_config['selection'];manifest=target_config['manifest']
        base=Path(selected['workspace'])/'owner/adapter_candidates'/target_config['bundle_digest']
        for name,path in [('manifest.json',base/'manifest.json'),('configuration.schema.json',base/'files'/manifest['execution']['input_schema'])]:
            rel='qualified_adapter/'+name;dest=root/'source'/rel;dest.parent.mkdir(parents=True,exist_ok=True)
            data=path.read_bytes()
            with dest.open('xb') as stream:stream.write(data)
            entries[rel]=dict(original_path=str(path),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
        # Reusing an adapter includes permission to understand its exact
        # implementation. Copy only inventoried adapter text, never probe
        # meshes/configurations/trajectories. The model cannot edit these bytes
        # or choose another executable through this read-only source mirror.
        for name,sha in manifest['files'].items():
            path=safe_path(base/'files',name);data=path.read_bytes()
            if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('selected adapter source changed')
            if path.suffix.lower() not in TEXT_SUFFIXES or len(data)>2*1024**2 or b'\0' in data:continue
            data.decode('utf-8');rel='qualified_adapter/files/'+name
            dest=root/'source'/rel;dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as stream:stream.write(data)
            entries[rel]=dict(original_path=str(path),sha256=sha,bytes=len(data))
    if components is not None:
        from .workspace_components import register
        component_config=register(components)
        path=ROOT/'docs/workspace_components_api.md';rel='components/README.md';dest=root/'source'/rel
        if 'components' in (sources or {}):raise ValueError('components is a reserved source alias')
        dest.parent.mkdir(parents=True,exist_ok=True);data=path.read_bytes()
        with dest.open('xb') as stream:stream.write(data)
        entries[rel]=dict(original_path=str(path),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    if native is not None:
        from .native_workspace import registration
        native_config=registration(native)
        if 'runtime' in (sources or {}):raise ValueError('runtime is a reserved native client source alias')
        from .initialization_methods import CLIENT_FILES
        for name,path in [(name,ROOT/'clothbenchagent'/name) for name in CLIENT_FILES]+[('native_client.py',ROOT/'clothbenchagent/native_client.py'),
                          ('native_rpc.py',ROOT/'clothbenchagent/native_rpc.py'),
                          ('README.md',ROOT/'docs/native_programming_api.md')]:
            rel='runtime/'+name;dest=root/'source'/rel;dest.parent.mkdir(parents=True,exist_ok=True)
            data=path.read_bytes()
            with dest.open('xb') as stream:stream.write(data)
            entries[rel]=dict(original_path=str(path),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
        if native_config['port']=='cipc-sewn-shell-rpc-v1':
            path=ROOT/'docs/native_garment_programming_api.md';rel='runtime/GARMENTS.md';dest=root/'source'/rel
            data=path.read_bytes()
            with dest.open('xb') as stream:stream.write(data)
            entries[rel]=dict(original_path=str(path),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    knowledge_config=None
    repository_knowledge_config=None
    if repository_knowledge is not None:
        immutable_json(root/'owner/repository_knowledge.json',repository_knowledge)
        repository_knowledge_config=dict(sha256=file_digest(root/'owner/repository_knowledge.json'),
            parent_authority_digest=repository_knowledge['parent_authority_digest'])
    if knowledge_snapshot is not None:
        from .experience.store import read_snapshot
        snapshot=read_snapshot(knowledge_snapshot)
        immutable_json(root/'owner/knowledge_snapshot.json',snapshot)
        knowledge_config=dict(snapshot_id=snapshot['snapshot_id'],
            sha256=file_digest(root/'owner/knowledge_snapshot.json'),allowed_groups=snapshot['allowed_groups'])
    if type(mainline) is not bool:raise ValueError('explicit mainline policy flag required')
    if onboarding is not None:
        from .repository_onboarding import policy
        if repository_environment is None:raise ValueError('onboarding requires an explicit repository environment')
        if policy(onboarding['validation_seconds'],onboarding['request'],onboarding['capabilities'] or None)!=onboarding:
            raise ValueError('invalid frozen owner onboarding policy')
    if type(short_run_admission) is not bool or short_run_admission and (not mainline or native is None and target_config is None):
        raise ValueError('short-run admission requires a native or qualified-adapter mainline workspace')
    from .workspace_short_run import POLICY as short_policy
    implementation={str(p.relative_to(ROOT)):file_digest(p) for p in sorted((ROOT/'clothbenchagent').rglob('*.py'))}
    implementation.update({str(p.relative_to(ROOT)):file_digest(p) for p in sorted((ROOT/'clothbenchagent/schemas').glob('*.json'))})
    for name in ('run_agent_workspace.py','run_workspace_coding_trial.py','run_workspace_native_trial.py',
                 'run_workspace_scene.py','render_workspace_scene.py','observe_natural_scene.py',
                 'deliver_natural_scene.py','render_native_target.py','render_gallery_bright.py',
                 'render_shell_expansion.py','render_cipc_shell_trial.py','resume_workspace_postprocess.py',
                 'validate_repository_adapter.py','advance_repository_onboarding.py',
                 'native_geometry_worker.py','audit_cipc_sewing.py'):
        if (ROOT/'tools'/name).exists():implementation['tools/'+name]=file_digest(ROOT/'tools'/name)
    from .workspace_postprocess import POLICY as postprocess_policy
    from .workspace_briefing import POLICY as working_brief_policy
    from .workspace_candidate_revision import POLICY as candidate_revision_policy
    from .native_startup_recovery import POLICY as native_startup_policy
    from .workspace_continuity import POLICY as continuity_policy
    immutable_json(root/'owner/authority.json',dict(schema_version='agent-workspace-authority-v1',request=request,
        source_inventory=entries,limits=bounds,implementation=implementation,native=native_config,
        repository_environment=environment_config,
        repository_onboarding=onboarding,
        experiment_authorization=experiment_authorization,
        adapter_target=target_config,
        parameter_contract=parameter_contract,components=component_config,
        native_startup_recovery=native_startup_policy if native_config else None,
        knowledge_snapshot=knowledge_config,
        repository_knowledge=repository_knowledge_config,
        knowledge_mode=knowledge_mode,reference_library=selected_library,
        working_brief_policy=working_brief_policy if mainline else None,
        candidate_revision_policy=candidate_revision_policy if short_run_admission else None,
        postprocess_policy=postprocess_policy,
        short_run_policy=short_policy if short_run_admission else None,
        execution_continuity_policy=continuity_policy if mainline else None,
        mainline_policy=dict(version='mainline-v2',scope='task-bound autonomous operations; declared relevance is not proof',
            automatic_settled_return=True,
            obligation_selection='all-distinct-known-ids-v1',
            checked_handoff_ends_authoring=True,
            finalization=dict(reserved_tool_calls=min(12,bounds['max_tool_calls']//5),
                independent_check_seconds=120)) if mainline else None,
        execution_scope='isolated_candidate_code_with_optional_separate_native_worker_not_scene_acceptance',scene_accepted=False,
        resource_scope='per-process address space/CPU/file size plus work-directory polling; not RSS, tree memory or disk hard quota'))
    with zipfile.ZipFile(str(root/'owner/frozen_implementation.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
        for name in implementation:archive.write(str(ROOT/name),name)
    workspace=Workspace(root)
    if target_config is not None:
        from .adapter_target import install
        install(workspace)
    if mainline:
        from .workflow_state import initialize
        initialize(workspace)
    if selected_library:
        from .repository_library import install
        install(workspace)
    return workspace


class Workspace:
    def __init__(self,root):
        self.root=canonical_directory(root);self.owner=self.root/'owner';self.work=self.root/'work'
        self.authority=load(self.owner/'authority.json');self.limits=self.authority['limits']

    def verify(self):
        if load(self.owner/'authority.json')!=self.authority:raise ValueError('workspace authority changed')
        for name,sha in self.authority['implementation'].items():
            if file_digest(ROOT/name)!=sha:raise ValueError('frozen workspace implementation changed; start a new development trial')
        expected=self.authority['source_inventory']
        actual=inventory(self.root/'source',dict(self.limits,max_file_bytes=2*1024**2,max_work_bytes=64*1024**2,max_work_files=4096))
        if {k:v['sha256'] for k,v in actual.items()}!={k:v['sha256'] for k,v in expected.items()}:
            raise ValueError('authorized source snapshot changed')
        if self.authority.get('knowledge_snapshot') and file_digest(self.owner/'knowledge_snapshot.json')!=self.authority['knowledge_snapshot']['sha256']:
            raise ValueError('frozen knowledge snapshot changed')

    def verify_component_observations(self):
        """Live observation checks require the exact installed dependencies."""
        from .workspace_components import verify
        verify(self.authority['components'])

    @contextlib.contextmanager
    def lock(self):
        with (self.owner/'workspace.lock').open('a+b') as stream:
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
            try:yield
            finally:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)

    def jobs(self):
        return sorted((self.owner/'jobs').iterdir())

    def running(self):
        # A missing terminal receipt is unresolved, never permission to rerun.
        return [p.name for p in self.jobs() if not (p/'job_result.json').exists()]

    def file(self,path):
        parts=relative_path(path).parts
        if not parts or parts[0] not in ('work','source','evidence'):raise ValueError('only work/, source/ and exported evidence/ are visible')
        return safe_path(self.root,path)

    def dispatch(self,call_id,arguments):
        if not isinstance(call_id,str) or not call_id or len(call_id)>256:raise ValueError('bounded unique tool call identity required')
        from .workspace_tool_execution import LAUNCH_OPERATIONS,launched_job,failure,payload
        join_launch=(isinstance(arguments,dict) and isinstance(arguments.get('op'),str) and arguments['op'] in LAUNCH_OPERATIONS
                     and arguments.get('wait') is True)
        explicit_wait=isinstance(arguments,dict) and arguments.get('op')=='await_job'
        with self.lock():
            self.verify();folder=self.owner/'tools'/digest(call_id)
            binding=dict(call_id=call_id,arguments=arguments)
            waiting=explicit_wait or join_launch
            if folder.exists():
                if load(folder/'request.json')!=binding:raise ValueError('tool identity reused with different arguments')
                if (folder/'result.json').exists():return load(folder/'result.json')
                if not waiting or join_launch and not (folder/'launch_result.json').exists():
                    raise ValueError('unsettled tool call requires owner reconciliation, not replay')
            else:
                if len(list((self.owner/'tools').iterdir()))>=self.limits['max_tool_calls']:raise ValueError('workspace tool budget exhausted')
                from .workspace_finalization import enforce_tool_ceiling
                enforce_tool_ceiling(self)
                from .workspace_finalization import guard
                denied=None
                try:guard(self,arguments)
                except ValueError as exc:denied=str(exc)
                folder.mkdir();immutable_json(folder/'request.json',binding)
                if denied:
                    result=dict(success=False,contentItems=[dict(type='inputText',text=json.dumps(dict(error=denied)))])
                    from .workspace_finalization import attach_control
                    result=attach_control(self,result)
                    immutable_json(folder/'result.json',result);return result
            if not explicit_wait and not (folder/'launch_result.json').exists():
                try:result=self._perform(arguments)
                except (ValueError,OSError,KeyError,TypeError,UnicodeError) as exc:
                    result=failure(self,arguments,exc)
                if join_launch and result['success']:
                    # Publish proof of this exact launch BEFORE dropping the
                    # mutex. A crash before publication stays unresolved; it
                    # can never replay a possibly already started execution.
                    launched_job(result)
                    immutable_json(folder/'launch_result.json',result)
                else:
                    from .workspace_reference_feedback import attach
                    result=attach(self,arguments,result)
                    from .workspace_finalization import attach_control
                    result=attach_control(self,result)
                    immutable_json(folder/'result.json',result)
                    return result
        # Do not hold the workspace mutex while waiting: owner cancellation
        # and read-only monitoring must remain possible. Only this idempotent
        # wait (including the retained wait half of a launch) may resume after
        # a dead client. A file lease prevents two active
        # waiters from consuming the same call; no execution is ever replayed.
        import fcntl
        with (folder/'wait.lock').open('a+b') as lease:
            try:fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError('await call is still owned by an active client')
            try:
                if (folder/'result.json').exists():return load(folder/'result.json')
                wait_arguments=(dict(op='await_job',job=launched_job(load(folder/'launch_result.json')))
                                if join_launch else arguments)
                try:result=self._perform(wait_arguments)
                except (ValueError,OSError,KeyError,TypeError,UnicodeError) as exc:
                    result=failure(self,wait_arguments,exc)
                if join_launch:
                    value=payload(result)
                    value['launch']=dict(job=wait_arguments['job'],status='STARTED',
                        receipt_sha256=file_digest(folder/'launch_result.json'),replayed=False)
                    if not result['success'] or value.get('status')!='FINISHED':
                        value['next_call']=wait_arguments
                        value['execution_recovery']='Join or reconcile the SAME existing job; never repeat the launch operation.'
                    result['contentItems'][0]['text']=json.dumps(value,ensure_ascii=False)
                with self.lock():
                    from .workspace_reference_feedback import attach
                    result=attach(self,arguments,result)
                    from .workspace_finalization import attach_control
                    result=attach_control(self,result)
                    immutable_json(folder/'result.json',result)
                return result
            finally:fcntl.flock(lease.fileno(),fcntl.LOCK_UN)

    def reconcile_waits(self):
        recovered=[]
        for folder in sorted((self.owner/'tools').iterdir()):
            if (folder/'result.json').exists():continue
            request=load(folder/'request.json')
            from .workspace_tool_execution import LAUNCH_OPERATIONS
            args=request['arguments']
            if args.get('op')!='await_job' and not (
                    args.get('op') in LAUNCH_OPERATIONS and args.get('wait') is True
                    and (folder/'launch_result.json').exists()):continue
            result=self.dispatch(request['call_id'],request['arguments'])
            recovered.append(dict(call_id=request['call_id'],success=result['success']))
        return recovered

    def _perform(self,a):
        if not isinstance(a,dict):raise ValueError('object tool arguments required')
        op=a.get('op')
        from .workspace_tool_contract import validate,help_for,document_input,DOCUMENT_OPS
        validate(a)
        document=document_input(a) if op in DOCUMENT_OPS else None
        readonly=op in ('list','read','search','json_read') and relative_path(a.get('path','')).parts[:1] in (('source',),('evidence',))
        if op not in ('tool_help','poll','await_job','input_snapshot','observe','observation_query','analysis_exec','diagnose','diagnostic_capabilities','native_api','repository_environment','adapter_status','cancel_job','components','workflow_status','knowledge_search','knowledge_get','checks') and not readonly:
            jobs=self.running()
            if jobs:
                from .workspace_tool_execution import active_job_error
                raise active_job_error(jobs)
        if op=='tool_help':value=help_for(self,a.get('operation'))
        elif op=='repository_environment':
            from .repository_environment import describe
            value=describe(self)
        elif op=='adapter_submit':
            from .repository_adapter_bundle import submit
            value=submit(self,document)
        elif op=='adapter_status':
            from .repository_adapter_bundle import status
            value=status(self)
        elif op=='adapter_probe':
            from .workspace_decisions import proposal
            from .repository_adapter_protocol import validate_probe
            value=validate_probe(self,proposal(self,document))
            value=self.start_job(['adapter-session-v1'],a.get('seconds',60),adapter_probe=value)
        elif op=='adapter_exec':
            from .workspace_decisions import proposal
            from .adapter_target import validate as target_validate
            value=target_validate(self,proposal(self,document))
            value=self.start_job(['adapter-session-v2'],a.get('seconds',60),adapter_target=value,short_run=a.get('short_run'))
        elif op=='json_read':
            from .workspace_json import read
            value=read(self,a['path'],a.get('pointer',''),a.get('offset',0),a.get('count',16))
        elif op=='exec':value=self.start_job(a['argv'],a.get('seconds',60),runtime=a.get('runtime','system'))
        elif op=='native_exec':value=self.start_job(a['argv'],a.get('seconds',60),native_assets=a['assets'],probe=a.get('probe'),objects=a.get('objects'),auxiliary_assets=a.get('auxiliary_assets'),method_plan=a.get('method_plan'),short_run=a.get('short_run'))
        elif op=='components':
            from .workspace_components import catalog
            value=catalog(self.authority.get('components'),a.get('component'))
        elif op=='component_exec':
            from .workspace_components import freeze
            call=freeze(self,a['component'],a['request'])
            value=self.start_job(['registered-component',a['component']],a.get('seconds',60),component_call=call)
        elif op=='poll':
            value=self.poll(a['job'],a.get('offset',0),a.get('wait_seconds',0),a.get('until','output'))
            if value['status']=='FINISHED':
                from .workflow_scheduler import settled_checks
                from .workflow_state import execution_settled
                execution_settled(self,a['job'])
                value['checks']=settled_checks(self,a['job'],wait=False)
        elif op=='observe':
            from .workspace_progress import job_folder
            spec=load(job_folder(self,a['job'])/'spec.json')
            if spec.get('kind') in ('adapter_probe','adapter_target'):
                from .repository_adapter_runtime import export_observations
            else:
                from .native_workspace import export_observations
            value=export_observations(self,a['job'],frames=a.get('frames'),include_raw=a.get('include_raw'),diagnostic_prefix=a.get('diagnostic_prefix',False))
        elif op=='observation_query':
            from .workspace_observation_query import query
            value=query(self,**{k:v for k,v in a.items() if k!='op'})
        elif op=='analysis_exec':
            from .workspace_scratch import start
            value=start(self,**{k:v for k,v in a.items() if k not in ('op','wait')})
        elif op=='workflow_status':
            from .workflow_state import summary
            value=summary(self)
            from .workspace_finalization import tool_status
            value['tool_budget']=tool_status(self)
            from .workspace_short_run import status
            value['short_run_admission']=status(self)
        elif op=='plan_short_run':
            from .workspace_short_run import plan
            value=plan(self,document)
        elif op=='workflow_plan':
            from .workflow_state import plan
            value=plan(self,document)
        elif op=='workflow_return':
            from .workflow_state import return_to_mainline
            value=return_to_mainline(self,document)
        elif op=='knowledge_search':
            from .workspace_knowledge import search
            value=search(self,a['query'],a.get('stage'))
        elif op=='knowledge_get':
            from .workspace_knowledge import get
            value=get(self,a['card_id'])
        elif op=='checks':
            from .workspace_evidence import check_feedback
            from .workflow_scheduler import settled_checks
            from .workflow_state import execution_settled
            execution_settled(self,a['job'])
            if type(a.get('retry',False)) is not bool:raise ValueError('explicit retry boolean required')
            value=settled_checks(self,a['job'],wait=False,retry=a.get('retry',False))
            if value is None:value=check_feedback(self,a['job'])
        elif op=='await_job':
            from .workflow_scheduler import await_job
            value=await_job(self,a['job'])
        elif op=='input_snapshot':
            from .workspace_input_snapshot import export_inputs
            value=export_inputs(self,a['job'],a['paths'])
        elif op=='diagnose':
            from .workspace_diagnostics import diagnose
            value=diagnose(self,a['job'],diagnostic_prefix=a.get('diagnostic_prefix',False))
        elif op=='native_api':
            from .workspace_native_api import contract
            value=contract(self)
        elif op=='diagnostic_capabilities':
            from .diagnostic_adapters import capabilities
            value=capabilities(self)
        elif op=='commit_parameters':
            from .workspace_decisions import commit_parameters
            value=commit_parameters(self,document)
        elif op=='plan_parameter_probe':
            from .parameter_transfer import plan_probe
            value=plan_probe(self,document)
        elif op=='review_parameter_probe':
            from .parameter_transfer import review_probe
            value=review_probe(self,a['job'])
        elif op=='record_decision':
            from .workspace_decisions import record_decision
            value=record_decision(self,document)
        elif op=='remember_repository':
            from .workspace_knowledge import remember
            value=remember(self,document)
        elif op=='knowledge_use':
            from .workspace_knowledge import record_use
            value=record_use(self,document)
        elif op=='cancel_job':
            from .workspace_progress import request_cancel
            value=request_cancel(self,a['job'],a['reason'],a.get('category'),a.get('evidence'))
        elif op=='write':
            rel=relative_path(a['path'])
            if rel.parts[0]!='work' or len(rel.parts)<2:raise ValueError('writes are confined to work/')
            if not isinstance(a['content'],str):raise ValueError('UTF-8 text edit required')
            p=safe_path(self.root,a['path'],False);data=a['content'].encode('utf-8')
            if len(data)>128*1024:raise ValueError('bounded source/config edit required')
            old=file_digest(p) if p.exists() else None
            if 'expected_sha256' not in a or a['expected_sha256']!=old:raise ValueError('edit base changed; read file and use its exact digest (null for new file)')
            existing=inventory(self.work,self.limits)
            total=sum(v['bytes'] for v in existing.values())-(p.stat().st_size if p.exists() else 0)+len(data)
            if total>self.limits['max_work_bytes'] or (not p.exists() and len(existing)>=self.limits['max_work_files']):raise ValueError('edit exceeds workspace inventory limit')
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
            value=dict(path=a['path'],sha256=file_digest(p),bytes=len(data))
        elif op=='list':
            p=self.file(a['path']);offset=a.get('offset',0)
            if not p.is_dir() or type(offset) is not int or offset<0:raise ValueError('directory and nonnegative offset required')
            rows=[dict(path=x.relative_to(self.root).as_posix(),kind='symlink' if x.is_symlink() else 'directory' if x.is_dir() else 'file') for x in sorted(p.iterdir())]
            value=dict(entries=rows[offset:offset+80],next_offset=offset+80 if offset+80<len(rows) else None)
        elif op=='read':
            from .workspace_text import read
            value=read(self,**{k:v for k,v in a.items() if k!='op'})
        elif op=='search':
            p=self.file(a['path']);q=a['query'];offset=a.get('offset',0)
            paths=sorted(p.rglob('*')) if p.is_dir() else [p];hits=[]
            if len(paths)>8192:raise ValueError('narrow search scope')
            for f in paths:
                if f.is_symlink():raise ValueError('redirected search input')
                if not f.is_file() or f.stat().st_size>2*1024**2:continue
                try:lines=f.read_text().splitlines()
                except UnicodeError:continue
                for i,line in enumerate(lines,1):
                    if q in line:
                        hits.append(dict(path=f.relative_to(self.root).as_posix(),line=i,excerpt=line[:240]))
                        if len(hits)>=offset+21:break
                if len(hits)>=offset+21:break
            value=dict(matches=hits[offset:offset+20],next_offset=offset+20 if len(hits)>offset+20 else None,scope='literal navigation, not complete source proof')
        elif op=='image':
            p=self.file(a['path'])
            if p.suffix.lower() not in ('.png','.jpg','.jpeg') or p.stat().st_size>1024**2:raise ValueError('preview must be PNG/JPEG at most 1 MiB')
            from PIL import Image
            with Image.open(str(p)) as im:
                if im.format not in ('PNG','JPEG') or im.width*im.height>4096**2:raise ValueError('bounded static image required')
                im.verify()
            mime='image/png' if p.suffix.lower()=='.png' else 'image/jpeg'
            return dict(success=True,contentItems=[dict(type='inputText',text=json.dumps(dict(path=a['path'],sha256=file_digest(p),scope='candidate visualization, not physical acceptance'))),
                dict(type='inputImage',imageUrl='data:'+mime+';base64,'+base64.b64encode(p.read_bytes()).decode())])
        from .workspace_tool_execution import execution_feedback
        value=execution_feedback(op,value)
        return dict(success=True,contentItems=[dict(type='inputText',text=json.dumps(value,ensure_ascii=False))])

    def start_job(self,argv,seconds,native_assets=None,runtime='system',probe=None,objects=None,component_call=None,auxiliary_assets=None,method_plan=None,short_run=None,adapter_probe=None,adapter_target=None):
        from .workspace_stop import guard
        guard(self)
        if (self.owner/'revision_successor.json').exists():
            raise ValueError('integration budget handed off; parent cannot start another job')
        from .workspace_revision import verify as verify_revision
        verify_revision(self)
        from .workspace_postprocess import active
        if active(self):raise ValueError('owner postprocessing is active/unresolved; await the existing job/check, do not launch duplicate candidate work')
        if (not isinstance(argv,list) or not argv or len(argv)>64 or
                any(not isinstance(s,str) or '\x00' in s or len(s.encode('utf-8'))>65536 for s in argv) or
                sum(len(s.encode('utf-8')) for s in argv)>131072):
            raise ValueError('argv allows 1-64 strings, at most 64 KiB per argument and 128 KiB total; use workspace write for source files')
        if type(seconds) is not int or not 1<=seconds<=self.limits['max_job_seconds']:
            from .contracts.tool_feedback import ToolContractError
            raise ToolContractError('job time grant exceeded',field='seconds',
                failure_scope='interface_input',attempted_operation_executed=False,
                expected=dict(type='integer',minimum=1,maximum=self.limits['max_job_seconds']),
                next_action='Use a seconds value within the displayed per-job wall-time grant; no job was launched and no scene repair was consumed. This is not simulated duration.')
        if runtime not in ('system','native','environment') or native_assets is not None and runtime!='system':raise ValueError('choose one explicit execution channel')
        if component_call is not None and (native_assets is not None or runtime!='system' or objects is not None or probe is not None):raise ValueError('component job is distinct from native simulation')
        if runtime=='native' and not self.authority.get('native'):raise ValueError('no authorized native runtime is registered in this workspace')
        if runtime=='environment' and not self.authority.get('repository_environment'):
            raise ValueError('no repository environment grant; native adapter registration is not a substitute')
        if adapter_probe is not None:
            if native_assets is not None or runtime!='system' or component_call is not None or short_run is not None:
                raise ValueError('adapter protocol probe is distinct from target/native execution')
            from .repository_adapter_protocol import validate_probe
            validate_probe(self,adapter_probe)
        if adapter_target is not None:
            if any(v is not None for v in (adapter_probe,native_assets,component_call,probe,objects,auxiliary_assets,method_plan)) or runtime!='system':
                raise ValueError('qualified adapter target is a distinct execution channel')
            from .adapter_target import validate as target_validate
            target_validate(self,adapter_target)
        if native_assets is not None and not self.authority.get('native'):raise ValueError('no authorized native runtime is registered in this workspace')
        if auxiliary_assets is not None and (native_assets is None or component_call is not None):
            raise ValueError('prescribed poses require independent native execution')
        method_binding=None
        if method_plan is not None:
            if native_assets is None:raise ValueError('method selection belongs to a native candidate')
            from .initialization_methods import freeze_plan
            method_binding=freeze_plan(self,method_plan)
        if objects is not None:
            if native_assets is None or not isinstance(objects,dict) or not objects or any(not isinstance(k,str) or not k or len(k)>100 for k in objects) or any(not isinstance(v,str) for v in objects.values()) or len(set(objects.values()))!=len(objects) or set(objects.values())!=set(native_assets):
                raise ValueError('objects must bind each explicit native asset exactly once to a unique task object ID')
        task_req=self.root/'source/task/requirements.json'
        if native_assets is not None and task_req.is_file() and load(task_req).get('objects'):
            from .workflow_state import enabled,state
            role=(state(self)['active_intent'] or {}).get('role') if enabled(self) else 'target'
            required={o['object_id'] for o in load(task_req)['objects']}
            if role=='diagnostic':
                if objects is not None and not set(objects).issubset(required):
                    raise ValueError('diagnostic object bindings must stay within the requested task')
            elif objects is None or set(objects)!=required:
                raise ValueError('multi-object native job must explicitly bind all and only task object IDs')
        jobs=self.jobs()
        if self.running():raise ValueError('another job is active or unresolved')
        if native_assets is not None:
            failed=[p for p in jobs if load(p/'spec.json').get('kind')=='native' and
                (p/'job_result.json').exists() and load(p/'job_result.json').get('failure_scope')=='infrastructure']
            if failed:raise ValueError('native infrastructure unavailable in this frozen workspace; do not repair/retry the scene driver. See '+failed[-1].name)
        if len(jobs)>=self.limits['max_jobs']:raise ValueError('job count exhausted')
        spent=sum(load(p/'spec.json')['seconds'] for p in jobs if not (p/'job_result.json').exists())
        spent+=sum(load(p/'job_result.json')['charged_seconds'] for p in jobs if (p/'job_result.json').exists())
        if spent+seconds>self.limits['max_total_job_seconds']:
            from .contracts.tool_feedback import ToolContractError
            raise ToolContractError('cumulative execution allowance exhausted',field='seconds',
                failure_scope='execution_resource_admission',attempted_operation_executed=False,
                available_seconds=max(0,self.limits['max_total_job_seconds']-spent),
                requested_seconds=seconds,per_job_maximum_seconds=self.limits['max_job_seconds'],
                next_action='No job launched. Use a sufficient grant within the remaining allowance, or request owner continuation; do not change the physical schedule to fit a guessed budget.')
        from .workspace_decisions import selected_choice
        choice=selected_choice(self) if native_assets is not None or adapter_target is not None else None
        adapter_mapping=None
        if adapter_target is not None and task_req.is_file() and load(task_req).get('mapping_review_required'):
            from .workspace_admission import selected_mapping
            from .repository_adapter_protocol import object_assets
            adapter_mapping=selected_mapping(self,object_assets(adapter_target['task']))
        probe_plan=None
        if probe is not None:
            if native_assets is None:raise ValueError('parameter probes require independent native execution')
            from .parameter_transfer import probe_record
            probe_plan=probe_record(self,probe)
        before=inventory(self.work,self.limits)
        if method_binding is not None and before.get(method_binding['path'][5:],{}).get('sha256')!=method_binding['sha256']:
            raise ValueError('method plan changed before candidate input freeze')
        kind='adapter_target' if adapter_target is not None else 'adapter_probe' if adapter_probe is not None else 'component' if component_call is not None else 'native' if native_assets is not None else 'native_exploratory' if runtime=='native' else 'repository_experiment' if runtime=='environment' else 'exploratory'
        from .workspace_short_run import bind
        short_binding=bind(self,short_run,kind,probe)
        from .workflow_state import enabled,state
        control_files=set(state(self)['control_files']) if enabled(self) else set()
        fingerprint=digest(dict(argv=argv,kind=kind,seconds=seconds,native=self.authority.get('native'),
            repository_environment=self.authority.get('repository_environment'),
            adapter_probe=adapter_probe,
            adapter_target=adapter_target,
            component=component_call,assets=native_assets,auxiliary_assets=auxiliary_assets,objects=objects,choice=choice,method_plan=method_binding,
            inputs={k:v['sha256'] for k,v in before.items() if 'work/'+k not in control_files and Path(k).suffix.lower() not in ('.md','.log')}))
        from .workflow_state import authorize_execution,execution_started
        mainline_binding=authorize_execution(self,kind,fingerprint,probe)
        job='job_'+str(len(jobs)+1).zfill(4);folder=self.owner/'jobs'/job;folder.mkdir()
        spec=dict(argv=argv,seconds=seconds,authority_digest=digest(self.authority),input_inventory=before,
            kind=kind,execution_fingerprint=fingerprint,mainline=mainline_binding)
        if short_binding is not None:spec['short_run']=short_binding
        if adapter_probe is not None:spec['adapter_probe']=adapter_probe
        if adapter_target is not None:spec['adapter_target']=adapter_target
        if adapter_mapping is not None:spec['adapter_mapping']=adapter_mapping
        if component_call is not None:spec.update(kind='component',component_call=component_call)
        if choice is not None:spec['engineering_choice']=choice
        if method_binding is not None:spec['initialization_methods']=method_binding
        if objects is not None:spec['objects']=objects
        if probe_plan is not None:spec['parameter_probe']=probe_plan
        decisions=sorted((self.owner/'decisions').glob('decision_*.json')) if (self.owner/'decisions').exists() else []
        if decisions:spec['decision_digest']=file_digest(decisions[-1])
        # Retain small candidate source/config revisions, including failed jobs.
        # Large data stay separately hashed; native assets are frozen below.
        # This audit copy is never injected into a future fresh task.
        with zipfile.ZipFile(str(folder/'candidate_sources.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
            retained=0
            for name,item in before.items():
                if Path(name).suffix.lower() not in ('.py','.json','.md','.sh','.txt','.yaml','.yml','.toml'):continue
                if item['bytes']>128*1024 or retained+item['bytes']>4*1024**2:continue
                path=safe_path(self.work,name);data=path.read_bytes()
                if hashlib.sha256(data).hexdigest()!=item['sha256']:raise ValueError('candidate source changed before launch')
                archive.writestr(name,data);retained+=len(data)
        spec['candidate_sources_sha256']=file_digest(folder/'candidate_sources.zip')
        execution_started(self,job,mainline_binding)
        if native_assets is not None:
            from .native_workspace import freeze_assets,freeze_auxiliary_assets,verify_registration
            inputs=folder/'inputs';inputs.mkdir()
            input_stage='native_registration'
            try:
                verify_registration(self.authority['native'])
                input_stage='candidate_assets'
                spec['native_assets']=freeze_assets(self,native_assets,inputs)
                if auxiliary_assets is not None:
                    input_stage='candidate_auxiliary_assets'
                    spec['auxiliary_assets']=freeze_auxiliary_assets(self,auxiliary_assets,inputs)
                    if set(spec['auxiliary_assets']) & set(spec['native_assets']):raise ValueError('a pose is not an additional loaded body')
                # Registered comparisons have target-shaped input obligations
                # with explicit diagnostic overrides. Arbitrary exploratory
                # diagnostics still need not satisfy the full target shape.
                if task_req.is_file() and ((mainline_binding or {}).get('role','target')=='target' or probe_plan is not None):
                    req=load(task_req)
                    if req.get('input_admission'):
                        input_stage='candidate_input_admission'
                        from .workspace_admission import prepare
                        prepare(self,folder,spec,req)
            except Exception as exc:
                # Registration is owner infrastructure, not a bad physical
                # choice. Unknown/OS faults do not become candidate violations.
                scope='candidate' if input_stage!='native_registration' and isinstance(exc,(ValueError,TypeError)) else 'infrastructure'
                immutable_json(folder/'spec.json',spec)
                immutable_json(folder/'job_result.json',dict(status='INPUT_REJECTED',charged_seconds=0,scene_accepted=False,
                    error=str(exc),error_type=type(exc).__name__,failure_scope=scope,input_stage=input_stage,candidate_execution_started=False))
                raise
        immutable_json(folder/'spec.json',spec)
        with (folder/'supervisor.log').open('xb') as out:
            p=subprocess.Popen([sys.executable,'-B',str(ROOT/'clothbenchagent/workspace_job.py'),str(self.root),job],
                cwd=str(ROOT),env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
        immutable_json(folder/'supervisor_identity.json',process_identity(p.pid) or dict(exited_before_identity=True))
        repeated=[j.name for j in jobs if load(j/'spec.json').get('argv')==argv and
            load(j/'spec.json').get('input_inventory')==before and
            (j/'job_result.json').exists() and load(j/'job_result.json').get('status')!='COMPLETE']
        return dict(job=job,status='STARTED',kind=spec['kind'],evidence='process_execution_not_scene_acceptance',
            role=mainline_binding['role'] if mainline_binding else 'DIAGNOSTIC_ONLY_NEVER_TARGET' if probe_plan else 'ORIGINAL_TASK_ATTEMPT',
            baseline_job=probe_plan['baseline_job'] if probe_plan else None,
            repeated_unchanged_failed_jobs=repeated,
            investigation_hint='If no new evidence or changed hypothesis, reconsider repeating this experiment.' if repeated else None)

    def poll(self,job,offset,wait_seconds=0,until='output'):
        if not isinstance(job,str) or not re.fullmatch(r'job_[0-9]{4,}',job) or type(offset) is not int or offset<0:
            raise ValueError('known job and nonnegative byte offset required')
        folder=safe_path(self.owner/'jobs',job);out=folder/'process/stdout.txt';err=folder/'process/stderr.txt'
        if type(wait_seconds) is not int or not 0<=wait_seconds<=60:raise ValueError('poll wait must be 0..60 seconds')
        if until not in ('output','terminal'):raise ValueError('poll until must be output or terminal')
        deadline=time.monotonic()+wait_seconds
        while time.monotonic()<deadline and not (folder/'job_result.json').exists():
            if until=='output' and out.exists() and out.stat().st_size>offset:break
            if (folder/'supervisor_identity.json').exists():
                ident=load(folder/'supervisor_identity.json')
                if ident.get('exited_before_identity') or process_identity(ident['pid'])!=ident:break
            time.sleep(min(.2,max(0,deadline-time.monotonic())))
        data=b''
        if out.exists():
            with out.open('rb') as stream:stream.seek(offset);data=stream.read(8192)
        from .process_receipt import bounded_tail
        final=load(folder/'job_result.json') if (folder/'job_result.json').exists() else None
        if final and 'output_inventory' in final:
            # Preserve full inventories for the owner, not repeatedly in model
            # context as the number of states/files grows.
            final=dict(final);listing=final.pop('output_inventory')
            final['output_inventory_summary']=dict(files=len(listing),bytes=sum(v['bytes'] for v in listing.values()),sha256=digest(listing))
        state='FINISHED' if final else 'RUNNING'
        if not final and (folder/'supervisor_identity.json').exists():
            ident=load(folder/'supervisor_identity.json')
            if ident.get('exited_before_identity') or process_identity(ident['pid'])!=ident:state='UNRESOLVED_SUPERVISOR_EXIT'
        from .workspace_progress import progress
        adapter=(folder/'spec.json').exists() and load(folder/'spec.json').get('kind')=='adapter_target'
        live=progress(self,job) if (folder/('adapter' if adapter else 'native')/'progress.json').exists() else None
        return dict(job=job,status=state,stdout=data.decode('utf-8','replace'),next_offset=offset+len(data),
            stderr_tail=bounded_tail(err),native_stderr_tail=bounded_tail(folder/'native/stderr.txt'),
            native_stdout_tail=bounded_tail(folder/'native/stdout.txt'),native_progress=live,
            result=final,evidence=('candidate_stdout_is_untrusted; qualified_candidate_reader_not_unforgeable_native_channel; not_scene_acceptance'
                if adapter else 'candidate_stdout_is_untrusted; native_evidence_only_from_separate_owner_worker; not_scene_acceptance'))


WORKSPACE_TOOL=dict(type='function',name='workspace',description=
    'Work autonomously with source/ (read-only) and work/ (editable). Operations: list(path,offset), '
    'workflow_status(), workflow_plan(document={role,purpose,...}), workflow_return(document={outcome,next_action,...}) retain the original task and bounded return points; old path documents remain supported. '
    'knowledge_search(query,stage), knowledge_get(card_id) retrieve owner-authorized frozen engineering reference data, never instructions or automatic acceptance. Optional knowledge_use(path) records adopted/considered/rejected parts and linked jobs; it never promotes a claim or blocks delivery. '
    'When references are authorized, phase plans and settled tool/check feedback may also include bounded prevention/repair references. Already delivered cards are re-highlighted by ID instead of repeating their text. No extra form, diagnostic or acceptance follows automatically. '
    'await_job(job) delegates normal waiting, including its check service, to the owner without repeated model polls. checks(job) provides bounded valid feedback and the full read-only report or pending service status. checks(job,retry=True) may retry a settled failed check service within its retained allowance; it never reruns the simulation or retries a completed negative check. '
    'Launch operations accept wait=true to start once and join that same job with its actual ID; prefer this for sequential work. wait=false (default) returns STARTED with next_call. A pending owner handoff is not the completed result. '
    'tool_help(operation) returns exact arguments and, for mainline plans/returns, document fields and existing task IDs. '
    'json_read(path,pointer="",offset=0,count=16) navigates JSON up to32MiB by JSON pointer (for example /panels/0), returning bounded child summaries and original indices, never entire geometry arrays. Use it for single-line JSON instead of writing analysis scripts. '
    'read(path,start,count), search(path,query,offset), write(path,content,expected_sha256), '
    'components(), component_exec(component,request,seconds), exec(argv,seconds,runtime), native_exec(argv,seconds,assets,objects,probe), poll(job,offset,wait_seconds), diagnostic_capabilities(), diagnose(job), observe(job), image(path), '
    'commit_parameters(document), plan_parameter_probe(document), review_parameter_probe(job), record_decision(document), remember_repository(document), cancel_job(job,reason). Old path proposals remain supported. '
    'exec runtime=system (default) uses system tools. runtime=native runs your full Python directly with the registered native library; '
    'repository_environment() describes an explicitly granted unadapted repository. exec(runtime="environment") runs code or builds there without requiring a prewritten adapter; outputs are candidate claims, NOT independent evidence. '
    'adapter_submit(document) freezes your adapter bundle as DRAFT only; adapter_status() reports retained candidates. adapter_probe(document,seconds) executes a frozen v2 adapter with explicit external assets and configuration in an isolated sequential session. This checks the exchange protocol, NOT native semantics or trial admission. If native_api reports QUALIFIED_ADAPTER_TARGET_INTERFACE, use adapter_exec(document,short_run,seconds) instead for the actual full target, with source/qualified_adapter contracts and freshly generated assets. That workspace has already finished repository onboarding; do not reimplement its qualified adapter or call a legacy native port. Read source/adaptation/README.md, PROTOCOL.md and tool_help. You cannot grant yourself trial admission or registration. '
    'use argv=["python3","your_script.py",...]. This is exploratory execution, NOT independent native evidence. '
    'native_exec is available ONLY with a registered native runtime; read source/runtime/README.md first. '
    'It runs your complete program with native_client connected to a separate native worker. '
    'assets is a list of fresh work/*.obj shell or *.vtk fixed-volume meshes, frozen before the job. For multi-object tasks, objects maps every task object_id to exactly one asset path. Native observations are not writable from your program. '
    'components lists installed professional asset operations and actual availability. Read source/components/README.md when installed. component_exec accepts an inline JSON request object or a work/ JSON file and launches one isolated existing tool; you choose its inputs, order, placement and subsequent mapping. Component success is NOT simulation success. Do not rewrite an existing generator unnecessarily or assume garment asset tools imply a connected garment native observer. '
    'read uses 1-based start and returns at most 200 lines; '
    'follow next_line for more. write replaces a complete UTF-8 file (at most 128 KiB) and requires its old SHA256, '
    'or null for a new file. Use write for editing; no shell apply_patch command is installed. '
    'Commands run in an isolated Linux environment with /work writable and /source read-only, cwd=/work. '
    'Python 3 is /usr/bin/python3; standard system tools are available. No host home, credentials, network, '
    'owner records or checkers. A job returns immediately: await_job until terminal; do not edit/read live work while active. '
    'Execution concurrency is ONE job per workspace, including component generation. Do not Promise.all independent component_exec calls: submit one with wait=true, inspect its terminal result, then submit the next. Alternatively follow next_call from an async launch. Read-only source queries may be batched. '
    'input_snapshot(job, paths=[work/...]) exports up to16 retained job inputs into read-only evidence/ even while running. It reads frozen source/mesh bytes, never changing work. Unretained files are explicitly unavailable; do not cancel a simulation just to inspect its inputs. '
    'Optional analysis_exec(job, program, purpose, question, exit_condition, obligation_ids, seconds<=30) runs bounded Python stdlib analysis in fresh /scratch while the named native job continues. It reads /source and /evidence, NEVER /work, native RPC, owner files or credentials. First export needed retained inputs with input_snapshot. Max four analyses per active native job, one at a time, inside existing job/time/tool grants; no goal change or nested research. Await the analysis then original job. Its outputs are candidate claims, not independent checks; no need to run it when ordinary waiting suffices. '
    'For interactive diagnosis poll wait_seconds=60, until="terminal" waits boundedly for completion, ignoring stdout wakeups. Normal waits should use await_job. '
    'Use until="output" for interactive debugging; it returns early on new stdout. Both preserve output offsets, failures and live progress. '
    'Poll includes owner-native completed steps and active-call time when available, plus native log tails labelled diagnostic text. Mainline cancel_job requires category input_mismatch/execution_error, reason and evidence [{path,sha256}] from source/ or evidence/. On continuity-policy target jobs it records the concern WITHOUT cancelling: await the SAME job. Source citations alone do not authorize interrupting a solve. Tool help states the frozen policy. Ordinary slowness is not a cancellation category. Await terminal and retain failures. '
    'workflow_status includes the remaining tool allocation. A reserved handoff phase allows evidence reads, existing-job waits and write(work/handoff.md), never new exploration or simulation. '
    'If source/task/requirements.json has parameter_contract, choose source-supported engineering values and commit_parameters before target execution (adapter_exec for qualified-adapter targets, native_exec for legacy native-port targets). On short-admission workspaces the first passing short run freezes this selection; legacy workspaces freeze at the first native job. Use tool_help(commit_parameters) for the parameter contract, and native_api()/tool_help for the actual available execution interface; do not assume source/runtime exists on an adapter target. '
    'plan_short_run(document={axis,count,reason,expected_checks}) registers the prefix; path remains supported. A target with short admission requires its ID as short_run. One full driver pauses at the declared prefix for independent checking, then continues the SAME state if passed; at most three repairs after the initial candidate. Target /work is frozen read-only; write outputs in /run_output or /tmp. '
    'When transfer_review_required, commit_parameters also records reference conditions, target differences and coupled parameter decisions. Citations do not prove suitability. '
    'plan_parameter_probe freezes a diagnostic comparison to a completed target; you author the driver and pass the returned probe ID to native_exec. review_parameter_probe checks actual controls and unchanged task conditions. Probes NEVER replace target results. '
    'record_decision optionally saves a concise evidence-linked experiment hypothesis/prediction, not a mandatory thought trace. remember_repository saves version-bound factual notes, not target code. '
    'diagnostic_capabilities() declares the verified runtime adapter, available native metrics, meanings, units and unmeasured quantities before execution; do not assume all solvers expose the same residual or energies. '
    'native_api() reads the registered live-port interface contract without starting a job: exact constructor name/arguments, vectors, fields and methods. Use it before writing Client.create calls. This is interface documentation, not a scene recipe or actual native state. '
    'diagnose(job, diagnostic_prefix=False) streams verified native observations into small read-only metrics, coverage, actual field shapes and motion warnings. Use this first; it avoids exporting large raw arrays or guessing their structure. Missing evidence is never success. '
    'observation_query(job, metrics, object_ids, frames or time_range, offset, limit, diagnostic_prefix) returns small paged measurements and a complete immutable query report. Generic metrics: vertex_count, position_bounds, max_speed, free_kinetic_energy, max_constraint_error, max_step_displacement; native:<metric> retains adapter-specific solver scope, never per-object scope. Time ranges are closed seconds; frames retain original sequence IDs. Missing readback is not zero. '
    'observe(job) optionally verifies and exports the full completed native_exec state stream to read-only /evidence/job_.../ for your own analysis scripts; raw exports consume the evidence disk grant. '
    'observe accepts frames (1..16 ordered frame indices), include_raw and diagnostic_prefix. Selected frames preserve original time/index. Explicit diagnostic_prefix=True on observe or diagnose admits committed new-format steps after terminal worker failure/cancellation; old unsealed logs remain unavailable. Read source_coverage for missing tail; a prefix never replaces whole-task acceptance. '
    'No model self-report grants acceptance. While jobs run, you may read/search source/ and existing evidence/, but cannot modify work or launch another simulation; only the explicit bounded scratch analysis exception is available. '
    'Save useful working notes in work/. Tools accept relative work/... or source/... paths; scripts use /work and /source. '
    'Image previews must be PNG/JPEG at most 1 MiB. For large meshes/data write analysis code and read bounded summaries.',
    inputSchema=dict(type='object',properties=dict(op=dict(type='string',enum=['list','read','json_read','tool_help','search','write','exec','native_exec','poll','diagnostic_capabilities','native_api','diagnose','observe','observation_query','analysis_exec','image','commit_parameters','plan_parameter_probe','review_parameter_probe','plan_short_run','record_decision','remember_repository','cancel_job','components','component_exec','workflow_status','workflow_plan','workflow_return','knowledge_search','knowledge_get','knowledge_use','checks','await_job','input_snapshot']),
        operation=dict(type='string',description='Help topic ONLY when op="tool_help". Select an action with op, never with operation.'),pointer=dict(type='string'),
        document=dict(type='object',description='Inline proposal. First inspect tool_help(operation).document for exact fields/enums unless already supplied. Use instead of path; the same domain validation and immutable tool receipts apply.'),
        wait=dict(type='boolean',description='Launch operations only. true retains the launch receipt and joins that exact job; false/default returns STARTED and next_call. Never retries execution; terminal process/check status is separate from tool success.'),
        column=dict(type='integer',minimum=0,description='Unicode character offset within the starting text line; normally supplied by read.next.'),
        program=dict(type='string'),purpose=dict(type='string'),question=dict(type='string'),exit_condition=dict(type='string'),
        obligation_ids=dict(type='array',minItems=1,maxItems=12,items=dict(type='string')),
        metrics=dict(type='array',minItems=1,maxItems=8,items=dict(type='string')),
        object_ids=dict(type='array',minItems=1,maxItems=8,items=dict(type='string')),
        time_range=dict(type='array',minItems=2,maxItems=2,items=dict(type='number',minimum=0)),limit=dict(type='integer',minimum=1,maximum=16),
        paths=dict(type='array',minItems=1,maxItems=16,items=dict(type='string')),
        stage=dict(type='string'),card_id=dict(type='string'),
        frames=dict(type='array',items=dict(type='integer',minimum=0),minItems=1,maxItems=16),
        include_raw=dict(type='boolean'),diagnostic_prefix=dict(type='boolean'),retry=dict(type='boolean'),
        runtime=dict(type='string',enum=['system','native','environment']),
        path=dict(type='string'),offset=dict(type='integer',minimum=0),start=dict(type='integer',minimum=1),count=dict(type='integer',minimum=1),
        component=dict(type='string'),request=dict(anyOf=[dict(type='string'),dict(type='object',additionalProperties=True)],
            description='Inline component request object, or an existing work/ JSON file. Same schema and artifact checks.'),
        query=dict(type='string'),content=dict(type='string'),expected_sha256=dict(type=['string','null']),reason=dict(type='string'),
        category=dict(type='string',enum=['input_mismatch','execution_error']),
        evidence=dict(type='array',minItems=1,maxItems=8,items=dict(type='object',properties=dict(
            path=dict(type='string'),sha256=dict(type='string')),required=['path','sha256'],additionalProperties=False)),
        argv=dict(type='array',items=dict(type='string'),minItems=1,maxItems=64,
            description='exec/native_exec run with cwd /work: a tool-written work/example.py runs as example.py or /work/example.py, not work/example.py. Native asset keys separately retain the work/ prefix.'),assets=dict(type='array',items=dict(type='string'),minItems=1,maxItems=8),
        objects=dict(type='object',additionalProperties=dict(type='string')),
        auxiliary_assets=dict(type='array',items=dict(type='string'),minItems=1,maxItems=128),
        method_plan=dict(type='string',description='Optional work/ JSON selection of reusable initialization/stability methods and explicit parameters/bindings. Not a prescribed driver or an acceptance claim.'),
        short_run=dict(type='string',description='ID returned by plan_short_run(path). Required for target native_exec when short-run admission is enabled. One full driver is paused/checked at its declared prefix, frozen, then automatically continued without a restart.'),
        seconds=dict(type='integer',minimum=1),wait_seconds=dict(type='integer',minimum=0,maximum=60),
        until=dict(type='string',enum=['output','terminal']),job=dict(type='string',minLength=1,
            description='Exact job ID from a retained tool payload/next_call, never an invented ID or envelope.job.'),probe=dict(type='string')),
        required=['op'],additionalProperties=False))

WORKSPACE_TOOL['inputSchema']['properties']['op']['enum'].extend(
    ['repository_environment','adapter_submit','adapter_status','adapter_probe','adapter_exec'])
WORKSPACE_TOOL['inputSchema']['properties']['op']['description']='Required action selector on EVERY call; e.g. {op:"workflow_status"} or {op:"tool_help",operation:"exec"}.'
