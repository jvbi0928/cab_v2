"""Owner-authored S01 native integration test, NOT an Agent construction trial.

Uses the failed pilot's freshly generated mesh only as a test fixture. No model
calls, no change/reset to that pilot's budgets/results, no formal paper labels.
"""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.asset_briefing import mesh_briefing
from clothbenchagent.contracts.scene_package import file_digest, immutable_json, number
from clothbenchagent.contracts.strict_io import load, loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.run_cipc_gallery_pilot import material


def measure(stream, instance, expected_run, asset_sha):
    """Recompute from native nodes/DBC/topology, not cached observation verdicts."""
    reference = next(c for c in instance['checks'] if c['check_id'] == 'loaded_geometry')['parameters']['references'][0]
    vertices, faces = reference['vertices'], reference['faces']
    selections = [c for c in instance['checks'] if c['stage']=='loaded' and c['predicate_id']=='boundary.selection']
    if len(selections) != 1:
        raise ValueError('one unambiguous fixed-region reference required')
    fixed = selections[0]['parameters']['vertex_ids']
    fixed_set = set(fixed)
    previous, sequence = None, 0
    count, max_drift, initial_error, mass, max_initial_velocity = 0, 0., 0., None, 0.
    centers, samples = [], []
    min_gravity, max_gravity = float('inf'), float('-inf')
    for line in stream:
        record = loads(line)
        if (record['run_id'] != expected_run or record['schema_version'] != 'cipc-native-v1' or
                record['coordinate_space'] != 'world' or record['length_unit'] != 'm'):
            raise ValueError('wrong native identity or units')
        raw = record['native_snapshot']
        sequence = validate_snapshot_clock(raw['step'], record['time'], previous, sequence)
        previous = record['time']
        if sequence and raw['step']['h'] != .02:
            raise ValueError('integration timestep changed')
        if abs(previous-count*.02) > 1e-12:
            raise ValueError('missing or retimed raw frame')
        components = record['components']
        if (len(components) != 1 or components[0]['object_id'] != 'cloth' or
                components[0]['asset_sha256'] != asset_sha or components[0]['representation'] != 'cloth' or
                components[0]['range'] != [0, 0, len(vertices), len(faces)]):
            raise ValueError('incorrect native component inventory')
        nodes = raw['nodes']
        if (len(nodes) != len(vertices) or raw['node_count'] != len(vertices) or raw['node_attribute_count'] != len(vertices) or
                [n['id'] for n in nodes] != list(range(len(vertices)))):
            raise ValueError('incomplete node identity')
        if raw['tetrahedra'] or raw['triangles'] != [[i]+face for i,face in enumerate(faces)]:
            raise ValueError('native topology differs from pre-run reference')
        if (len(raw['constraints']) != len(fixed) or
                [r[0] for r in raw['constraints']] != list(range(len(fixed))) or
                {r[1] for r in raw['constraints']} != fixed_set):
            raise ValueError('fixed-region membership mismatch')
        for row in raw['constraints']:
            if len(row) != 5 or row[1] != int(row[1]):
                raise ValueError('malformed actual constraint')
            target = vertices[int(row[1])]
            if max(abs(number(v)-w) for v,w in zip(row[2:],target)) > 1e-6:
                raise ValueError('constraint target differs from original fixed region')
        for motion in raw['constraint_motions']:
            if (len(motion) != 6 or not 0 <= motion[0] <= motion[1] <= len(fixed) or
                    any(number(v) != 0 for v in motion[2:])):
                raise ValueError('unexpected prescribed motion')
        for node in nodes:
            for field in ('position', 'velocity', 'body_force'):
                if len(node[field]) != 3:
                    raise ValueError('missing vector field')
                for value in node[field]: number(value)
            if number(node['mass']) <= 0:
                raise ValueError('invalid nodal mass')
            if count == 0:
                initial_error = max(initial_error, max(abs(v-w) for v,w in zip(node['position'], vertices[node['id']])))
                max_initial_velocity = max(max_initial_velocity, max(abs(v) for v in node['velocity']))
                g = node['body_force'][1]/node['mass']
                min_gravity, max_gravity = min(min_gravity,g), max(max_gravity,g)
                if any(abs(node['body_force'][k]/node['mass']) > 1e-8 for k in (0,2)):
                    raise ValueError('unexpected horizontal gravity')
            if node['id'] in fixed_set:
                # Compare actual loaded material points, not only their centroid.
                max_drift = max(max_drift, math.sqrt(sum((a-b)**2 for a,b in zip(node['position'], loaded_positions[node['id']])))) if count else max_drift
        if count == 0:
            loaded_positions = [n['position'] for n in nodes]
            mass = sum(n['mass'] for n in nodes)
        center = (min(n['position'][1] for n in nodes)+max(n['position'][1] for n in nodes))/2
        centers.append(center)
        if count in (0,5,10,20,30): samples.append({'step': count, 'time': record['time'], 'bbox_center_y': center})
        count += 1
    if count != 31 or abs(previous-.6) > 1e-12:
        raise ValueError('incomplete development time window')
    probe_down, full_down = centers[0]-min(centers[:6]), centers[0]-min(centers)
    checks = {'initial_geometry': initial_error <= 1e-6, 'fixed_edge_hold': max_drift <= 1e-10,
        'zero_initial_velocity': max_initial_velocity <= 1e-8,
        'gravity': max(abs(min_gravity+9.81), abs(max_gravity+9.81)) <= 1e-8,
        'total_mass': abs(mass-472.641509*.000318) <= 1e-8,
        'probe_downward_witness': .001 <= probe_down <= 1.1,
        'final_downward_witness': .001 <= full_down <= 1.1}
    return {'scope': 'raw-state development integration checks, not physical trajectory accuracy or formal adjudication',
        'passed': all(checks.values()), 'checks': checks, 'actual_frames': count, 'actual_final_time_s': previous,
        'fixed_vertex_count': len(fixed), 'position_constraint_dofs': len(fixed)*3, 'max_fixed_drift_m': max_drift,
        'max_initial_geometry_error_m': initial_error, 'total_mass_kg': mass,
        'gravity_y_min_max': [min_gravity,max_gravity], 'probe_downward_excursion_m': probe_down,
        'final_downward_excursion_m': full_down, 'samples': samples}


