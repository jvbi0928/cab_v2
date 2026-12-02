"""Replay initialization decisions and independently check native pre-reset state.

Partial/failed runs are still audited; process success never implies acceptance.
"""
import argparse
import json
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_initialization import InitializationController
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.garment_seam_quality import geometry_tolerance


def native_metrics(snapshot, previous, garment_nodes, stitches, gravity, initial_masses, initial_targets):
    nodes=snapshot['nodes'];n=garment_nodes
    if [node['id'] for node in nodes]!=list(range(len(initial_masses))):raise ValueError('native identity mismatch')
    if [node['mass'] for node in nodes]!=initial_masses:raise ValueError('native mass changed')
    if {int(row[1]):list(row[2:]) for row in snapshot['constraints']}!=initial_targets:raise ValueError('native targets changed')
    def norm(v):return math.sqrt(sum(x*x for x in v))
    for node in nodes:
        if any(not math.isfinite(v) for key in ('position','velocity','body_force') for v in node[key]):
            raise ValueError('nonfinite native state')
    p=[node['position'] for node in nodes]
    return dict(cloth_max_speed_m_s=max(norm(node['velocity']) for node in nodes[:n]),
        displacement_max_m=max(norm([p[i][j]-previous[i][j] for j in range(3)]) for i in range(n)),
        seam_max_m=max(norm([p[a][j]-(1-t)*p[b][j]-t*p[c][j] for j in range(3)]) for (a,b,c),t in stitches),
        body_max_error_m=max(abs(p[i][j]-target[j]) for i,target in initial_targets.items() for j in range(3)),
        effective_force_error_n=max(abs(node['body_force'][j]-node['mass']*gravity[j]) for node in nodes for j in range(3)))


def audit(root):
    root=Path(root).resolve();req=json.loads((root/'request.json').read_text());ex=json.loads((root/'execution.json').read_text())
    checks={};errors=[]
    closure=geometry_tolerance(req)
    checks['execution_artifacts_unchanged']=all((root/p).is_file() and file_digest(root/p)==sha for p,sha in ex['artifacts'].items())
    checks['source_inputs_unchanged']=ex['inputs_unchanged'] and all(Path(p).is_file() and file_digest(p)==sha for p,sha in req['inputs'].items())
    binding=root/'initial_binding.json';checks['initial_native_binding']=binding.exists() and json.loads(binding.read_text()).get('passed') is True
    controller=InitializationController(req['policy'])
    stage=read_native_obj(req['stage'],True);n=len(stage['vertices']);samples=sorted(root.glob('sample_*.json'))
    previous=None;masses=None;targets=None;summary=[]
    for i,path in enumerate(samples):
        try:
            row=json.loads(path.read_text());snap_path=root/('snapshot_%04d.json'%i)
            snap=json.loads(snap_path.read_text());geo=json.loads((root/('geometry_%04d.json'%i)).read_text())
            if row['step']!=i or file_digest(snap_path)!=row['snapshot_sha256']:raise ValueError('snapshot clock/hash mismatch')
            if file_digest(root/'native'/('shell%d.obj'%i))!=row['export_sha256']:raise ValueError('mesh export changed')
            if any(row.get(k)!=v for k,v in geo.items()):raise ValueError('independent geometry report mismatch')
            if 'geometry_seam_tolerance_m' in req and geo.get('geometry_seam_tolerance_m')!=closure:
                raise ValueError('collision closure tolerance changed or unrecorded')
            if i==0:
                previous=[node['position'] for node in snap['nodes']]
                masses=[node['mass'] for node in snap['nodes']]
                targets={int(c[1]):list(c[2:]) for c in snap['constraints']}
                if set(targets)!=set(range(n,len(masses))):raise ValueError('cloth fixed or body unfixed')
                if row['time_s']!=0 or snap['step'].get('available'):raise ValueError('not a fresh initial state')
                if row['maximum_stretch']>req['policy']['stretch_max'] or any(row['geometry'][k]!=0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')):
                    raise ValueError('invalid initial geometry')
                gravity=[0.,0.,0.]
            else:
                cmd=controller.command();gravity=cmd['gravity']
                witness=json.loads((root/('command_%04d.json'%i)).read_text())
                if witness['command']!=cmd:raise ValueError('command differs from replayed policy')
                native=witness['native_readback']
                if (native['dt']!=cmd['dt'] or native['seam_stiffness']!=cmd['seam_stiffness'] or
                        native['gravity']!=gravity or native['force_readback_max_error_n']>1e-12):
                    raise ValueError('effective command mismatch')
            actual=native_metrics(snap,previous,n,stage['stitches'],gravity,masses,targets)
            if any(abs(row[k]-v)>1e-12 for k,v in actual.items()):raise ValueError('summary differs from actual pre-reset native state')
            if row['native_step']!=snap['step']:raise ValueError('native convergence record mismatch')
            if i:
                decision=controller.observe(row)
                if decision!=row['decision']:raise ValueError('controller decisions cannot be replayed')
                reset=row['relaxation']
                expect=cmd['reset_velocity_after_step'] and controller.phase!='failed'
                if reset.get('applied') is not expect:raise ValueError('unexpected relaxation in this phase')
                if expect and (reset.get('post_reset_max_speed_m_s')!=0. or reset.get('positions_mass_forces_constraints_material_unchanged') is not True):
                    raise ValueError('relaxation did not preserve non-velocity state')
            previous=[node['position'] for node in snap['nodes']]
            summary.append({k:row[k] for k in ('step','time_s','seam_max_m','cloth_max_speed_m_s','displacement_max_m','maximum_stretch','geometry')})
        except (KeyError,ValueError,TypeError,IndexError,OSError) as error:
            errors.append('step %d: %s'%(i,error));break
    checks['native_readback_and_controller_replay']=bool(samples) and not errors
    checks['controller_reached_undamped_target']=controller.phase=='ready'
    checks['completed_without_timeout']=ex['status']=='INITIALIZATION_READY_PENDING_AUDIT' and not ex['timed_out'] and ex['returncode']==0
    checks['complete_prefix']=ex['completed_steps']==len(summary)-1==controller.steps
    final=ex.get('controller') or {}
    checks['terminal_record_matches_replay']=final.get('phase')==controller.phase and final.get('completed_steps')==controller.steps and final.get('simulated_time_s')==controller.time
    result=dict(schema='garment-initialization-engineering-audit-v1',checks=checks,
        initialization_gate_passed=all(checks.values()),target=req['policy']['target'],replayed_phase=controller.phase,
        errors=errors,samples=summary,physics_accepted=False,autonomous_nl=False,body_motion_started=False,
        scope='static-body initialization only; full scene witness, garment fit/quality and body motion are separate',
        execution_sha256=file_digest(root/'execution.json'),auditor_sha256=file_digest(__file__))
    immutable_json(root/'initialization_audit.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='samples'},ensure_ascii=False))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);audit(p.parse_args().root)
