"""Owner-authored infrastructure fixtures, NOT autonomous/native physics proof."""
import copy
import json
import os
from pathlib import Path
import socket
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_environment import workspace, bundle
from tests.test_agent_workspace import invoke
from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.repository_adapter_bundle import submit, retained, stage_result
from clothbenchagent.repository_adapter_protocol import validate_probe, check_schema
from clothbenchagent.repository_adapter_runtime import SessionBroker, freeze_inputs


PROGRAM = '''import json, sys
from pathlib import Path
sys.path.insert(0, '/source/adaptation')
from adapter_session_api import serve
import solver_fixture
state = {}
def handler(op, args, task, output):
    if op == 'close': return {}
    if op == 'initialize':
        assert not Path('/work/not_in_bundle.py').exists()
        assert not Path('/inputs/../owner').exists()
        state['time'] = 0.
        state['objects'] = {}
        for obj in task['objects']:
            lines = Path(task['assets'][obj['asset']]['path']).read_text().splitlines()
            points = [[float(s) for s in line.split()[1:4]] for line in lines if line.startswith('v ')]
            faces = [line for line in lines if line.startswith('f ')]
            state['objects'][obj['id']] = (points, faces)
            if any(i >= len(points) for i in task['configuration']['pins']):
                raise ValueError('pin outside actual input topology')
    else:
        state['time'] += args['dt']
        for points, faces in state['objects'].values():
            for i, point in enumerate(points):
                if i not in task['configuration']['pins']:
                    point[0] += solver_fixture.convert(args['dt']) * task['configuration']['gain']
    # MUTATION_SITE
    objects = {}
    for name, (points, faces) in state['objects'].items():
        path = Path(output)/(name+'.obj')
        path.write_text(''.join('v %.15g %.15g %.15g\\n' % tuple(p) for p in points) + '\\n'.join(faces)+'\\n')
        objects[name] = {'path':path.name, 'format':'obj-tri-v1'}
    return {'time':state['time'], 'objects':objects}
serve(handler)
'''


def executable(w, program=PROGRAM):
    value = bundle(w)
    (w.work/'bridge.py').write_text(program)
    schema = dict(type='object', additionalProperties=False, required=['gain','pins'],
        properties=dict(gain=dict(type='number', minimum=0),
            pins=dict(type='array', maxItems=100, items=dict(type='integer',minimum=0))))
    (w.work/'config.json').write_text(json.dumps(schema))
    value.update(schema_version='repository-adapter-bundle-v2', execution=dict(
        protocol='adapter-session-v1', entrypoint='execute', input_schema='work/config.json'))
    value['files'] = {'work/'+p:file_digest(w.work/p) for p in ('bridge.py','config.json')}
    return value


def task(w, x=0.):
    p = w.work/'sheet.obj'
    p.write_text('v %s 0 0\nv %s 0 0\nv %s 1 0\nf 1 2 3\n' % (x, x+1, x))
    return dict(schema_version='adapter-task-v1',
        assets=dict(sheet=dict(path='work/sheet.obj', sha256=file_digest(p), format='obj-tri-v1')),
        objects=[dict(id='fabric',asset='sheet',role='deformable_shell')],
        configuration=dict(gain=1.,pins=[0]))


def probe(w, code=PROGRAM):
    key = submit(w, executable(w, code))['bundle_digest']
    return dict(bundle_digest=key, task=task(w), step_sizes=[.01,.02])


def test_v2_separates_schema_assets_and_frozen_code(tmp_path):
    w=workspace(tmp_path); value=probe(w)
    assert validate_probe(w,value)==value
    (w.work/'bridge.py').write_text('raise RuntimeError("mutable work is not executed")')
    manifest, base=retained(w,value['bundle_digest'],executable=True)
    assert manifest['schema_version']=='repository-adapter-bundle-v2'
    assert (base/'files/work/bridge.py').read_text()==PROGRAM
    altered=copy.deepcopy(value);altered['task']['configuration']['unregistered']=3
    with pytest.raises(ValueError,match='declared schema'):validate_probe(w,altered)
    assert not stage_result(w,dict(status='AGENT_TASK_COMPLETE'))['scene_accepted']


def test_legacy_bundle_remains_draft_not_implicitly_executable(tmp_path):
    w=workspace(tmp_path); key=submit(w,bundle(w))['bundle_digest']
    with pytest.raises(ValueError,match='legacy draft'):
        validate_probe(w,dict(bundle_digest=key,task=task(w),step_sizes=[]))


@pytest.mark.parametrize('field,value',[
    ('$ref','https://example.org/remote-schema'), ('pattern','(a+)+$'),
    ('oneOf',[{'type':'object'}]), ('format','uri')])
