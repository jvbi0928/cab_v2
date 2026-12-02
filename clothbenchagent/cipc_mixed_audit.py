"""Finite, owner-only mixed-adapter validation; never target scene authoring."""
import copy
import hashlib
from pathlib import Path
import time
import zipfile

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json
from .adapter_reference_validation import archived_probe, compare_sequences, validation_replay_workspace
from .cipc_mixed_observation import StreamInspector, equal, FORMAT


def meshes(probe):
    from .artifact_geometry import read
    task = probe['task']; result = {}
    for obj in task['objects']:
        a = task['assets'][obj['asset']]
        result[obj['id']] = read(strict_io.confined(Path(probe['input_root']), a['path'][8:]), a['format'])
    return result


def inspect_probe(probe):
    from .artifact_geometry import read
    inspector = StreamInspector(probe['task'], meshes(probe), probe['steps'])
    for row in probe['rows']:
        o = row['observations']['native_state']
        if o['format'] != FORMAT: raise ValueError('wrong passive format')
        raw = strict_io.load(Path(probe['snapshot_root'])/o['retained_path'], max_bytes=32*1024**2)
        state = inspector.consume(raw, row['seq'])
        for part in state['components']:
            item = row['objects'][part['object_id']]; mesh = read(Path(probe['snapshot_root'])/item['retained_path'], item['format'])
            a, b = part['vertex_range']; ta, tb = part['triangle_range']; va, vb = part['tetrahedron_range']
            equal('candidate export/passive positions', mesh['vertices'], state['positions'][a:b])
            if mesh['faces'] != [[i-a for i in f] for f in state['triangles'][ta:tb]] or mesh['tets'] != [[i-a for i in t] for t in state['tetrahedra'][va:vb]]:
                raise ValueError('candidate export/passive topology differs')
    return inspector.summary()


def run_reference(probe, output, constraint_order='interleaved'):
    from .agent_workspace import create
    from .repository_environment import command, verify
    from .process_receipt import run_process, read_process_receipt
    from .workspace_job import check_work_limits
    environment = probe['environment']
    fields = ('schema_version','repository_id','repository','python','python_prefix','files','module_roots','preloads','required_envelope')
    w = create(output, 'Owner-only independent native comparison, not target execution.',
        repository_environment={k:environment[k] for k in fields}, knowledge_mode='cold',
        limits=dict(max_address_space_bytes=8*1024**3, max_job_seconds=60))
    implementation = w.owner/'reference_implementation'; implementation.mkdir()
    with zipfile.ZipFile(str(w.owner/'frozen_implementation.zip')) as archive:
        for name, sha in w.authority['implementation'].items():
            data = archive.read(name)
            if hashlib.sha256(data).hexdigest() != sha: raise ValueError('frozen reference changed')
            path = strict_io.confined(implementation, name, must_exist=False); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
    inputs = w.owner/'inputs'; inputs.mkdir()
    task = copy.deepcopy(probe['task'])
    for key, asset in task['assets'].items():
        src = strict_io.confined(Path(probe['input_root']), asset['path'][8:]); name = key+src.suffix
        (inputs/name).write_bytes(src.read_bytes()); asset['path'] = '/inputs/'+name
    preloads = {r['module']: r['path'] for r in environment['preloads']}
    config = dict(task=task, steps=probe['steps'], constraint_order=constraint_order, solver_sha256=environment['files'][preloads['JGSL']],
        reader_sha256=environment['files'][preloads['CBAReadOnly']])
    immutable_json(inputs/'config.json', config)
    results = w.owner/'results'; results.mkdir(); process = w.owner/'reference_process'; process.mkdir()
    argv = command(w, dict(seconds=60, argv=['python3','/validator/clothbenchagent/cipc_mixed_reference.py','/inputs/config.json']),
        work_readonly=True, extra_mounts=['--ro-bind',str(implementation),'/validator',
            '--ro-bind',str(inputs),'/inputs','--bind',str(results),'/results'])
    env = dict(PATH='/usr/bin:/bin', LANG='C.UTF-8')
    result = run_process(argv, w.work, env, 60, process, monitor=lambda:check_work_limits(w, results))
    read_process_receipt(process, argv, w.work, digest(env)); w.verify(); verify(w.authority['repository_environment'])
    ok = result['returncode']==0 and not result['timed_out'] and not result.get('monitor_error')
    row = dict(status='COMPLETE' if ok else 'PROCESS_FAILED', process=result, result_root=str(results),
        environment_identity=environment['identity'], implementation_digest=digest(w.authority['implementation']),
        config_sha256=file_digest(inputs/'config.json'), model_invocations=0, candidate_code_loaded=False)
    if ok:
        row['rows'] = strict_io.load(results/'sequence.json'); row['terminal'] = strict_io.load(results/'terminal.json')
        if row['terminal']['terminated'] or len(row['rows']) != len(probe['steps'])+1:
            raise ValueError('reference did not finish all requested states')
        # Numerical checking stays in the owner's scientific environment, not
        # in an arbitrary solver Python installation (which may lack NumPy).
        from .artifact_geometry import read
        checked = dict(probe, rows=row['rows'], snapshot_root=str(results))
        try:
            row['state_checks'] = inspect_probe(checked)
            for entry in row['rows']:
                index=entry['seq']
                raw=strict_io.load(results/entry['observations']['native_state']['retained_path'],max_bytes=32*1024**2)['after']
                positions=[r[1] for r in raw['positions']]
                for suffix,fmt,key in [('obj','obj-tri-v1','triangles'),('vtk','vtk-legacy-ascii-tet4-v1','tetrahedra')]:
                    if key=='tetrahedra' and not raw[key]:continue
                    native=read(results/('%04d_native.%s'%(index,suffix)),fmt)
                    equal('native writer/passive positions',native['vertices'],positions,atol=1e-6,rtol=5e-6)
                    if native['faces' if suffix=='obj' else 'tets']!=[r[1] for r in raw[key]]:
                        raise ValueError('native writer/passive topology differs')
        except (ValueError,KeyError,TypeError,IndexError) as exc:
            row['state_checks']=dict(status='FAIL',error=str(exc))
    immutable_json(w.owner/'reference_result.json', row)
    return row


