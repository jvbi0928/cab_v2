"""Owner-side, data-only validation of retained adapter exports.

Historical workspaces are read as evidence, never resumed with a changed
implementation. Reference equality is NOT native-state authority for the
candidate: identical positions can conceal wrong velocity or a restart.
"""
import copy
import hashlib
import math
from pathlib import Path
import re
import zipfile

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest


POLICY = dict(schema_version='adapter-reference-comparison-v1',
    position_atol_m=1e-6, position_rtol=5e-6,
    time_atol_s=1e-12, time_rtol=1e-9,
    topology='identical ordered triangles and vertex count at every sample',
    basis='Position bound is the pre-existing six-significant-digit OBJ exchange bound, not a fitted physical tolerance.',
    required_candidate_evidence=['effective_parameters', 'native_step_activity',
                                 'native_state_continuity'],
    scope='Finite, same-input exported trajectory comparison; no all-input or physical-correctness certificate.')


def archived_probe(root, job):
    """Validate retained identities without executing an obsolete framework.

    No Workspace.verify bypass is used to resume work: this function returns
    data only, and revalidates the archived implementation ZIP as bytes.
    """
    from .agent_workspace import Workspace
    from .repository_adapter_bundle import retained
    from .process_receipt import read_process_receipt
    if not isinstance(job, str) or not re.fullmatch(r'job_[0-9]{4,}', job):
        raise ValueError('explicit retained job identifier required')
    w = Workspace(Path(root).absolute())
    folder = strict_io.confined(w.owner, 'jobs/'+job, must_exist=False)
    if not folder.is_dir(): raise ValueError('retained job directory required')
    authority = w.authority
    binding = {}

    def read(name, limit=8*1024**2):
        path = strict_io.confined(w.root, name)
        row = strict_io.load(path, max_bytes=limit)
        binding[name] = file_digest(path)
        return row

    read('owner/authority.json')
    frozen = strict_io.confined(w.owner, 'frozen_implementation.zip')
    with zipfile.ZipFile(str(frozen)) as archive:
        if len(archive.namelist()) != len(set(archive.namelist())) or set(archive.namelist()) != set(authority['implementation']):
            raise ValueError('archived implementation inventory differs')
        for name, sha in authority['implementation'].items():
            if archive.getinfo(name).file_size > 8*1024**2 or hashlib.sha256(archive.read(name)).hexdigest() != sha:
                raise ValueError('archived implementation bytes differ: '+name)
    binding['owner/frozen_implementation.zip'] = file_digest(frozen)
    spec = read('owner/jobs/'+job+'/spec.json')
    outcome = read('owner/jobs/'+job+'/job_result.json')
    report = read('owner/jobs/'+job+'/adapter_validation.json')
    if spec['kind'] != 'adapter_probe' or spec['authority_digest'] != digest(authority):
        raise ValueError('job authority differs')
    value = spec['adapter_probe']
    manifest, bundle = retained(w, value['bundle_digest'], executable=True)
    for ref in manifest['source_refs']:
        source = strict_io.confined(w.root,ref['path'])
        if file_digest(source) != ref['sha256']:
            raise ValueError('retained native source reference changed')
        binding[ref['path']] = ref['sha256']
    for path in [bundle/'manifest.json', bundle/'receipt.json'] + [bundle/'files'/n for n in manifest['files']]:
        binding[path.relative_to(w.root).as_posix()] = file_digest(path)
    task = read('owner/jobs/'+job+'/inputs/task.json')
    if (report['bundle_digest'] != value['bundle_digest'] or report['task_digest'] != digest(value['task']) or
            report['frozen_task_digest'] != digest(task) or
            report['environment_identity'] != authority['repository_environment']['identity']):
        raise ValueError('probe task/environment binding differs')
    # Freeze is allowed to rewrite paths only, never object/configuration data.
    expected = copy.deepcopy(value['task'])
    for name, row in task['assets'].items():
        if not row['path'].startswith('/inputs/'):
            raise ValueError('non-confined frozen input')
        p = strict_io.confined(folder/'inputs', row['path'][len('/inputs/'):])
        if file_digest(p) != row['sha256']:
            raise ValueError('archived asset changed')
        binding[p.relative_to(w.root).as_posix()] = row['sha256']
        expected['assets'][name]['path'] = row['path']
    if expected != task:
        raise ValueError('frozen task changes more than input paths')
    schedule=None
    if 'schedule' in value:
        from .adapter_schedule import Schedule,validate
        validate(value['schedule'],allow_conditions=False)
        schedule=Schedule(value['schedule']);commands=[]
        while not schedule.closed:
            command=schedule.command();commands.append(command);schedule.observe(command)
        saved=read('owner/jobs/'+job+'/schedule_receipt.json')
        if (saved!=schedule.receipt() or report.get('schedule_receipt_sha256')!=binding['owner/jobs/'+job+'/schedule_receipt.json']):
            raise ValueError('archived bounded probe schedule changed')
        steps=[c['arguments']['dt'] for c in commands if c['op']=='advance']
    else:
        steps=value['step_sizes']
        commands = [dict(op='initialize', arguments={})]
        commands += [dict(op='advance', arguments=dict(dt=float(dt))) for dt in steps]
        commands += [dict(op='close', arguments={})]
    if not steps or any(type(dt) not in (int, float) or not math.isfinite(dt) or dt <= 0 for dt in steps):
        raise ValueError('reference audit requires a nonempty finite step schedule')
    rows = []; elapsed = 0.
    for i, command in enumerate(commands):
        prefix = 'owner/jobs/'+job+'/transcript/%04d_' % i
        request = read(prefix+'request.json'); response = read(prefix+'response.json')
        if request != dict(seq=i, **command) or response.get('seq') != i or response.get('ok') is not True:
            raise ValueError('incomplete/out-of-order protocol transcript')
        if command['op'] == 'close':
            if response['result'] != {}: raise ValueError('invalid close acknowledgement')
            continue
        if i: elapsed += steps[i-1]
        row = read('owner/jobs/'+job+'/snapshots/%04d.json' % i)
        if schedule and row.get('command')!=command:raise ValueError('archived bounded stage command changed')
        if (row['seq'] != i or row['status'] != 'EXPORTED' or row['requested_time'] != elapsed or
                row['authority'] != 'candidate_export_not_independent_native_observation' or
                row['reported_time'] != response['result']['time'] or
                not math.isclose(row['reported_time'], elapsed, rel_tol=POLICY['time_rtol'], abs_tol=POLICY['time_atol_s']) or
                set(row['objects']) != {o['id'] for o in task['objects']} or
                set(response['result']['objects']) != set(row['objects'])):
            raise ValueError('snapshot identity/clock/objects differs')
        for name, artifact in row['objects'].items():
            p = strict_io.confined(folder/'snapshots', artifact['retained_path'])
            if (file_digest(p) != artifact['sha256'] or p.stat().st_size != artifact['bytes'] or
                    artifact['format'] != response['result']['objects'][name]['format']):
                raise ValueError('committed export changed')
            binding[p.relative_to(w.root).as_posix()] = artifact['sha256']
        formats=manifest['execution'].get('observations',{})
        if (set(row.get('observations',{}))!=set(formats) or
                set(response['result'].get('observations',{}))!=set(formats)):
            raise ValueError('retained native observation inventory differs')
        for name,artifact in row.get('observations',{}).items():
            p=strict_io.confined(folder/'snapshots',artifact['retained_path'])
            if (file_digest(p)!=artifact['sha256'] or p.stat().st_size!=artifact['bytes'] or
                    artifact['format']!=formats[name] or
                    response['result']['observations'][name]['format']!=formats[name]):
                raise ValueError('retained native observation changed')
            binding[p.relative_to(w.root).as_posix()]=artifact['sha256']
        rows.append(row)
    if len(list((folder/'snapshots').glob('*.json'))) != len(rows) or len(list((folder/'transcript').glob('*.json'))) != 2*len(commands):
        raise ValueError('unexpected/missing transcript or snapshot records')
    inv = read('owner/jobs/'+job+'/process/process_invocation.json')
    process = read_process_receipt(folder/'process', inv['argv'], inv['cwd'], inv['environment_digest'])
    # Retain all process/log identities, not just a success string.
    for p in (folder/'process').rglob('*'):
        if p.is_file(): binding[p.relative_to(w.root).as_posix()] = file_digest(p)
    if (outcome['status'] != 'COMPLETE' or report['status'] != 'COMPLETE' or
            report['protocol_completed'] is not True or report['response_count'] != len(commands) or
            process['returncode'] != 0 or process['timed_out'] or process.get('monitor_error')):
        raise ValueError('only complete retained probe sequences can be positive references')
    return dict(root=str(w.root), job=job, binding=binding, identity=digest(binding),
        manifest=manifest, task=task, steps=steps, rows=rows, snapshot_root=str(folder/'snapshots'),
        input_root=str(folder/'inputs'), environment=authority['repository_environment'],
        historical_implementation_verified=True, candidate_code_executed_by_audit=False)


