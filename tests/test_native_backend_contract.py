"""Synthetic adverse receipts and CPU/GPU dispatch contracts, not GPU experiments."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.native_stiffgipc import read_snapshots, observation_rows
from clothbenchagent.scene_verifier.backend_contract import validate_execution_contract, verify_build
from clothbenchagent.scene_verifier.observer_registry import validate_observer_plan
from tests.test_scene_package_pipeline import tmp_path, session_fixture


def test_fresh_shell_cpu_proof_uses_same_exact_launcher_and_rejects_old_observer(tmp_path,monkeypatch):
    from clothbenchagent.scene_verifier import backend_contract as module
    binary=tmp_path/'binary.so';binary.write_bytes(b'synthetic, never executed')
    launcher=Path(__file__).resolve().parents[1]/'tools/launch_cipc_native.py'
    files={'binary':dict(category='library',path=str(binary)),'launcher':dict(category='source',path=str(launcher))}
    monkeypatch.setattr(module,'verify_build',lambda *args: {'binary_sha256':file_digest(binary)})
    plan=dict(native_observer={'adapter':'cipc-shell-state-v1'},execution_contract=dict(
        schema_version='native-execution-contract-v1',precision='double',requested_backend='cpu',binary_file_id='binary',
        proof_id='cipc-shell-state-cpu-v1',build_reference={'kind':'cipc-isolated-build-v1'}),
        stages={'loaded':{'argv':['python',str(launcher),'--binary',str(binary),'--binary-sha256',file_digest(binary)]}})
    assert validate_execution_contract(plan,files)['requested_backend']=='cpu'
    plan['native_observer']['adapter']='cipc-native-v1'
    with pytest.raises(ValueError):validate_execution_contract(plan,files)


def gpu_row(step=0):
    return {'schema_version':'stiffgipc-device-snapshot-v1','run_id':'synthetic',
        'native_completed_step':step,'driver_completed_step':step,'dt':.01,'time':step*.01,
        'actual_backend':'gpu','precision':'double',
        'device':{'ordinal':0,'name':'synthetic device','driver_version':12020,'runtime_version':12020,'compute_capability':[6,1]},
        'snapshot':{'owner':'cuda_device','source':'GIPC._vertexes and device_TetraData buffers',
            'generation':step,'readback_generation':step,'host_mirror_reused':False,'readback_complete':True,
            'completion':'cudaDeviceSynchronize success then blocking fresh cudaMemcpy then sync',
            'validity':'immutable snapshot of this completed step only'},
        'nodes':[[0,0,0],[1,0,0],[0,0,1]],'velocities':[[0,0,0]]*3,'masses':[1,1,1],
        'boundary_types':[1,0,1],'apply_gravity':[1,1,1],'triangles':[[0,1,2]],'tetrahedra':[],
        'soft_target_indices':[],'soft_target_positions':[],
        'timing':{'solver_wall_seconds':0 if step==0 else .1,'device_stream_seconds':0 if step==0 else .05,
                  'observer_sync_seconds':.001,'observer_readback_seconds':.002}}


def write_rows(path, rows):
    path.write_text('\n'.join(json.dumps(r) for r in rows)+'\n')


def test_valid_gpu_rows_keep_actual_identity_complete_clock_and_native_arrays(tmp_path):
    path = tmp_path/'native.jsonl'
    write_rows(path,[gpu_row(),gpu_row(1)])
    assert len(list(read_snapshots(path,'synthetic')))==2
    rows = [r for r,_ in observation_rows(path,{'run_id':'synthetic','expected_subjects':['cloth:0']})]
    assert next(r['value'] for r in rows if r['kind']=='constraint')['vertex_ids']==[0,2]
    assert all(r['value']['mode']=='dynamic_constraint' for r in rows if r['kind']=='object_state')
    assert not any(r['kind']=='contact' for r in rows)


@pytest.mark.parametrize('change',['cpu','unknown','precision','clock','warmup','mirror','incomplete','wrong_generation',
    'wrong_stream','changed_device','soft_constraints','volume','renumber','nan','truncated','partial_array'])
def test_gpu_adverse_conditions_never_become_valid_snapshot(tmp_path,change):
    rows=[gpu_row(),gpu_row(1)]
    row=rows[-1]
    if change in ('cpu','unknown'): row['actual_backend']=change
    elif change=='precision': row['precision']='float'
    elif change=='clock': row['time']=.02
    elif change=='warmup': rows=rows[1:]
    elif change=='mirror': row['snapshot']['host_mirror_reused']=True
    elif change=='incomplete': row['snapshot']['readback_complete']=False
    elif change=='wrong_generation': row['snapshot']['readback_generation']=0
    elif change=='wrong_stream': row['snapshot']['completion']='async cudaMemcpy enqueued'
    elif change=='changed_device': row['device']['ordinal']=1
    elif change=='soft_constraints': row['soft_target_indices']=[1]
    elif change=='volume': row['tetrahedra']=[[0,1,2,3]]
    elif change=='renumber': row['triangles']=[[0,2,1]]
    elif change=='nan': row['nodes'][0][1]=float('nan')
    elif change=='partial_array': row['masses'].pop()
    path=tmp_path/'native.jsonl'
    write_rows(path,rows)
    if change=='truncated': path.write_text(path.read_text()+'{')
    with pytest.raises(ValueError): list(read_snapshots(path,'synthetic'))


def test_gpu_scope_cannot_be_extended_by_configuration_or_claimed_object_ids(tmp_path):
    config={'adapter':'stiffgipc-device-v1','scene_no':3,'frame_limit':2,'length_unit':'m','center_definition':'centroid'}
    assert validate_observer_plan(config)['execution_modes']==['gpu']
    for field,value in [('scene_no',4),('frame_limit',0),('center_definition','guess'),('import','os')]:
        with pytest.raises(ValueError): validate_observer_plan(dict(config,**{field:value}))
    path=tmp_path/'native.jsonl'
    write_rows(path,[gpu_row()])
    with pytest.raises(ValueError): list(observation_rows(path,{'run_id':'synthetic','expected_subjects':['fake','cloth:0']}))


def build_fixture(tmp_path):
    # This is data-contract evidence only. The binary is NEVER executed and
    # neither this fixture nor its success may be counted as native validation.
    source=tmp_path/'source'; source.mkdir()
    code=source/'code.cu'; code.write_text('synthetic source')
    binary=tmp_path/'binary'; binary.write_bytes(b'synthetic binary')
    compiler=tmp_path/'compiler'; compiler.write_bytes(b'synthetic compiler')
    flags=tmp_path/'flags'; flags.write_text('synthetic flags')
    cmake=tmp_path/'cmake'; cmake.write_bytes(b'synthetic build tool')
    port=Path(__file__).resolve().parents[1]/'clothbenchagent/native_ports/stiffgipc_snapshot_v1.hpp'
    sources={'code.cu':file_digest(code)}
    manifest={'schema_version':'stiffgipc-fresh-build-v1','source_root':str(source),'source_hashes':sources,
        'source_digest':digest(sources),'build_configuration_hashes':{str(flags):file_digest(flags)},
        'compiler_hashes':{str(compiler):file_digest(compiler)},'instrumentation_sha256':file_digest(port),
        'command':[str(cmake),'--build'],'cmake_sha256':file_digest(cmake)}
    mp=tmp_path/'manifest.json'; mp.write_text(json.dumps(manifest))
    result={'schema_version':'stiffgipc-fresh-build-result-v1','status':'BUILT','binary':str(binary),
        'binary_sha256':file_digest(binary),'build_manifest_sha256':file_digest(mp),
        'returncode':0,'timed_out':False,'sources_and_configuration_unchanged':True}
    rp=tmp_path/'result.json'; rp.write_text(json.dumps(result))
    files={'manifest':{'path':str(mp),'category':'build_receipt'},'result':{'path':str(rp),'category':'build_receipt'},
           'binary':{'path':str(binary),'category':'executable'}}
    ref={'kind':'stiffgipc-fresh-build-v1','manifest_file_id':'manifest','result_file_id':'result','command_file_ids':[]}
    return ref,files,binary,code,compiler,flags


@pytest.mark.parametrize('change',['source','binary','compiler','flags','receipt'])
def test_changed_source_build_or_binary_invalidates_build_receipt(tmp_path,change):
    ref,files,binary,source,compiler,flags=build_fixture(tmp_path)
    assert verify_build(ref,files,binary)['binary_sha256']==file_digest(binary)
    paths={'source':source,'binary':binary,'compiler':compiler,'flags':flags,'receipt':Path(files['manifest']['path'])}
    path=paths[change]; path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError): verify_build(ref,files,binary)


def test_gpu_request_cannot_use_cpu_observer_and_missing_contract_blocks_before_launch(tmp_path):
    ref,files,binary,_,_,_=build_fixture(tmp_path)
    contract={'schema_version':'native-execution-contract-v1','requested_backend':'gpu','precision':'double',
              'binary_file_id':'binary','proof_id':'stiffgipc-device-v1','build_reference':ref}
    plan={'execution_contract':contract,'native_observer':{'adapter':'stiffgipc-device-v1'},'stages':{'loaded':{'argv':[str(binary)]}}}
    assert validate_execution_contract(plan,files)['requested_backend']=='gpu'
    bad=copy.deepcopy(plan); bad['native_observer']['adapter']='cipc-native-v1'
    with pytest.raises(ValueError): validate_execution_contract(bad,files)
    del plan['execution_contract']
    with pytest.raises(ValueError): validate_execution_contract(plan,files)


def test_legacy_session_never_infers_backend_from_hardware_label_and_keeps_reliable_stage(tmp_path):
    session=session_fixture(tmp_path)
    result=session.run()
    assert result['status']=='ACCEPTED'
    assert result['last_reliable_completed_stage']=='formal'
    assert all(r['actual_backend']=='unknown' and r['status']=='UNAVAILABLE' for r in result['backend_receipts'])
