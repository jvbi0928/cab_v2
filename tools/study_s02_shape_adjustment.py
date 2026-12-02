"""Independent S02 shape trials; keep prior results and frozen physics intact.

Tolerance-only trials preserve the exact rest mesh. An optional, explicitly
declared sub-2mm rest/initial imperfection is a separate sensitivity experiment,
never an image edit or an unrecorded replacement of the planar task.
"""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads, confined
from tools.study_s02_fine_retry import contract, measure as native_measure


def imperfection(vertices, amplitude_m):
    if not math.isfinite(amplitude_m) or not 0 <= amplitude_m <= .002:
        raise ValueError('Declared initial/rest imperfection must be in [0, 2] mm')
    result = copy.deepcopy(vertices)
    # Smooth, reproducible, symmetric, zero at both supports and every edge.
    # The original plane has a tiny roundoff tilt; add to, never flatten, its z.
    for i, point in enumerate(result):
        u = (i % 81) / 80.
        v = (i // 81) / 80.
        point[2] += amplitude_m * math.sin(2 * math.pi * u) * math.sin(math.pi * v)
    return result


def input_audit(plan):
    for path, sha in plan['source_hashes'].items():
        if file_digest(path) != sha:
            raise ValueError('Trial implementation changed after freeze: ' + path)
    for item in plan['bound_files']:
        if file_digest(item['path']) != item['sha256']:
            raise ValueError('Bound predecessor or native implementation changed')
    root = Path(plan['root'])
    config = load(root / 'config.json')
    if digest(config) != plan['case']['config_sha256']:
        raise ValueError('Trial configuration changed')
    if file_digest(config['objects'][0]['path']) != config['objects'][0]['sha256']:
        raise ValueError('Trial mesh changed')


def freeze(root, previous, tolerance, amplitude_mm, wall_seconds):
    root, previous = Path(root).absolute(), Path(previous).absolute()
    root.relative_to(ROOT)
    if root.exists() or any(p.is_symlink() for p in (root,) + tuple(root.parents)):
        raise ValueError('New nonredirected trial directory required')
    if not math.isfinite(tolerance) or not 1e-6 <= tolerance <= 1e-3:
        raise ValueError('Bounded Newton tolerance required')
    if not 60 <= wall_seconds <= 3600:
        raise ValueError('Bounded native trial wall time required')
    prior = load(previous / 'plan.json')
    result = load(previous / 'result.json')
    if prior['schema'] != 's02-fine-native-dbc-retry-v1' or result['status'] != 'PASS':
        raise ValueError('Use the retained S02 80x80 predecessor')
    if result['plan_sha256'] != file_digest(previous / 'plan.json'):
        raise ValueError('Predecessor plan changed')
    for name, sha in result['artifacts'].items():
        if file_digest(confined(previous, name)) != sha:
            raise ValueError('Predecessor artifact changed: ' + name)
    config = copy.deepcopy(load(previous / 'config.json'))
    mesh = read_mesh(config['objects'][0]['path'], 'obj-tri-v1')
    if len(mesh['vertices']) != 6561 or len(mesh['faces']) != 12800:
        raise ValueError('Exact 80x80 predecessor topology required')
    points = imperfection(mesh['vertices'], amplitude_mm / 1000.)
    root.mkdir(parents=True)
    destination = root / 'cloth.obj'
    if amplitude_mm == 0:
        with destination.open('xb') as stream:
            stream.write(Path(config['objects'][0]['path']).read_bytes())
    else:
        with destination.open('x') as stream:
            for point in points:
                stream.write('v ' + ' '.join(format(x, '.17g') for x in point) + '\n')
            for face in mesh['faces']:
                stream.write('f ' + ' '.join(str(i + 1) for i in face) + '\n')
    config['objects'][0].update(path=str(destination), sha256=file_digest(destination))
    actual = read_mesh(destination, 'obj-tri-v1')
    if selected_regions(actual['vertices'], config['objects'][0]['constraint_boxes']) != [[0], [80]]:
        raise ValueError('Trial must retain exactly two original corner material nodes')
    case = copy.deepcopy(prior['case'])
    case.update(id=root.name, config_sha256=digest(config))
    immutable_json(root / 'config.json', config)
    sources = [Path(__file__).resolve(), ROOT / 'tools/study_s02_fine_retry.py', ROOT / 'tools/gallery_motion_audit.py',
               ROOT / 'tools/study_cipc_materials.py', ROOT / 'clothbenchagent/cipc_shell_driver.py',
               ROOT / 'clothbenchagent/cipc_target_motion.py', ROOT / 'clothbenchagent/native_cipc.py']
    binary = list(Path(prior['build']).glob('JGSL*.so'))
    if len(binary) != 1:
        raise ValueError('One retained native binary required')
    bound = [previous / 'plan.json', previous / 'result.json', previous / 'config.json',
             previous / 'metrics.json', Path(mesh['path']) if 'path' in mesh else Path(load(previous / 'config.json')['objects'][0]['path'])] + binary
    for name in ('Library/FEM/Shell/IMPLICIT_EULER.h', 'Python/Drivers/FEMDiscreteShellBase.py'):
        bound.append(Path(prior['repository']) / name)
    plan = {'schema': 's02-shape-adjustment-v1', 'root': str(root), 'previous': str(previous),
            'repository': prior['repository'], 'build': prior['build'], 'python': prior['python'],
            'case': case, 'acceptance': contract(case), 'newton_tolerance': tolerance,
            'initial_rest_imperfection_mm': amplitude_mm,
            'scope': 'Same material, gravity, two pins, motion, dt and duration. Tolerance and explicitly declared rest/initial imperfection only. Not material calibration.',
            'limits': {'address_space_bytes': 8 * 1024**3, 'output_bytes': 1024**3,
                       'disk_reserve_bytes': 768 * 1024**2, 'seconds_per_case': wall_seconds},
            'source_hashes': {str(p): file_digest(p) for p in sources},
            'bound_files': [{'path': str(p), 'sha256': file_digest(p)} for p in bound],
            'model_calls': 0, 'formal_ready': False, 'agent_closed_loop_success': False}
    for p in sources:
        target = root / 'implementation_snapshot' / p.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(p.read_bytes())
    immutable_json(root / 'plan.json', plan)
    input_audit(plan)
    return plan


def shape_measure(root, write=False):
    import numpy as np
    root = Path(root)
    plan = load(root / 'plan.json')
    input_audit(plan)
    child = load(root / 'execution/child_result.json')
    if child['newton_tolerance'] != plan['newton_tolerance'] or child['completed_steps'] != 200:
        raise ValueError('Native tolerance or full duration differs from declared trial')
    measured = native_measure(root, write=write)
    config = load(root / 'config.json')
    rest = np.asarray(read_mesh(config['objects'][0]['path'], 'obj-tri-v1')['vertices'])
    middle = 40
    interior = (abs(rest[:, 0]) < .35) & (rest[:, 1] > .65) & (rest[:, 1] < 1.35)
    history = []
    with (root / 'execution/observations/observations.jsonl').open() as stream:
        for step, line in enumerate(stream):
            row = loads(line)
            snap = row['native_snapshot']
            if step and snap['step']['tolerance'] != plan['newton_tolerance']:
                raise ValueError('Observed Newton tolerance differs')
            p = np.asarray([n['position'] for n in snap['nodes']])
            mass = np.asarray([n['mass'] for n in snap['nodes']])
            history.append({'step': step, 'time_s': row['time'],
                'top_center_drop_m': float(rest[middle, 1] - p[middle, 1]),
                'com_drop_m': float(np.sum(mass * (rest[:, 1] - p[:, 1])) / sum(mass)),
                'interior_z_span_m': float(np.ptp(p[interior, 2])),
                'global_z_span_m': float(np.ptp(p[:, 2]))})
    result = {'native_checks': measured['status'], 'shape_quality': 'REVIEW_REQUIRED',
              'scope': 'Shape diagnostics, not a calibrated wrinkle target or proof of equilibrium.',
              'newton_tolerance': plan['newton_tolerance'],
              'initial_rest_imperfection_mm': plan['initial_rest_imperfection_mm'],
              'history': history, 'final': history[-1]}
    if write:
        immutable_json(root / 'shape_diagnostics.json', result)
    elif load(root / 'shape_diagnostics.json') != result:
        raise ValueError('Shape remeasurement differs')
    return result


def child(root):
    from clothbenchagent.cipc_shell_driver import run
    root = Path(root)
    plan = load(root / 'plan.json')
    input_audit(plan)
    limits = plan['limits']
    resource.setrlimit(resource.RLIMIT_AS, (limits['address_space_bytes'],) * 2)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limits['output_bytes'],) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    run(load(root / 'config.json'), plan['repository'], plan['build'], root / 'execution', 200,
        development_motion=plan['case']['motion'], development_newton_tolerance=plan['newton_tolerance'],
        development_output_bytes=limits['output_bytes'])


