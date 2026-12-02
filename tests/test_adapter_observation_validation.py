"""Synthetic transport/readback fixtures, not physical acceptance evidence."""
import copy
import json
import os
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_adapter_protocol import workspace, executable, task, PROGRAM, broker_fixture, run_probe
from clothbenchagent.repository_adapter_bundle import submit
from clothbenchagent.adapter_observation_validation import normalize, differences, FORMAT
from clothbenchagent.contracts.strict_io import load


def readback():
    from tests.test_cipc_state_port import binding_fixture
    raw,snap=binding_fixture();snap['constraint_motions']=[]
    return dict(schema_version=FORMAT,driver_time_s=0.,snapshot=snap,input=raw,
                trace=dict(process_integrator_calls=0,input_json=''))


def test_native_projection_is_data_only_and_preserves_material_inventory():
    state,raw=normalize(readback())
    assert state['material']['density']['sample_count']==3
    assert state['material']['density']['minimum']==pytest.approx(100.)
    assert state['process_integrator_calls']==0 and not state['completed']
    assert raw['input']['parameters']['h']==.02


@pytest.mark.parametrize('fault',['count','availability','mass','initial_trace','nan','inventory','volume'])
def test_missing_stale_or_inconsistent_native_data_fails(fault):
    value=readback()
    if fault=='count':value['trace']['process_integrator_calls']=1
    if fault=='availability':value['snapshot']['step']['available']=True
    if fault=='mass':value['snapshot']['nodes'][0]['mass']=42.
    if fault=='initial_trace':value['trace']['input_json']='{}'
    if fault=='nan':value['driver_time_s']=float('nan')
    if fault=='inventory':value['snapshot'].pop('shell_material')
    if fault=='volume':value['snapshot']['tetrahedra']=[[0,1,2,3]]
    with pytest.raises(ValueError):normalize(value)


def test_completed_step_requires_consumed_entry_bytes_not_a_post_step_echo():
    value=readback();p=value['input']['parameters'];step=value['snapshot']['step']
    step.update(available=True,sequence=1,h=p['h'],collision_enabled=p['collision'],mu=p['mu'],
                thickness=p['offset'],dhat2=p['dhat2'])
    value['trace']['process_integrator_calls']=1;value['driver_time_s']=.02
    with pytest.raises(ValueError,match='actual integrator input trace'):normalize(value)
    value['trace']['input_json']=json.dumps(value['input'])
    assert normalize(value)[0]['completed']
    value['input']['positions'][0][1][0]=1.
    with pytest.raises(ValueError,match='consumed native input'):normalize(value)


def test_fixed_comparison_policy_does_not_average_away_bad_samples():
    assert not differences([1.,2.],[1.+1e-13,2.])
    assert differences([1.,2.],[1.,2.001])
    assert differences([1,2],[1,3])
    assert differences(True,1)
    assert differences({'a':1},{'a':1,'b':0})
    assert len(differences(list(range(100)),[100]*100))==32


@pytest.mark.parametrize('protocol,streams',[
    ('adapter-session-v1',{'native':FORMAT}),('adapter-session-v2',None),
    ('adapter-session-v2',{}),('adapter-session-v2',{'../escape':FORMAT}),
    ('adapter-session-v2',{'native':'/absolute'})])
def test_observation_streams_are_explicit_frozen_contract(protocol,streams,tmp_path):
    w=workspace(tmp_path);doc=executable(w);doc['execution']['protocol']=protocol
    if streams is not None:doc['execution']['observations']=streams
    with pytest.raises(ValueError):submit(w,doc)


def response():
    return dict(seq=0,ok=True,result=dict(time=0,objects=dict(fabric=dict(path='state.obj',format='obj-tri-v1')),
        observations=dict(native=dict(path='native.json',format=FORMAT))))


