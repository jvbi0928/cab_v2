"""External validation oracle, NOT an internal-Agent production adapter.

Executes official native calls in an independent sandbox. No candidate module
is imported. Deliberately solver-specific; shared comparison/lifecycle logic
lives elsewhere. This module must not be supplied as a target-scene solution.
"""
import json
import math
import os
from pathlib import Path
import sys


FIELDS = {'units', 'coordinate_system', 'initial_velocity_m_per_s', 'fixed_vertex_ids',
    'density_kg_per_m3', 'young_modulus_pa', 'poisson_ratio', 'shell_thickness_m',
    'nominal_time_step_s', 'gravity_m_per_s2', 'collision_enabled', 'newton_tolerance',
    'friction_coefficient', 'friction_velocity_epsilon_squared', 'friction_iterations',
    'static_solve', 'bending_stiffness_multiplier', 'fiber_stiffness', 'inextensibility_limit',
    'strain_limit', 'strain_limit_hat', 'strain_stiffness', 'contact_thickness_m',
    'contact_offset_m', 'contact_stiffness_multiplier'}
SCALARS = {'newton_tolerance':'PNTol', 'friction_coefficient':'mu',
    'friction_velocity_epsilon_squared':'epsv2', 'friction_iterations':'fricIterAmt',
    'collision_enabled':'withCollision', 'static_solve':'staticSolve',
    'bending_stiffness_multiplier':'bendingStiffMult'}
VECTORS = {'gravity_m_per_s2':'gravity', 'fiber_stiffness':'fiberStiffMult',
    'inextensibility_limit':'inextLimit', 'strain_limit':'s',
    'strain_limit_hat':'sHat', 'strain_stiffness':'kappa_s'}


def validate_task(task, mesh):
    from .artifact_geometry import read
    from .contracts.strict_io import exact_fields, validate_data
    validate_data(task)
    c = task['configuration']; exact_fields(c, FIELDS)
    if (task['schema_version'] != 'adapter-task-v1' or len(task['objects']) != 1 or
            task['objects'][0]['role'] != 'deformable_shell' or len(task['assets']) != 1 or
            task['assets'][task['objects'][0]['asset']]['format'] != 'obj-tri-v1' or
            c['units'] != 'm_s_kg' or c['coordinate_system'] != 'right_handed_y_up' or
            c['initial_velocity_m_per_s'] != [0,0,0] or c['static_solve'] is not False):
        raise ValueError('reference scope: one fresh uniform zero-velocity triangle shell, metre/Y-up, dynamic OIPC')
    geometry = read(mesh, 'obj-tri-v1')
    pins = c['fixed_vertex_ids']; n = len(geometry['vertices'])
    if not pins or len(set(pins)) != len(pins) or any(type(v) is not int or not 0 <= v < n for v in pins):
        raise ValueError('reference requires explicit unique in-range fixed IDs')
    for name in ('density_kg_per_m3','young_modulus_pa','shell_thickness_m','nominal_time_step_s',
                 'newton_tolerance','contact_thickness_m','contact_stiffness_multiplier'):
        if type(c[name]) not in (int,float) or not math.isfinite(c[name]) or c[name] <= 0:
            raise ValueError('positive reference parameter required: '+name)
    if not -1 < c['poisson_ratio'] < .5: raise ValueError('invalid reference Poisson ratio')
    return geometry


def observed_checks(row, raw, configuration, mesh, steps, index, previous):
    """Check actual reference storage, not echoing the requested parameters."""
    c = configuration; data = raw['input']; p = data['parameters']; failures = []
    def equal(label, actual, expected):
        if isinstance(expected, (list, tuple)):
            ok = len(actual) == len(expected) and all(
                math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-12) for x,y in zip(actual,expected))
        elif type(expected) is bool: ok = actual is expected
        else: ok = math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-12)
        if not ok: failures.append(label)
    equal('native time', row['time'], sum(steps[:index]))
    equal('native entry count', row['process_integrator_calls'], index)
    equal('native completion count', row['sequence'], index)
    equal('native step', row['native_dt'], steps[index-1] if index else c['nominal_time_step_s'])
    n = len(mesh['vertices'])
    for name in ('positions','velocities','masses','forces'):
        if len(row[name]) != n: failures.append('incomplete native '+name)
    for name in ('positions','nodes'):
        if len(data[name]) != n: failures.append('incomplete consumed '+name)
    if row['terminated'] or row['completed'] != (index>0): failures.append('termination/completion')
    if row['triangles'] != mesh['faces']: failures.append('topology')
    actual_pins = row['constraints']
    if len(actual_pins) != len(c['fixed_vertex_ids']) or {v['vertex'] for v in actual_pins} != set(c['fixed_vertex_ids']):
        failures.append('fixed IDs')
    for pin in actual_pins:
        if type(pin['vertex']) is not int or not 0<=pin['vertex']<n:
            failures.append('out-of-range native fixed ID')
        else: equal('constraint target', pin['target'], mesh['vertices'][pin['vertex']])
    for name, field in [('density_kg_per_m3','density'),('young_modulus_pa','youngs_modulus'),
                        ('poisson_ratio','poisson_ratio'),('shell_thickness_m','thickness'),
                        ('bending_stiffness_multiplier','bending_multiplier')]:
        quantity = row['material'][field]
        count = n if field=='density' else len(mesh['faces'])
        if quantity['complete'] is not True or quantity['sample_count'] != count:
            failures.append('incomplete material '+field)
        equal(field+' minimum', quantity['minimum'], c[name])
        equal(field+' maximum', quantity['maximum'], c[name])
    for mass, force in zip(row['masses'],row['forces']):
        equal('mass-weighted gravity', force, [mass*g for g in c['gravity_m_per_s2']])
    mapping = dict(collision_enabled='collision',newton_tolerance='tolerance',friction_coefficient='mu',
        friction_velocity_epsilon_squared='epsv2',friction_iterations='friction_iterations',
        static_solve='static_solve',bending_stiffness_multiplier='bending',fiber_stiffness='fiber',
        inextensibility_limit='fiber_limit',strain_limit='s',strain_limit_hat='s_hat',
        strain_stiffness='kappa_s',contact_offset_m='offset')
    for key, native in mapping.items(): equal(native,p[native],c[key])
    equal('IPC thickness squared',p['dhat2'],c['contact_thickness_m']**2)
    if not index:
        for a,b in zip(row['positions'],mesh['vertices']): equal('initial positions',a,b)
        for v in row['velocities']: equal('initial velocities',v,[0,0,0])
    else:
        # Read at the actual integrator entry. Exports alone cannot prove this.
        if [v[1] for v in data['positions']] != previous['positions']:
            failures.append('position continuity')
        if [v[2] for v in data['nodes']] != previous['velocities']:
            failures.append('velocity continuity')
        if not raw['snapshot']['step']['converged']: failures.append('native convergence')
    return dict(status='FAIL' if failures else 'PASS', failures=sorted(set(failures)),
        scope='reference process native storage/entry/completion only',
        unverified=['OIPC stiffness multiplier conversion is retained as native kappa; not independently inverted'])