def compare_sequences(left_root, left, right_root, right):
    """Solver-neutral indexed mesh comparison; no surface-for-volume substitution."""
    from .artifact_geometry import read
    if len(left) != len(right) or not left:
        return dict(status='FAIL', reason='sample inventory differs or empty', samples=[])
    samples = []
    for i, (a, b) in enumerate(zip(left, right)):
        failures = []; unknown = []
        if a['seq'] != i or b['seq'] != i:
            failures.append('sample sequence differs')
        times = (a['reported_time'], b['reported_time'])
        if any(type(t) not in (int, float) or not math.isfinite(t) for t in times) or not math.isclose(
                *times, rel_tol=POLICY['time_rtol'], abs_tol=POLICY['time_atol_s']):
            failures.append('sample time differs')
        if not a['objects'] or set(a['objects']) != set(b['objects']):
            failures.append('object inventory differs')
        errors = {}
        for name in set(a['objects']) & set(b['objects']):
            assets = []
            for root, row in [(left_root, a), (right_root, b)]:
                item = row['objects'][name]
                p = strict_io.confined(Path(root), item['retained_path'])
                if p.stat().st_size > 64*1024**2 or file_digest(p) != item['sha256']:
                    raise ValueError('reference comparison artifact changed')
                assets.append((p, item['format']))
            formats=[fmt for _,fmt in assets]
            if (formats[0]!=formats[1] or
                    formats[0] not in ('obj-tri-v1','vtk-legacy-ascii-tet4-v1')):
                unknown.append(name+': no independently validated exchange reader'); continue
            aa, bb = [read(p, fmt) for p, fmt in assets]
            if (len(aa['vertices']) != len(bb['vertices']) or aa['faces'] != bb['faces'] or
                    aa.get('tets',[]) != bb.get('tets',[])):
                failures.append(name+': indexed topology differs'); continue
            pairs = [(x,y) for va,vb in zip(aa['vertices'],bb['vertices']) for x,y in zip(va,vb)]
            errors[name] = max((abs(x-y) for x,y in pairs), default=0.)
            if not pairs or any(not math.isfinite(x) or not math.isfinite(y) or
                    abs(x-y) > POLICY['position_atol_m'] + POLICY['position_rtol']*max(abs(x),abs(y)) for x,y in pairs):
                failures.append(name+': coordinates differ beyond fixed exchange precision')
        samples.append(dict(seq=i, status='FAIL' if failures else 'UNKNOWN' if unknown else 'PASS',
            failures=failures, unknown=unknown, max_coordinate_error_m=errors))
    statuses = [s['status'] for s in samples]
    return dict(status='FAIL' if 'FAIL' in statuses else 'UNKNOWN' if 'UNKNOWN' in statuses else 'PASS', samples=samples)


