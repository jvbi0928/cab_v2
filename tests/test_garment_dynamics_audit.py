"""Synthetic protocol fixtures only; these are NOT native physics evidence."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import pytest
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.garment_initialization import policy,InitializationController
from clothbenchagent.garment_dynamics import dynamics_checks,PostInitializationSchedule
from clothbenchagent.stability_window import window_policy
from tools.audit_garment_dynamics import audit
from tools.audit_garment_initialization import native_metrics


def synthetic_run(tmpdir,bounded=False,transient=False,accuracy=None,seam_policy=None,motion_gap=.001):
    root=Path(str(tmpdir))/'toy';root.mkdir();(root/'dynamics').mkdir();(root/'native').mkdir()
    def write(path,value):path.write_text(json.dumps(value))
    stage=root/'paper.obj'
    stage.write_text('v 0 0 0\nv .001 0 0\nv 0 1 0\nvt 0 0\nvt .001 0\nvt 0 1\nf 1/1 2/2 3/3\nstitch 0 1 2 0\n')
    positions=[[0.,0.,0.],[.001,0.,0.],[0.,1.,0.],[2.,0.,0.],[3.,0.,0.],[2.,1.,0.]]
    frames=[]
    for i in range(2):
        f=root/('body%d.obj'%i)
        f.write_text(''.join('v %.9f %.9f %.9f\n'%(x+i*.001,y+.75,z) for x,y,z in positions[3:])+'f 1 2 3\n')
        frames.append(dict(path=str(f),sha256=file_digest(f),source_frame=i))
    motion=dict(dt=.04,frames=frames,body_max_error_m=.005,body_relative_l2_error=.01)
    if accuracy:
        from clothbenchagent.garment_dynamics import motion_accuracy_policy,motion_accuracy_limit
        declared=motion_accuracy_policy(accuracy)
        motion.update(motion_accuracy_policy=declared,body_median_edge_m=.0097,
            body_max_error_m=motion_accuracy_limit(.0097,declared))
    p=policy();controller=InitializationController(p)
    config=dict(static_steps=5,motion=motion)
    if seam_policy:
        from clothbenchagent.garment_seam_quality import seam_quality_policy,diagnostics,quality_evidence
        config['seam_quality_policy']=seam_quality_policy(seam_policy)
    if bounded:config['stability_window']=window_policy(.04,5,.08,.8)
    raw=dict(material=['synthetic'],parameters=dict(h=.04,collision=True,static_solve=False),
        nodes=[[i,list(v),[0.,0.,0.],2.] for i,v in enumerate(positions)])
    write(root/'native_initial_input.json',dict(shell_input=raw,stitches=[[0,1,2,0.]]))
    write(root/'initial_binding.json',dict(passed=True))
    req=dict(policy=p,dynamics=config,stage=str(stage),inputs={str(stage):file_digest(stage)})
    write(root/'request.json',req)
    previous=None;time=0.;i=0;post_index=0;schedule=None;cloth_shift=0.
    while True:
        init=controller.phase!='ready'
        dest=root if init else root/'dynamics'
        frame=None
        if not i:command=None;gravity=[0.,0.,0.];phase='initial'
        elif init:command=controller.command();gravity=command['gravity'];phase=command['phase']
        else:
            if schedule is None:schedule=PostInitializationSchedule(config,controller.steps)
            phase,frame=schedule.next()
            command=dict(phase=phase,dt=.04,seam_stiffness=controller.stiffness,gravity=p['gravity_m_s2'],reset_velocity_after_step=False)
            gravity=command['gravity']
        delta=.001 if frame is not None and frame['source_frame']==1 else 0.
        if not init and transient and post_index==3:cloth_shift=.0037
        now=[[x+delta+(cloth_shift if j<3 else 0.),y,z] for j,(x,y,z) in enumerate(positions)]
        if frame is not None:now[1][0]=now[0][0]+motion_gap
        targets={j:now[j] for j in range(3,6)}
        nodes=[dict(id=j,position=now[j],velocity=[0.,0.,0.],mass=2.,body_force=[2*g for g in gravity]) for j in range(6)]
        if previous is not None:
            for j,node in enumerate(nodes):
                node['velocity']=[(x-y)/.04 for x,y in zip(now[j],previous['nodes'][j]['position'])]
        step=dict(available=bool(i),sequence=i,h=.04,converged=True,residual=0.,tolerance=.001,collision_enabled=True)
        snap=dict(nodes=nodes,constraints=[[j-3,j]+targets[j] for j in targets],step=step)
        if previous is None:previous=deepcopy(snap)
        path=dest/('snapshot_%04d.json'%i);write(path,snap)
        mesh=root/'native'/('shell%d.obj'%i);mesh.write_text('synthetic fixture, not geometry')
        geo=dict(maximum_stretch=1.05,geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0,
            raw_separate_panel_intersections=0,closed_seam_logical_adjacencies=0),export_sha256=file_digest(mesh))
        if seam_policy:geo['geometry_seam_tolerance_m']=.002
        write(dest/('geometry_%04d.json'%i),geo)
        if i:time+=command['dt']
        row=dict(step=i,time_s=time,native_step=step,effective_gravity=gravity,snapshot_sha256=file_digest(path))
        row.update(geo);row.update(native_metrics(snap,[n['position'] for n in previous['nodes']],3,[([0,1,2],0.)],gravity,[2.]*6,targets))
        if seam_policy:row['seam_diagnostics']=diagnostics(now,[([0,1,2],0.)])
        if i:
            shell=deepcopy(raw);shell['positions']=[[j,n['position']] for j,n in enumerate(previous['nodes'])]
            shell['nodes']=[[j,positions[j],n['velocity'],2.] for j,n in enumerate(previous['nodes'])]
            shell['force']=[2*g for _ in nodes for g in gravity];shell['constraints']=[[j-3,[j]+targets[j]] for j in targets]
            d2=sum((targets[j][k]-previous['nodes'][j]['position'][k])**2 for j in targets for k in range(3))
            done=dict(sequence=i,h=.04,initial_dbc_alpha=1.,final_dbc_penalty_stiffness=0.,target_error_squared_m2=0.,
                requested_displacement_squared_m2=d2,body_max_coordinate_error_m=0.,target_relative_error=0.,rayleigh_cache_origin_sequence=1)
            trace=dict(process_integrator_calls=i,entry=dict(sequence=i,shell=shell,stitches=[[0,1,2,0.]],
                seam_stiffness=command['seam_stiffness'],rayleigh_alpha=.02,rayleigh_beta=.001,
                seam_collision_policy='weighted-seam-endpoints-v1'),completion=done)
            with gzip.open(str(dest/('trace_%04d.json.gz'%i)),'wt') as f:json.dump(trace,f)
            witness=dict(command=command,native_readback=dict(dt=.04,seam_stiffness=command['seam_stiffness'],gravity=gravity,force_readback_max_error_n=0.))
            if not init:witness['motion_frame']=frame
            write(dest/('command_%04d.json'%i),witness)
            if init:
                row['decision']=controller.observe(row)
                row['relaxation']=dict(applied=command['reset_velocity_after_step'],positions_mass_forces_constraints_material_unchanged=True,post_reset_max_speed_m_s=0.)
            else:
                row.update(phase=phase,motion_frame=frame,motion_target_readback_error_m=0.,dbc_progress=done,relaxation=dict(applied=False))
                row['checks']=dynamics_checks(row,phase,p,motion,True,bounded,config.get('seam_quality_policy'))
                if seam_policy:row['seam_quality']=quality_evidence(row['seam_max_m'],phase,p,config['seam_quality_policy'])
                decision=schedule.observe(i,row['checks'])
                if decision is not None:row['stability_decision']=decision
                post_index+=1
        write(dest/('sample_%04d.json'%i),row);previous=snap
        if schedule and schedule.terminal:break
        i+=1
    ex=dict(inputs_unchanged=True,completed_steps=controller.steps,controller=dict(phase=controller.phase,completed_steps=controller.steps,simulated_time_s=controller.time),
        returncode=0,timed_out=False,interrupted_signal=None,status='DYNAMICS_COMPLETE_PENDING_AUDIT',wall_seconds=0.,
        dynamics=dict(schedule.result(),final_step=i),
        artifacts={p.relative_to(root).as_posix():file_digest(p) for p in root.rglob('*') if p.is_file()})
    write(root/'execution.json',ex)
    return root


def test_replays_complete_synthetic_protocol(tmpdir):
    result=audit(synthetic_run(tmpdir))
    assert not result['errors']
    assert result['initialization_gate_passed'] and result['static_window_passed'] and result['dynamics_gate_passed']
    assert result['physics_accepted'] is False and result['autonomous_nl'] is False
    assert result['limitations'][0]=='one generated cloth scene (single garment or independent outfit) and one native body'


@pytest.mark.parametrize('accuracy',[None,'strict-v1','balanced-v2','absolute-5mm-v3'])
def test_audit_and_report_use_recorded_accuracy_not_current_default(tmpdir,accuracy):
    from tools.report_garment_dynamics import report
    root=synthetic_run(tmpdir,bounded=True,accuracy=accuracy)
    result=audit(root)
    assert result['dynamics_gate_passed'] and not result['errors']
    summary=report(root)
    recorded=json.loads((root/'request.json').read_text())['dynamics']['motion']
    assert summary['motion_accuracy']['policy']==recorded.get('motion_accuracy_policy')
    assert summary['motion_accuracy']['body_max_error_m']==recorded['body_max_error_m']
    text=(root/'RESULTS.md').read_text()
    assert (accuracy or '历史请求显式数值') in text


@pytest.mark.parametrize('fault',['truncated_trace','missing_frame','wrong_command','changed_source','failed_exit'])
def test_auditor_rejects_missing_or_corrupt_evidence(tmpdir,fault):
    root=synthetic_run(tmpdir)
    if fault=='truncated_trace':
        p=sorted((root/'dynamics').glob('trace_*.json.gz'))[-1];p.write_bytes(p.read_bytes()[:20])
    elif fault=='missing_frame':sorted((root/'dynamics').glob('sample_*.json'))[-1].unlink()
    elif fault=='wrong_command':
        p=sorted((root/'dynamics').glob('command_*.json'))[-1];value=json.loads(p.read_text())
        value['command']['gravity']=[0.,0.,0.];p.write_text(json.dumps(value))
    elif fault=='changed_source':
        p=root/'paper.obj';p.write_text(p.read_text()+'\n')
    else:
        p=root/'execution.json';value=json.loads(p.read_text());value['returncode']=2;p.write_text(json.dumps(value))
    assert audit(root)['dynamics_gate_passed'] is False


def test_bounded_replay_preserves_failed_window_and_requires_new_complete_one(tmpdir):
    root=synthetic_run(tmpdir,bounded=True,transient=True)
    result=audit(root)
    assert not result['errors'] and result['dynamics_gate_passed']
    assert result['stability_window']['rejected_windows']==1
    assert result['accepted_static_steps']==5 and result['static_steps']==7
    assert result['settling_steps']==4 and len(result['nonstationary_steps'])==1
    assert result['accepted_static_duration_s']==.2


@pytest.mark.parametrize('fault',['decision','terminal_counter','early_motion','erase_failed_check','window_range'])
def test_bounded_replay_rejects_forged_recovery_even_with_updated_artifact_hash(tmpdir,fault):
    root=synthetic_run(tmpdir,bounded=True,transient=True)
    ex_path=root/'execution.json';ex=json.loads(ex_path.read_text())
    paths=sorted((root/'dynamics').glob('sample_*.json'))
    if fault in ('terminal_counter','window_range'):
        if fault=='terminal_counter':ex['dynamics']['stability_window']['rejected_windows']=0
        else:ex['dynamics']['stability_window']['accepted_window']=[1,5]
    else:
        path=paths[3];row=json.loads(path.read_text())
        if fault=='decision':row['stability_decision']['validation_run']=5
        elif fault=='early_motion':row['phase']='body_motion'
        else:row['checks']['stationary']=True
        path.write_text(json.dumps(row));ex['artifacts'][path.relative_to(root).as_posix()]=file_digest(path)
    ex_path.write_text(json.dumps(ex))
    assert audit(root)['dynamics_gate_passed'] is False


@pytest.mark.parametrize('seam_policy',['strict-2mm-v1','dynamic-3mm-v1'])
def test_declared_seam_policy_replays_and_reports(tmpdir,seam_policy):
    from tools.report_garment_dynamics import report
    root=synthetic_run(tmpdir,bounded=True,seam_policy=seam_policy)
    result=audit(root)
    assert not result['errors'] and result['dynamics_gate_passed']
    summary=report(root)
    assert summary['seam_quality']==result['seam_quality']
    assert summary['seam_quality']['geometry_seam_tolerance_m']==.002
    assert summary['seam_quality']['motion_history']['warning_steps']==[]


def test_motion_warning_continues_and_remains_visible_in_replay_and_report(tmpdir):
    from tools.report_garment_dynamics import report
    root=synthetic_run(tmpdir,bounded=True,seam_policy='dynamic-3mm-v1',motion_gap=.0025)
    result=audit(root)
    assert result['dynamics_gate_passed'] and not result['errors']
    summary=report(root);h=summary['seam_quality']['motion_history']
    assert len(h['warning_steps'])==2 and h['warning_duration_s']==.08
    assert h['longest_warning_streak_steps']==2 and h['maximum_warning_gap_m']==pytest.approx(.0025)
    assert summary['phases']['static_validation']['maxima']['seam_max_m']<=.002


@pytest.mark.parametrize('fault',['warning','distribution','geometry'])
def test_seam_evidence_forgery_rejected_even_after_artifact_rehash(tmpdir,fault):
    root=synthetic_run(tmpdir,bounded=True,seam_policy='dynamic-3mm-v1')
    sample_path=sorted((root/'dynamics').glob('sample_*.json'))[-1]
    row=json.loads(sample_path.read_text());ex_path=root/'execution.json';ex=json.loads(ex_path.read_text())
    if fault=='warning':row['seam_quality']['state']='warning'
    elif fault=='distribution':row['seam_diagnostics']['p95_m']=0.
    else:
        geo_path=sample_path.with_name(sample_path.name.replace('sample_','geometry_'))
        geo=json.loads(geo_path.read_text());geo['geometry_seam_tolerance_m']=.003
        geo_path.write_text(json.dumps(geo));row['geometry_seam_tolerance_m']=.003
        ex['artifacts'][geo_path.relative_to(root).as_posix()]=file_digest(geo_path)
    sample_path.write_text(json.dumps(row));ex['artifacts'][sample_path.relative_to(root).as_posix()]=file_digest(sample_path)
    ex_path.write_text(json.dumps(ex))
    result=audit(root)
    assert result['errors'] and result['dynamics_gate_passed'] is False
