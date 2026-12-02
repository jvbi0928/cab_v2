"""Owner integration of complete candidate Python with a separate native worker.

All candidate code stays in the candidate namespace. Only bounded native API
requests cross to the pinned worker. Raw observations never enter /work.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import re
import threading
import time

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load

ROOT=Path(__file__).resolve().parents[1]
LIMITS=dict(max_steps=400,max_calls=2000,max_vertices=20000,max_triangles=40000,
    max_memory_bytes=4*1024**3,max_file_bytes=8*1024**3,max_output_bytes=16*1024**3)
GARMENT_LIMITS=dict(max_steps=1000,max_calls=12000,max_vertices=65000,max_triangles=130000,
    max_memory_bytes=8*1024**3,max_file_bytes=16*1024**3,max_output_bytes=48*1024**3)


def registration(spec):
    from .agent_workspace import canonical_directory
    from .cipc_state_port import verify
    from .runtime_libraries import inventory
    if not isinstance(spec,dict) or set(spec)-{'port','repository','build','python','limits','required_envelope','seam_reader'}:
        raise ValueError('explicit native runtime registration required')
    garment=spec.get('port')=='cipc-sewn-shell-rpc-v1'
    if spec.get('port') not in ('cipc-fresh-shell-rpc-v1','cipc-sewn-shell-rpc-v1'): raise ValueError('native port not implemented')
    if garment!=('seam_reader' in spec):raise ValueError('sewn-shell port requires its separate native seam reader')
    repository=canonical_directory(spec['repository']);build=canonical_directory(spec['build'])
    from .cipc_solver_policy import require_runtime
    require_runtime(repository,build,'sewn_shell_state' if garment else 'full_state')
    python=Path(spec['python']).resolve()
    if not python.is_file(): raise ValueError('native interpreter missing')
    if garment:
        from .cipc_garment_port import verify as garment_verify
        seam_reader=canonical_directory(spec['seam_reader']);port=garment_verify(repository,build,seam_reader)
    else:port=verify(repository,build)
    ceiling=GARMENT_LIMITS if garment else LIMITS
    limits=dict(ceiling);limits.update(spec.get('limits',{}))
    if set(limits)!=set(ceiling) or any(type(v) is not int or not 0<v<=ceiling[k] for k,v in limits.items()):
        raise ValueError('native limits must not exceed reviewed port ceilings')
    envelope=spec.get('required_envelope')
    if envelope is not None:
        from .resource_envelope import require_envelope
        require_envelope(envelope)
    files={str(p):file_digest(p) for p in sorted((repository/'Python/Drivers').glob('*.py'))}
    for p in (python,build/'build_manifest.json',build/'build_result.json',next(build.glob('JGSL*.so'))):files[str(p)]=file_digest(p)
    libraries=inventory(load(build/'build_manifest.json')['dependency_hashes'])
    files.update(libraries['files'])
    if garment:
        for p in [seam_reader/'build_result.json']+list(seam_reader.glob('*.so')):files[str(p)]=file_digest(p)
        files.update(load(build/'build_manifest.json')['source_hashes'])
    result=dict(port=spec['port'],repository=str(repository),build=str(build),python=str(python),
        identity=port,files=files,limits=limits,required_envelope=envelope,
        resource_scope='verified required inherited cgroup' if envelope else 'per-process address space/CPU/file limits and output polling; NOT process-tree RSS or disk hard quota')
    if garment:result['seam_reader']=str(seam_reader)
    return result


def verify_registration(config):
    from .cipc_state_port import verify
    from .cipc_solver_policy import require_runtime
    require_runtime(config['repository'],config['build'],
        'sewn_shell_state' if config['port']=='cipc-sewn-shell-rpc-v1' else 'full_state')
    if config['required_envelope'] is not None:
        from .resource_envelope import require_envelope
        require_envelope(config['required_envelope'])
    for path,sha in config['files'].items():
        if file_digest(path)!=sha: raise ValueError('frozen native runtime dependency changed: '+path)
    if config['port']=='cipc-sewn-shell-rpc-v1':
        from .cipc_garment_port import verify as garment_verify
        identity=garment_verify(config['repository'],config['build'],config['seam_reader'])
    else:identity=verify(config['repository'],config['build'])
    if identity!=config['identity']: raise ValueError('native state port identity changed')


def freeze_assets(workspace, paths, folder):
    from .asset_formats import read_mesh,inspect_mesh
    from .agent_workspace import relative_path
    if not isinstance(paths,list) or not 1<=len(paths)<=8 or len(set(paths))!=len(paths):
        raise ValueError('one to eight explicit unique mesh inputs required')
    rows={};nodes=faces=tets=0;limit=workspace.authority['native']['limits']
    for index,path in enumerate(paths):
        rel=relative_path(path)
        if rel.parts[0]!='work' or rel.suffix not in ('.obj','.vtk'): raise ValueError('native input is an explicit work/*.obj or *.vtk mesh')
        source=workspace.file(path)
        kind='shell' if rel.suffix=='.obj' else 'fixed_volume'
        profile='obj-tri-v1' if kind=='shell' else 'vtk-legacy-ascii-tet4-v1'
        sewn=workspace.authority['native'].get('port','cipc-fresh-shell-rpc-v1')=='cipc-sewn-shell-rpc-v1'
        if sewn and kind!='shell':raise ValueError('sewn-shell port accepts surface/paper assets only')
        if sewn and any(line.split()[:1]==['stitch'] for line in source.read_text().splitlines()):
            from .cipc_garment_assets import read_native_obj
            parsed=read_native_obj(source,True);mesh=dict(parsed,tets=[],sha256=file_digest(source))
            kind='garment';profile='cipc-unwelded-paper-obj-v1'
        else:mesh=read_mesh(source,profile,max_bytes=workspace.limits['max_file_bytes'])
        inspect_mesh(mesh,'tet' if kind=='fixed_volume' else 'shell')
        if kind=='fixed_volume':
            # The native reader is line-oriented, unlike general VTK. Reject
            # legal-but-incompatible packing instead of silently misloading it.
            lines=source.read_text().splitlines();a=next(i for i,s in enumerate(lines) if s.startswith('POINTS '));b=next(i for i,s in enumerate(lines) if s.startswith('CELLS '));c=next(i for i,s in enumerate(lines) if s.startswith('CELL_TYPES '))
            if b-a-1!=len(mesh['vertices']) or c-b-1!=len(mesh['tets']) or any(len(s.split())!=3 for s in lines[a+1:b]) or any(len(s.split())!=5 for s in lines[b+1:c]):
                raise ValueError('native VTK requires one point/tetrahedron per line')
        nodes+=len(mesh['vertices']);faces+=len(mesh['faces'])
        tets+=len(mesh['tets'])
        if nodes>limit['max_vertices'] or faces>limit['max_triangles'] or tets>40000: raise ValueError('native mesh grant exceeded')
        dest=folder/('asset_'+str(index)+rel.suffix);shutil.copyfile(str(source),str(dest))
        if file_digest(dest)!=mesh['sha256']: raise ValueError('native input changed while copying')
        rows[path]=dict(path=str(dest),sha256=mesh['sha256'],vertices=len(mesh['vertices']),triangles=len(mesh['faces']),tetrahedra=len(mesh['tets']),kind=kind,profile=profile)
    return rows


def freeze_auxiliary_assets(workspace,paths,folder):
    """Freeze prescribed surface poses without pretending they are new bodies.

    No motion directory scanning, frame interpolation, or automatic playback.
    The candidate explicitly submits and later consumes each source pose. The
    native port checks its topology against the addressed body's loaded mesh.
    """
    from .agent_workspace import relative_path
    from .asset_formats import read_mesh,inspect_mesh
    if workspace.authority['native']['port']!='cipc-sewn-shell-rpc-v1':
        raise ValueError('auxiliary poses require a registered prescribed-target port')
    if not isinstance(paths,list) or not 1<=len(paths)<=128 or any(not isinstance(p,str) for p in paths) or len(set(paths))!=len(paths):
        raise ValueError('one to 128 unique explicit pose paths required')
    rows={};total=0;limit=workspace.authority['native']['limits']
    for i,path in enumerate(paths):
        rel=relative_path(path)
        if rel.parts[0]!='work' or rel.suffix!='.obj':raise ValueError('pose must be a work/*.obj file')
        source=workspace.file(path);total+=source.stat().st_size
        if total>1024**3:raise ValueError('frozen pose byte grant exceeded')
        mesh=read_mesh(source,'obj-tri-v1',max_bytes=min(64*1024**2,workspace.limits['max_file_bytes']))
        inspect_mesh(mesh,'shell')
        if len(mesh['vertices'])>limit['max_vertices'] or len(mesh['faces'])>limit['max_triangles']:
            raise ValueError('pose inventory exceeds native body ceiling')
        dest=folder/('pose_'+str(i)+'.obj');shutil.copyfile(str(source),str(dest))
        if file_digest(dest)!=mesh['sha256']:raise ValueError('pose changed during freeze')
        rows[path]=dict(path=str(dest),sha256=mesh['sha256'],vertices=len(mesh['vertices']),triangles=len(mesh['faces']))
    return rows


def launch_spec(workspace,folder,spec,channel):
    """Only an owner-written delegate runs in the native environment."""
    from .python_runtime import prepare_launch
    cfg=workspace.authority['native'];verify_registration(cfg)
    output=folder/'native';output.mkdir()
    geometry=None;geometry_roots=[]
    components=workspace.authority.get('components')
    if cfg['port']=='cipc-sewn-shell-rpc-v1' and components and components.get('garment'):
        from .workspace_components import verify
        verify(components)
        geometry=dict(python=components['garment']['python'],maximum_seconds=120)
        geometry_roots=components['garment']['python_roots']
    identity=dict(run_id=folder.name,workspace_authority_digest=digest(workspace.authority),
        candidate_inventory_digest=digest(spec['input_inventory']),assets_digest=digest(spec['native_assets']),
        binary_sha256=cfg['identity']['binary_sha256'],native_config_digest=digest(cfg))
    if 'auxiliary_assets' in spec:identity['auxiliary_assets_digest']=digest(spec['auxiliary_assets'])
    config_values=dict(output=str(output),identity=identity,port=cfg['port'],
        observation_protocol='native-step-checkpoints-v1',
        assets=spec['native_assets'],objects=spec.get('objects'),limits=cfg['limits'],
        seam_reader=cfg.get('seam_reader'),auxiliary_assets=spec.get('auxiliary_assets',{}),
        fixed_volume_input_witness=cfg['identity'].get('fixed_volume_input_witness',False),geometry=geometry)
    if spec.get('short_run'):
        config_values['short_run']=dict(spec['short_run'],maximum_wait_seconds=spec['seconds'])
        (folder/'short_gate').mkdir(exist_ok=True)
    if spec.get('input_admission'):
        from .workspace_decisions import execution_requirements
        req=load(workspace.root/'source/task/requirements.json')
        admission=spec['input_admission']
        if (digest(req)!=admission['requirements_digest'] or
                file_digest(folder/'input_admission.json')!=admission['report_sha256'] or
                load(folder/'input_admission.json')['status']!='INPUTS_COMPATIBLE_NOT_RUN'):
            raise ValueError('task input admission changed before native launch')
        effective=execution_requirements(workspace,req,spec)
        config_values['task_input_check']=dict(version=admission['version'],
            requirements_digest=digest(req),requirements=effective,
            effective_requirements_digest=digest(effective),
            experiment_role='DIAGNOSTIC_ONLY_NEVER_TARGET' if spec.get('parameter_probe') else 'ORIGINAL_TASK',
            parameter_probe_id=(spec.get('parameter_probe') or {}).get('probe_id'),
            mapping_review=load(folder/'input_admission.json').get('mapping_review'))
    config=immutable_json(folder/'native_config.json',config_values)
    driver=folder/'native_delegate.py'
    with driver.open('x') as f:f.write('from clothbenchagent.native_worker import main\nif __name__ == "__main__":\n    main()\n')
    files={}
    def add(key,path,category='source'):
        path=Path(path).resolve();files[key]=dict(path=str(path),sha256=file_digest(path),category=category)
    for p in sorted((ROOT/'clothbenchagent').rglob('*.py')):add('framework_'+p.relative_to(ROOT).as_posix(),p)
    if geometry:
        for name in ('native_geometry_worker.py','audit_cipc_sewing.py'):
            add('geometry_'+name,ROOT/'tools'/name)
    for i,path in enumerate(cfg['files']):add('native_'+str(i),path,'library' if '.so' in Path(path).name else 'source')
    for i,row in enumerate(spec['native_assets'].values()):add('asset_'+str(i),row['path'],'asset')
    for i,row in enumerate(spec.get('auxiliary_assets',{}).values()):add('auxiliary_'+str(i),row['path'],'asset')
    add('python',cfg['python'],'executable');add('sandbox','/usr/bin/bwrap','executable')
    add('launcher',ROOT/'clothbenchagent/python_runtime.py');add('worker',ROOT/'clothbenchagent/native_worker.py')
    add('jgsl',next(Path(cfg['build']).glob('JGSL*.so')),'library')
    if cfg.get('seam_reader'):add('seams',next(Path(cfg['seam_reader']).glob('CBA_SEAMS*.so')),'library')
    add('drivers',Path(cfg['repository'])/'Python/Drivers/__init__.py')
    add('delegate',driver);add('config',config,'config')
    profile=dict(schema_version='controlled-python-runtime-v1',interpreter_file_id='python',launcher_file_id='launcher',
        sandbox_file_id='sandbox',python_prefix=str(Path(cfg['python']).parents[1]),driver_file_id='delegate',
        module_roots=[str(ROOT),cfg['build'],str(Path(cfg['repository'])/'Python')],
        entry_module='clothbenchagent.native_worker',entry_function='main',module_checks=[
            dict(module='clothbenchagent.native_worker',file_id='worker',attributes=['main']),
            dict(module='JGSL',file_id='jgsl',attributes=['FEM.DiscreteShell.CBA_Runtime_Snapshot',
                'FEM.DiscreteShell.CBA_Garment_Trace' if cfg['port']=='cipc-sewn-shell-rpc-v1' else 'FEM.DiscreteShell.CBA_Input_Trace']),
            dict(module='Drivers',file_id='drivers',attributes=['FEMDiscreteShellBase'])],
        limits=dict(max_memory_bytes=cfg['limits']['max_memory_bytes'],max_file_bytes=cfg['limits']['max_file_bytes'],max_cpu_seconds=spec['seconds']+10))
    if cfg.get('seam_reader'):
        profile['module_roots'].append(cfg['seam_reader'])
        profile['module_checks'].append(dict(module='CBA_SEAMS',file_id='seams',attributes=['snapshot']))
    argv=[cfg['python'],str(driver),'--config',str(config)]
    command,environment,receipt=prepare_launch(profile,files,{'native':dict(argv=argv)},argv,output,output,{})
    # Transport is local even when evidence lives on exFAT or a network disk.
    # Only worker gets the private channel directory; candidate gets one inode.
    command[1:1]=['--bind',str(channel),'/native-channel']
    if spec.get('short_run'):command[1:1]=['--ro-bind',str(folder/'short_gate'),'/short-gate-control']
    for root in geometry_roots:command[1:1]=['--ro-bind',root,root]
    return command,environment,identity,profile,receipt


def stop_recorded(folder):
    from .workflow_budget import process_identity
    path=folder/'process_identity.json'
    if not path.exists(): return
    saved=load(path)
    if saved.get('exited_before_identity'): return
    if process_identity(saved['pid'])==saved:
        try:os.killpg(saved['pid'],signal.SIGKILL)
        except ProcessLookupError:pass


def run(workspace,folder,spec):
    from .native_startup_recovery import run as recover_startup
    return recover_startup(workspace,folder,spec,_run_once)


def _run_once(workspace,folder,spec,seconds,startup_deadline=None):
    from .local_ipc import channel
    with channel(folder/'channel_lease.json') as endpoint:
        return _run(workspace,folder,spec,endpoint,seconds,startup_deadline)


def _run(workspace,folder,spec,channel,seconds=None,startup_deadline=None):
    from .process_receipt import run_process,read_process_receipt
    from .python_runtime import verified_readiness
    from .workspace_job import sandbox_command,check_work_limits
    from .agent_workspace import inventory
    from .local_ipc import InfrastructureUnavailable
    cfg=workspace.authority['native'];started=time.monotonic()
    allowance=spec['seconds'] if seconds is None else min(spec['seconds'],seconds)
    candidate_inputs=None;candidate_output=None
    if spec.get('short_run'):
        candidate_inputs=folder/'candidate_inputs'
        if not candidate_inputs.exists():shutil.copytree(str(workspace.work),str(candidate_inputs))
        if inventory(candidate_inputs,workspace.limits)!=spec['input_inventory']:
            raise ValueError('short candidate changed while freezing read-only inputs')
        candidate_output=folder/'candidate_output';candidate_output.mkdir(exist_ok=True)
    command,environment,identity,profile,receipt=launch_spec(workspace,folder,spec,channel)
    native=folder/'native';settled={}
    short_lock=threading.Lock()
    def monitor():
        from .workspace_progress import check_cancel
        check_cancel(workspace,folder)
        check_work_limits(workspace,extra=candidate_output)
        total=0;count=0
        for p in native.rglob('*'):
            if p.is_symlink(): raise ValueError('redirected native output')
            if p.is_file():total+=p.stat().st_size;count+=1
            if total>cfg['limits']['max_output_bytes'] or count>4096:raise ValueError('native output polling grant exceeded')
        if spec.get('short_run') and short_lock.acquire(False):
            try:
                from .short_run_runtime import service
                try:service(workspace,folder,spec,allowance-(time.monotonic()-started))
                except (OSError,ValueError) as exc:
                    from .process_receipt import SupervisedStop
                    settled['short_infrastructure_error']=type(exc).__name__+': '+str(exc)
                    raise SupervisedStop(settled['short_infrastructure_error'],'short_check_infrastructure')
            finally:short_lock.release()
    def worker():
        try:settled['process']=run_process(command,native,environment,max(.01,allowance-(time.monotonic()-started)),native,monitor=monitor)
        except Exception as exc:settled['error']=type(exc).__name__+': '+str(exc)
    thread=threading.Thread(target=worker);thread.start();candidate=None
    try:
        while not (native/'worker_ready.json').exists():
            if not thread.is_alive():
                failure=settled.get('process',{})
                if failure.get('error_stage')=='process_spawn':
                    raise InfrastructureUnavailable('native worker spawn failed','native_worker_spawn_failed',True,failure.get('os_errno'))
                raise InfrastructureUnavailable('native worker failed before candidate execution; inspect native stderr','native_worker_preflight_failed',True)
            if (time.monotonic()-started>min(45,allowance) or
                    startup_deadline is not None and time.monotonic()>=startup_deadline):
                raise InfrastructureUnavailable('native worker readiness deadline before candidate execution','native_worker_readiness_timeout',True)
            time.sleep(.05)
        verified_readiness(native,profile,receipt)
        if load(native/'worker_ready.json')['identity']!=identity:raise ValueError('native readiness identity mismatch')
        if not thread.is_alive():raise InfrastructureUnavailable('native worker exited at readiness before candidate execution','native_worker_readiness_exit',True)
        if startup_deadline is not None and time.monotonic()>=startup_deadline:
            raise InfrastructureUnavailable('shared startup deadline exhausted before candidate invocation','native_startup_budget_exhausted',True)
        candidate=folder/'process';candidate.mkdir()
        child_command=sandbox_command(workspace,spec,work_readonly=candidate_inputs is not None,input_root=candidate_inputs)
        mounts=['--ro-bind',str(channel/'rpc.sock'),'/native.sock']
        if candidate_output is not None:mounts+=['--bind',str(candidate_output),'/run_output']
        from .initialization_methods import CLIENT_FILES
        for name in ('native_client.py','native_rpc.py','workspace_exec.py')+CLIENT_FILES:
            mounts+=['--ro-bind',str(ROOT/'clothbenchagent'/name),'/native_tools/'+name]
        mounts+=['--setenv','PYTHONPATH','/native_tools']
        child_command[1:1]=mounts
        limits=dict(max_address_space_bytes=workspace.limits['max_address_space_bytes'],
            max_file_bytes=workspace.limits['max_file_bytes'],max_cpu_seconds=spec['seconds']+10)
        index=child_command.index('--')+1
        child_command[index:index]=['/usr/bin/python3','-I','-B','/native_tools/workspace_exec.py',json.dumps(limits)]
        remaining=allowance-(time.monotonic()-started)
        if remaining<=0:raise InfrastructureUnavailable('job grant exhausted before candidate launch','native_startup_budget_exhausted',True)
        process=run_process(child_command,workspace.work,{'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},remaining,candidate,monitor=monitor)
        # A candidate can exit without close(). Do not leave a native listener
        # alive, or mistake a partial stream for a completed native experiment.
        thread.join(timeout=min(5,max(0,allowance-(time.monotonic()-started))))
        if thread.is_alive():stop_recorded(native);thread.join(timeout=10)
        if thread.is_alive():raise RuntimeError('native process outcome unresolved')
        read_process_receipt(candidate,child_command,workspace.work,digest({'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}))
        read_process_receipt(native,command,native,digest(environment))
        verified_readiness(native,profile,receipt);verify_registration(cfg);workspace.verify()
        result=load(native/'native_result.json') if (native/'native_result.json').exists() else dict(status='MISSING_NATIVE_TERMINAL')
        initial_path=native/'initial_input_check.json';initial_summary=None
        if initial_path.exists():
            initial_report=load(initial_path)
            if initial_report.get('identity')!=identity:raise ValueError('initial input report identity differs')
            immutable_json(workspace.root/'evidence'/folder.name/'initial_input_check.json',initial_report)
            initial_summary=dict(status=initial_report['status'],
                report='evidence/'+folder.name+'/initial_input_check.json',sha256=file_digest(initial_path))
        okay=(process['returncode']==0 and not process['timed_out'] and not process.get('monitor_error') and
            settled.get('process',{}).get('returncode')==0 and not settled.get('process',{}).get('timed_out') and
            not settled.get('process',{}).get('monitor_error') and result['status']=='NATIVE_SESSION_COMPLETE' and result['identity']==identity)
        evidence=None
        from .native_state_journal import HEAD,checkpoint
        if (native/HEAD).exists():
            try:_,evidence=checkpoint(native,identity)
            except (ValueError,OSError):evidence=dict(available=False,reason='Checkpoint invalid; use retained logs, not guessed states')
        outcome=dict(status='COMPLETE' if okay else 'PROCESS_FAILED',process=process,native=result,checkpoint_evidence=evidence,
            native_process=settled,output_inventory=inventory(workspace.work,workspace.limits),
            scene_accepted=False,origin='candidate_program_separate_native_worker',charged_seconds=time.monotonic()-started)
        if initial_summary is not None:outcome['initial_input_check']=initial_summary
        if spec.get('short_run'):
            p=folder/'short_gate/decision.json'
            outcome['short_admission']=load(p) if p.exists() else dict(status='SHORT_HORIZON_NOT_REACHED')
            if outcome['short_admission'].get('failure_scope')=='infrastructure':outcome['failure_scope']='infrastructure'
            if settled.get('short_infrastructure_error'):
                outcome.update(failure_scope='infrastructure',short_check_error=settled['short_infrastructure_error'])
            if outcome['short_admission'].get('status')!='SHORT_PASSED_CONTINUE_SAME_STATE':outcome['status']='PROCESS_FAILED'
        return outcome
    finally:
        if thread.is_alive():stop_recorded(native);thread.join(timeout=10)
        if thread.is_alive():raise InfrastructureUnavailable('native process cleanup unresolved; no replay allowed','native_cleanup_unresolved')


def observations(workspace,job):
    return _observation_stream(workspace,job)


def _observation_stream(workspace,job,diagnostic_prefix=False):
    return observation_source(workspace,job,diagnostic_prefix)[0]


def observation_source(workspace,job,diagnostic_prefix=False):
    """Owner-only access; candidate logs/manifest lookalikes are never inputs."""
    from .agent_workspace import safe_path
    from .native_target_observation import verified_stream
    workspace.verify()
    folder=safe_path(workspace.owner/'jobs',job)
    spec=load(folder/'spec.json');result=load(folder/'job_result.json')
    if 'candidate_sources_sha256' in spec and file_digest(folder/'candidate_sources.zip')!=spec['candidate_sources_sha256']:
        raise ValueError('retained candidate source archive changed')
    if spec.get('kind')!='native':raise ValueError('native job required')
    if result['status']!='COMPLETE':
        if diagnostic_prefix:
            from .native_failure_evidence import supported,source
            if supported(folder):return source(workspace,folder,spec,result)
        native_process=result.get('native_process',{}).get('process',{})
        candidate_process=result.get('process',{})
        if (not diagnostic_prefix or result['status']!='PROCESS_FAILED' or
                result.get('native',{}).get('status')!='NATIVE_SESSION_COMPLETE' or
                native_process.get('returncode')!=0 or native_process.get('timed_out') is not False or
                native_process.get('monitor_error') or candidate_process.get('timed_out') is not False or
                candidate_process.get('monitor_error')):
            raise ValueError('completed native job required; diagnostic access needs a sealed successful native worker')
    identity=result['native']['identity']
    if (identity['workspace_authority_digest']!=digest(workspace.authority) or identity['run_id']!=job or
            identity['native_config_digest']!=digest(workspace.authority['native']) or
            identity['candidate_inventory_digest']!=digest(spec['input_inventory']) or identity['assets_digest']!=digest(spec['native_assets'])):
        raise ValueError('native stream is bound to different candidate inputs')
    if load(folder/'native/native_result.json') != result['native']:
        raise ValueError('native terminal record differs from owner receipt')
    if ('auxiliary_assets' in spec or 'auxiliary_assets_digest' in identity) and identity.get('auxiliary_assets_digest')!=digest(spec.get('auxiliary_assets',{})):
        raise ValueError('native stream motion sources differ from frozen inputs')
    manifest=load(folder/'native/stream_manifest.json')
    binding=dict(source_manifest_sha256=file_digest(folder/'native/stream_manifest.json'),source_identity=identity,
        source_manifest_kind=manifest['schema_version'],source_coverage=dict(extent='sealed_native_stream',
            committed_states=manifest['state_count'],whole_task_verified=False,candidate_status=result['status']))
    return verified_stream(folder/'native',identity),binding


def export_observations(workspace,job,frames=None,include_raw=None,diagnostic_prefix=False):
    """Read-only diagnostic copy, never the source for official acceptance.

    Candidate analyses and plots can be arbitrarily programmed, without
    granting write access to original evidence or checkers. A replay verifies
    hashes rather than overwriting a prior export. Only new-format committed
    prefixes are recoverable after worker failure; legacy unsealed rows are not.
    """
    if not isinstance(job,str) or not re.fullmatch(r'job_[0-9]{4,}',job):raise ValueError('known job required')
    if type(diagnostic_prefix) is not bool or include_raw is not None and type(include_raw) is not bool:
        raise ValueError('explicit boolean export flags required')
    if frames is not None:
        if (not isinstance(frames,list) or not 1<=len(frames)<=16 or
                any(type(i) is not int or i<0 for i in frames) or frames!=sorted(set(frames))):
            raise ValueError('select 1..16 ordered unique nonnegative frame indices')
    if frames is not None or include_raw is False or diagnostic_prefix:
        return _selected_export(workspace,job,frames,include_raw is True,diagnostic_prefix)
    original=workspace.owner/'jobs'/job/'native'
    first=last=None;count=0
    for state,raw in observations(workspace,job):
        if first is None:first=state
        last=state;count+=1
    if first is None:raise ValueError('no actual native states')
    manifest=load(original/'stream_manifest.json')
    dest=workspace.root/'evidence'/job
    files=manifest['files']
    limit=workspace.limits['max_work_bytes']
    existing=sum(p.stat().st_size for p in (workspace.root/'evidence').rglob('*') if p.is_file())
    if not dest.exists() and existing+sum(r['bytes'] for r in files.values())+16384>limit:
        raise ValueError('read-only evidence export grant exceeded; original observations retained')
    if not dest.exists():
        import tempfile
        temp=Path(tempfile.mkdtemp(prefix='export_',dir=str(workspace.owner)))
        for name,row in files.items():
            shutil.copyfile(str(original/name),str(temp/name))
            if file_digest(temp/name)!=row['sha256']:raise ValueError('observation changed during export')
        immutable_json(temp/'stream_manifest.json',manifest)
        temp.rename(dest)
    if load(dest/'stream_manifest.json')!=manifest or any(file_digest(dest/name)!=row['sha256'] for name,row in files.items()):
        raise ValueError('existing evidence copy changed; refusing overwrite')
    return dict(job=job,origin='owner_native_readback_readonly_export',states=count,
        initial_time=first['time'],final_time=last['time'],vertices=len(first['positions']),
        fixed_vertices=len(first['constraints']),files=['evidence/'+job+'/'+name for name in sorted(files)],
        manifest='evidence/'+job+'/stream_manifest.json',scene_accepted=False,
        instruction='Analyze files with your own scripts via exec; /evidence is read-only. Official checks use original owner data, never your reports.')


def _selected_export(workspace,job,frames,include_raw,diagnostic_prefix):
    import tempfile
    # Verify the ENTIRE sealed source, including raw records, before publishing
    # any selected subset. Selection never launders a damaged parent stream.
    rows,binding=observation_source(workspace,job,diagnostic_prefix)
    count=sum(1 for _ in rows)
    if not count or frames is not None and frames[-1]>=count:
        raise ValueError('selected frame outside verified native coverage')
    selection=dict(frames=frames,include_raw=include_raw,diagnostic_prefix=diagnostic_prefix)
    # Keep old exports immutable; a changed binding format gets a new cache key.
    name=job+'_selection_'+digest(dict(format_version=2,selection=selection))[:20]
    dest=workspace.root/'evidence'/name
    binding=dict(binding,selection=selection,source_states=count)
    if dest.exists():
        manifest=load(dest/'selection_manifest.json')
        if any(manifest.get(k)!=v for k,v in binding.items()) or any(
                (dest/f).is_symlink() or file_digest(dest/f)!=row['sha256'] or
                (dest/f).stat().st_size!=row['bytes'] for f,row in manifest['files'].items()):
            raise ValueError('existing selected evidence changed; refusing overwrite')
        return manifest['result']
    existing=sum(p.stat().st_size for p in (workspace.root/'evidence').rglob('*') if p.is_file())
    limit=workspace.limits['max_work_bytes']
    with tempfile.TemporaryDirectory(prefix='selected_export_',dir=str(workspace.owner)) as temporary:
        temp=Path(temporary)/'payload';temp.mkdir()
        return _write_selected(workspace,job,frames,include_raw,diagnostic_prefix,binding,count,name,dest,temp,existing,limit)


def _write_selected(workspace,job,frames,include_raw,diagnostic_prefix,binding,count,name,dest,temp,existing,limit):
    rows,current=observation_source(workspace,job,diagnostic_prefix)
    if any(binding.get(k)!=v for k,v in current.items()):raise ValueError('source evidence changed during selection')
    streams={'states.jsonl':(temp/'states.jsonl').open('x')}
    if include_raw:streams['raw_states.jsonl']=(temp/'raw_states.jsonl').open('x')
    first=last=None;written=0;size=0
    wanted=set(frames) if frames is not None else None
    try:
        for index,(state,raw) in enumerate(rows):
            if wanted is not None and index not in wanted:continue
            if state.get('sequence')!=index:raise ValueError('native frame sequence mismatch')
            if first is None:first=state
            last=state;written+=1
            for filename,value in [('states.jsonl',state)]+([('raw_states.jsonl',raw)] if include_raw else []):
                line=json.dumps(value,allow_nan=False,separators=(',',':'))+'\n';size+=len(line.encode())
                if existing+size+16384>limit:raise ValueError('selected evidence export grant exceeded; originals retained')
                streams[filename].write(line)
    finally:
        for stream in streams.values():stream.close()
    result=dict(job=job,states=written,source_states=count,frame_indices=frames,
        initial_time=first['time'],final_time=last['time'],diagnostic_only=True,scene_accepted=False,
        source_coverage=binding['source_coverage'],source_manifest_kind=binding['source_manifest_kind'],
        candidate_status=load(workspace.owner/'jobs'/job/'job_result.json')['status'],
        files=['evidence/'+name+'/'+f for f in sorted(streams)],manifest='evidence/'+name+'/selection_manifest.json',
        scope='Selected verified records, not whole-task acceptance; original frame numbers preserved.')
    manifest=dict(binding,files={f:dict(sha256=file_digest(temp/f),bytes=(temp/f).stat().st_size) for f in streams},result=result)
    immutable_json(temp/'selection_manifest.json',manifest);temp.rename(dest)
    return result


def exploratory_command(workspace,spec):
    """Full native Python for investigation, not an observation authority.

    Only registered runtime inputs and an isolated prefix are mounted; no
    owner/checker/auth/old-run directories. No method allowlist applies here.
    """
    from .workspace_job import sandbox_command
    cfg=workspace.authority['native'];verify_registration(cfg)
    if spec['argv'][0] not in ('python','python3','/usr/bin/python3',cfg['python']):
        raise ValueError('native exploratory runtime expects Python argv; system commands use runtime=system')
    prefix=Path(cfg['python']).parents[1]
    if prefix in (Path('/'),Path('/home'),Path('/home/gts')):raise ValueError('runtime prefix is too broad')
    command=sandbox_command(workspace,dict(spec,argv=[]))
    # Insert after /tmp is private, so explicitly registered /tmp inputs are
    # not accidentally hidden. Candidate code remains only under /work.
    mounts=['--ro-bind',str(prefix),str(prefix)]
    for path in sorted(cfg['files']):
        p=Path(path)
        if prefix not in p.parents and not any(Path(x) in p.parents for x in ('/usr','/bin','/lib','/lib64')):
            mounts+=['--ro-bind',path,path]
    mounts+=['--ro-bind',str(ROOT/'clothbenchagent/workspace_exec.py'),'/runtime/workspace_exec.py']
    env=dict(PYTHONPATH=cfg['build']+':'+str(Path(cfg['repository'])/'Python'),
        PATH=str(prefix/'bin')+':/usr/bin:/bin',PYTHONNOUSERSITE='1',OMP_NUM_THREADS='1',
        MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',CIPC_OUTPUT_FOLDER='/work/native_output')
    for key,value in env.items():mounts+=['--setenv',key,value]
    index=command.index('--');command[index:index]=mounts
    limits=dict(max_address_space_bytes=cfg['limits']['max_memory_bytes'],
        max_file_bytes=workspace.limits['max_file_bytes'],max_cpu_seconds=spec['seconds']+10)
    command+=['/usr/bin/python3','-I','-B','/runtime/workspace_exec.py',json.dumps(limits),cfg['python'],'-B']+spec['argv'][1:]
    return command


def run_exploratory(workspace,folder,spec):
    from .process_receipt import run_process,read_process_receipt
    from .workspace_job import check_work_limits
    from .agent_workspace import inventory
    command=exploratory_command(workspace,spec);process=folder/'process';process.mkdir()
    environment={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}
    def monitor():
        from .workspace_progress import check_cancel
        check_cancel(workspace,folder);check_work_limits(workspace)
    status=run_process(command,workspace.work,environment,spec['seconds'],process,monitor=monitor)
    read_process_receipt(process,command,workspace.work,digest(environment))
    workspace.verify();verify_registration(workspace.authority['native'])
    return dict(status='COMPLETE' if status['returncode']==0 and not status['timed_out'] and not status.get('monitor_error') else 'PROCESS_FAILED',
        process=status,output_inventory=inventory(workspace.work,workspace.limits),scene_accepted=False,
        origin='candidate_full_native_python_exploration',
        observation_authority=False,scope='actual isolated process execution; candidate controls imports, outputs and self-reports; not independent native verification')
