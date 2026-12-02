"""C-IPC-specific finite base suite. Does not author or repair adapters.

Fixture geometry is validation input, NOT autonomous target asset generation.
References are solver-specific external validation code. Orchestration, frozen
identity and scoped decisions do not depend on a target scene name.
"""
import copy
import time
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json
from .adapter_reference_validation import archived_probe, compare_sequences, validation_replay_workspace

SUITE = 'cipc-fresh-shell-base-v1'
CAPABILITIES = [
    'external_obj_tri_shell', 'identity_mks_y_up_mapping', 'exact_index_vertex_pins',
    'zero_velocity_gravity_shell_dynamics', 'sequential_implicit_euler_advance',
    'obj_state_export', 'cipc_shell_native_readback_v1']
LIMITATIONS = [
    'Finite fresh single-shell tests, not arbitrary-input certification or target-scene acceptance.',
    'Self-contact, shell-volume contact, sewing, moving pins, nonzero initial velocity and restart are not qualified.',
    'Reader samples are cross-checked, not an unforgeable native observation channel.',
    'Resource ceilings are per-process plus polling, not aggregate RSS/disk hard quotas.']


def fixture_cases(task):
    """A fixed validation policy, selected before any outcomes are available."""
    cases = []
    for name, nx, nz, size, origin, lift, pins, changes, steps in [
        ('hinged_grid',2,2,[.27,.19],[-.13,.81,.07],0.,[0,2],
         dict(density_kg_per_m3=245.,young_modulus_pa=72000.,poisson_ratio=.27,
              shell_thickness_m=.00032,bending_stiffness_multiplier=1.3),[.005,.003,.004]),
        ('asymmetric_grid',3,2,[.31,.23],[.21,1.17,-.16],.025,[0,3,8],
         dict(density_kg_per_m3=310.,young_modulus_pa=98000.,poisson_ratio=.31,
              shell_thickness_m=.00041,bending_stiffness_multiplier=2.1,
              gravity_m_per_s2=[.2,-7.2,.1],friction_coefficient=.14),[.004,.006,.003]),
        ('larger_grid',6,5,[.46,.37],[-.37,1.34,-.21],.017,[0,6],
         dict(density_kg_per_m3=190.,young_modulus_pa=56000.,poisson_ratio=.24,
              shell_thickness_m=.00028,bending_stiffness_multiplier=.8,
              gravity_m_per_s2=[0.,-9.81,0.]),[.003,.004,.005,.002])]:
        vertices = [[origin[0]+size[0]*i/nx,origin[1]+lift*(i/nx)*(j/nz),origin[2]+size[1]*j/nz]
                    for j in range(nz+1) for i in range(nx+1)]
        faces = []
        for j in range(nz):
            for i in range(nx):
                a=j*(nx+1)+i; b=a+1; c=a+nx+1; d=c+1
                faces.extend([[a,c,b],[b,c,d]])
        obj = ''.join('v %.17g %.17g %.17g\n'%tuple(v) for v in vertices)
        obj += ''.join('f %d %d %d\n'%tuple(v+1 for v in f) for f in faces)
        value=copy.deepcopy(task); value['configuration'].update(changes)
        value['configuration'].update(fixed_vertex_ids=pins,nominal_time_step_s=steps[0])
        # Keep contact distance in step with shell thickness, explicitly.
        value['configuration']['contact_thickness_m']=value['configuration']['shell_thickness_m']
        cases.append(dict(id=name,task=value,steps=steps,mesh=obj,
            vertex_count=len(vertices),triangle_count=len(faces)))
    return cases


def _wait(w, launched):
    folder=w.owner/'jobs'/launched['job']; deadline=time.monotonic()+90
    while not (folder/'job_result.json').is_file() and time.monotonic()<deadline:
        time.sleep(.2)
    if not (folder/'job_result.json').is_file():
        raise RuntimeError('unresolved validation supervisor; do not relaunch: '+str(folder))
    return folder,strict_io.load(folder/'job_result.json')


