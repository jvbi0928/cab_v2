"""Durable owner check/delivery jobs. Never edits or relaunches candidate inputs.

Each attempt has its own supervisor, logs and unpublished output. Only a verified
terminal output is atomically published. Failed attempts remain immutable and
consume the same service budget; recovery is not a new simulation attempt.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from .contracts.scene_package import digest,file_digest
from .contracts.strict_io import load,canonical
from .workflow_budget import process_identity

ROOT=Path(__file__).resolve().parents[1]
ENV={'PATH':'/usr/local/bin:/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'}
POLICY=dict(version='owner-postprocess-v2',max_attempts=3,
    check_seconds=7200,delivery_seconds=3600,diagnostic_seconds=3600,memory_bytes=8*1024**3,
    file_bytes=256*1024**2,output_bytes=2*1024**3,output_files=8192)


class ServiceUnavailable(RuntimeError):pass


def record(path,value):
    """Publish a complete immutable record; a killed writer leaves only a temp.

    All owner writers share a lock and atomic rename, including on volumes
    without hard links. Unpublished temporary bytes remain after failed writes.
    """
    from .contracts.atomic_publication import write_bytes
    return write_bytes(path,canonical(value)+b'\n')


@contextlib.contextmanager
def lease(path):
    with Path(path).open('a+b') as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def enabled(workspace):return workspace.authority.get('postprocess_policy')==POLICY


def active(workspace):
    """Unsettled services block new candidate execution, not read-only access."""
    parent=workspace.owner/'postprocess'
    if not parent.exists():return []
    return [p.name for p in sorted(parent.iterdir()) if p.is_dir() and
        any(not (a/'result.json').exists() for a in p.glob('attempt_[0-9][0-9][0-9][0-9]'))]


def inventory(root,policy=POLICY):
    result={};total=0
    for path in sorted(Path(root).rglob('*')):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):raise ValueError('redirected service output')
        if not path.is_file():continue
        size=path.stat().st_size;total+=size
        if size>policy['file_bytes'] or total>policy['output_bytes'] or len(result)>=policy['output_files']:
            raise ValueError('postprocess output allowance exceeded')
        result[path.relative_to(root).as_posix()]=dict(bytes=size,sha256=file_digest(path))
    return result


def definition(workspace,kind,job,requirements,root=None):
    from .workspace_progress import job_folder
    workspace.verify()
    if not enabled(workspace):raise ValueError('workspace has no frozen postprocess policy')
    if kind not in ('check','delivery','diagnostic'):raise ValueError('known owner postprocess kind required')
    folder=job_folder(workspace,job)
    paths=[workspace.owner/'authority.json',folder/'spec.json',folder/'job_result.json']
    for name in ('candidate_sources.zip','native/stream_manifest.json','adapter/stream_manifest.json'):
        if (folder/name).exists():paths.append(folder/name)
    if kind=='delivery':
        root=Path(root).resolve()
        if workspace.root!=root/'workspace':raise ValueError('delivery root must own this workspace')
        from .workspace_scene_recovery import resolve,RENDERABLE
        report,req,bindings=resolve(workspace)
        if report['status'] not in RENDERABLE or report.get('selected_job')!=job or req!=requirements:
            raise ValueError('delivery requires the current verified target and requirements')
        paths += [Path(p) for p in bindings]
        paths.append(workspace.owner/'scene_checks'/job/'scene_check.json')
    if kind=='diagnostic':
        from .workspace_failure_playback import describe,requirements as frozen_requirements
        if requirements!=frozen_requirements(workspace):raise ValueError('diagnostic requirements differ from frozen task')
        paths += [Path(p) for p in describe(workspace,job)['bindings']]
    spec=dict(schema_version='owner-postprocess-spec-v1',kind=kind,job=job,
        authority_digest=digest(workspace.authority),requirements=requirements,
        root=str(root) if kind=='delivery' else None,policy=POLICY,python=sys.executable,
        bindings={str(p):file_digest(p) for p in paths})
    if kind in ('delivery','diagnostic'):
        from .workspace_render_source import prepare
        spec['render_source']=prepare(workspace,kind,job,requirements,root)
    return spec


def validate(workspace,spec):
    workspace.verify()
    if spec['authority_digest']!=digest(workspace.authority) or spec['policy']!=POLICY:
        raise ValueError('postprocess authority changed')
    if any(Path(p).is_symlink() or file_digest(p)!=sha for p,sha in spec['bindings'].items()):
        raise ValueError('postprocess input changed; refusing recovery')


def alive(identity):
    if not identity or identity.get('exited_before_identity'):return False
    if process_identity(identity['pid'])!=identity:return False
    try:return Path('/proc/{}/stat'.format(identity['pid'])).read_text().rsplit(')',1)[1].split()[0]!='Z'
    except FileNotFoundError:return False


def command(workspace,service,attempt,spec):
    limits=dict(max_address_space_bytes=POLICY['memory_bytes'],max_file_bytes=POLICY['file_bytes'],
        max_cpu_seconds=load(attempt/'request.json')['seconds']+10)
    if spec['kind']=='check':
        argv=[spec['python'],'-B','-m','clothbenchagent.workspace_postprocess','work',str(workspace.root),service.name,attempt.name]
    elif 'render_source' in spec:
        argv=['/usr/local/bin/blender','--background','--threads','4','--python-exit-code','1',
            '--python',str(ROOT/'tools/render_workspace_scene.py'),'--',
            '--service-spec',str(service/'spec.json'),'--service-sha256',digest(spec),'--output',str(attempt/'payload')]
    elif spec['kind']=='diagnostic':
        argv=['/usr/local/bin/blender','--background','--threads','4','--python',str(ROOT/'tools/render_workspace_scene.py'),
            '--','--workspace',str(workspace.root),'--diagnostic-job',spec['job'],'--output',str(attempt/'payload')]
    else:
        argv=['/usr/local/bin/blender','--background','--threads','4','--python',str(ROOT/'tools/render_workspace_scene.py'),
            '--','--root',spec['root'],'--output',str(attempt/'payload')]
    return [spec['python'],'-I','-B',str(ROOT/'clothbenchagent/workspace_exec.py'),json.dumps(limits)]+argv


def verify_payload(workspace,spec,attempt):
    validate(workspace,spec)
    payload=attempt/'payload'
    if spec['kind']=='check':
        row=load(payload/'scene_check.json',max_bytes=16*1024**2)
        if row.get('job')!=spec['job'] or row.get('requirements_digest')!=digest(spec['requirements']):
            raise ValueError('postprocess check identity differs')
        if row.get('status') in ('TARGET_BINDING_VERIFIED','DIAGNOSTIC_BINDING_VERIFIED'):
            from .repository_execution import verify
            source=verify(workspace,spec['job'],check=row)
            if row.get('state_stream_sha256')!=source['state_stream_sha256']:
                raise ValueError('positive check refers to a different native stream')
    else:
        from tools.deliver_natural_scene import verify_playback
        row=verify_playback(payload)
        if row['source']['run_id']!=spec['job']:raise ValueError('delivery selected a different target')
        if 'render_source' in spec and row['source']!=spec['render_source']['info']:
            raise ValueError('delivery differs from owner-checked display source')
        if spec['kind']=='diagnostic':
            from .workspace_failure_playback import verify
            verify(workspace,spec['job'],payload)
        elif row['source'].get('diagnostic_only'):
            raise ValueError('diagnostic prefix cannot become full target delivery')
    return inventory(payload)


def settle(workspace,service,attempt,spec,interrupted=False):
    """Only call after the recorded child has exited; never invent an exit code."""
    from .process_receipt import read_process_receipt
    request=load(attempt/'request.json');process=attempt/'process'
    result=dict(status='SERVICE_INTERRUPTED',service=service.name,attempt=attempt.name,
        spec_sha256=file_digest(service/'spec.json'),request_sha256=file_digest(attempt/'request.json'),
        charged_seconds=request['seconds'],charged_basis='reserved_unknown_tail',
        model_calls=0,simulation_restarted=False,scene_accepted=False)
    if (process/'process_result.json').exists():
        receipt=read_process_receipt(process,command(workspace,service,attempt,spec),ROOT,digest(ENV))
        result.update(process=receipt,process_receipt_sha256=file_digest(process/'process_result.json'),
            charged_seconds=receipt['wall_seconds'],charged_basis='measured_process_wall',status='SERVICE_FAILED')
        if receipt.get('stop_category')=='explicit_user_stop':
            result.update(status='SERVICE_CANCELLED_USER',failure_scope='explicit_user_stop')
        if receipt['returncode']==0 and not receipt['timed_out'] and not receipt.get('monitor_error'):
            try:result.update(files=verify_payload(workspace,spec,attempt),status='SERVICE_COMPLETE')
            except (ValueError,OSError,KeyError,TypeError) as exc:result['error']=type(exc).__name__+': '+str(exc)
    elif not interrupted:raise ValueError('postprocess worker exit receipt is missing')
    record(attempt/'result.json',result)
    return result


def state(workspace,service,attempt,spec):
    if (attempt/'result.json').exists():
        result=load(attempt/'result.json')
        if result['spec_sha256']!=file_digest(service/'spec.json') or result['request_sha256']!=file_digest(attempt/'request.json'):
            raise ValueError('postprocess result binding changed')
        if result.get('process_receipt_sha256'):
            from .process_receipt import read_process_receipt
            process=attempt/'process'
            if file_digest(process/'process_result.json')!=result['process_receipt_sha256']:
                raise ValueError('postprocess process receipt changed')
            receipt=read_process_receipt(process,command(workspace,service,attempt,spec),ROOT,digest(ENV))
            if receipt!=result['process'] or result['charged_seconds']!=receipt['wall_seconds']:
                raise ValueError('postprocess charge/process differs from exit receipt')
            if result['status']=='SERVICE_COMPLETE' and (receipt['returncode']!=0 or receipt['timed_out'] or receipt.get('monitor_error')):
                raise ValueError('failed service cannot be relabelled complete')
        if result['status']=='SERVICE_COMPLETE' and verify_payload(workspace,spec,attempt)!=result['files']:
            raise ValueError('completed postprocess output changed')
        return result
    launch=attempt/'launch.json'
    if not launch.exists():return dict(status='SERVICE_UNRESOLVED',reason='launch identity missing; no duplicate launch')
    if alive(load(launch)['identity']):return dict(status='SERVICE_RUNNING')
    child=attempt/'process/process_identity.json'
    if not child.exists() or alive(load(child)):
        return dict(status='SERVICE_UNRESOLVED',reason='supervisor stopped but worker exit not established; no duplicate launch')
    return settle(workspace,service,attempt,spec,interrupted=True)


def publish(workspace,service,attempt,spec,result):
    """Recoverable verified copies followed by one atomic directory rename."""
    from .contracts.atomic_publication import copy_file,sync_directory
    validate(workspace,spec)
    dest=(workspace.owner/'scene_checks'/spec['job'] if spec['kind']=='check' else
        workspace.owner/'failure_playbacks'/spec['job'] if spec['kind']=='diagnostic' else Path(spec['root'])/'delivery')
    dest.parent.mkdir(exist_ok=True)
    staging=attempt/'publication'
    if not dest.exists():
        staging.mkdir(exist_ok=True)
        # Incomplete copies are retained. Matching finished files can be reused;
        # changed bytes are never silently overwritten or accepted.
        existing=inventory(staging)
        if any(name not in result['files'] or row!=result['files'][name] for name,row in existing.items()):
            raise ValueError('unfinished publication contains changed files')
        for name,row in result['files'].items():
            target=staging/name
            if target.exists():continue
            target.parent.mkdir(parents=True,exist_ok=True)
            copy_file(attempt/'payload'/name,target,row,attempt/'copy_staging',
                service/'publication.lock',POLICY['output_bytes'])
        if inventory(staging)!=result['files']:raise ValueError('incomplete service publication')
        staging.rename(dest)
        sync_directory(dest.parent)
    if inventory(dest)!=result['files']:raise ValueError('published output changed; refusing overwrite')
    published=dict(service=service.name,attempt=attempt.name,result_sha256=file_digest(attempt/'result.json'),
        destination=str(dest),files=result['files'],scene_accepted=False)
    path=service/'publication.json'
    if path.exists():
        if load(path)!=published:raise ValueError('publication identity changed')
    else:record(path,published)
    if spec['kind']=='delivery':
        from tools.deliver_natural_scene import verify_playback
        rendered=verify_playback(dest)
        report=dict(status='DELIVERED_UNCERTIFIED_EVIDENCE',scene_accepted=False,
            frames=rendered['native_frames'],manifest_sha256=file_digest(dest/'manifest.json'))
        p=Path(spec['root'])/'delivery_result.json'
        if p.exists():
            if load(p)!=report:raise ValueError('delivery result changed')
        else:record(p,report)
    elif spec['kind']=='diagnostic':
        from .workspace_failure_playback import verify
        rendered=verify(workspace,spec['job'],dest)
        record(workspace.owner/'failure_playback_results'/(spec['job']+'.json'),dict(
            status='DIAGNOSTIC_PREFIX_DELIVERED',job=spec['job'],diagnostic_only=True,
            scene_accepted=False,physics_certified=False,whole_task_verified=False,
            frames=rendered['native_frames'],source_coverage=rendered['source']['diagnostic_report']['source_coverage'],
            manifest_sha256=file_digest(dest/'manifest.json'),html=str(dest/'index.html'),
            publication_sha256=file_digest(path)))
    return dict(result,published=True,destination=str(dest))


def published_check(workspace,job,requirements):
    """Read-only verification of a published check, including its worker receipt."""
    service=workspace.owner/'postprocess'/('check_'+job)
    spec=load(service/'spec.json');validate(workspace,spec)
    if spec['kind']!='check' or spec['job']!=job or spec['requirements']!=requirements:
        raise ValueError('published check request identity changed')
    published=load(service/'publication.json')
    number=published['attempt']
    if not re.fullmatch(r'attempt_[0-9]{4}',number):raise ValueError('invalid published check attempt')
    attempt=service/number
    if not (attempt/'result.json').is_file():raise ValueError('published check has no settled worker')
    result=state(workspace,service,attempt,spec)
    dest=workspace.owner/'scene_checks'/job
    expected=dict(service=service.name,attempt=number,result_sha256=file_digest(attempt/'result.json'),
        destination=str(dest),files=result.get('files'),scene_accepted=False)
    if result['status']!='SERVICE_COMPLETE' or published!=expected or inventory(dest)!=result['files']:
        raise ValueError('published check evidence changed')
    paths=[service/'spec.json',service/'publication.json',attempt/'result.json']
    return {str(p):file_digest(p) for p in paths}


def run(workspace,kind,job,requirements,root=None,wait=True,retry=False,seconds=None):
    """Idempotent join; only explicit retry can create another failed-service attempt."""
    if type(wait) is not bool or type(retry) is not bool or seconds is not None and (type(seconds) is not int or seconds<=0):
        raise ValueError('explicit service flags and positive integer seconds required')
    from .workspace_stop import requested
    stop=requested(workspace)
    if stop:return dict(stop,status='SERVICE_CANCELLED_USER',service=kind+'_'+job,simulation_restarted=False)
    spec=definition(workspace,kind,job,requirements,root)
    parent=workspace.owner/'postprocess';parent.mkdir(exist_ok=True)
    service=parent/(kind+'_'+job);service.mkdir(exist_ok=True)
    with lease(service/'service.lock'):
        stop=requested(workspace)
        if stop:return dict(stop,status='SERVICE_CANCELLED_USER',service=service.name,simulation_restarted=False)
        saved=service/'spec.json'
        if saved.exists():
            if load(saved)!=spec:raise ValueError('postprocess request changed; original attempt retained')
        else:record(saved,spec)
        attempts=sorted(service.glob('attempt_[0-9][0-9][0-9][0-9]'))
        result=state(workspace,service,attempts[-1],spec) if attempts else None
        if result and result['status']=='SERVICE_COMPLETE':return publish(workspace,service,attempts[-1],spec,result)
        if result and result['status'] in ('SERVICE_RUNNING','SERVICE_UNRESOLVED'):
            attempt=attempts[-1]
        elif result and not retry:
            spent=sum(load(a/'result.json')['charged_seconds'] for a in attempts)
            return dict(result,service=service.name,service_charged_seconds=spent,
                retry_available=len(attempts)<POLICY['max_attempts'] and POLICY[kind+'_seconds']-spent>=1)
        else:
            spent=sum(load(a/'result.json')['charged_seconds'] for a in attempts)
            available=POLICY[kind+'_seconds']-spent
            allowance=min(int(available),seconds if seconds is not None else POLICY[kind+'_seconds'])
            if type(allowance) is not int or allowance<=0 or len(attempts)>=POLICY['max_attempts']:
                return dict(status='SERVICE_BUDGET_EXHAUSTED',service=service.name,charged_seconds=spent,scene_accepted=False)
            attempt=service/('attempt_%04d'%(len(attempts)+1));attempt.mkdir()
            record(attempt/'request.json',dict(spec_sha256=file_digest(saved),seconds=allowance,
                previous_charged_seconds=spent,retry_of=attempts[-1].name if attempts else None))
            try:
                with (attempt/'supervisor_stdout.txt').open('xb') as out,(attempt/'supervisor_stderr.txt').open('xb') as err:
                    child=subprocess.Popen([spec['python'],'-B','-m','clothbenchagent.workspace_postprocess','supervise',
                        str(workspace.root),service.name,attempt.name],cwd=str(ROOT),env=ENV,stdout=out,stderr=err,start_new_session=True)
            except OSError as exc:
                result=dict(status='SERVICE_START_FAILED',service=service.name,attempt=attempt.name,
                    spec_sha256=file_digest(saved),request_sha256=file_digest(attempt/'request.json'),
                    charged_seconds=0,charged_basis='supervisor_not_started',model_calls=0,
                    simulation_restarted=False,scene_accepted=False,error=str(exc))
                record(attempt/'result.json',result);return result
            record(attempt/'launch.json',dict(identity=process_identity(child.pid) or dict(exited_before_identity=True)))
    while True:
        stop=requested(workspace)
        if stop:return dict(stop,status='SERVICE_CANCELLED_USER',service=service.name,attempt=attempt.name,simulation_restarted=False)
        with lease(service/'service.lock'):
            validate(workspace,spec);result=state(workspace,service,attempt,spec)
            if result['status']=='SERVICE_COMPLETE':return publish(workspace,service,attempt,spec,result)
        if not wait or result['status']!='SERVICE_RUNNING':return dict(result,service=service.name,attempt=attempt.name,scene_accepted=False)
        time.sleep(.2)  # owner wait only, no model calls


def supervise(workspace,service,attempt):
    from .process_receipt import run_process
    spec=load(service/'spec.json');validate(workspace,spec)
    process=attempt/'process';process.mkdir()
    def monitor():
        from .workspace_stop import monitor as stop_monitor
        stop_monitor(workspace)
        # Poll sizes without repeatedly hashing large rendered artifacts.
        total=count=0
        for p in service.rglob('*'):
            if p.is_symlink():raise ValueError('redirected postprocess file')
            if p.is_file():
                size=p.stat().st_size;total+=size;count+=1
                if size>POLICY['file_bytes'] or total>POLICY['output_bytes'] or count>POLICY['output_files']:
                    raise ValueError('shared postprocess output allowance exceeded')
    run_process(command(workspace,service,attempt,spec),ROOT,ENV,load(attempt/'request.json')['seconds'],process,monitor=monitor)
    with lease(service/'service.lock'):
        settle(workspace,service,attempt,spec)


def work(workspace,service,attempt):
    spec=load(service/'spec.json');validate(workspace,spec)
    if spec['kind']!='check':raise ValueError('check worker only')
    from .workspace_scene import check_job
    check_job(workspace,spec['requirements'],spec['job'],attempt/'payload')
    validate(workspace,spec)


def deliver(root,retry=False,wait=True,seconds=None):
    from .agent_workspace import Workspace
    from .workspace_finalization import close_report
    root=Path(root).resolve();workspace=Workspace(root/'workspace')
    from .workspace_stop import requested
    stop=requested(workspace)
    if stop:return dict(stop,status='SERVICE_CANCELLED_USER',simulation_restarted=False)
    from .workspace_scene_recovery import resolve,RENDERABLE
    actual,req,_=resolve(workspace)
    if actual['status'] not in RENDERABLE:raise ValueError('completed and independently checked target required')
    job=actual['selected_job']
    outcome=run(workspace,'delivery',job,req,root,wait=wait,retry=retry,seconds=seconds)
    if outcome['status']=='SERVICE_COMPLETE':delivery=load(root/'delivery_result.json')
    elif outcome['status']=='SERVICE_RUNNING':delivery=dict(status='PENDING',service=outcome['service'])
    else:delivery=dict(status='DELIVERY_FAILED',service_state=outcome['status'],service=outcome['service'])
    with workspace.lock():close_report(workspace,True,delivery)
    return dict(outcome,delivery=delivery)


def failure_playback(workspace,job,retry=False,wait=True,seconds=None):
    """Diagnostic-only sibling of delivery; never changes scene completion."""
    from .workspace_failure_playback import requirements
    result=run(workspace,'diagnostic',job,requirements(workspace),retry=retry,wait=wait,seconds=seconds)
    if result['status']=='SERVICE_COMPLETE':
        return dict(result,diagnostic_playback=load(workspace.owner/'failure_playback_results'/(job+'.json')))
    return result


def failed_target_playback(workspace,retry=False,wait=True,seconds=None):
    from .workspace_stop import requested
    stop=requested(workspace)
    if stop:return dict(stop,status='DIAGNOSTIC_PLAYBACK_CANCELLED_USER',simulation_restarted=False)
    from .workspace_failure_playback import latest_failed_target,describe
    job=latest_failed_target(workspace)
    if job is None:return dict(status='DIAGNOSTIC_PLAYBACK_UNAVAILABLE',reason='No terminal failed original target',scene_accepted=False)
    try:describe(workspace,job)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        return dict(status='DIAGNOSTIC_PLAYBACK_UNAVAILABLE',job=job,reason=type(exc).__name__+': '+str(exc),
            scene_accepted=False,simulation_restarted=False,
            scope='No verified retained trajectory; original failure/logs remain. Never synthesize frames or rerun a failed solver for playback.')
    return failure_playback(workspace,job,retry=retry,wait=wait,seconds=seconds)


if __name__=='__main__':
    from .agent_workspace import Workspace
    action,root,name,number=sys.argv[1:]
    if not re.fullmatch(r'(check|delivery|diagnostic)_job_[0-9]{4,}',name) or not re.fullmatch(r'attempt_[0-9]{4}',number):
        raise ValueError('known owner service and attempt required')
    w=Workspace(Path(root));service=w.owner/'postprocess'/name;attempt=service/number
    {'supervise':supervise,'work':work}[action](w,service,attempt)