def test_schema_cannot_trigger_remote_regex_or_unbounded_branch_evaluation(field,value):
    with pytest.raises(ValueError,match='unsupported'):
        check_schema(dict(type='object',**{field:value}))


def test_schema_can_name_a_native_parameter_pattern_without_evaluating_regex():
    check_schema(dict(type='object',properties=dict(pattern=dict(type='string'))))


def test_schema_errors_are_settled_tool_feedback_not_model_session_crashes(tmp_path):
    w=workspace(tmp_path); value=executable(w)
    schema=dict(type='object', properties=dict(density=dict(type='number',minimum='not-a-number')))
    (w.work/'config.json').write_text(json.dumps(schema))
    value['files']['work/config.json']=file_digest(w.work/'config.json')
    result,row=invoke(w,'invalid-schema',op='adapter_submit',document=value)
    assert not result['success'] and 'invalid configuration schema' in row['error']
    assert (w.owner/'tools'/digest('invalid-schema')/'result.json').is_file()
    assert not (w.owner/'adapter_candidates').exists()


def test_schema_keyword_error_identifies_the_actual_field(tmp_path):
    with pytest.raises(ValueError,match='configuration_schema/properties/pins: pattern'):
        check_schema(dict(type='object',properties=dict(pins=dict(type='string',pattern='x'))))


def test_unique_items_supported_and_duplicate_configuration_rejected(tmp_path):
    w=workspace(tmp_path); value=executable(w)
    p=w.work/'config.json'; schema=json.loads(p.read_text())
    schema['properties']['pins']['uniqueItems']=True
    p.write_text(json.dumps(schema)); value['files']['work/config.json']=file_digest(p)
    key=submit(w,value)['bundle_digest']
    request=dict(bundle_digest=key,task=task(w),step_sizes=[])
    assert validate_probe(w,request)==request
    request['task']['configuration']['pins']=[0,0]
    with pytest.raises(ValueError,match='declared schema'):validate_probe(w,request)


def test_six_significant_digit_export_is_not_a_false_input_failure(tmp_path):
    w=workspace(tmp_path);b,folder,s=broker_fixture(w,tmp_path)
    try:
        # Use translated geometry so noninteger coordinates exceed one metre.
        p=folder/'inputs/assets/sheet.obj'
        p.write_text('v 1.23456789 0 0\nv 2.23456789 0 0\nv 1.23456789 1 0\nf 1 2 3\n')
        (folder/'results/state.obj').write_text('v 1.23457 0 0\nv 2.23457 0 0\nv 1.23457 1 0\nf 1 2 3\n')
        b._response(dict(seq=0,ok=True,result=dict(time=0,objects=dict(fabric=dict(path='state.obj',format='obj-tri-v1')))))
        assert b.initial['fabric']['status']=='PASS'
        assert b.initial['fabric']['max_coordinate_error_m']>1e-6
    finally:s.close()


def test_retained_inventory_detects_unpinned_helpers(tmp_path):
    w=workspace(tmp_path);value=probe(w)
    _,base=retained(w,value['bundle_digest'])
    (base/'files/work/extra.py').write_text('pass\n')
    with pytest.raises(ValueError,match='inventory changed'):
        retained(w,value['bundle_digest'])


@pytest.mark.parametrize('steps',[[True],[-1],[0],[float('nan')],[.01]*513])
def test_diagnostic_schedule_is_explicit_and_bounded(tmp_path,steps):
    w=workspace(tmp_path);value=probe(w);value['step_sizes']=steps
    with pytest.raises(ValueError):validate_probe(w,value)


def test_asset_change_and_unknown_binding_are_rejected_before_execution(tmp_path):
    w=workspace(tmp_path);value=probe(w)
    value['task']['objects'][0]['asset']='missing'
    with pytest.raises(ValueError,match='binding missing'):validate_probe(w,value)
    value['task']['objects'][0]['asset']='sheet'
    (w.work/'sheet.obj').write_text('changed\n')
    with pytest.raises(ValueError,match='asset changed'):validate_probe(w,value)


def broker_fixture(w, tmp_path):
    folder=tmp_path/'probe';folder.mkdir();(folder/'results').mkdir()
    frozen=freeze_inputs(w,folder,task(w))
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    return SessionBroker(w,folder,frozen,[.02],listener),folder,listener


