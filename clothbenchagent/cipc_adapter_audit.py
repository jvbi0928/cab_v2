#!/usr/bin/env python3
"""Audit a retained adapter probe against independent official native calls.

Read-only with respect to the original workspace. No Agent invocation, adapter
mutation, profile registration or target task handoff. Reference-specific code
is validation infrastructure and is never presented as internally authored.
"""
import argparse
import copy
import json
from pathlib import Path
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]

from clothbenchagent.contracts import strict_io
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.adapter_reference_validation import archived_probe, compare_sequences, qualification, POLICY


def case_plan(probe):
    from clothbenchagent.cipc_adapter_reference import validate_task
    task = probe['task']; obj = task['objects'][0]; asset = task['assets'][obj['asset']]
    mesh = strict_io.confined(Path(probe['input_root']),asset['path'][len('/inputs/'):])
    geometry = validate_task(task,mesh)
    fixed = task['configuration']['fixed_vertex_ids']
    free = sorted(set(range(len(geometry['vertices'])))-set(fixed))
    if not free or not any(task['configuration']['gravity_m_per_s2']):
        raise ValueError('these sensitivity controls require gravity and at least one free vertex')
    cases = []
    for name, mode in [('pristine','pristine'),('repeat','pristine'),('observer_disabled','disabled'),
                       ('observer_enabled','observed'),('gravity_zero','pristine'),
                       ('different_pin','pristine'),('half_dt','pristine')]:
        case = dict(id=name,mode=mode,task=copy.deepcopy(task),steps=list(probe['steps']))
        if name == 'gravity_zero': case['task']['configuration']['gravity_m_per_s2'] = [0,0,0]
        if name == 'different_pin': case['task']['configuration']['fixed_vertex_ids'] = fixed[:-1]+[free[0]]
        if name == 'half_dt': case['steps'] = [dt/2 for dt in case['steps']]
        case['expectation'] = 'DIFFERENT' if name in ('gravity_zero','different_pin','half_dt') else 'MATCH'
        cases.append(case)
    return mesh, cases