def qualification(comparisons, reference_state_status, readback=None):
    """No API accepts candidate-submitted success for mandatory native evidence."""
    obligations = {name:dict(status='UNKNOWN', reason='Not independently observed inside candidate process')
                   for name in POLICY['required_candidate_evidence']}
    obligations['exported_reference_parity'] = dict(status=comparisons['status'])
    obligations['reference_native_state'] = dict(status=reference_state_status,
        scope='Independent reference process only; cannot certify candidate storage')
    if readback is not None:
        for name in POLICY['required_candidate_evidence']:
            obligations[name]=dict(status=readback['status'],
                scope='Finite candidate-reader samples independently cross-checked; no all-input or unforgeable provenance claim')
    statuses=[v['status'] for v in obligations.values()]
    status = 'FAILED' if 'FAIL' in statuses else 'VALIDATED_PROBE_ONLY' if all(v=='PASS' for v in statuses) else 'INCOMPLETE'
    return dict(status=status, state='DRAFT', obligations=obligations,
        trial_admitted=False, scene_accepted=False, adapter_registered=False)


def validation_replay_workspace(probe, destination):
    """Copy an exact historical bundle for owner validation, not an Agent run.

    Environment identity must stay identical. This is deliberately NOT the
    target-child handoff API, and does not grant/reset any model/repair budget.
    """
    from .agent_workspace import create
    from .repository_adapter_bundle import submit
    from .contracts.scene_package import immutable_json
    # Re-read the source, rather than trusting a caller-supplied manifest/pass.
    checked = archived_probe(probe['root'],probe['job'])
    if checked['identity'] != probe['identity']: raise ValueError('replay source changed')
    root = Path(checked['root']); manifest = checked['manifest']; key = digest(manifest)
    aliases = {r['path'].split('/')[1] for r in manifest['source_refs']}
    fields = ('schema_version','repository_id','repository','python','python_prefix','files',
              'module_roots','preloads','required_envelope')
    w = create(destination,'Owner-controlled immutable candidate validation replay; no autonomous task claim.',
        sources={alias:str(root/'source'/alias) for alias in aliases},knowledge_mode='cold',
        repository_environment={k:checked['environment'][k] for k in fields},
        limits=dict(max_address_space_bytes=8*1024**3,max_job_seconds=60))
    origin = dict(workspace=str(root),job=checked['job'],archived_probe_identity=checked['identity'],
                  bundle_digest=key,model_invocations=0,role='validation_only_not_target_child')
    immutable_json(w.owner/'validation_replay_origin.json',origin)
    for name,sha in manifest['files'].items():
        source = root/'owner/adapter_candidates'/key/'files'/name
        target = strict_io.confined(w.root,name,must_exist=False); target.parent.mkdir(parents=True,exist_ok=True)
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest()!=sha: raise ValueError('candidate changed during validation import')
        target.write_bytes(data)
    result = submit(w,manifest,_validation_origin=origin)
    if result['bundle_digest'] != key: raise ValueError('validation import changed the candidate')
    task = copy.deepcopy(checked['task'])
    for name,row in task['assets'].items():
        source = strict_io.confined(Path(checked['input_root']),row['path'][len('/inputs/'):])
        target = w.work/('validation_'+name+source.suffix)
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest()!=row['sha256']: raise ValueError('replay input changed')
        target.write_bytes(data); row['path']='work/'+target.name
    return w,dict(bundle_digest=key,task=task,step_sizes=checked['steps'])
