"""Reference-check unit tests; synthetic fixtures are not physical evidence."""
import json
import os
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.adapter_reference_validation import compare_sequences, qualification, archived_probe


def sequence(root, delta=0.):
    root.mkdir()
    rows=[]
    for i in range(3):
        path=root/('%04d.obj'%i)
        path.write_text('v 0 0 0\nv 1 0 0\nv 0 %.10g 0\nf 1 2 3\n'%(1+i*.001+delta))
        rows.append(dict(seq=i,reported_time=i*.01,objects=dict(cloth=dict(
            retained_path=path.name,format='obj-tri-v1',sha256=file_digest(path)))))
    return rows


def test_equal_exports_do_not_promote_or_prove_candidate_native_state(tmp_path):
    a=sequence(tmp_path/'a'); b=sequence(tmp_path/'b')
    result=compare_sequences(tmp_path/'a',a,tmp_path/'b',b)
    assert result['status']=='PASS'
    decision=qualification(result,'PASS')
    assert decision['status']=='INCOMPLETE' and decision['state']=='DRAFT'
    assert not decision['trial_admitted'] and not decision['scene_accepted']
    assert decision['obligations']['native_state_continuity']['status']=='UNKNOWN'


@pytest.mark.parametrize('mutation',['coordinates','topology','time','missing','object','sequence'])
def test_each_discriminating_difference_fails(tmp_path,mutation):
    a=sequence(tmp_path/'a'); b=sequence(tmp_path/'b',.01 if mutation=='coordinates' else 0.)
    if mutation=='topology':
        p=tmp_path/'b/0001.obj';p.write_text(p.read_text().replace('f 1 2 3','f 1 3 2'))
        b[1]['objects']['cloth']['sha256']=file_digest(p)
    if mutation=='time': b[1]['reported_time']=.02
    if mutation=='missing': b.pop()
    if mutation=='object': b[1]['objects']['other']=b[1]['objects'].pop('cloth')
    if mutation=='sequence': b[1]['seq']=2
    result=compare_sequences(tmp_path/'a',a,tmp_path/'b',b)
    assert result['status']=='FAIL'
    assert qualification(result,'PASS')['status']=='FAILED'


def test_unknown_format_missing_native_reference_and_nan_time_cannot_pass(tmp_path):
    a=sequence(tmp_path/'a'); b=sequence(tmp_path/'b')
    b[0]['objects']['cloth']['format']='unknown-v1'
    assert compare_sequences(tmp_path/'a',a,tmp_path/'b',b)['status']=='UNKNOWN'
    assert qualification(dict(status='PASS'),'UNKNOWN')['status']=='INCOMPLETE'
    b[1]['reported_time']=float('nan')
    assert compare_sequences(tmp_path/'a',a,tmp_path/'b',b)['status']=='FAIL'


def test_damaged_unselected_frame_and_redirected_artifact_are_rejected(tmp_path):
    a=sequence(tmp_path/'a'); b=sequence(tmp_path/'b')
    p=tmp_path/'b/0001.obj';p.write_text('changed')
    with pytest.raises(ValueError,match='artifact changed'):
        compare_sequences(tmp_path/'a',a,tmp_path/'b',b)
    p.unlink();p.symlink_to(tmp_path/'a/0001.obj')
    with pytest.raises(ValueError,match='symlink'):
        compare_sequences(tmp_path/'a',a,tmp_path/'b',b)


def test_print_precision_does_not_hide_materially_wrong_displacement(tmp_path):
    a=sequence(tmp_path/'a'); b=sequence(tmp_path/'b',1e-7)
    assert compare_sequences(tmp_path/'a',a,tmp_path/'b',b)['status']=='PASS'
    p=tmp_path/'b/0002.obj';p.write_text(p.read_text().replace('1.0020001','1.003'))
    b[2]['objects']['cloth']['sha256']=file_digest(p)
    assert compare_sequences(tmp_path/'a',a,tmp_path/'b',b)['status']=='FAIL'


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='actual isolated subprocess opt-in')
def test_archive_validation_reads_frozen_history_without_resuming_or_importing_candidate(tmp_path):
    from tests.test_repository_adapter_protocol import workspace, probe, run_probe
    from clothbenchagent.contracts.strict_io import load
    w=workspace(tmp_path);value=probe(w)
    folder,report=run_probe(w,value); key=folder.name
    retained=archived_probe(w.root,key)
    assert len(retained['rows'])==3 and not retained['candidate_code_executed_by_audit']
    # Mutable exploratory work is not the immutable adapter dependency set.
    (w.work/'bridge.py').write_text('raise Exception("must not run")')
    assert archived_probe(w.root,key)['identity']==retained['identity']
    from clothbenchagent.adapter_reference_validation import validation_replay_workspace
    from clothbenchagent.repository_adapter_bundle import retained as retained_bundle
    replay, document=validation_replay_workspace(retained,tmp_path/'replay')
    assert document['bundle_digest']==value['bundle_digest']
    manifest,base=retained_bundle(replay,document['bundle_digest'])
    receipt=load(base/'receipt.json')
    assert receipt['author_origin']=='owner_replay_of_immutable_candidate'
    assert receipt['validation_replay_source']['model_invocations']==0
    assert not receipt['trial_admitted']
    replay_folder,_=run_probe(replay,document)
    observed=archived_probe(replay.root,replay_folder.name)
    assert compare_sequences(retained['snapshot_root'],retained['rows'],observed['snapshot_root'],observed['rows'])['status']=='PASS'
    folder=w.owner/'jobs'/key
    old=load(folder/'snapshots/0001.json')
    old['reported_time']+=.1
    (folder/'snapshots/0001.json').write_text(json.dumps(old))
    with pytest.raises(ValueError,match='clock'):
        archived_probe(w.root,key)