def run_reference(destination, case, mesh, environment):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.repository_environment import command, verify
    from clothbenchagent.process_receipt import run_process, read_process_receipt
    from clothbenchagent.workspace_job import check_work_limits
    w = create(destination, 'Owner-only native reference validation; not an autonomous target task.',
        limits=dict(max_address_space_bytes=8*1024**3,max_job_seconds=60),
        repository_environment=environment,knowledge_mode='cold')
    # Freeze the reviewed framework, NOT candidate code, into the reference
    # sandbox. This is a separate process without owner/credentials mounts.
    implementation = w.owner/'reference_implementation'; implementation.mkdir()
    with zipfile.ZipFile(str(w.owner/'frozen_implementation.zip')) as archive:
        for name, sha in w.authority['implementation'].items():
            data = archive.read(name)
            import hashlib
            if hashlib.sha256(data).hexdigest() != sha: raise ValueError('reference implementation changed')
            target = strict_io.confined(implementation,name,must_exist=False)
            target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(data)
    inputs = w.owner/'inputs'; inputs.mkdir()
    (inputs/'mesh.obj').write_bytes(mesh.read_bytes())
    binary = environment['preloads'][0]['path']
    config = dict(case,mesh_sha256=file_digest(mesh),binary_sha256=environment['files'][binary])
    immutable_json(inputs/'config.json',config)
    output = w.owner/'results'; output.mkdir()
    process = w.owner/'reference_process'; process.mkdir()
    spec = dict(seconds=60,argv=['python3','/validator/clothbenchagent/cipc_adapter_reference.py','/inputs/config.json'])
    argv = command(w,spec,work_readonly=True,extra_mounts=[
        '--ro-bind',str(implementation),'/validator','--ro-bind',str(inputs),'/inputs',
        '--bind',str(output),'/results'])
    env = dict(PATH='/usr/bin:/bin',LANG='C.UTF-8')
    result = run_process(argv,w.work,env,60,process,monitor=lambda:check_work_limits(w,output))
    read_process_receipt(process,argv,w.work,digest(env)); w.verify(); verify(w.authority['repository_environment'])
    for name,sha in w.authority['implementation'].items():
        if file_digest(implementation/name) != sha: raise ValueError('frozen reference implementation changed')
    if strict_io.load(inputs/'config.json') != config or file_digest(inputs/'mesh.obj') != config['mesh_sha256']:
        raise ValueError('reference inputs changed during execution')
    ok = result['returncode'] == 0 and not result['timed_out'] and not result.get('monitor_error')
    record = dict(status='COMPLETE' if ok else 'PROCESS_FAILED',process=result,
        environment_identity=w.authority['repository_environment']['identity'],
        configuration_sha256=file_digest(inputs/'config.json'),
        implementation_digest=digest(w.authority['implementation']),origin='external_native_reference',
        files={p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*') if p.is_file()},
        result_root=str(output))
    if ok:
        rows = strict_io.load(output/'sequence.json')
        terminal = strict_io.load(output/'terminal.json')
        if len(rows)!=len(case['steps'])+1 or terminal['terminated'] or terminal['steps']!=len(case['steps']):
            raise ValueError('reference did not finish the specified schedule')
        record.update(rows=rows,terminal=terminal)
    immutable_json(w.owner/'reference_result.json',record)
    return record


def replay_candidate(probe, destination, checkpoint=None):
    from clothbenchagent.adapter_reference_validation import validation_replay_workspace
    w,value = validation_replay_workspace(probe,destination)
    cases = dict(unchanged=copy.deepcopy(value),out_of_range_pin=copy.deepcopy(value),out_of_range_face=copy.deepcopy(value),
                 unsupported_role=copy.deepcopy(value),nonzero_initial_velocity=copy.deepcopy(value))
    from clothbenchagent.artifact_geometry import read
    mesh = w.file(next(iter(value['task']['assets'].values()))['path'])
    cases['out_of_range_pin']['task']['configuration']['fixed_vertex_ids']=[len(read(mesh,'obj-tri-v1')['vertices'])]
    # An explicit invalid asset, not a changed adapter or a forged input hash.
    lines=mesh.read_text().splitlines();changed=False
    for i,line in enumerate(lines):
        fields=line.split()
        if fields and fields[0]=='f':
            fields[1]=str(len(read(mesh,'obj-tri-v1')['vertices'])+1)
            lines[i]=' '.join(fields);changed=True;break
    if not changed:raise ValueError('face-index negative control needs an actual input face')
    invalid=w.work/'validation_out_of_range_face.obj';invalid.write_text('\n'.join(lines)+'\n')
    asset_id=cases['out_of_range_face']['task']['objects'][0]['asset']
    cases['out_of_range_face']['task']['assets'][asset_id].update(path='work/'+invalid.name,sha256=file_digest(invalid))
    cases['unsupported_role']['task']['objects'][0]['role']='fixed_volume'
    cases['nonzero_initial_velocity']['task']['configuration']['initial_velocity_m_per_s']=[0,1,0]
    immutable_json(w.owner/'negative_test_plan.json',dict(cases=cases,
        expected='unchanged completes with same exports; each invalid input is rejected before any state export; a crash/timeout is not safe rejection',
        origin='external validation of unmodified internal candidate; not internal-Agent task execution'))
    results = {}
    for name,document in cases.items():
        if checkpoint: checkpoint(30)
        w.verify()
        from clothbenchagent.repository_adapter_protocol import validate_probe
        try:
            validate_probe(w,document)
        except ValueError as exc:
            results[name]=dict(status='FAIL' if name=='unchanged' else 'PASS',layer='host_input_rejection',error=str(exc))
            continue
        # A resource/mainline/startup refusal is not evidence that the bad
        # input was correctly diagnosed. Let it remain an infrastructure error.
        launched = w.start_job(['adapter-session-v1'],30,adapter_probe=document)
        folder = w.owner/'jobs'/launched['job']; deadline=time.monotonic()+90
        while not (folder/'job_result.json').is_file() and time.monotonic()<deadline:
            time.sleep(.2)
        if not (folder/'job_result.json').is_file():
            # No speculative cancellation or duplicate launch. Leave unresolved
            # supervisor evidence for recovery instead of inventing a rejection.
            raise RuntimeError('validation job unresolved; inspect '+str(folder))
        terminal = strict_io.load(folder/'job_result.json')
        path=folder/'adapter_validation.json'
        result = strict_io.load(path) if path.is_file() else None
        if name=='unchanged':
            if terminal['status']=='COMPLETE':
                replay=archived_probe(w.root,folder.name)
                comparison=compare_sequences(probe['snapshot_root'],probe['rows'],replay['snapshot_root'],replay['rows'])
                results[name]=dict(status=comparison['status'],job=folder.name,comparison=comparison)
            else: results[name]=dict(status='FAIL',job=folder.name,terminal=terminal)
        else:
            safely_rejected=(result is not None and result['adapter_error'] is not None and
                result['response_count']==1 and not list((folder/'snapshots').glob('*.json')) and
                not result['process']['timed_out'] and not result['process'].get('monitor_error') and
                result['process']['returncode'] in (0,1))
            results[name]=dict(status='PASS' if safely_rejected else 'FAIL',job=folder.name,
                layer='candidate_protocol_rejection' if safely_rejected else 'unexpected_execution_outcome',
                adapter_error=result.get('adapter_error') if result else None,terminal_status=terminal['status'])
        print(json.dumps(dict(candidate_case=name,result=results[name]['status'])),flush=True)
    immutable_json(w.owner/'negative_test_result.json',results)
    return results


def audit(workspace, job, output, checkpoint=None):
    from clothbenchagent.cipc_solver_policy import experimentation_environment, verify_installation, verify_observer
    baseline = verify_installation(); observer = verify_observer()
    probe = archived_probe(workspace,job)
    # No silent rebinding of a candidate to the observed/different binary.
    binaries = [r['path'] for r in probe['environment']['preloads'] if r['module']=='JGSL']
    if binaries not in ([baseline['binary']],[observer['binary']]):
        raise ValueError('reference requires an exactly approved upstream or shell-observation candidate environment')
    mesh,cases = case_plan(probe)
    output = Path(output).absolute()
    if output != output.resolve() or output.exists(): raise ValueError('fresh nonredirected audit output required')
    output.mkdir(parents=True)
    validator_sha = file_digest(__file__)
    from clothbenchagent.adapter_observation_validation import NUMERIC_POLICY, FORMAT
    plan = dict(schema_version='adapter-reference-audit-plan-v1',validator_sha256=validator_sha,
        policy=POLICY,archived_probe=probe['binding'],
        native_readback_policy=NUMERIC_POLICY,native_readback_format=FORMAT,
        candidate_bundle=probe['manifest'],input_sha256=file_digest(mesh),cases=cases,
        reference_origin='External framework validation oracle; not internally generated production adaptation',
        pristine_policy=baseline,observer_policy=observer,
        model_invocations=0,scope='Archived exports and declared native reader samples; not new target trial or budget reset')
    immutable_json(output/'plan.json',plan)  # before any reference result exists
    environments = {False:experimentation_environment(),True:experimentation_environment('full_state')}
    runs = {}
    for case in cases:
        if checkpoint: checkpoint(60)
        runs[case['id']] = run_reference(output/case['id'],case,mesh,environments[case['mode']!='pristine'])
        print(json.dumps(dict(case=case['id'],status=runs[case['id']]['status'])),flush=True)
    candidate_tests = replay_candidate(probe,output/'candidate_replay',checkpoint)
    comparisons = {}; checks = {}
    complete = all(r['status']=='COMPLETE' for r in runs.values())
    parity = dict(status='UNKNOWN',reason='Reference process incomplete')
    if complete:
        base = runs['pristine']; left = base['result_root']; rows = base['rows']
        parity = compare_sequences(probe['snapshot_root'],probe['rows'],left,rows)
        for case in cases[1:]:
            row = runs[case['id']]
            comp = compare_sequences(left,rows,row['result_root'],row['rows'])
            # Geometry alone must not hide different solver decisions in controls.
            counters_equal = [s['native_iterations'] for s in rows]==[s['native_iterations'] for s in row['rows']]
            comp['native_iteration_sequence_equal'] = counters_equal
            comp['export_bytes_equal'] = [s['objects'] for s in rows]==[s['objects'] for s in row['rows']]
            comparisons[case['id']] = comp
            checks[case['id']] = ('PASS' if (comp['status']=='FAIL' if case['expectation']=='DIFFERENT'
                else comp['status']=='PASS' and counters_equal) else 'FAIL')
        disabled = runs['observer_disabled']; enabled = runs['observer_enabled']
        checks['observer_switch_bytes'] = ('PASS' if [r['objects'] for r in disabled['rows']]==[r['objects'] for r in enabled['rows']]
            and disabled['terminal']==enabled['terminal'] else 'FAIL')
        checks['reference_effective_state'] = ('PASS' if all(r['native_checks']['status']=='PASS' for r in enabled['rows']) else 'FAIL')
    reference_status = 'PASS' if checks and all(v=='PASS' for v in checks.values()) else 'FAIL' if complete else 'UNKNOWN'
    from clothbenchagent.adapter_observation_validation import compare as compare_readback
    readback=(compare_readback(probe,runs['observer_enabled']['result_root']) if complete else
              dict(status='UNKNOWN',reason='Independent native reference incomplete'))
    decision = qualification(parity,reference_status,readback)
    decision['obligations']['candidate_input_rejection'] = dict(
        status='PASS' if all(r['status']=='PASS' for r in candidate_tests.values()) else 'FAIL',
        scope='Unchanged replay plus four explicit invalid-input cases; not exhaustive validation')
    if decision['obligations']['candidate_input_rejection']['status']=='FAIL': decision['status']='FAILED'
    # Source evidence was read-only throughout; detect changes, don't amend it.
    after = archived_probe(workspace,job)
    if after['identity'] != probe['identity']: raise ValueError('historical evidence changed during audit')
    if file_digest(__file__) != validator_sha: raise ValueError('validation orchestration changed during audit')
    report = dict(schema_version='adapter-reference-audit-v1',plan_sha256=file_digest(output/'plan.json'),
        archived_probe_identity=probe['identity'],bundle_digest=digest(probe['manifest']),
        candidate_reference_comparison=parity,control_comparisons=comparisons,checks=checks,
        candidate_native_readback_comparison=readback,
        runs={k:{n:v for n,v in r.items() if n!='rows'} for k,r in runs.items()},qualification=decision,
        candidate_negative_input_validation=candidate_tests,
        candidate_native_state=('CROSS_CHECKED_READER_SAMPLES' if readback['status']=='PASS' else 'NOT_VALIDATED'),model_tokens_observed=0,
        reference_wall_seconds=sum(r['process']['wall_seconds'] for r in runs.values()),
        limitations=['Only the archived finite probe was compared; not AD01 full flow or changed-task reuse.',
            'Reference alone cannot prove candidate state. Declared reader samples are separately cross-checked; no unforgeable channel or all-input proof is claimed.',
            'No profile was registered; no historical candidate/environment/receipt was modified.'])
    immutable_json(output/'report.json',report)
    print(json.dumps(dict(report=str(output/'report.json'),comparison=parity['status'],qualification=decision['status'])),flush=True)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--job',required=True)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    audit(args.workspace,args.job,args.output)