def compare_readback(probe, reference):
    """All declared passive fields, not a cherry-picked position-only check."""
    failures = []; count = 0
    def visit(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict) and set(a)==set(b):
            for key in a: visit(a[key], b[key], path+'.'+key)
        elif isinstance(a, list) and isinstance(b, list) and len(a)==len(b):
            for i, (x, y) in enumerate(zip(a, b)): visit(x, y, path+'[%d]'%i)
        elif type(a) in (int, float) and type(b) in (int, float):
            try: equal(path, a, b)
            except ValueError:
                if len(failures)<16: failures.append(path)
        elif a != b:
            if len(failures)<16: failures.append(path)
    if len(probe['rows']) != len(reference['rows']): return dict(status='FAIL', issues=['state count differs'])
    for row, other in zip(probe['rows'], reference['rows']):
        a = strict_io.load(Path(probe['snapshot_root'])/row['observations']['native_state']['retained_path'], max_bytes=32*1024**2)
        b = strict_io.load(Path(reference['result_root'])/other['observations']['native_state']['retained_path'], max_bytes=32*1024**2)
        visit(a, b, 'state[%d]'%row['seq']); count += 1
    return dict(status='FAIL' if failures else 'PASS', states=count, issues=failures,
        scope='All passive arrays/Driver fields, before/after boundaries and exact counter text; finite same-input comparison.')


def fixture_plan(probe):
    """Predetermined changed-input policy; no trajectories or scene IDs."""
    original = meshes(probe); cases = []
    for name in ('translated_rescaled', 'free_volume'):
        task = copy.deepcopy(probe['task']); c = task['configuration']; geometry = copy.deepcopy(original)
        if name == 'translated_rescaled':
            for mesh in geometry.values():
                mesh['vertices'] = [[p[0]*.9+.013, p[1]*1.1+.007, p[2]*1.2-.021] for p in mesh['vertices']]
            c['gravity_m_per_s2'] = [.2, -8.3, .1]
            c['shell_material'].update(mass_density_kg_per_m3=370., young_modulus_pa=130000., poisson_ratio=.27, thickness_m=.004)
            c['volume_material'].update(mass_density_kg_per_m3=720., young_modulus_pa=67000., poisson_ratio=.31)
            c['nominal_time_step_s'] = .003; steps = [.0015, .0025, .002]
        else:
            volumes = {o['id'] for o in task['objects'] if o['role']=='deformable_volume'}
            for entry in c['objects']:
                if entry['object_id'] in volumes: entry['fixed_vertex_ids'] = []
            steps = [.001, .002, .003, .002]
        cases.append(dict(id=name, task=task, geometry=geometry, steps=steps))
    return cases