def test_host_catches_wrong_initial_geometry_and_retains_exact_received_bytes(tmp_path):
    w=workspace(tmp_path);b,folder,s=broker_fixture(w,tmp_path)
    try:
        (folder/'results/state.obj').write_text('v 100 0 0\nv 101 0 0\nv 100 1 0\nf 1 2 3\n')
        b._response(dict(seq=0,ok=True,result=dict(time=0,objects=dict(fabric=dict(path='state.obj',format='obj-tri-v1')))))
        assert b.initial['fabric']['status']=='FAIL'
        (folder/'results/state.obj').write_text('candidate overwrote its output')
        assert 'v 100' in (folder/'snapshots/0000/fabric.obj').read_text()
    finally:s.close()


def test_unknown_export_format_is_not_mislabeled_as_verified_correspondence(tmp_path):
    w=workspace(tmp_path);b,folder,s=broker_fixture(w,tmp_path)
    try:
        (folder/'results/state.bin').write_bytes(b'uninterpreted candidate data')
        b._response(dict(seq=0,ok=True,result=dict(time=0,
            objects=dict(fabric=dict(path='state.bin',format='unregistered-format')))))
        assert b.initial['fabric']['status']=='UNKNOWN'
    finally:s.close()


@pytest.mark.parametrize('row',[
    dict(seq=1,ok=True,result={}),
    dict(seq=True,ok=True,result={}),
    dict(seq=0,ok=True,result=dict(time=.02,objects={})),
    dict(seq=0,ok=True,result=dict(time=0,objects={})),
    dict(seq=0,ok=True,result=dict(time=0,objects=dict(fabric=dict(path='../inputs/task.json',format='obj-tri-v1')))),
    dict(seq=0,ok=True,result=dict(time=0,objects=dict(fabric=dict(path='/etc/passwd',format='obj-tri-v1')))),
    dict(seq=0,ok=True,result=dict(time=0,objects={},scene_accepted=True)),
])
def test_protocol_sequence_clock_identity_path_and_authority_are_checked(tmp_path,row):
    w=workspace(tmp_path);b,folder,s=broker_fixture(w,tmp_path)
    try:
        with pytest.raises(ValueError):b._response(row)
    finally:s.close()


def test_redirected_candidate_export_is_not_read_by_owner(tmp_path):
    w=workspace(tmp_path);b,folder,s=broker_fixture(w,tmp_path)
    (folder/'results/a.obj').symlink_to(w.owner/'authority.json')
    try:
        with pytest.raises(ValueError,match='symlink'):
            b._response(dict(seq=0,ok=True,result=dict(time=0,objects=dict(fabric=dict(path='a.obj',format='obj-tri-v1')))))
    finally:s.close()


def test_copy_rejects_directory_link_swapped_after_lexical_check(tmp_path):
    from clothbenchagent.repository_adapter_runtime import _copy
    root=tmp_path/'results';root.mkdir()
    private=tmp_path/'owner';private.mkdir();(private/'private.txt').write_text('not granted')
    (root/'subdir').symlink_to(private, target_is_directory=True)
    target=tmp_path/'copied.txt'
    with pytest.raises(OSError):_copy(root/'subdir/private.txt',target,1024,root)
    assert not target.exists()


def test_probe_tool_contract_available_and_cannot_be_target(tmp_path):
    w=workspace(tmp_path,mainline=True);value=probe(w)
    result,row=invoke(w,'help-probe',op='tool_help',operation='adapter_probe')
    assert result['success'] and row['document']['properties']['task']['schema_version']=='adapter-task-v1'
    result,row=invoke(w,'target',op='workflow_plan',document=dict(role='target',purpose='Try an unvalidated adapter'))
    assert result['success'],row
    result,row=invoke(w,'launch',op='adapter_probe',document=value,seconds=10)
    assert not result['success'] and 'role' in row['error']
    assert not list((w.owner/'jobs').iterdir())


def retained_failure_fixture(w):
    from clothbenchagent.contracts.scene_package import immutable_json
    folder=w.owner/'jobs/job_0001';folder.mkdir();(folder/'results').mkdir()
    frozen=freeze_inputs(w,folder,task(w))
    immutable_json(folder/'spec.json',dict(kind='adapter_probe',authority_digest=digest(w.authority)))
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        b=SessionBroker(w,folder,frozen,[.01],listener)
        (folder/'results/state.obj').write_text((w.work/'sheet.obj').read_text())
        for i,t in enumerate([0,.01]):
            b._response(dict(seq=i,ok=True,result=dict(time=t,
                objects=dict(fabric=dict(path='state.obj',format='obj-tri-v1')),
                diagnostics=dict(candidate_claim=True))))
        immutable_json(folder/'job_result.json',dict(status='PROCESS_FAILED',scene_accepted=False))
    finally:listener.close()
    return folder


