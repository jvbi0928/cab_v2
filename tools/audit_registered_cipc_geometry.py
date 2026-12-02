"""Independent known-coordinate audit for the tiny registry development scene.

The expected vertices/connectivity are authored here, not reconstructed by the
reader being tested. This authorizes ONLY this tiny asset/layout test scope.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads


def audit(session_root):
    session = Path(session_root).resolve()
    records = [load(path) for path in sorted((session/'execution_records').glob('*.json'))]
    loaded = [record for record in records if record['stage'] == 'loaded']
    if len(loaded) != 1 or loaded[0]['returncode'] != 0 or loaded[0]['timed_out']:
        raise ValueError('one completed native loaded execution required')
    record = loaded[0]
    raw_path = Path(record['output_dir'])/'native/observations.jsonl'
    if file_digest(raw_path) != record['artifacts']['native/observations.jsonl']['sha256']:
        raise ValueError('raw snapshot hash changed')
    with raw_path.open() as stream:
        raw = loads(stream.readline())
    if raw['run_id'] != record['run_id'] or raw['time'] != 0:
        raise ValueError('wrong initial snapshot identity/time')
    state = raw['native_snapshot']
    floor = [[-1., 0., -1.], [-1., 0., 1.], [1., 0., 1.], [1., 0., -1.]]
    expected = floor + [[x, 3., z] for x, _, z in floor] + [
        [-.05, .005, -.05], [.05, .005, -.05], [0., .005, .05], [0., .1+.005, 0.]]
    checks = {
        'exact_native_node_ids': [row['id'] for row in state['nodes']] == list(range(12)),
        'exact_native_world_positions': [row['position'] for row in state['nodes']] == expected,
        # Native ABI prefixes each connectivity row with its element ID.
        'shell_connectivity_and_winding': state['triangles'] == [[0, 0, 1, 2], [1, 0, 2, 3], [2, 4, 5, 6], [3, 4, 6, 7]],
        'tet_connectivity_and_winding': state['tetrahedra'] == [[0, 8, 10, 9, 11]],
        'component_ranges': [row['range'] for row in raw['components']] == [[0, 0, 4, 2], [4, 2, 8, 4], [8, 0, 12, 1]],
        'all_initial_velocities_zero': all(row['velocity'] == [0, 0, 0] for row in state['nodes']),
    }
    return {'schema_version': 'known-asset-native-audit-v1', 'status': 'PASS' if all(checks.values()) else 'FAIL',
        'scope': 'Exact four-vertex shell and single tetrahedron at the authored 0/3/.005 translations only; not general loader support.',
        'checks': checks, 'run_id': record['run_id'], 'candidate_digest': record['candidate_digest'],
        'raw_sha256': file_digest(raw_path), 'audit_code_sha256': file_digest(__file__),
        'component_asset_hashes': {row['object_id']: row['asset_sha256'] for row in raw['components']}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = audit(args.session)
    immutable_json(args.output, result)
    print(json.dumps(result))
    return 0 if result['status'] == 'PASS' else 2


if __name__ == '__main__':
    sys.exit(main())