@pytest.mark.parametrize('fault',['none','missing','format','symlink','quota'])
def test_sidecar_frozen_before_next_step_with_all_quotas_and_paths(tmp_path,fault):
    w=workspace(tmp_path);b,folder,s=broker_fixture(w,tmp_path);b.observation_formats={'native':FORMAT}
    (folder/'results/state.obj').write_bytes((w.work/'sheet.obj').read_bytes())
    p=folder/'results/native.json';p.write_text('{"candidate":true}')
    row=response()
    if fault=='missing':row['result']['observations']={}
    if fault=='format':row['result']['observations']['native']['format']='wrong-format'
    if fault=='symlink':p.unlink();p.symlink_to(w.owner/'authority.json')
    if fault=='quota':w.limits['max_work_files']=2
    try:
        if fault!='none':
            with pytest.raises((ValueError,OSError)):b._response(row)
        else:
            b._response(row);p.write_text('overwritten')
            retained=load(folder/'snapshots/0000.json')
            assert retained['observation_origin']=='candidate_reader_unvalidated'
            assert (folder/'snapshots/0000/observations/native.json').read_text()=='{"candidate":true}'
            assert b.file_count==3
    finally:s.close()


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolated transport opt-in')
def test_real_sidecar_archival_export_and_replay_does_not_grant_native_authority(tmp_path):
    from clothbenchagent.adapter_reference_validation import archived_probe,validation_replay_workspace
    from clothbenchagent.repository_adapter_runtime import export_observations
    w=workspace(tmp_path)
    code=PROGRAM.replace("return {'time':state['time'], 'objects':objects}",
        "Path(output,'native.json').write_text(json.dumps({'synthetic_time':state['time']}))\n"
        "    return {'time':state['time'],'objects':objects,'observations':{'native':{'path':'native.json','format':'synthetic-readback-v1'}}}")
    doc=executable(w,code);doc['execution'].update(protocol='adapter-session-v2',observations={'native':'synthetic-readback-v1'})
    value=dict(bundle_digest=submit(w,doc)['bundle_digest'],task=task(w),step_sizes=[.01,.02])
    folder,result=run_probe(w,value);archived=archived_probe(w.root,folder.name)
    assert result['independent_native_state']=='NOT_VALIDATED'
    export=export_observations(w,folder.name,[0,2],True)
    assert not export['observation_authority']
    assert load(w.root/export['directory']/'0002/observations/native.json')['synthetic_time']==.03
    replay,new_value=validation_replay_workspace(archived,tmp_path/'replay')
    new_folder,_=run_probe(replay,new_value)
    assert len(archived_probe(replay.root,new_folder.name)['rows'])==3
    (folder/'snapshots/0001/observations/native.json').write_text('{}')
    with pytest.raises(ValueError):archived_probe(w.root,folder.name)
    with pytest.raises(ValueError):export_observations(w,folder.name,[0],True)


def test_readback_pass_is_finite_probe_not_trial_admission():
    from clothbenchagent.adapter_reference_validation import qualification
    result=qualification(dict(status='PASS'),'PASS',dict(status='PASS'))
    assert result['status']=='VALIDATED_PROBE_ONLY' and result['state']=='DRAFT'
    assert not result['trial_admitted'] and not result['scene_accepted']


def test_initial_native_snapshot_has_no_completed_iteration_count(tmp_path,monkeypatch):
    from clothbenchagent import cipc_adapter_reference as reference
    from clothbenchagent.adapter_observation_validation import compare
    from clothbenchagent.contracts.scene_package import file_digest,immutable_json
    value=readback();state,raw=normalize(value)
    # Transport/projection fixture only. This is not an independent physics test.
    monkeypatch.setattr(reference,'validate_task',lambda *args: {})
    monkeypatch.setattr(reference,'observed_checks',lambda *args: dict(failures=[]))
    obj=tmp_path/'sheet.obj';obj.write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
    immutable_json(tmp_path/'sidecar.json',value)
    immutable_json(tmp_path/'0000_native.json',dict(state=state,raw=raw))
    probe=dict(manifest=dict(execution=dict(observations=dict(native=FORMAT))),input_root=str(tmp_path),
        snapshot_root=str(tmp_path),steps=[],task=dict(objects=[dict(id='cloth',asset='mesh')],configuration={},
        assets=dict(mesh=dict(path='/inputs/sheet.obj'))),rows=[dict(reported_time=0,observations=dict(native=dict(
        retained_path='sidecar.json',sha256=file_digest(tmp_path/'sidecar.json'))),objects=dict(cloth=dict(
        retained_path='sheet.obj',format='obj-tri-v1')))])
    result=compare(probe,tmp_path)
    assert result['status']=='PASS' and result['samples'][0]['native_iterations'] is None