def test_observe_exposes_failed_committed_prefix_without_granting_native_authority(tmp_path):
    from clothbenchagent.repository_adapter_runtime import export_observations
    w=workspace(tmp_path);folder=retained_failure_fixture(w)
    with pytest.raises(ValueError,match='diagnostic_prefix'):
        export_observations(w,'job_0001',include_raw=True)
    result,row=invoke(w,'prefix-observe',op='observe',job='job_0001',frames=[0,1],
                      include_raw=True,diagnostic_prefix=True)
    assert result['success'],row
    assert row['origin']=='candidate_adapter_exports' and not row['observation_authority']
    assert row['source_status']=='PROCESS_FAILED' and not row['scene_accepted']
    directory=w.root/row['directory']
    assert (directory/'0001/fabric.obj').read_bytes()==(folder/'snapshots/0001/fabric.obj').read_bytes()
    assert load(directory/'0001.json')['candidate_diagnostics']==dict(candidate_claim=True)
    assert export_observations(w,'job_0001',[0,1],True,True)==row
    (directory/'0001/fabric.obj').write_text('changed public copy')
    with pytest.raises(ValueError,match='evidence changed'):
        export_observations(w,'job_0001',[0,1],True,True)


def test_observe_does_not_hide_unselected_corrupt_state_or_fabricate_missing_frames(tmp_path):
    from clothbenchagent.repository_adapter_runtime import export_observations
    w=workspace(tmp_path);folder=retained_failure_fixture(w)
    with pytest.raises(ValueError,match='outside retained'):
        export_observations(w,'job_0001',[2],True,True)
    (folder/'snapshots/0001/fabric.obj').write_text('changed original state')
    with pytest.raises(ValueError,match='committed adapter export changed'):
        export_observations(w,'job_0001',[0],True,True)


def run_probe(w,value):
    result,row=invoke(w,'probe-'+str(len(w.jobs())),op='adapter_probe',document=value,seconds=20)
    assert result['success'],row
    folder=w.owner/'jobs'/row['job']; deadline=time.monotonic()+35
    while not (folder/'job_result.json').exists() and time.monotonic()<deadline:time.sleep(.1)
    result=load(folder/'job_result.json')
    stderr=(folder/'process/stderr.txt').read_text() if (folder/'process/stderr.txt').exists() else ''
    assert result['status']=='COMPLETE',(result,stderr)
    return folder,result


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real sandbox opt-in')
def test_real_frozen_session_consumes_changed_external_inputs_and_keeps_one_process(tmp_path):
    w=workspace(tmp_path);value=probe(w)
    (w.work/'not_in_bundle.py').write_text('not granted')
    (w.work/'bridge.py').write_text('raise RuntimeError("never execute mutable work")')
    first,result=run_probe(w,value)
    assert result['protocol_completed'] and result['input_correspondence']['status']=='PASS'
    assert not result['trial_admitted'] and result['independent_native_state']=='NOT_VALIDATED'
    from clothbenchagent.asset_formats import read_mesh
    mesh=read_mesh(first/'snapshots/0002/fabric.obj','obj-tri-v1')
    assert mesh['vertices'][0][0]==0.
    assert mesh['vertices'][1][0]==pytest.approx(1.21)
    assert len(list((first/'process').glob('process_identity.json')))==1
    assert len(list((first/'transcript').glob('*_request.json')))==4
    value['task']=task(w,5.)
    value['task']['configuration']=dict(gain=2.,pins=[1])
    second,result2=run_probe(w,value)
    mesh=read_mesh(second/'snapshots/0002/fabric.obj','obj-tri-v1')
    assert mesh['vertices'][0][0]==pytest.approx(5.42)
    assert mesh['vertices'][1][0]==6.
    assert result2['bundle_digest']==result['bundle_digest']
    assert result2['task_digest']!=result['task_digest']
    assert result2['input_correspondence']['status']=='PASS'
    assert retained(w,value['bundle_digest'])[0]['version']=='1.0.0'
    result,observed=invoke(w,'observe-complete',op='observe',job=second.name,frames=[0,2],include_raw=True)
    assert result['success'] and observed['source_states']==3
    assert not observed['observation_authority']
    mesh=read_mesh(w.root/observed['directory']/'0002/fabric.obj','obj-tri-v1')
    assert mesh['vertices'][0][0]==pytest.approx(5.42)


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real sandbox opt-in')
def test_real_successful_process_with_wrong_export_does_not_pass_input_check(tmp_path):
    w=workspace(tmp_path)
    code=PROGRAM.replace('# MUTATION_SITE',"\n    for points, faces in state['objects'].values():\n        points[0][0] += 100")
    value=probe(w,code)
    folder,result=run_probe(w,value)
    assert result['status']=='COMPLETE' and result['input_correspondence']['status']=='FAIL'
    assert not result['trial_admitted'] and not result['scene_accepted']
