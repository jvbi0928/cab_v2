"""Owner-only upstream comparison oracle; never a production target adapter.

This module is not exposed to the internal Agent. It imports no candidate
code. Native exports independently cross-check the passive storage copies.
"""
import json
import os
from pathlib import Path
import sys


def mesh_text(mesh, fmt):
    vertices = ''.join('%.17g %.17g %.17g\n' % tuple(v) for v in mesh['vertices'])
    if fmt == 'obj-tri-v1':
        return ''.join('v '+line+'\n' for line in vertices.splitlines()) + ''.join(
            'f %d %d %d\n' % tuple(i+1 for i in f) for f in mesh['faces'])
    if fmt != 'vtk-legacy-ascii-tet4-v1': raise ValueError('unsupported reference mesh format')
    tets = mesh['tets']; n = len(tets)
    return ('# vtk DataFile Version 2.0\nowner validation fixture, not target asset\nASCII\n'
        'DATASET UNSTRUCTURED_GRID\nPOINTS %d double\n' % len(mesh['vertices']) + vertices +
        'CELLS %d %d\n' % (n, 5*n) + ''.join('4 %d %d %d %d\n' % tuple(t) for t in tets) +
        'CELL_TYPES %d\n' % n + '10\n'*n)


def child(config_path):
    from .contracts.strict_io import load, confined
    from .contracts.scene_package import file_digest, immutable_json
    from .artifact_geometry import read
    import JGSL
    import CBAReadOnly
    import Drivers
    cfg = load(config_path); task = cfg['task']; c = task['configuration']; out = Path('/results')
    if file_digest(JGSL.__file__) != cfg['solver_sha256'] or file_digest(CBAReadOnly.__file__) != cfg['reader_sha256']:
        raise ValueError('reference did not preload exact approved modules')
    os.chdir('/tmp'); Path('output').mkdir(exist_ok=True); sys.argv = ['owner_mixed_reference']
    sim = Drivers.FEMDiscreteShellBase('double', 3); v = JGSL.Vector3d
    sim.output_folder = '/results/native'; Path(sim.output_folder).mkdir()
    sim.dt = sim.frame_dt = c['nominal_time_step_s']; sim.gravity = v(*c['gravity_m_per_s2'])
    contact = c['contact']; shell = c['shell_material']
    sim.withCollision = contact['enabled']; sim.PNTol = c['solver']['newton_residual_tolerance']
    sim.mu = contact['friction_coefficient']; sim.epsv2 = contact['friction_velocity_epsilon_squared_m2_per_s2']
    sim.fricIterAmt = contact['friction_iterations']; sim.staticSolve = sim.flow = sim.split = sim.zeroVel = False
    parts = []; meshes = {}; vertex = triangle = tet = 0; deferred_pins = []
    order=cfg.get('constraint_order','interleaved')
    if order not in ('interleaved','after_all_loads'):raise ValueError('unknown reference initialization control')
    def fix(i):
        JGSL.FEM.Init_Dirichlet(sim.X, v(0, 0, 0), v(1, 1, 1), v(0, 0, 0), v(0, 0, 0), v(0, 1, 0),
            0, sim.DBC, sim.DBCMotion, JGSL.Vector4i(i, 0, i+1, -1))
    pins = {p['object_id']: p['fixed_vertex_ids'] for p in c['objects']}
    for obj in task['objects']:
        asset = task['assets'][obj['asset']]
        path = confined(Path('/inputs'), asset['path'][len('/inputs/'):])
        if file_digest(path) != asset['sha256']: raise ValueError('reference asset bytes changed')
        mesh = read(path, asset['format']); meshes[obj['id']] = mesh
        if obj['role'] == 'deformable_shell':
            sim.add_shell_3D(str(path), v(0, 0, 0), v(0, 0, 0), v(0, 1, 0), 0)
            ts = [triangle, triangle+len(mesh['faces'])]; vs = [0, 0]; triangle = ts[1]
        elif obj['role'] == 'deformable_volume':
            sim.add_object_3D(str(path), v(0, 0, 0), v(0, 0, 0), v(0, 1, 0), 0, v(1, 1, 1))
            ts = [0, 0]; vs = [tet, tet+len(mesh['tets'])]; tet = vs[1]
        else: raise ValueError('unsupported reference role')
        parts.append(dict(object_id=obj['id'], vertex_range=[vertex, vertex+len(mesh['vertices'])],
            triangle_range=ts, tetrahedron_range=vs))
        for local in pins[obj['id']]:
            i = vertex+local
            if order=='after_all_loads':deferred_pins.append(i)
            else:fix(i)
        vertex += len(mesh['vertices'])
    for i in deferred_pins:fix(i)
    sim.initialize(shell['mass_density_kg_per_m3'], shell['young_modulus_pa'], shell['poisson_ratio'], shell['thickness_m'], 0)
    sim.bendingStiffMult = shell['bending_stiffness_multiplier']
    sim.s = JGSL.Vector2d(1, 0); sim.sHat = JGSL.Vector2d(1, 1); sim.kappa_s = JGSL.Vector2d(0, 0)
    sim.fiberStiffMult = JGSL.Vector4d(0, 0, 0, 0); sim.inextLimit = v(0, 0, 0)
    if tet:
        material = c['volume_material']
        sim.initialize_added_objects(v(0, 0, 0), material['mass_density_kg_per_m3'], material['young_modulus_pa'], material['poisson_ratio'])
    sim.initialize_OIPC(contact['barrier_activation_distance_m'], contact['surface_offset_m'], contact['barrier_stiffness_multiplier'])
    rows = []
    def snapshot(): return json.loads(json.dumps(CBAReadOnly.snapshot(sim), allow_nan=False))
    for index in range(len(cfg['steps'])+1):
        before = None
        if index:
            sim.dt = cfg['steps'][index-1]; before = snapshot(); sim.advance_one_time_step(sim.dt)
        after = snapshot()
        counter = Path(sim.output_folder)/'counter.txt'
        envelope = dict(schema_version='cipc-passive-readback-v1', before=before, after=after, components=parts,
            counter_text=counter.read_text() if counter.exists() else '')
        # This native writer is independent of both the candidate exporter and
        # our passive helper. It includes all global points, even volume nodes.
        native = out/('%04d_native.obj' % index)
        JGSL.MeshIO.Write_TriMesh_Obj(sim.X, sim.Elem, str(native))
        if tet:
            native_tet = out/('%04d_native.vtk' % index)
            JGSL.MeshIO.Write_TetMesh_Vtk(sim.X, sim.tet, str(native_tet))
        observation = '%04d_observation.json' % index; immutable_json(out/observation, envelope)
        objects = {}
        for obj, part in zip(task['objects'], parts):
            a, b = part['vertex_range']; mesh = dict(meshes[obj['id']], vertices=[r[1] for r in after['positions'][a:b]])
            fmt = task['assets'][obj['asset']]['format']; name = '%04d_%s.%s' % (index, obj['id'], 'obj' if fmt=='obj-tri-v1' else 'vtk')
            path = out/name; path.write_text(mesh_text(mesh, fmt))
            objects[obj['id']] = dict(retained_path=name, format=fmt, sha256=file_digest(path))
        rows.append(dict(seq=index, reported_time=float(sim.t), objects=objects,
            observations=dict(native_state=dict(retained_path=observation, format='cipc-passive-readback-v1', sha256=file_digest(out/observation)))))
    immutable_json(out/'sequence.json', rows)
    immutable_json(out/'terminal.json', dict(steps=len(cfg['steps']), time=float(sim.t), native_iterations=int(sim.PNIterCount),
        terminated=bool(JGSL.Get_Parameter('Terminate', False)), candidate_code_loaded=False))


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from clothbenchagent.cipc_mixed_reference import child as execute
    execute(sys.argv[1])