def audit(workspace, job, output, installation):
    from .cipc_solver_policy import verify_installation
    from .cipc_mixed_reference import mesh_text
    baseline = verify_installation(); probe = archived_probe(workspace, job)
    certificate = strict_io.load(Path(installation)/'validation.json')
    if (certificate['status'] != 'PASSIVE_EXPERIMENT_ENVIRONMENT_ONLY' or
            certificate['environment_identity'] != probe['environment']['identity'] or
            any(file_digest(path)!=sha for path,sha in certificate['original_evidence'].items())):
        raise ValueError('passive installation identity/control evidence changed')
    if not any(p['module']=='JGSL' and p['path']==baseline['binary'] for p in probe['environment']['preloads']):
        raise ValueError('pristine upstream numerical binary required')
    output = Path(output).absolute()
    if output.exists() or output != output.resolve(): raise ValueError('fresh nonredirected audit output required')
    output.mkdir(parents=True); cases = fixture_plan(probe)
    immutable_json(output/'plan.json', dict(schema_version='cipc-mixed-finite-audit-v1', source_identity=probe['identity'],
        workspace=str(workspace), job=job, bundle_digest=digest(probe['manifest']), environment_identity=probe['environment']['identity'],
        cases=cases, installation=str(installation), installation_sha256=file_digest(Path(installation)/'validation.json'),
        role='external independent finite validation; no model calls, target execution or registration'))
    results = {}
    def assess(name, candidate):
        row = dict(candidate_identity=candidate['identity'])
        try: row['state_checks']=inspect_probe(candidate)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            row['state_checks']=dict(status='FAIL', error=str(exc))
        reference=run_reference(candidate,output/name/'reference'); row['reference']=reference
        if reference['status']=='COMPLETE':
            row['geometry']=compare_sequences(candidate['snapshot_root'],candidate['rows'],reference['result_root'],reference['rows'])
            row['readback']=compare_readback(candidate,reference)
        row['status']='PASS' if (row['state_checks']['status']=='CHECKED_CALL_BOUNDARY_SAMPLES' and
            reference.get('state_checks',{}).get('status')=='CHECKED_CALL_BOUNDARY_SAMPLES' and
            row.get('geometry',{}).get('status')=='PASS' and row.get('readback',{}).get('status')=='PASS') else 'FAIL'
        results[name]=row; immutable_json(output/(name+'_result.json'),row)
        print(name+': '+row['status'],flush=True)
    assess('original', probe)
    for case in cases:
        w, value=validation_replay_workspace(probe, output/case['id']/'candidate')
        task=copy.deepcopy(case['task'])
        for obj in task['objects']:
            asset=task['assets'][obj['asset']]; suffix='.obj' if asset['format']=='obj-tri-v1' else '.vtk'
            path=w.work/('fixture_'+obj['asset']+suffix); path.write_text(mesh_text(case['geometry'][obj['id']],asset['format']))
            asset.update(path='work/'+path.name,sha256=file_digest(path))
        value.update(task=task,step_sizes=case['steps'])
        launched=w.start_job(['adapter-session-v1'],60,adapter_probe=value)
        folder=w.owner/'jobs'/launched['job']; deadline=time.monotonic()+90
        while not (folder/'job_result.json').exists() and time.monotonic()<deadline: time.sleep(.2)
        if not (folder/'job_result.json').exists(): raise RuntimeError('unresolved validation job; do not relaunch: '+str(folder))
        result=strict_io.load(folder/'job_result.json')
        if result['status']=='COMPLETE': assess(case['id'],archived_probe(w.root,folder.name))
        else:
            results[case['id']]=dict(status='FAIL',terminal=result)
            immutable_json(output/(case['id']+'_result.json'),results[case['id']])
    if archived_probe(workspace,job)['identity']!=probe['identity']: raise ValueError('archived candidate changed during audit')
    status='FINITE_REFERENCE_CHECKS_PASSED' if all(r['status']=='PASS' for r in results.values()) else 'FINITE_REFERENCE_CHECKS_FAILED'
    report=dict(status=status,source_identity=probe['identity'],bundle_digest=digest(probe['manifest']),
        cases=results,plan_sha256=file_digest(output/'plan.json'),model_invocations=0,adapter_registered=False,target_admitted=False,
        limitations=['Finite mixed shell/tet cases only, not arbitrary-input certification.',
            'Original adapter and source run remain DRAFT and unchanged.',
            'No target natural-language, asset-generation, short-run or delivery stage was executed.'],
        files={p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*') if p.is_file()})
    immutable_json(output/'report.json',report)
    print(status,flush=True)
    return report


def repeat_reference(workspace, job, output, constraint_order='interleaved'):
    """Two fixed repeats of the SAME owner program, no tuning or pass search."""
    probe=archived_probe(workspace,job);output=Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh repeat directory required')
    output.mkdir(parents=True)
    immutable_json(output/'plan.json',dict(workspace=str(workspace),job=job,identity=probe['identity'],
        repeats=2,constraint_order=constraint_order,policy='Identical candidate input and independent reference implementation; no parameter or tolerance changes.',
        model_invocations=0,target_admitted=False))
    runs=[run_reference(probe,output/('repeat_%d'%i),constraint_order) for i in range(2)]
    report=dict(status='REPEAT_INCOMPLETE',runs=runs,model_invocations=0,target_admitted=False,adapter_registered=False)
    if all(r['status']=='COMPLETE' for r in runs):
        left=dict(probe,rows=runs[0]['rows'],snapshot_root=runs[0]['result_root'])
        geometry=compare_sequences(left['snapshot_root'],left['rows'],runs[1]['result_root'],runs[1]['rows'])
        readback=compare_readback(left,runs[1])
        p0=Path(runs[0]['result_root']);p1=Path(runs[1]['result_root'])
        report.update(status='REPEAT_EQUAL' if readback['status']=='PASS' else 'REFERENCE_REPEAT_VARIATION',
            geometry=geometry,readback=readback,
            initial_exact=(strict_io.load(p0/'0000_observation.json')==strict_io.load(p1/'0000_observation.json')))
    report['files']={p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*') if p.is_file()}
    immutable_json(output/'report.json',report)
    print(report['status'],flush=True)
    return report