def run(predecessor, root, repository, build):
    predecessor, root = Path(predecessor).absolute(), Path(root).absolute()
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected engineering test root required')
    prior = load(predecessor/'result.json')
    instance = load(predecessor/'frozen_instance.json')
    production = Path(prior['production_root'])
    if len(instance['assets']) != 1:
        raise ValueError('single public S01 cloth required')
    asset = instance['assets'][0]
    path = production/asset['path']
    briefing = mesh_briefing(path, asset['sha256'], asset['format_profile'], 'm', 'world')
    config = material()
    config.update(schema='cipc-world-shell-regions-v1', objects=[{'object_id': 'cloth', 'path': str(path),
        'sha256': asset['sha256'], 'representation': 'cloth', 'mode': 'dynamic_constraint',
        'constraint_box': {'minimum': [0,0,0], 'maximum': [0,1,1], 'coordinate_space': 'native_normalized_component_bounds'}}])
    root.mkdir(parents=True)
    run_id = root.name
    authority = {'evidence_level': 'owner_authored_native_integration_test', 'model_calls': 0,
        'agent_closed_loop_success': False, 'formal_ready': False, 'pilot_result_unchanged': str(predecessor/'result.json'),
        'pilot_result_sha256': file_digest(predecessor/'result.json'),
        'pre_run_reference': str(predecessor/'frozen_instance.json'), 'reference_sha256': file_digest(predecessor/'frozen_instance.json'),
        'asset_origin': 'fixture reused from failed pilot production, not a new end-to-end trial',
        'code': {str(p.relative_to(ROOT)): file_digest(p) for p in (Path(__file__).resolve(), ROOT/'clothbenchagent/cipc_shell_driver.py', ROOT/'clothbenchagent/native_cipc.py')},
        'limits': {'steps': 30, 'timeout_seconds': 300, 'address_space_bytes': 8*1024**3}}
    immutable_json(root/'authority.json', authority)
    immutable_json(root/'config.json', config)
    immutable_json(root/'public_asset_briefing.json', briefing)
    env = dict(os.environ, CBA_RUN_ID=run_id, CBA_STAGE='formal', CBA_OUTPUT_DIR=str(root/'execution'), PYTHONPATH=str(ROOT))
    command = ['/home/gts/anaconda3/envs/IPC/bin/python3.10', '-B', '-m', 'clothbenchagent.cipc_shell_driver',
               '--config', str(root/'config.json'), '--repository', str(Path(repository).absolute()), '--build-directory', str(Path(build).absolute())]
    started = time.monotonic()
    with (root/'stdout.txt').open('xb') as out, (root/'stderr.txt').open('xb') as err:
        try:
            child = subprocess.run(command, cwd=str(ROOT), env=env, stdout=out, stderr=err, timeout=300)
            execution = {'argv': command, 'exit_code': child.returncode, 'timeout': False}
        except subprocess.TimeoutExpired:
            execution = {'argv': command, 'exit_code': None, 'timeout': True}
    execution['wall_seconds'] = time.monotonic()-started
    immutable_json(root/'process.json', execution)
    result = {'status': 'ERROR', 'agent_closed_loop_success': False, 'formal_ready': False}
    if execution['exit_code'] == 0:
        try:
            with (root/'execution/observations/observations.jsonl').open() as stream:
                metrics = measure(stream, instance, run_id, asset['sha256'])
            result.update(status='PASS' if metrics['passed'] else 'FAIL', measurements=metrics)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            result['error'] = type(exc).__name__+': '+str(exc)
    result['artifacts'] = {str(p.relative_to(root)): file_digest(p) for p in sorted(root.rglob('*')) if p.is_file()}
    immutable_json(root/'result.json', result)
    print(json.dumps({k:v for k,v in result.items() if k != 'artifacts'}), flush=True)
    return 0 if result['status'] == 'PASS' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('predecessor', 'root', 'repository', 'build-directory'):
        parser.add_argument('--'+key, required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if not args.execute: parser.error('--execute required for owner-authored native integration test')
    return run(args.predecessor, args.root, args.repository, args.build_directory)


if __name__ == '__main__':
    sys.exit(main())
