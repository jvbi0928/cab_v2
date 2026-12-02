"""Independent replay of continuous initialization, static window and body motion.

Engineering evidence only. No registration as an autonomous garment capability.
"""
import argparse
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.garment_initialization import InitializationController
from clothbenchagent.garment_dynamics import verify_entry,constant_input,motion_targets,dynamics_checks,PostInitializationSchedule
from tools.audit_garment_initialization import native_metrics
from clothbenchagent.garment_seam_quality import (geometry_tolerance,diagnostics,quality_evidence,
    quality_history,seam_groups)


def audit(root):
    root=Path(root).resolve()
    req=json.loads((root/'request.json').read_text());ex=json.loads((root/'execution.json').read_text())
    cfg=req['dynamics'];motion=cfg['motion'];p=req['policy']
    closure=geometry_tolerance(req);quality=cfg.get('seam_quality_policy')
    read=lambda path:json.loads(path.read_text())
    sources_ok=ex['inputs_unchanged'] and all(Path(path).is_file() and file_digest(path)==sha for path,sha in req['inputs'].items())
    artifacts_ok=all((root/path).is_file() and file_digest(root/path)==sha for path,sha in ex['artifacts'].items())
    binding=read(root/'initial_binding.json');initial=read(root/'native_initial_input.json')
    constant=constant_input(initial['shell_input']);stage=read_native_obj(req['stage'],True);n=len(stage['vertices'])
    groups=[]
    if cfg.get('seam_panel_mesh'):
        evidence=cfg['seam_panel_mesh'];mesh_path=Path(evidence['path'])
        if req['inputs'].get(str(mesh_path))!=evidence['sha256'] or file_digest(mesh_path)!=evidence['sha256']:
            raise ValueError('per-seam location source changed or unbound')
        groups=seam_groups(read(mesh_path),stage['stitches'])
    if cfg.get('seam_groups',[])!=groups:
        raise ValueError('seam location groups differ from bound panel mesh')
    controller=InitializationController(p);errors=[];summary=[];static=[];moving=[];settling=[];post_rows=[]
    previous=None;targets=None;time_s=0.;cache_origin=0;last_h=None
    init_paths=sorted(root.glob('sample_*.json'));post_paths=sorted((root/'dynamics').glob('sample_*.json'))
    schedule=PostInitializationSchedule(cfg,len(init_paths)-1)
    init_checked=0;post_checked=0;last_static_snapshot=None
    for i,path in enumerate(init_paths+post_paths):
        try:
            row=read(path);dest=path.parent;is_init=dest==root
            snap_path=dest/('snapshot_%04d.json'%i);snap=read(snap_path)
            if row['step']!=i or path.name!='sample_%04d.json'%i:raise ValueError('non-contiguous native step sequence')
            if file_digest(snap_path)!=row['snapshot_sha256']:raise ValueError('snapshot hash mismatch')
            geo=read(dest/('geometry_%04d.json'%i))
            if any(row.get(k)!=v for k,v in geo.items()):raise ValueError('geometry summary differs from independent report')
            if 'geometry_seam_tolerance_m' in req or quality is not None:
                if geo.get('geometry_seam_tolerance_m')!=closure:
                    raise ValueError('collision closure tolerance changed or unrecorded')
            if quality is not None:
                actual_seams=diagnostics([node['position'] for node in snap['nodes']],stage['stitches'],groups)
                if row.get('seam_diagnostics')!=actual_seams:
                    raise ValueError('seam distribution/location differs from native snapshot')
            if file_digest(root/'native'/('shell%d.obj'%i))!=row['export_sha256']:raise ValueError('native export changed')
            if i==0:
                if not is_init or row['time_s']!=0 or snap['step']['available']:raise ValueError('not a fresh initial state')
                previous=snap;masses=[node['mass'] for node in snap['nodes']]
                targets={int(c[1]):list(c[2:]) for c in snap['constraints']}
                if set(targets)!=set(range(n,len(masses))):raise ValueError('cloth fixed or body unfixed')
                if row['maximum_stretch']>p['stretch_max'] or any(row['geometry'][k]!=0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')):
                    raise ValueError('initial geometry invalid')
                gravity=[0.,0.,0.];phase='initial_geometry'
            else:
                witness=read(dest/('command_%04d.json'%i))
                if is_init:
                    command=controller.command();phase=command['phase']
                else:
                    if controller.phase!='ready':raise ValueError('dynamics before initialized')
                    phase,frame=schedule.next()
                    command=dict(phase=phase,dt=motion['dt'],seam_stiffness=controller.stiffness,
                        gravity=list(p['gravity_m_s2']),reset_velocity_after_step=False)
                    if row['phase']!=phase or row['motion_frame']!=frame or witness['motion_frame']!=frame:
                        raise ValueError('wrong source frame or validation schedule')
                    if frame is not None:targets=motion_targets(frame,n)
                gravity=command['gravity'];time_s+=command['dt']
                if abs(row['time_s']-time_s)>1e-9 or witness['command']!=command:raise ValueError('clock or command differs from replay')
                effective=witness['native_readback']
                if any(effective[k]!=command[k] for k in ('dt','seam_stiffness','gravity')) or effective['force_readback_max_error_n']>1e-12:
                    raise ValueError('actuator readback mismatch')
                with gzip.open(str(dest/('trace_%04d.json.gz'%i)),'rt') as stream:trace=json.load(stream)
                verify_entry(trace,snap,previous,initial['stitches'],command,targets,constant)
                # Native cache is rebuilt only for changed h/DOF, not k_stitch.
                if last_h!=command['dt']:cache_origin=i
                if trace['completion']['rayleigh_cache_origin_sequence']!=cache_origin:raise ValueError('native Rayleigh cache history differs')
                last_h=command['dt']
                native_parameters=trace['entry']['shell']['parameters']
                for k,v in initial['shell_input']['parameters'].items():
                    if k not in ('h','kappa','kappa_s') and native_parameters[k]!=v:raise ValueError('physical parameter changed: '+k)
                if any(a[1]!=b[1] for a,b in zip(trace['entry']['shell']['nodes'],initial['shell_input']['nodes'])):
                    raise ValueError('native nodal reference positions changed')
            actual=native_metrics(snap,[node['position'] for node in previous['nodes']],n,stage['stitches'],gravity,masses,targets)
            if any(abs(row[k]-v)>1e-12 for k,v in actual.items()):raise ValueError('reported metrics differ from native state')
            if row['native_step']!=snap['step']:raise ValueError('native convergence record differs')
            if i and is_init:
                if controller.observe(row)!=row['decision']:raise ValueError('initialization policy cannot be replayed')
                reset=command['reset_velocity_after_step'] and controller.phase!='failed'
                if row['relaxation']['applied'] is not reset:raise ValueError('initialization reset mismatch')
                if reset and (row['relaxation'].get('positions_mass_forces_constraints_material_unchanged') is not True or row['relaxation'].get('post_reset_max_speed_m_s')!=0.):
                    raise ValueError('unverified relaxation')
                init_checked+=1
            elif not is_init:
                if row['dbc_progress']!=trace['completion']:raise ValueError('reported DBC progress differs from actual entry/completion')
                checks=dynamics_checks(row,phase,p,motion,True,schedule.window is not None,quality)
                if checks!=row['checks']:raise ValueError('phase checks cannot be reproduced')
                if quality is not None and row.get('seam_quality')!=quality_evidence(row['seam_max_m'],phase,p,quality):
                    raise ValueError('seam quality classification cannot be reproduced')
                decision=schedule.observe(i,checks)
                if row.get('stability_decision')!=decision:
                    raise ValueError('stability counters/window cannot be replayed')
                post_checked+=1
                post_rows.append(row)
                (static if phase=='static_validation' else settling if phase=='settling' else moving).append(row)
                if phase=='static_validation':last_static_snapshot=snap
            summary.append({k:row[k] for k in ('step','time_s','seam_max_m','cloth_max_speed_m_s','maximum_stretch','body_max_error_m','geometry')})
            summary[-1]['phase']=phase
            # Reconstruct ONLY the explicit, checked native velocity reset.
            # The next actual C++ entry must match this state exactly.
            previous=deepcopy(snap)
            if i and is_init and reset:
                for node in previous['nodes']:node['velocity']=[0.,0.,0.]
        except (OSError,EOFError,ValueError,KeyError,TypeError,IndexError) as error:
            errors.append('step %d: %s'%(i,error));break
    common=dict(source_inputs_unchanged=sources_ok,artifacts_unchanged=artifacts_ok,
        initial_native_binding=binding.get('passed') is True,
        replay_without_errors=not errors and bool(summary),
        initialization_ready=controller.phase=='ready',
        initialization_complete_prefix=init_checked==len(init_paths)-1==ex['completed_steps'])
    ctl=ex.get('controller') or {}
    common['initialization_terminal_record']=ctl.get('phase')==controller.phase and ctl.get('completed_steps')==controller.steps and ctl.get('simulated_time_s')==controller.time
    post=ex.get('dynamics') or {}
    schedule_result=schedule.result()
    if schedule.window:
        interval=schedule.window.accepted_window
        accepted=[] if interval is None else post_rows[interval[0]-1:interval[1]]
        static_ok=(schedule.window.phase=='ready' and len(accepted)==cfg['static_steps'] and
            all(r['phase']=='static_validation' and all(r['checks'].values()) for r in accepted) and
            all(all(v for k,v in r['checks'].items() if k!='stationary') for r in static+settling))
        post_checks=(static_ok and all(all(r['checks'].values()) for r in moving))
        record_ok=all(post.get(k)==v for k,v in schedule_result.items())
    else:
        accepted=static
        static_ok=len(static)==cfg['static_steps'] and all(all(r['checks'].values()) for r in static)
        post_checks=all(all(row['checks'].values()) for row in static+moving)
        record_ok=True
    complete=dict(successful_exit=ex['returncode']==0 and not ex['timed_out'] and ex.get('interrupted_signal') is None,
        terminal_status=ex['status']=='DYNAMICS_COMPLETE_PENDING_AUDIT',
        complete_schedule=static_ok and schedule_result['completed'] and len(moving)==len(motion['frames']),
        post_record_matches=record_ok and post.get('completed') is True and post.get('static_steps_completed')==len(static) and post.get('motion_steps_completed')==len(moving) and post.get('final_step')==len(summary)-1,
        post_checks_pass=post_checks)
    response={}
    if moving and last_static_snapshot:
        for label,indices in [('cloth',range(n)),('body',range(n,len(masses)))]:
            response[label+'_max_coordinate_displacement_m']=max(abs(previous['nodes'][j]['position'][k]-last_static_snapshot['nodes'][j]['position'][k]) for j in indices for k in range(3))
    complete['actual_body_and_cloth_response']=all(response.get(k,0)>1e-5 for k in ('body_max_coordinate_displacement_m','cloth_max_coordinate_displacement_m'))
    result=dict(schema='garment-dynamics-engineering-audit-v1',checks=common,completion_checks=complete,errors=errors,
        initialization_gate_passed=all(common.values()),
        static_window_passed=all(common.values()) and static_ok,
        dynamics_gate_passed=all(common.values()) and all(complete.values()),
        static_steps=len(static),motion_steps=len(moving),static_duration_s=len(static)*motion['dt'],motion_duration_s=len(moving)*motion['dt'],
        response=response,samples=summary,physics_accepted=False,autonomous_nl=False,
        limitations=['one generated cloth scene (single garment or independent outfit) and one native body','open body mesh: surface intersection check, not closed-solid containment','native Rayleigh damping retained','engineering gate, not garment-fit aesthetics or formal benchmark certification'],
        auditor_sha256=file_digest(__file__),execution_sha256=file_digest(root/'execution.json'))
    if schedule.window:
        result.update(stability_window=schedule.window.summary(),settling_steps=len(settling),
            settling_duration_s=len(settling)*motion['dt'],accepted_static_steps=len(accepted),
            accepted_static_duration_s=len(accepted)*motion['dt'],
            nonstationary_steps=[r['step'] for r in static+settling if not r['checks']['stationary']])
    if quality is not None:
        result['seam_quality']=dict(policy=quality,geometry_seam_tolerance_m=closure,
            motion_history=quality_history(moving,motion['dt']))
    immutable_json(root/'dynamics_audit.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='samples'},ensure_ascii=False))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    result=audit(p.parse_args().root);sys.exit(0 if result['dynamics_gate_passed'] else 2)