def test_reference_scope_rejects_unhandled_task_fields_and_invalid_vertex_ids(tmp_path):
    from clothbenchagent.cipc_adapter_reference import validate_task, FIELDS
    p=tmp_path/'sheet.obj';p.write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n')
    c={name:1 for name in FIELDS}
    c.update(units='m_s_kg',coordinate_system='right_handed_y_up',initial_velocity_m_per_s=[0,0,0],
        fixed_vertex_ids=[0],static_solve=False,poisson_ratio=.2)
    task=dict(schema_version='adapter-task-v1',objects=[dict(id='cloth',asset='mesh',role='deformable_shell')],
        assets=dict(mesh=dict(format='obj-tri-v1')),configuration=c)
    assert len(validate_task(task,p)['vertices'])==3
    c['fixed_vertex_ids']=[3]
    with pytest.raises(ValueError,match='in-range'):validate_task(task,p)
    c['fixed_vertex_ids']=[0];c['extra_parameter']=1
    with pytest.raises(ValueError):validate_task(task,p)


def observation_fixture():
    from clothbenchagent.cipc_adapter_reference import FIELDS
    c={name:1. for name in FIELDS}
    c.update(nominal_time_step_s=.01,gravity_m_per_s2=[0,-1,0],fixed_vertex_ids=[0],
        collision_enabled=True,static_solve=False,poisson_ratio=.2,contact_thickness_m=.001,
        fiber_stiffness=[0]*4,inextensibility_limit=[0]*3,strain_limit=[1,0],
        strain_limit_hat=[1,1],strain_stiffness=[0,0])
    mesh=dict(vertices=[[0,0,0],[1,0,0],[0,0,1]],faces=[[0,1,2]])
    p=dict(collision=True,tolerance=1,mu=1,epsv2=1,friction_iterations=1,static_solve=False,
        bending=1,fiber=[0]*4,fiber_limit=[0]*3,s=[1,0],s_hat=[1,1],kappa_s=[0,0],offset=1,dhat2=1e-6)
    material={key:dict(minimum=c[name],maximum=c[name],sample_count=3 if key=='density' else 1,complete=True)
        for name,key in [('density_kg_per_m3','density'),('young_modulus_pa','youngs_modulus'),
            ('poisson_ratio','poisson_ratio'),('shell_thickness_m','thickness'),('bending_stiffness_multiplier','bending_multiplier')]}
    row=dict(time=0,process_integrator_calls=0,sequence=0,native_dt=.01,terminated=False,completed=False,
        positions=mesh['vertices'],velocities=[[0,0,0]]*3,masses=[2]*3,forces=[[0,-2,0]]*3,
        triangles=mesh['faces'],constraints=[dict(vertex=0,target=[0,0,0])],material=material)
    raw=dict(input=dict(parameters=p,positions=list(enumerate(mesh['vertices'])),
        nodes=[[i,[0,0,0],[0,0,0],2] for i in range(3)]))
    return row,raw,c,mesh


@pytest.mark.parametrize('mutation',['mass','force','missing','parameter','constraint','counter','material'])
def test_effective_reference_checks_read_actual_values_and_require_complete_inventory(mutation):
    from clothbenchagent.cipc_adapter_reference import observed_checks
    row,raw,c,mesh=observation_fixture()
    assert observed_checks(row,raw,c,mesh,[.01],0,None)['status']=='PASS'
    if mutation=='mass':row['masses'][0]=3
    if mutation=='force':row['forces'][0]=[0,-1,0]
    if mutation=='missing':row['forces']=[]
    if mutation=='parameter':raw['input']['parameters']['mu']=.3
    if mutation=='constraint':row['constraints']=[]
    if mutation=='counter':row['process_integrator_calls']=1
    if mutation=='material':row['material']['density']['sample_count']=1
    assert observed_checks(row,raw,c,mesh,[.01],0,None)['status']=='FAIL'


def test_reference_continuity_detects_velocity_reset_not_only_same_positions():
    from clothbenchagent.cipc_adapter_reference import observed_checks
    row,raw,c,mesh=observation_fixture()
    previous=dict(positions=row['positions'],velocities=[[0,-.01,0]]*3)
    row.update(time=.01,process_integrator_calls=1,sequence=1,completed=True)
    raw['snapshot']=dict(step=dict(converged=True))
    result=observed_checks(row,raw,c,mesh,[.01],1,previous)
    assert 'velocity continuity' in result['failures']