def child(config_path):
    from .contracts.strict_io import load
    from .contracts.scene_package import file_digest, immutable_json
    from .cipc_interface_probe import _normalize
    cfg = load(config_path); task = cfg['task']; c = task['configuration']; out = Path('/results')
    mesh_path = Path('/inputs/mesh.obj'); mesh = validate_task(task, mesh_path)
    if file_digest(mesh_path) != cfg['mesh_sha256']: raise ValueError('reference mesh changed')
    # repository_bootstrap has preloaded the approved exact binary before here.
    import JGSL
    if file_digest(JGSL.__file__) != cfg['binary_sha256']: raise ValueError('wrong reference binary')
    os.chdir('/tmp'); Path('output').mkdir(exist_ok=True); sys.argv = ['native_reference']
    import Drivers
    sim = Drivers.FEMDiscreteShellBase('double',3)
    sim.output_folder = '/results/native/'; Path(sim.output_folder).mkdir()
    sim.dt = sim.frame_dt = c['nominal_time_step_s']
    constructors = {2:JGSL.Vector2d,3:JGSL.Vector3d,4:JGSL.Vector4d}
    for key, native in SCALARS.items(): setattr(sim,native,c[key])
    for key, native in VECTORS.items(): setattr(sim,native,constructors[len(c[key])](*c[key]))
    v = JGSL.Vector3d
    sim.add_shell_3D(str(mesh_path),v(0,0,0),v(0,0,0),v(0,1,0),0)
    # Independent direct native DBC path, not the candidate wrapper method.
    for vertex in c['fixed_vertex_ids']:
        JGSL.FEM.Init_Dirichlet(sim.X,v(0,0,0),v(1,1,1),v(0,0,0),v(0,0,0),v(0,1,0),0,
            sim.DBC,sim.DBCMotion,JGSL.Vector4i(vertex,0,vertex+1,-1))
    sim.initialize(c['density_kg_per_m3'],c['young_modulus_pa'],c['poisson_ratio'],c['shell_thickness_m'],0)
    sim.initialize_OIPC(c['contact_thickness_m'],c['contact_offset_m'],c['contact_stiffness_multiplier'])
    observed = cfg['mode'] == 'observed'
    if cfg['mode'] != 'pristine':
        JGSL.Set_Parameter('CBA.observe', observed)
        JGSL.Set_Parameter('CBA.observe_fixed_volumes',False)
        JGSL.FEM.DiscreteShell.CBA_Reset_Observation()
    rows = []; initial = None; previous = None
    for index in range(len(cfg['steps'])+1):
        if index:
            sim.dt = cfg['steps'][index-1]; sim.advance_one_time_step(sim.dt)
        state = None
        if observed:
            state, raw, consumed = _normalize(sim,JGSL.FEM.DiscreteShell,True,initial,index)
            if not index: initial = consumed
            checks = observed_checks(state,raw,c,mesh,cfg['steps'],index,previous)
            immutable_json(out/('%04d_native.json'%index),dict(state=state,raw=raw,checks=checks))
            previous = state
        name = '%04d.obj'%index
        JGSL.MeshIO.Write_TriMesh_Obj(sim.X,sim.Elem,str(out/name))
        rows.append(dict(seq=index,reported_time=float(sim.t),native_iterations=int(sim.PNIterCount),
            native_checks=checks if observed else None,objects={task['objects'][0]['id']:
                dict(retained_path=name,format='obj-tri-v1',sha256=file_digest(out/name))}))
    immutable_json(out/'sequence.json',rows)
    immutable_json(out/'terminal.json',dict(time=sim.t,steps=len(cfg['steps']),
        native_iterations=int(sim.PNIterCount),terminated=bool(JGSL.Get_Parameter('Terminate',False)),
        origin='external_reference_native_calls',candidate_code_loaded=False))


if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    # Re-import with package context for explicit relative dependencies.
    from clothbenchagent.cipc_adapter_reference import child as run
    run(sys.argv[1])