def check_case(probe, runs):
    """Recompute comparisons; never infer a pass from a candidate's label."""
    from .adapter_observation_validation import compare
    if any(r['status']!='COMPLETE' for r in runs.values()):
        return dict(status='UNKNOWN',reason='independent reference did not complete')
    comparisons={}
    base=runs['pristine']
    comparisons['candidate_geometry']=compare_sequences(probe['snapshot_root'],probe['rows'],base['result_root'],base['rows'])
    for name in ('disabled','observed'):
        ref=runs[name]
        item=compare_sequences(base['result_root'],base['rows'],ref['result_root'],ref['rows'])
        item['iteration_sequence_equal']=[v['native_iterations'] for v in base['rows']]==[v['native_iterations'] for v in ref['rows']]
        if not item['iteration_sequence_equal']:item['status']='FAIL'
        comparisons[name]=item
    comparisons['native_readback']=compare(probe,runs['observed']['result_root'])
    checks=[v['status'] for v in comparisons.values()]
    checks+=['PASS' if all(r['native_checks']['status']=='PASS' for r in runs['observed']['rows']) else 'FAIL']
    return dict(status='FAIL' if 'FAIL' in checks else 'PASS' if all(v=='PASS' for v in checks) else 'UNKNOWN',
                comparisons=comparisons)


def run(workspace, job, output, checkpoint):
    from .cipc_adapter_audit import audit, run_reference
    from .cipc_solver_policy import experimentation_environment
    from .adapter_observation_validation import FORMAT
    probe=archived_probe(workspace,job)
    if FORMAT not in probe['manifest']['execution'].get('observations',{}).values():
        raise ValueError('no registered independent base suite for this native observation format')
    output=Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh base-validation output required')
    output.mkdir(parents=True)
    cases=fixture_cases(probe['task'])
    plan=dict(schema_version=SUITE,source=dict(workspace=str(workspace),job=job,identity=probe['identity']),
        bundle_digest=digest(probe['manifest']),environment_identity=probe['environment']['identity'],
        cases=cases,capabilities=CAPABILITIES,limitations=LIMITATIONS,
        origin='owner finite validation fixtures; exact internally authored adapter; no target task or model calls')
    immutable_json(output/'plan.json',plan)
    original=audit(workspace,job,output/'original',checkpoint=checkpoint)
    results={}; envs={False:experimentation_environment(),True:experimentation_environment('full_state')}
    for case in cases:
        checkpoint(30)
        w,value=validation_replay_workspace(probe,output/case['id']/'candidate')
        mesh=w.work/'base_fixture.obj';mesh.write_text(case['mesh'])
        value['task']=copy.deepcopy(case['task']); value['step_sizes']=case['steps']
        asset_id=value['task']['objects'][0]['asset']
        value['task']['assets'][asset_id].update(path='work/'+mesh.name,sha256=file_digest(mesh))
        folder,terminal=_wait(w,w.start_job(['adapter-session-v1'],30,adapter_probe=value))
        row=dict(workspace=str(w.root),job=folder.name,terminal=terminal,runs={})
        if terminal['status']=='COMPLETE':
            candidate=archived_probe(w.root,folder.name)
            for mode in ('pristine','disabled','observed'):
                checkpoint(60)
                refcase=dict(id=case['id'],mode=mode,task=value['task'],steps=case['steps'])
                row['runs'][mode]=run_reference(output/case['id']/mode,refcase,mesh,envs[mode!='pristine'])
            row['decision']=check_case(candidate,row['runs'])
        else:row['decision']=dict(status='FAIL',reason='candidate did not complete changed input')
        results[case['id']]=row
    decision=decide(original,results,probe['manifest'])
    # All evidence, including unsuccessful processes, is committed. No report
    # is a pass merely because subprocess exit status was zero.
    files={p.relative_to(output).as_posix():file_digest(p) for p in sorted(output.rglob('*')) if p.is_file()}
    report=dict(schema_version='adapter-base-validation-v1',plan_sha256=file_digest(output/'plan.json'),
        original=original,cases=results,decision=decision,files=files,model_invocations=0,
        bundle_digest=plan['bundle_digest'],environment_identity=plan['environment_identity'],limitations=LIMITATIONS)
    immutable_json(output/'report.json',report)
    return report


