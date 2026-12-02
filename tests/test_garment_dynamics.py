from copy import deepcopy
from pathlib import Path
import pytest
from clothbenchagent.garment_dynamics import dynamics_checks,verify_entry,constant_input,motion_manifest
from clothbenchagent.garment_initialization import policy
from tools.prepare_cipc_garment_overlay import transform,OLD_EXCLUSIONS


def sample():
    return dict(native_step=dict(converged=True,residual=0.,tolerance=.001,collision_enabled=True),
        cloth_max_speed_m_s=0.,displacement_max_m=0.,seam_max_m=.001,maximum_stretch=1.05,
        body_max_error_m=0.,geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0),
        effective_gravity=[0.,-9.81,0.],effective_force_error_n=0.,relaxation=dict(applied=False),
        motion_target_readback_error_m=0.,dbc_progress=dict(requested_displacement_squared_m2=1.,target_error_squared_m2=1e-6))


MANIFEST=dict(body_relative_l2_error=.01,body_max_error_m=.005)


def test_moving_cloth_not_subject_to_static_stationarity_or_fixed_body_gate():
    row=sample();row.update(cloth_max_speed_m_s=2.,displacement_max_m=.08,body_max_error_m=.002)
    assert all(dynamics_checks(row,'body_motion',policy(),MANIFEST,True).values())
    checks=dynamics_checks(row,'static_validation',policy(),MANIFEST,True)
    assert not checks['stationary'] and not checks['body_fixed']


@pytest.mark.parametrize('fault',['gap','stretch','geometry','nan','body_error','relative_error','target_load','reset','trace','force','gravity','solver'])
def test_fail_closed_motion_gates(fault):
    row=sample();trace=True
    if fault=='gap':row['seam_max_m']=.003
    if fault=='stretch':row['maximum_stretch']=2.
    if fault=='geometry':row['geometry']={}
    if fault=='nan':row['cloth_max_speed_m_s']=float('nan')
    if fault=='body_error':row['body_max_error_m']=.006
    if fault=='relative_error':row['dbc_progress']['target_error_squared_m2']=.01
    if fault=='target_load':row['motion_target_readback_error_m']=.01
    if fault=='reset':row['relaxation']['applied']=True
    if fault=='trace':trace=False
    if fault=='force':row['effective_force_error_n']=.1
    if fault=='gravity':row['effective_gravity']=[0.,0.,0.]
    if fault=='solver':row['native_step']['converged']=False
    assert not all(dynamics_checks(row,'body_motion',policy(),MANIFEST,trace).values())


def fixture():
    previous=dict(nodes=[dict(position=[0.,0.,0.],velocity=[0.,0.,0.],mass=2.)])
    snap=deepcopy(previous);snap['step']=dict(sequence=1,available=True,h=.04)
    command=dict(dt=.04,seam_stiffness=1.,gravity=[0.,-9.81,0.])
    shell=dict(positions=[[0,[0.,0.,0.]]],nodes=[[0,[0.,0.,0.],[0.,0.,0.],2.]],
        constraints=[[0,[0.,0.,0.,0.]]],parameters=dict(h=.04,collision=True,static_solve=False),force=[0.,-19.62,0.],material=['constant'])
    trace=dict(process_integrator_calls=1,entry=dict(sequence=1,shell=shell,stitches=[[0,0,0,0.]],seam_stiffness=1.,rayleigh_alpha=.02,rayleigh_beta=.001),
        completion=dict(sequence=1,h=.04,initial_dbc_alpha=1.,final_dbc_penalty_stiffness=0.,
            target_error_squared_m2=0.,requested_displacement_squared_m2=0.,body_max_coordinate_error_m=0.,
            target_relative_error=0.,rayleigh_cache_origin_sequence=1))
    trace['entry']['seam_collision_policy']='weighted-seam-endpoints-v1'
    return [trace,snap,previous,[[0,0,0,0.]],command,{0:[0.,0.,0.]},dict(material=['constant'])]


