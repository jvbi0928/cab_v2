"""Isolated frozen-adapter probe with owner-controlled sequential requests.

This is a real executor, but NOT a trusted native-state observer. Host checks
protocol and exported input correspondence; native semantics/parity and trial
admission remain separate. Never imports adapter code into the owner process.
"""
import copy
import hashlib
import math
import os
from pathlib import Path
import socket
import stat
import tempfile

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json
from .adapter_session_api import encode, MAX_MESSAGE

# I/O precision only, not a physics threshold or permission to move the asset.
INITIAL_EXPORT_ATOL_M = 1e-6
INITIAL_EXPORT_RTOL = 5e-6  # permits six-significant-digit native text exports


def _source_fd(source, root):
    """Anchor every candidate path component; do not follow a swapped symlink.

    Lexical checks alone are racy while candidate children may still run.
    Root is an owner-created directory whose parent is never candidate-writable.
    """
    rel = source.relative_to(root)
    if not rel.parts or any(p in ('..', '.') for p in rel.parts):
        raise ValueError('confined adapter artifact required')
    directory = os.open(str(root), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in rel.parts[:-1]:
            next_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory); directory = next_fd
        return os.open(rel.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)


def _copy(source, dest, maximum, source_root, expected=None):
    """Bounded no-follow byte copy; never open candidate-selected host paths."""
    fd = _source_fd(source, source_root)
    total = 0
    sha = hashlib.sha256()
    with os.fdopen(fd, 'rb') as src:
        meta = os.fstat(src.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_size > maximum:
            raise ValueError('bounded regular adapter artifact required')
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open('xb') as out:
            while True:
                chunk = src.read(min(1024*1024, maximum-total+1))
                if not chunk: break
                total += len(chunk)
                if total > maximum:
                    raise ValueError('adapter artifact byte limit exceeded')
                sha.update(chunk); out.write(chunk)
    if expected is not None and sha.hexdigest() != expected:
        raise ValueError('adapter input changed during freeze')
    return dict(sha256=sha.hexdigest(), bytes=total)


def freeze_inputs(workspace, folder, task):
    frozen = copy.deepcopy(task)
    dest = folder/'inputs'; dest.mkdir()
    for name, row in frozen['assets'].items():
        source = workspace.file(row['path'])
        # Preserve a suffix for native loaders, never the host or work path.
        relative = 'assets/' + name + source.suffix
        _copy(source, dest/relative, workspace.limits['max_file_bytes'], workspace.work, row['sha256'])
        row['path'] = '/inputs/' + relative
    immutable_json(dest/'task.json', frozen)
    return frozen


def _initial_comparison(task, inputs, snapshots, objects):
    """Independent parser of retained input/export bytes, NOT solver proof."""
    from .artifact_geometry import read
    comparisons = {}
    for obj in task['objects']:
        name = obj['id']; asset = task['assets'][obj['asset']]; state = objects[name]
        supported=('obj-tri-v1','vtk-legacy-ascii-tet4-v1')
        if asset['format'] not in supported or state['format']!=asset['format']:
            comparisons[name] = dict(status='UNKNOWN', reason='No independent input-correspondence reader for these formats')
            continue
        source = read(inputs/asset['path'][len('/inputs/'):], asset['format'])
        exported = read(snapshots/state['retained_path'], state['format'])
        same_count = len(source['vertices']) == len(exported['vertices'])
        topology = same_count and source['faces'] == exported['faces'] and source['tets']==exported['tets']
        pairs = [(x,y) for a,b in zip(source['vertices'],exported['vertices']) for x,y in zip(a,b)] if same_count else []
        error = max((abs(x-y) for x,y in pairs),default=0.) if same_count else None
        coordinates = same_count and all(abs(x-y) <= INITIAL_EXPORT_ATOL_M + INITIAL_EXPORT_RTOL*abs(x) for x,y in pairs)
        comparisons[name] = dict(status='PASS' if topology and coordinates else 'FAIL',
            same_vertex_count=same_count, same_indexed_topology=topology,
            max_coordinate_error_m=error, atol_m=INITIAL_EXPORT_ATOL_M, rtol=INITIAL_EXPORT_RTOL,
            scope='Declared input-order mesh export only; not effective native state or physical correctness')
    return comparisons


class SessionBroker:
    """One child, monotone commands, no restart or speculative cancellation.

    A response is retained before sending the next request. An owner boundary
    callback may check/freeze a prefix synchronously; the child cannot advance
    while that check runs. This callback is never supplied by candidate code.
    """
    def __init__(self, workspace, folder, task, steps, listener, observation_formats=None, boundary=None,
                 schedule=None, inspector=None):
        self.workspace, self.folder, self.task = workspace, folder, task
        self.listener = listener
        self.observation_formats = observation_formats or {}
        self.boundary = boundary
        from .adapter_schedule import Schedule
        self.schedule = Schedule(schedule) if schedule is not None else None
        self.inspector = inspector
        if self.schedule and steps:raise ValueError('cannot mix fixed and staged schedules')
        self.connection = None
        self.buffer = b''
        self.pending = b''
        self.commands = [dict(op='initialize', arguments={})]
        if self.schedule is None:
            self.commands += [dict(op='advance', arguments=dict(dt=float(dt))) for dt in steps]
            self.commands += [dict(op='close', arguments={})]
        self.index = 0
        self.expected_time = 0.
        self.responses = []
        self.failure = None
        self.closed = False
        self.initial = None
        self.byte_count = 0
        self.file_count = 0
        (folder/'transcript').mkdir()
        (folder/'snapshots').mkdir()

    def _send(self):
        request = dict(seq=self.index, **self.commands[self.index])
        immutable_json(self.folder/'transcript'/('%04d_request.json' % self.index), request)
        self.pending = encode(request)

    def poll(self):
        if self.connection is None:
            try: self.connection, _ = self.listener.accept()
            except BlockingIOError: return
            self.connection.setblocking(False)
            self._send()
        if self.pending:
            try:
                count = self.connection.send(self.pending)
                self.pending = self.pending[count:]
            except BlockingIOError: return
            if self.pending: return
        while not self.closed:
            try: chunk = self.connection.recv(MAX_MESSAGE+1)
            except BlockingIOError: break
            if not chunk:
                self.closed = True
                if self.index < len(self.commands) and self.failure is None:
                    self.failure = 'control channel closed before required response'
                break
            self.buffer += chunk
            if len(self.buffer) > MAX_MESSAGE:
                raise ValueError('adapter response exceeds metadata limit')
            if b'\n' not in self.buffer: break
            line, trailing = self.buffer.split(b'\n', 1)
            if trailing:
                raise ValueError('unsolicited adapter response before the next request')
            self.buffer = b''
            response = strict_io.loads(line.decode())
            self._response(response)
            if self.index < len(self.commands) and self.failure is None:
                self._send()
            break

    def _response(self, row):
        strict_io.exact_fields(row, {'seq', 'ok'}, {'result', 'error'})
        if type(row['seq']) is not int or row['seq'] != self.index or type(row['ok']) is not bool:
            raise ValueError('out-of-order adapter response')
        if self.index >= len(self.commands):
            raise ValueError('response after close')
        immutable_json(self.folder/'transcript'/('%04d_response.json' % self.index), row)
        if not row['ok']:
            if set(row) != {'seq', 'ok', 'error'} or not isinstance(row['error'], str):
                raise ValueError('malformed adapter error')
            self.failure = row['error'][:2000]
            self.responses.append(dict(seq=self.index, status='REJECTED', error=self.failure))
            return
        if set(row) != {'seq', 'ok', 'result'} or not isinstance(row['result'], dict):
            raise ValueError('successful response requires a data object')
        command = self.commands[self.index]
        result = row['result']
        if command['op'] == 'close':
            if result != {}: raise ValueError('close response must be an empty acknowledgment, not an acceptance claim')
            if self.schedule:self.schedule.observe(command)
            self.responses.append(dict(seq=self.index, status='CLOSED'))
            self.index += 1
            return
        required={'time','objects'} | ({'observations'} if self.observation_formats else set())
        strict_io.exact_fields(result, required, {'diagnostics'})
        if command['op'] == 'advance': self.expected_time += command['arguments']['dt']
        actual_time = result['time']
        if type(actual_time) not in (int, float) or not math.isfinite(actual_time) or not math.isclose(
                actual_time, self.expected_time, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError('adapter reported clock disagrees with requested integration schedule')
        objects = result['objects']
        if not isinstance(objects, dict) or set(objects) != {o['id'] for o in self.task['objects']}:
            raise ValueError('export object bindings differ from task')
        retained = {}
        observations=result.get('observations',{})
        if not isinstance(observations,dict) or set(observations)!=set(self.observation_formats):
            raise ValueError('missing/extra declared native observation streams')
        if self.file_count + len(objects) + len(observations) + 1 > self.workspace.limits['max_work_files']:
            raise ValueError('retained adapter exports exceed file grant')
        for name, artifact in objects.items():
            strict_io.exact_fields(artifact, {'path', 'format'})
            from .repository_adapter_protocol import identifier
            identifier(artifact['format'])
            # confined rejects absolute, traversal, symlinks and special files.
            source = strict_io.confined(self.folder/'results', artifact['path'])
            relative = '%04d/%s%s' % (self.index, name, source.suffix)
            target = self.folder/'snapshots'/relative
            record = _copy(source, target, self.workspace.limits['max_file_bytes'], self.folder/'results')
            self.byte_count += record['bytes']
            if self.byte_count > self.workspace.limits['max_work_bytes']:
                raise ValueError('retained adapter exports exceed byte grant')
            retained[name] = dict(record, retained_path=relative, format=artifact['format'])
        readbacks={}
        for name,artifact in observations.items():
            strict_io.exact_fields(artifact,{'path','format'})
            if artifact['format']!=self.observation_formats[name]:
                raise ValueError('native observation format differs from frozen execution contract')
            source=strict_io.confined(self.folder/'results',artifact['path'])
            relative='%04d/observations/%s%s'%(self.index,name,source.suffix)
            info=_copy(source,self.folder/'snapshots'/relative,
                self.workspace.limits['max_file_bytes'],self.folder/'results')
            self.byte_count+=info['bytes']
            if self.byte_count>self.workspace.limits['max_work_bytes']:
                raise ValueError('retained native readback exceeds byte grant')
            readbacks[name]=dict(info,retained_path=relative,format=artifact['format'])
        if command['op'] == 'initialize':
            self.initial = _initial_comparison(self.task, self.folder/'inputs', self.folder/'snapshots', retained)
        record = dict(seq=self.index, status='EXPORTED', reported_time=actual_time,
                      requested_time=self.expected_time, objects=retained,
                      authority='candidate_export_not_independent_native_observation')
        if self.schedule:record['command']=copy.deepcopy(command)
        if 'diagnostics' in result: record['candidate_diagnostics'] = result['diagnostics']
        if self.observation_formats:
            record['observations']=readbacks
            record['observation_origin']='candidate_reader_unvalidated'
        self.byte_count += len(strict_io.canonical(record)) + 1
        if self.byte_count > self.workspace.limits['max_work_bytes']:
            raise ValueError('retained adapter metadata exceed byte grant')
        immutable_json(self.folder/'snapshots'/('%04d.json' % self.index), record)
        self.file_count += len(objects) + len(readbacks) + 1
        self.responses.append(record)
        self.index += 1
        if self.boundary is not None:
            self.boundary(record)
        if self.schedule:
            from .adapter_schedule import stage_ready
            self.schedule.observe(command,stage_ready(self.schedule,command,self.inspector))
            self.commands.append(self.schedule.command())

    def finish(self):
        if self.connection is not None:
            self.connection.close()


def run(workspace, folder, spec):
    from .repository_adapter_bundle import retained
    from .repository_adapter_protocol import validate_probe
    from .repository_environment import command, verify
    from .local_ipc import channel
    from .process_receipt import run_process, read_process_receipt
    from .workspace_progress import check_cancel
    from .workspace_job import check_work_limits
    target=spec.get('kind')=='adapter_target'
    value = validate_probe(workspace, spec['adapter_target' if target else 'adapter_probe'],
        operation='adapter_exec' if target else 'adapter_probe')
    manifest, bundle = retained(workspace, value['bundle_digest'], executable=True)
    task = freeze_inputs(workspace, folder, value['task'])
    (folder/'results').mkdir()
    (folder/'process').mkdir()
    gate=None
    if target:
        from .adapter_target import TargetGate
        try:gate=TargetGate(workspace,folder,spec,manifest,task)
        except (ValueError,KeyError,TypeError,IndexError) as exc:
            report=dict(status='INPUT_REJECTED',failure_scope='candidate',candidate_execution_started=False,
                error=type(exc).__name__+': '+str(exc),scene_accepted=False,physics_certified=False)
            immutable_json(folder/'adapter_validation.json',report)
            return report
        except Exception as exc:
            # An owner checker defect is not candidate physics. This branch
            # precedes socket setup and run_process; no candidate is launched.
            import traceback
            immutable_json(folder/'owner_prelaunch_error.json',dict(error=type(exc).__name__+': '+str(exc),
                traceback=traceback.format_exc()[-12000:],candidate_execution_started=False))
            report=dict(status='OWNER_PRELAUNCH_ERROR',failure_scope='infrastructure',
                candidate_execution_started=False,error=type(exc).__name__+': '+str(exc),
                next_action='Repair/review the owner checker; preserve task, assets, parameters and cumulative accounting. Do not guess scene changes.',
                scene_accepted=False,physics_certified=False)
            immutable_json(folder/'adapter_validation.json',report)
            return report
    entry = manifest['entrypoints'][manifest['execution']['entrypoint']]
    env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
    with channel(folder/'control_channel.json') as transport:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(transport/'rpc.sock')); listener.listen(1); listener.setblocking(False)
            broker = SessionBroker(workspace, folder, task, value.get('step_sizes',[]), listener,
                manifest['execution'].get('observations'), boundary=gate.consume if gate else None,
                schedule=value.get('schedule'),inspector=gate.inspector if gate else None)
            argv = ['python3', '/work/'+entry[len('work/'):], '--control', '/channel/rpc.sock',
                    '--input', '/inputs/task.json', '--output', '/results']
            cmd = command(workspace, dict(spec, argv=argv), work_root=bundle/'files/work', work_readonly=True,
                extra_mounts=['--ro-bind', str(folder/'inputs'), '/inputs',
                              '--bind', str(folder/'results'), '/results',
                              '--ro-bind', str(transport), '/channel'])
            def monitor():
                check_cancel(workspace, folder)
                check_work_limits(workspace, folder/'results')
                broker.poll()
            try:
                process = run_process(cmd, workspace.work, env, spec['seconds'], folder/'process', monitor=monitor)
                # Fast final reply may arrive between the last poll and exit.
                if not process.get('monitor_error'):
                    try: broker.poll()
                    except (ValueError, OSError) as exc: broker.failure = str(exc)
            finally:
                broker.finish()
                if gate is not None:gate.close()
                if broker.schedule:
                    receipt=broker.schedule.receipt()
                    # Explicit replay semantics: old boolean-only receipts are
                    # still replayed with their original waiting policy.
                    if gate is not None:receipt['outcome_policy']='owner-stage-outcome-v2'
                    immutable_json(folder/'schedule_receipt.json',receipt)
            read_process_receipt(folder/'process', cmd, workspace.work, digest(env))
    workspace.verify(); verify(workspace.authority['repository_environment'])
    retained(workspace, value['bundle_digest'], executable=True)
    finished = (broker.index == len(broker.commands) and not broker.failure
        and (broker.schedule is None or broker.schedule.closed))
    ok = finished and process['returncode'] == 0 and not process['timed_out'] and not process.get('monitor_error')
    comparisons = broker.initial or {}
    statuses = [row['status'] for row in comparisons.values()]
    io = 'FAIL' if 'FAIL' in statuses else 'PASS' if statuses and all(s == 'PASS' for s in statuses) else 'UNKNOWN'
    if gate is not None:
        return gate.finish(process,ok,broker.failure,comparisons)
    report = dict(schema_version='adapter-protocol-probe-v1', bundle_digest=value['bundle_digest'],
        task_digest=digest(value['task']), frozen_task_digest=digest(task),
        environment_identity=manifest['environment_identity'],
        status='COMPLETE' if ok else 'PROCESS_FAILED', process=process,
        protocol_completed=ok, response_count=len(broker.responses),
        input_correspondence=dict(status=io, objects=comparisons),
        adapter_error=broker.failure, independent_native_state='NOT_VALIDATED',
        native_reference_parity='NOT_RUN', trial_admitted=False, scene_accepted=False,
        same_process_scope='One candidate process, sequential command transcript; NOT independently established native-state continuity.',
        next_action='Review independent native observations and reference/negative cases before any capability admission.')
    if broker.schedule:
        report['schedule_receipt_sha256']=file_digest(folder/'schedule_receipt.json')
    immutable_json(folder/'adapter_validation.json', report)
    public = workspace.root/'evidence/adapter_probes'; public.mkdir(exist_ok=True)
    immutable_json(public/(folder.name+'.json'), report)
    return report


def export_observations(workspace, job, frames=None, include_raw=None, diagnostic_prefix=False):
    """Expose committed probe exports without relabeling them native truth.

    Reuses observe(), read-only evidence and ordinary analysis tools. Only
    terminal jobs are eligible; damaged or missing committed bytes are not
    substituted from live candidate output. Failed runs require prefix opt-in.
    """
    from .workspace_progress import job_folder
    from .agent_workspace import inventory
    workspace.verify()
    folder = job_folder(workspace, job)
    spec = strict_io.load(folder/'spec.json')
    if spec.get('kind') not in ('adapter_probe','adapter_target') or spec['authority_digest'] != digest(workspace.authority):
        raise ValueError('adapter probe from this workspace required')
    if type(diagnostic_prefix) is not bool or include_raw is not None and type(include_raw) is not bool:
        raise ValueError('explicit boolean export flags required')
    if frames is not None and (not isinstance(frames,list) or not 1<=len(frames)<=16 or
            any(type(i) is not int or i<0 for i in frames) or frames!=sorted(set(frames))):
        raise ValueError('select 1..16 ordered unique nonnegative frame indices')
    if not (folder/'job_result.json').is_file():
        raise ValueError('await the same adapter probe; live exports are not committed evidence')
    outcome = strict_io.load(folder/'job_result.json')
    if outcome['status'] != 'COMPLETE' and not diagnostic_prefix:
        raise ValueError('failed adapter probe: use diagnostic_prefix=True to inspect retained states, not to accept the task')
    rows = []
    binding = dict(job=job, spec_sha256=file_digest(folder/'spec.json'),
        job_result_sha256=file_digest(folder/'job_result.json'), snapshots={})
    for path in sorted((folder/'snapshots').glob('[0-9][0-9][0-9][0-9].json')):
        row = strict_io.load(path, max_bytes=128*1024)
        if row['seq'] != len(rows) or row['authority'] != 'candidate_export_not_independent_native_observation':
            raise ValueError('adapter prefix has missing/out-of-order committed metadata')
        for artifact in list(row['objects'].values())+list(row.get('observations',{}).values()):
            source = strict_io.confined(folder/'snapshots',artifact['retained_path'])
            if file_digest(source)!=artifact['sha256'] or source.stat().st_size!=artifact['bytes']:
                raise ValueError('committed adapter export changed; refusing to launder a selected subset')
        binding['snapshots'][path.name] = file_digest(path)
        rows.append(row)
    if not rows: raise ValueError('no committed adapter states; startup failure is not a trajectory')
    if frames is None: frames=sorted(set([0,len(rows)-1]))
    if frames[-1]>=len(rows): raise ValueError('frame outside retained adapter prefix')
    raw=include_raw is True
    binding.update(frames=frames,include_raw=raw,diagnostic_prefix=diagnostic_prefix)
    destination=workspace.root/'evidence'/('adapter_'+job+'_'+digest(binding)[:20])
    if destination.exists():
        manifest=strict_io.load(destination/'manifest.json')
        if manifest['binding']!=binding: raise ValueError('existing adapter evidence identity changed')
        for name,info in manifest['files'].items():
            p=strict_io.confined(destination,name)
            if file_digest(p)!=info['sha256'] or p.stat().st_size!=info['bytes']:
                raise ValueError('existing adapter evidence changed; refusing overwrite')
        return manifest['result']
    existing=inventory(workspace.root/'evidence',workspace.limits)
    selected_bytes=sum((folder/'snapshots'/('%04d.json'%i)).stat().st_size for i in frames)
    selected_files=len(frames)+1
    if raw:
        selected_bytes+=sum(a['bytes'] for i in frames for a in
            list(rows[i]['objects'].values())+list(rows[i].get('observations',{}).values()))
        selected_files+=sum(len(rows[i]['objects'])+len(rows[i].get('observations',{})) for i in frames)
    if (selected_bytes+len(strict_io.canonical(binding))+32768+sum(r['bytes'] for r in existing.values())>workspace.limits['max_work_bytes'] or
            selected_files+len(existing)>workspace.limits['max_work_files']):
        raise ValueError('adapter export exceeds shared evidence allowance; original data retained')
    with tempfile.TemporaryDirectory(prefix='adapter_export_',dir=str(workspace.owner)) as temporary:
        payload=Path(temporary)/'payload';payload.mkdir()
        files={}
        for i in frames:
            row=rows[i]; name='%04d.json'%i
            files[name]=_copy(folder/'snapshots'/name,payload/name,128*1024,folder/'snapshots',binding['snapshots'][name])
            if raw:
                for artifact in list(row['objects'].values())+list(row.get('observations',{}).values()):
                    name=artifact['retained_path']
                    files[name]=_copy(strict_io.confined(folder/'snapshots',name),payload/name,
                        workspace.limits['max_file_bytes'],folder/'snapshots',artifact['sha256'])
        result=dict(job=job,origin='candidate_adapter_exports',observation_authority=False,
            scene_accepted=False,physics_certified=False,frames=frames,
            source_states=len(rows),source_status=outcome['status'],include_raw=raw,
            manifest='evidence/'+destination.name+'/manifest.json',
            directory='evidence/'+destination.name,
            scope='Retained candidate exports, NOT trusted native readback, parity, continuity or task acceptance.',
            instruction='Use read/json_read or ordinary exec analysis on /evidence. Raw meshes are available only with include_raw=True. Original owner data remain immutable.')
        immutable_json(payload/'manifest.json',dict(binding=binding,files=files,result=result))
        output=inventory(payload,workspace.limits)
        if (sum(r['bytes'] for r in output.values())+sum(r['bytes'] for r in existing.values())>workspace.limits['max_work_bytes'] or
                len(output)+len(existing)>workspace.limits['max_work_files']):
            raise ValueError('adapter export exceeds shared evidence allowance; original data retained')
        payload.rename(destination)
    return result
