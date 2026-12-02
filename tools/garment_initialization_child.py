"""Actual native driver for the evidence-driven garment initialization pilot."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from clothbenchagent.garment_initialization import InitializationController
from clothbenchagent.cipc_garment_initialization import CIPCInitializationAdapter
from clothbenchagent.garment_dynamics import constant_input,verify_entry,dynamics_checks,motion_targets,PostInitializationSchedule
from clothbenchagent.garment_seam_quality import geometry_tolerance,diagnostics,quality_evidence


def run(request):
    cfg=json.loads(Path(request).read_text());output=Path(cfg['output'])
    controller=InitializationController(cfg['policy']);adapter=CIPCInitializationAdapter(cfg)
    start=time.monotonic()
    dynamics=cfg.get('dynamics')
    closure_tolerance=geometry_tolerance(cfg)
    quality=(dynamics or {}).get('seam_quality_policy')
    if quality is not None:
        from clothbenchagent.cipc_garment_assets import read_native_obj
        stitches=read_native_obj(cfg['stage'],True)['stitches']
    constant=constant_input(adapter.initial_input)
    previous=adapter.initial_snapshot

    def trace_step(step,snap,command,dest):
        raw=adapter.backend.CBA_Garment_Trace()
        trace=dict(process_integrator_calls=raw['process_integrator_calls'],
            entry=json.loads(raw['entry_json']),completion=json.loads(raw['completion_json']))
        path=dest/('trace_%04d.json.gz'%step)
        with gzip.open(str(path),'xt',encoding='utf-8',compresslevel=1) as stream:
            json.dump(trace,stream,allow_nan=False,separators=(',',':'))
        try:
            verify_entry(trace,snap,previous,adapter.stitches,command,adapter.targets,constant)
        except (ValueError,KeyError,TypeError,IndexError) as error:
            immutable_json(dest/('trace_failure_%04d.json'%step),dict(error=str(error),physics_accepted=False))
            raise
        return trace

    def capture(step,snap,dest=output):
        row=adapter.metrics(step,snap)
        adapter.sim.write(step)
        immutable_json(dest/('snapshot_%04d.json'%step),snap)
        exported=output/'native'/('shell%d.obj'%step);measured=dest/('geometry_%04d.json'%step)
        subprocess.run([cfg['geometry_python'],'-B',str(ROOT/'tools/measure_garment_initialization.py'),
            '--stage',cfg['stage'],'--body',cfg['body'],'--mesh',str(exported),'--output',str(measured),
            '--seam-tolerance',str(closure_tolerance)],check=True,timeout=120)
        row.update(json.loads(measured.read_text()))
        if abs(row['seam_max_m']-row['export_seam_max_m'])>2e-6:
            raise ValueError('native and independent exported seam measurements disagree')
        if row['geometry_seam_tolerance_m']!=closure_tolerance:
            raise ValueError('geometry worker changed collision classification tolerance')
        if quality is not None:
            row['seam_diagnostics']=diagnostics([node['position'] for node in snap['nodes']],
                stitches,dynamics.get('seam_groups',[]))
        row['wall_seconds']=time.monotonic()-start
        row['snapshot_sha256']=file_digest(dest/('snapshot_%04d.json'%step))
        return row

    row=capture(0,adapter.initial_snapshot)
    immutable_json(output/'sample_0000.json',row)
    if any(row['geometry'][k]!=0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')) or row['maximum_stretch']>cfg['policy']['stretch_max']:
        raise ValueError('initial geometry does not pass; no native integration performed')
    for step in range(1,cfg['max_steps']+1):
        command=controller.command();effective=adapter.apply(command)
        immutable_json(output/('command_%04d.json'%step),dict(command=command,native_readback=effective))
        adapter.sim.current_frame=step;adapter.sim.advance_one_time_step(command['dt'])
        snap=adapter.snapshot();row=capture(step,snap)
        if dynamics:
            trace_step(step,snap,command,output)
            row['native_entry_witness']=True
        decision=controller.observe(row)
        row['relaxation']=(adapter.relax(snap) if command['reset_velocity_after_step'] and controller.phase!='failed' else dict(applied=False))
        row['decision']=decision
        immutable_json(output/('sample_%04d.json'%step),row)
        previous=adapter.snapshot()
        print('CBA_INITIALIZATION '+json.dumps({k:row[k] for k in ('step','time_s','seam_max_m','cloth_max_speed_m_s','displacement_max_m','maximum_stretch','geometry','wall_seconds','decision')}),flush=True)
        if adapter.jgsl.Get_Parameter('Terminate',False):raise RuntimeError('native requested termination')
        if controller.phase in ('ready','failed'):break
    immutable_json(output/'controller_result.json',dict(phase=controller.phase,failure=controller.failure,
        completed_steps=controller.steps,simulated_time_s=controller.time,initialization_ready=controller.phase=='ready',
        target=cfg['policy']['target'],physics_accepted=False,autonomous_nl=False,body_motion_started=False,
        status='INITIALIZATION_READY_PENDING_AUDIT' if controller.phase=='ready' else 'NOT_ACCEPTED'))
    if controller.phase=='ready' and dynamics:
        dest=output/'dynamics';dest.mkdir()
        motion=dynamics['motion'];dt=motion['dt']
        schedule=PostInitializationSchedule(dynamics,controller.steps)
        # Keep the complete live solver state, including velocity and native
        # Rayleigh cache. No draped-OBJ restart, no reset, no seam retuning.
        while not schedule.terminal:
            phase,frame=schedule.next()
            step+=1
            command=dict(phase=phase,dt=dt,seam_stiffness=controller.stiffness,
                gravity=list(cfg['policy']['gravity_m_s2']),reset_velocity_after_step=False)
            target_error=None
            if frame is not None:
                targets=motion_targets(frame,adapter.n)
                adapter.jgsl.FEM.Load_Dirichlet(frame['path'],adapter.n,adapter.jgsl.Vector3d(0,-.75,0),adapter.sim.DBC)
                loaded={int(c[1]):list(c[2:]) for c in adapter.snapshot()['constraints']}
                if set(loaded)!=set(targets):raise ValueError('motion constraint membership changed')
                target_error=max(abs(loaded[i][j]-targets[i][j]) for i in targets for j in range(3))
                if target_error>1e-12:raise ValueError('native motion loader differs from source frame')
                adapter.targets=targets
            effective=adapter.apply(command)
            immutable_json(dest/('command_%04d.json'%step),dict(command=command,native_readback=effective,motion_frame=frame))
            adapter.sim.current_frame=step;adapter.sim.advance_one_time_step(dt)
            snap=adapter.snapshot();row=capture(step,snap,dest)
            trace=trace_step(step,snap,command,dest)
            row.update(phase=phase,motion_frame=frame,motion_target_readback_error_m=target_error,
                dbc_progress=trace['completion'],relaxation=dict(applied=False),native_entry_witness=True)
            row['checks']=dynamics_checks(row,phase,cfg['policy'],motion,True,schedule.window is not None,quality)
            if quality is not None:
                row['seam_quality']=quality_evidence(row['seam_max_m'],phase,cfg['policy'],quality)
            if adapter.jgsl.Get_Parameter('Terminate',False):row['checks']['not_terminated']=False
            decision=schedule.observe(step,row['checks'])
            if decision is not None:row['stability_decision']=decision
            immutable_json(dest/('sample_%04d.json'%step),row)
            previous=snap
            print('CBA_DYNAMICS '+json.dumps({k:row[k] for k in ('step','time_s','phase','seam_max_m','body_max_error_m','cloth_max_speed_m_s','maximum_stretch','checks','wall_seconds')}),flush=True)
        post=dict(schedule.result(),
            initialization_steps=controller.steps,final_step=step,simulated_time_s=adapter.sim.t,
            continuous_process=True,velocity_resets_after_initialization=0,physics_accepted=False,autonomous_nl=False)
        immutable_json(output/'dynamics_result.json',post)
        return 0 if post['completed'] else 2
    return 0 if controller.phase=='ready' else 2


if __name__=='__main__':sys.exit(run(sys.argv[1]))
