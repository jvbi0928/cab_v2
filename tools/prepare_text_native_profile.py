"""Extend the fresh-shell profile only after re-auditing existing native evidence.

This starts no solver and does not certify a new task. Every later generated
task still needs its own loaded geometry, constraints and runtime checks.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.repository_profile import register_repository_profile
from clothbenchagent.native_cipc import snapshot_rows

NATIVE = Path('/home/gts/benchmark/projects/Codim-IPC-main')
BASE = ROOT/'clothbenchagent/repository_profiles/cipc_cpu_fresh_shell_20261105_v1_1.json'


def audit_geometry(frame):
    """Independent small OBJ parser compares every loaded coordinate and face ID."""
    if frame['time'] != 0 or frame['coordinate_space'] != 'world' or frame['length_unit'] != 'm':
        raise ValueError('initial world-metre frame required')
    snapshot = frame['native_snapshot']
    nodes = snapshot['nodes']; triangles = snapshot['triangles']
    if any(type(n['id']) is not int for n in nodes) or [n['id'] for n in nodes] != list(range(len(nodes))):
        raise ValueError('native node indexing changed')
    if any(len(n['position'])!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in n['position']) for n in nodes):
        raise ValueError('nonfinite or malformed native coordinates')
    if any(len(t)!=4 or any(type(x) is not int for x in t) for t in triangles):
        raise ValueError('malformed native triangle IDs')
    result = []; last_v = last_f = 0
    for comp in frame['components']:
        path = Path(comp['asset'])
        if any(p.is_symlink() for p in (path,)+tuple(path.parents)):
            raise ValueError('redirected native input asset')
        if file_digest(path) != comp['asset_sha256']:
            raise ValueError('native input asset hash changed')
        vertices = []; faces = []
        for line in path.read_text().splitlines():
            parts = line.split()
            if not parts or parts[0].startswith('#'):
                continue
            if parts[0] == 'v':
                if len(parts) != 4:
                    raise ValueError('unsupported OBJ vertex record')
                vertices.append([float(v) for v in parts[1:]])
                if any(not math.isfinite(v) for v in vertices[-1]):
                    raise ValueError('nonfinite OBJ coordinates')
            elif parts[0] == 'f':
                if len(parts) != 4 or any('/' in v for v in parts[1:]):
                    raise ValueError('only positive-index triangular OBJ evidence audited')
                face = [int(v)-1 for v in parts[1:]]
                if any(v < 0 or v >= len(vertices) for v in face):
                    raise ValueError('invalid OBJ triangle')
                faces.append(face)
            else:
                raise ValueError('unsupported OBJ record in loader evidence')
        v0, f0, v1, f1 = comp['range']
        if [v0, f0, v1-v0, f1-f0] != [last_v, last_f, len(vertices), len(faces)]:
            raise ValueError('native component range differs from input topology')
        errors = [abs(x-y) for v, n in zip(vertices, nodes[v0:v1]) for x, y in zip(v, n['position'])]
        if not errors or max(errors) > 1e-12:
            raise ValueError('native loaded geometry differs from world-space OBJ')
        if triangles[f0:f1] != [[f0+i]+[v0+j for j in face] for i, face in enumerate(faces)]:
            raise ValueError('native face connectivity/indexing differs from OBJ')
        result.append(dict(object_id=comp['object_id'], input_sha256=comp['asset_sha256'],
            vertices=len(vertices), triangles=len(faces), max_coordinate_error=max(errors), all_faces_equal=True))
        last_v, last_f = v1, f1
    if last_v != len(nodes) or last_f != len(triangles) or snapshot['tetrahedra']:
        raise ValueError('unaccounted native geometry')
    return result


def prepare(output):
    output = Path(output).absolute()
    if output.exists() or output != output.resolve():
        raise ValueError('fresh canonical profile output required')
    output.relative_to(ROOT)
    profile = load(BASE)
    roots = dict(repository=str(NATIVE), framework=str(ROOT))
    # Baseline registration verifies the exact binary, all sources and previous
    # raw artifacts BEFORE the new extension can make any claim.
    register_repository_profile(profile, output/'baseline_registry', roots)
    raw = ROOT/profile['artifacts']['loaded_raw']['path']
    with raw.open() as stream:
        frame = json.loads(stream.readline())
    geometry = audit_geometry(frame)
    rows = snapshot_rows(frame['native_snapshot'], frame['components'], frame['time'],
                         frame['settings'], frame['center_definition'])
    metrics = ('time.step', 'collision.friction', 'physics.gravity', 'motion.initial_velocity')
    available = {r.get('metric') for r in rows if r.get('basis') == 'runtime_effective'}
    if not set(metrics).issubset(available):
        raise ValueError('requested runtime metrics missing from actual native readback')
    evaluation = load(ROOT/profile['artifacts']['evaluation']['path'])
    if any(c['status'] != 'PASS' for c in evaluation['checks']):
        raise ValueError('historical native checks did not pass')
    report = dict(schema_version='native-profile-extension-audit-v1', status='PASS',
        baseline_sha256=file_digest(BASE), loaded_raw_sha256=file_digest(raw), geometry=geometry,
        independently_rederived_metrics=sorted(set(metrics) & available),
        native_check_count=len(evaluation['checks']), new_solver_executions=0, model_calls=0,
        scope='Re-audit of existing fresh gravity-only fixed/free triangular-shell evidence, not a new scene acceptance.')
    immutable_json(output/'audit.json', report)
    profile['profile_version'] = '1.3.0'
    profile['artifacts']['loader_reaudit'] = dict(root='framework', path=(output/'audit.json').relative_to(ROOT).as_posix(),
        sha256=file_digest(output/'audit.json'), media_type='application/json', basis='native_run',
        claim_scope='Independent all-node/all-triangle comparison of existing actual loaded OBJ evidence; zero new native runs.')
    for key, path, root, symbol in (
        ('world_shell_loader', NATIVE/'Python/Drivers/FEMDiscreteShellBase.py', 'repository', 'def add_shell_3D('),
        ('range_constraints', NATIVE/'Python/Drivers/FEMDiscreteShellBase.py', 'repository', 'def set_DBC_with_range('),
        ('profile_loader_auditor', Path(__file__).resolve(), 'framework', 'def audit_geometry('),
        ('exact_launcher', ROOT/'tools/launch_cipc_native.py', 'framework', 'def main(')):
        profile['source_refs'][key] = dict(root=root, path=path.relative_to(Path(roots[root])).as_posix(),
            sha256=file_digest(path), symbol=symbol,
            line=next(i for i, line in enumerate(path.read_text().splitlines(), 1) if symbol in line),
            basis='source_derived' if key == 'exact_launcher' else 'native_verified',
            context='Restricted fresh-shell loader/constraint path and its read-only native evidence audit.')
    def interface(key, category, meaning, binding, sources, units):
        value = copy.deepcopy(profile['interfaces']['completed_steps'])
        value.update(category=category, meaning=meaning, native_binding=binding, units=units,
            supports_requirements=[meaning], source_refs=sources,
            validation_artifact_ids=value['validation_artifact_ids']+['loader_reaudit'])
        profile['interfaces'][key] = value
    interface('world_shell_obj', 'asset_loader', 'World-space positive-index triangular OBJ loading, stable component/node/triangle IDs.',
        'FEMDiscreteShellBase.add_shell_3D -> FEM.DiscreteShell.Add_Shell',
        ['world_shell_loader','bridge','profile_loader_auditor','runtime_snapshot'], ['m','1'])
    interface('fixed_position_dofs', 'index_constraints', 'Actual fixed-position DOFs and targets for fixed/free shell components.',
        'FEMDiscreteShellBase.set_DBC_with_range -> FEM.Init_Dirichlet -> CBA_Runtime_Snapshot',
        ['range_constraints','bridge','runtime_snapshot','framework_reader'], ['m','1'])
    interface('native_snapshot_stream', 'observation', 'Actual complete positions, topology, DOFs, finite-state, vectors and step readback.',
        'CBA_Runtime_Snapshot -> native_cipc.snapshot_rows',
        ['runtime_snapshot','framework_reader','framework_observation_adapter','state_reader'], ['m','s','1','m/s','m/s2'])
    for name, unit, vector in (('time.step','s',False), ('collision.friction','1',False),
                              ('physics.gravity','m/s2',True), ('motion.initial_velocity','m/s',True)):
        metric = copy.deepcopy(profile['metrics']['material.density'])
        metric.update(unit=unit, meaning='Actual native '+name+' readback; configuration alone is not sufficient.',
            observation_kind='effective_vector' if vector else 'effective_parameter',
            sampling_stage='initialization' if name == 'motion.initial_velocity' else 'completed_step',
            supported_predicates=[('physics.vector_parameter' if vector else 'physics.parameter_range')+'@1.0',
                                  'evidence.effective_quantities@1.0'])
        profile['metrics'][name] = metric
    profile['repository']['limitations'].append('1.3.0 adds only source/evidence-bound world OBJ, fixed-DOF and actual vector/time/friction bindings, with strict finite geometry and typed index audit. Every new mesh/task still requires runtime validation.')
    immutable_json(output/'profile.json', profile)
    receipt = register_repository_profile(profile, output/'registry', roots)
    print(json.dumps(dict(status='REGISTERED', profile_version=profile['profile_version'], profile_digest=receipt['profile_digest'],
                         native_runs=0, loader_components=len(geometry))), flush=True)
    return profile, receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    prepare(parser.parse_args().output)