def decide(original,cases,manifest):
    passed=(original['qualification']['status']=='VALIDATED_PROBE_ONLY' and
            set(cases)=={'hinged_grid','asymmetric_grid','larger_grid'} and
            all(v['decision']['status']=='PASS' for v in cases.values()))
    declared={v['id'] for v in manifest['capabilities']}
    qualified=declared & set(CAPABILITIES) if passed else set()
    # A declared dependency is never silently waved through just because the
    # dependent name appears in the suite's supported vocabulary.
    while True:
        blocked={v['id'] for v in manifest['capabilities'] if v['id'] in qualified and
                 not set(v.get('prerequisites',[]))<=qualified}
        if not blocked:break
        qualified-=blocked
    return dict(state='BASE_VALIDATED' if passed else 'DRAFT',
        capabilities=[v for v in CAPABILITIES if v in qualified],
        unqualified_capabilities=sorted(declared-qualified),
        trial_admitted=False,adapter_registered=False,scene_accepted=False)


def verify(output):
    """Fail closed when any retained source, candidate or reference is changed."""
    output=Path(output);report=strict_io.load(output/'report.json',max_bytes=8*1024**2)
    if report['schema_version']!='adapter-base-validation-v1':raise ValueError('unknown base-validation record')
    inventory={p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
    if inventory!=set(report['files'])|{'report.json'}:raise ValueError('base evidence inventory differs')
    for name,sha in report['files'].items():
        if file_digest(strict_io.confined(output,name))!=sha:raise ValueError('base-validation evidence changed: '+name)
    if report['plan_sha256']!=file_digest(output/'plan.json'):raise ValueError('base plan changed')
    plan=strict_io.load(output/'plan.json')
    source=plan['source'];probe=archived_probe(source['workspace'],source['job'])
    if (probe['identity']!=source['identity'] or report['bundle_digest']!=digest(probe['manifest']) or
            report['environment_identity']!=probe['environment']['identity']):raise ValueError('base source identity changed')
    if plan['cases']!=fixture_cases(probe['task']) or plan['schema_version']!=SUITE:
        raise ValueError('base suite is not the owner-selected fixed policy')
    if report['original']!=strict_io.load(output/'original/report.json'):
        raise ValueError('original audit record differs')
    for case in plan['cases']:
        row=report['cases'][case['id']]
        if row['terminal']['status']!='COMPLETE':continue
        candidate=archived_probe(row['workspace'],row['job'])
        if digest(candidate['manifest'])!=report['bundle_digest'] or candidate['environment']['identity']!=report['environment_identity']:
            raise ValueError('candidate changed between validation cases')
        task=copy.deepcopy(candidate['task'])
        for name,item in task['assets'].items():
            mesh=strict_io.confined(Path(candidate['input_root']),item['path'][len('/inputs/'):])
            if mesh.read_text()!=case['mesh']:raise ValueError('base fixture geometry differs')
            task['assets'][name]=case['task']['assets'][name]
        if task!=case['task'] or candidate['steps']!=case['steps']:raise ValueError('base fixture inputs differ')
        from .process_receipt import read_process_receipt
        for mode,run in row['runs'].items():
            base=output/case['id']/mode/'owner'
            inv=strict_io.load(base/'reference_process/process_invocation.json')
            receipt=read_process_receipt(base/'reference_process',inv['argv'],inv['cwd'],inv['environment_digest'])
            if receipt!=run['process'] or strict_io.load(base/'reference_result.json')!=run:
                raise ValueError('reference process/result differs')
            config=strict_io.load(base/'inputs/config.json')
            expected_task=copy.deepcopy(candidate['task'])
            for name in expected_task['assets']:expected_task['assets'][name]['path']='work/base_fixture.obj'
            if config['task']!=expected_task or config['steps']!=case['steps'] or config['mode']!=mode:
                raise ValueError('independent reference consumed different fixture inputs')
        if check_case(candidate,row['runs'])!=row['decision']:raise ValueError('base comparisons differ')
    if decide(report['original'],report['cases'],probe['manifest'])!=report['decision']:
        raise ValueError('base decision differs')
    return report
