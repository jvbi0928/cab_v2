"""Use the frozen bright renderer for separately audited S02 shape trials."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads, confined
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools import render_gallery_bright as renderer
from tools.render_cipc_gallery import surface_groups, clamp_geometry


def freeze(collection, study, base):
    collection, study, base = Path(collection).absolute(), Path(study).absolute(), Path(base).absolute()
    collection.relative_to(ROOT)
    if collection.exists() or any(p.is_symlink() for p in (collection,) + tuple(collection.parents)):
        raise ValueError('New nonredirected presentation collection required')
    result = load(study / 'result.json')
    native_plan = load(study / 'plan.json')
    if native_plan['schema'] != 's02-shape-adjustment-v1' or result['status'] != 'PASS':
        raise ValueError('Complete checked shape trial required')
    plan = copy.deepcopy(renderer.check_collection(base))
    entry = next(e for e in plan['entries'] if e['candidate_id'] == 'S02')
    entry.update(adapter='s02_shape_adjustment', study=str(study), native_plan_sha256=file_digest(study / 'plan.json'))
    entry.pop('case', None)
    entry.pop('static_case', None)
    for path in (Path(__file__).resolve(), ROOT / 'tools/study_s02_shape_adjustment.py', ROOT / 'tools/study_s02_fine_retry.py'):
        plan['source_hashes'][str(path)] = file_digest(path)
    plan['edition_scope'] = 'S02 shape sensitivity trial only. Tolerance and initial/rest imperfection explicitly recorded; original atlas unchanged.'
    plan['trial_settings'] = {k: native_plan[k] for k in ('newton_tolerance', 'initial_rest_imperfection_mm')}
    collection.mkdir(parents=True)
    immutable_json(collection / 'collection_plan.json', plan)
    for path, sha in plan['source_hashes'].items():
        if file_digest(path) != sha:
            raise ValueError('Frozen render implementation changed')
        target = collection / 'implementation_snapshot' / Path(path).relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(Path(path).read_bytes())


def trial_native(entry, static=False):
    if static or entry['candidate_id'] != 'S02' or entry['adapter'] != 's02_shape_adjustment':
        raise ValueError('Explicit S02 shape trial adapter required')
    root = Path(entry['study'])
    plan, result = load(root / 'plan.json'), load(root / 'result.json')
    if (plan['schema'] != 's02-shape-adjustment-v1' or result['status'] != 'PASS'
            or result['plan_sha256'] != entry['native_plan_sha256']
            or file_digest(root / 'plan.json') != entry['native_plan_sha256']):
        raise ValueError('Trial result or identity changed')
    for name, sha in result['artifacts'].items():
        if file_digest(confined(root, name)) != sha:
            raise ValueError('Trial artifact changed')
    started = time.monotonic()
    audit = subprocess.run(['/home/gts/anaconda3/bin/python3', '-B', str(ROOT / 'tools/study_s02_shape_adjustment.py'),
                            '--root', str(root), '--audit'], cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=900)
    if audit.returncode or loads(audit.stdout)['status'] != 'PASS':
        raise ValueError('Independent native shape remeasurement failed: ' + audit.stderr[-1500:])
    raw = root / 'execution/observations/observations.jsonl'
    frames, overlays = [], []
    previous, sequence = None, 0
    with raw.open() as stream:
        for step, line in enumerate(stream):
            row = loads(line)
            if row['run_id'] != plan['case']['id'] or abs(row['time'] - step * .01) > 1e-12:
                raise ValueError('Native identity or time mismatch')
            sequence = validate_snapshot_clock(row['native_snapshot']['step'], row['time'], previous, sequence)
            previous = row['time']
            frames.append((step, row['time'], surface_groups(row)))
            overlays.append(clamp_geometry(row))
    if len(frames) != 201:
        raise ValueError('Incomplete trial trajectory')
    return frames, {'source': str(raw), 'source_sha256': file_digest(raw), 'study_root': str(root),
        'plan_sha256': file_digest(root / 'plan.json'), 'result_path': str(root / 'result.json'),
        'result_sha256': file_digest(root / 'result.json'), 'native_clamp_overlays': overlays,
        'object_display_colors': {'cloth': [.045, .35, .48, 1]},
        'trial_settings': {k: plan[k] for k in ('newton_tolerance', 'initial_rest_imperfection_mm')},
        'independent_remeasurement': {'status': 'PASS', 'wall_seconds': time.monotonic() - started},
        'spec': {'candidate_id': 'S02', 'name': entry['name'], 'segments': 80, 'steps': 200, 'duration': 2.,
                 'objects': [{'object_id': 'cloth', 'kind': 'cloth', 'shape': 'rectangle'}]}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection', required=True)
    parser.add_argument('--study')
    parser.add_argument('--base')
    parser.add_argument('--freeze', action='store_true')
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:])
    if args.freeze:
        freeze(args.collection, args.study, args.base)
    else:
        renderer.load_native = trial_native
        renderer.render(args.collection, 'S02')