def execute(plan):
    root = Path(plan['root'])
    input_audit(plan)
    limits = plan['limits']
    stats = os.statvfs(str(ROOT))
    if stats.f_bavail * stats.f_frsize < limits['output_bytes'] + limits['disk_reserve_bytes']:
        raise ValueError('Insufficient disk reserve for bounded trial')
    result = {'status': 'ERROR', 'candidate_id': 'S02', 'plan_sha256': file_digest(root / 'plan.json'),
              'model_calls': 0, 'formal_ready': False, 'agent_closed_loop_success': False}
    env = dict(os.environ, CBA_RUN_ID=plan['case']['id'], CBA_STAGE='material_study', PYTHONPATH=str(ROOT),
               OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
    start = time.monotonic()
    with (root / 'stdout.txt').open('xb') as out, (root / 'stderr.txt').open('xb') as err:
        try:
            proc = subprocess.run([plan['python'], '-B', str(Path(__file__).resolve()), '--root', str(root), '--child'],
                                  cwd=str(ROOT), env=env, stdout=out, stderr=err, timeout=limits['seconds_per_case'])
            result['returncode'] = proc.returncode
            if proc.returncode == 0:
                measured = shape_measure(root, True)
                result.update(status=measured['native_checks'], shape_quality=measured['shape_quality'], final_shape=measured['final'])
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
            result['error'] = type(exc).__name__ + ': ' + str(exc)
    input_audit(plan)
    result['wall_seconds_including_measurement'] = time.monotonic() - start
    result['artifacts'] = {p.relative_to(root).as_posix(): file_digest(p) for p in sorted(root.rglob('*')) if p.is_file()}
    immutable_json(root / 'result.json', result)
    print(json.dumps({k: v for k, v in result.items() if k != 'artifacts'}), flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--previous')
    parser.add_argument('--tolerance', type=float, default=1e-4)
    parser.add_argument('--imperfection-mm', type=float, default=0.)
    parser.add_argument('--wall-seconds', type=int, default=1200)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--audit', action='store_true')
    args = parser.parse_args()
    if args.child:
        child(args.root)
    elif args.audit:
        checked = shape_measure(args.root)
        print(json.dumps({'status': checked['native_checks'], 'final': checked['final']}))
    elif args.execute and args.previous:
        sys.exit(0 if execute(freeze(args.root, args.previous, args.tolerance, args.imperfection_mm, args.wall_seconds))['status'] == 'PASS' else 1)
    else:
        parser.error('Explicit execute, child or audit operation required')
