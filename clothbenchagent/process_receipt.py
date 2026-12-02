"""Durable native process exit proof; not a solver checkpoint adapter."""
import os
from pathlib import Path
import signal
import subprocess
import time

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from .workflow_budget import process_identity


class SupervisedStop(RuntimeError):
    """Expected owner stop: terminate descendants AND retain their exit receipt."""
    def __init__(self,reason,category):
        super().__init__(reason)
        self.category=category


def bounded_tail(path,max_bytes=4000):
    """Read bounded diagnostics without first allocating an entire log file."""
    if type(max_bytes) is not int or not 1<=max_bytes<=65536:raise ValueError('bounded tail size required')
    path=Path(path)
    if not path.exists():return ''
    with path.open('rb') as stream:
        stream.seek(max(0,path.stat().st_size-max_bytes))
        return stream.read(max_bytes).decode('utf-8',errors='replace')


def _artifacts(output):
    result = {}
    for path in sorted(Path(output).rglob('*')):
        if path.is_symlink():
            raise ValueError('redirected native process output')
        if path.is_file() and path != Path(output)/'process_result.json':
            result[path.relative_to(output).as_posix()] = {'sha256': file_digest(path), 'bytes': path.stat().st_size}
    return result


def run_process(argv, cwd, env, timeout, output, monitor=None):
    if not argv or not all(isinstance(arg, str) for arg in argv):
        raise ValueError('explicit argv list required')
    output = Path(output)
    invocation = {'argv': argv, 'cwd': str(cwd), 'environment_digest': digest(env), 'timeout': timeout}
    immutable_json(output/'process_invocation.json', invocation)
    if (output/'process_result.json').exists() or (output/'process_identity.json').exists():
        raise ValueError('existing process invocation cannot be launched again')
    started, process = time.monotonic(), None
    result = {'returncode': None, 'timed_out': False}
    with (output/'stdout.txt').open('wb') as out, (output/'stderr.txt').open('wb') as err:
        try:
            process = subprocess.Popen(argv, cwd=str(cwd), env=env, stdout=out, stderr=err, start_new_session=True)
            immutable_json(output/'process_identity.json', process_identity(process.pid) or {'exited_before_identity': True})
            try:
                if monitor is None:
                    result['returncode'] = process.wait(timeout=timeout)
                else:
                    deadline=time.monotonic()+timeout
                    while process.poll() is None:
                        try:monitor()
                        except (ValueError,OSError,SupervisedStop) as exc:
                            result['monitor_error']=str(exc)
                            if isinstance(exc,SupervisedStop):result['stop_category']=exc.category
                            break
                        remaining=deadline-time.monotonic()
                        if remaining<=0:raise subprocess.TimeoutExpired(argv,timeout)
                        try:result['returncode']=process.wait(timeout=min(.2,remaining))
                        except subprocess.TimeoutExpired:continue
                    if process.poll() is not None:result['returncode']=process.returncode
            except subprocess.TimeoutExpired:
                result['timed_out'] = True
        except OSError as exc:
            result['error'] = str(exc)
            # Classify only failure to spawn, not an arbitrary later OS fault.
            if process is None:
                result.update(error_stage='process_spawn',error_type=type(exc).__name__,os_errno=exc.errno)
        finally:
            if process is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                result['returncode'] = process.wait()
    result['wall_seconds'] = time.monotonic()-started
    value = {'invocation_digest': digest(invocation), 'result': result, 'artifacts': _artifacts(output)}
    immutable_json(output/'process_result.json', value)
    return result


def read_process_receipt(output, argv, cwd, environment_digest):
    output = Path(output)
    if any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('redirected process receipt directory')
    invocation = load(output/'process_invocation.json')
    if invocation['argv'] != argv or invocation['cwd'] != str(cwd) or invocation['environment_digest'] != environment_digest:
        raise ValueError('process receipt invocation mismatch')
    value = load(output/'process_result.json')
    if value['invocation_digest'] != digest(invocation) or value['artifacts'] != _artifacts(output):
        raise ValueError('native process receipt or output changed')
    ident_path = output/'process_identity.json'
    if ident_path.exists():
        identity = load(ident_path)
        if identity.get('exited_before_identity') is not True and process_identity(identity['pid']) == identity:
            raise ValueError('recorded native process is still alive')
    elif not value['result'].get('error'):
        raise ValueError('missing native launch identity')
    return value['result']