def test_actual_entry_binds_to_previous_state_and_operands():
    assert verify_entry(*fixture())


@pytest.mark.parametrize('fault',['sequence','seams','stiffness','damping','targets','material','position','velocity','force','progress','nan','cache','h','collision_policy'])
def test_corrupt_native_trace_rejected(fault):
    args=fixture();trace=args[0];entry=trace['entry'];shell=entry['shell'];done=trace['completion']
    if fault=='sequence':trace['process_integrator_calls']=2
    if fault=='seams':entry['stitches']=[]
    if fault=='stiffness':entry['seam_stiffness']=2.
    if fault=='damping':entry['rayleigh_beta']=0.
    if fault=='targets':shell['constraints'][0][1][1]=.1
    if fault=='material':shell['material']=['changed']
    if fault=='position':shell['positions'][0][1][0]=.1
    if fault=='velocity':shell['nodes'][0][2][0]=.1
    if fault=='force':shell['force'][1]=0.
    if fault=='progress':done['target_error_squared_m2']=.1
    if fault=='nan':done['target_error_squared_m2']=float('nan')
    if fault=='cache':done['rayleigh_cache_origin_sequence']=0
    if fault=='h':done['h']=.01
    if fault=='collision_policy':entry.pop('seam_collision_policy')
    with pytest.raises(ValueError):verify_entry(*args)


def test_constant_input_normalizes_pybind_tuples():
    assert constant_input(dict(material=[(1,2)],positions=[1],nodes=[1],parameters={}))==dict(material=[[1,2]])


def test_overlay_requires_unambiguous_anchors_and_preserves_old_shell_scope():
    implicit='#include <FEM/Shell/CBA_OBSERVATION.h>\n    Eigen::setNbThreads(1);\n    T rayleighBeta  = (T)0.001;\n            rayleighK0_cached = tmpK0;\n    return PNIter;\n'+OLD_EXCLUSIONS
    shell='    shell_m.def("CBA_Runtime_Snapshot", &CBA_Runtime_Snapshot);'
    result,binding=transform(implicit,shell)
    assert 'stitchInfo.empty()' in result and '!stitchInfo.empty()' in result
    assert 'CBA_Garment_Trace' in binding and 'CBA_Input_Trace' in binding
    assert 'CBA_Stitch_Collision_Exclusions(stitchInfo, stitchRatio)' in result
    with pytest.raises(ValueError):transform(implicit+implicit,shell)
    with pytest.raises(ValueError):transform(implicit.replace('    return PNIter;',''),shell)


def test_motion_manifest_preflight_and_resolution_gate(tmpdir):
    tmp_path=Path(str(tmpdir))
    body=tmp_path/'body.obj';body.write_text('v 0 0 0\nv .04 0 0\nv 0 0 .04\nf 1 2 3\n')
    folder=tmp_path/'Projects/FEMShell/input/Kick';folder.mkdir(parents=True)
    text='v 0 .75 0\nv .04 .75 0\nv 0 .79 0\nf 1 2 3\n'
    (folder/'shell0.obj').write_text(text)
    manifest=motion_manifest(tmp_path,body,'Kick',1)
    assert manifest['body_max_error_m']==.005 and manifest['frames'][0]['source_frame']==0
    assert manifest['motion_accuracy_policy']['name']=='absolute-5mm-v3'
    assert '5 mm absolute, independent of mesh resolution' in manifest['threshold_basis']
    strict=motion_manifest(tmp_path,body,'Kick',1,accuracy_policy='strict-v1')
    assert strict['motion_accuracy_policy']['median_edge_fraction']==.25
    with pytest.raises(ValueError,match='accuracy policy'):
        motion_manifest(tmp_path,body,'Kick',1,accuracy_policy='unregistered')
    (folder/'shell0.obj').write_text(text.replace('.75','.85'))
    with pytest.raises(ValueError):motion_manifest(tmp_path,body,'Kick',1)
