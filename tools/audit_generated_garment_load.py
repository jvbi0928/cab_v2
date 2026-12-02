"""Independently compare a generated OBJ with actual C-IPC initial native arrays.

This deliberately does not use asset_formats.read_mesh or the observer's row
normalizer for expected values. It is a loader test, not garment dynamics or a
claim that C-IPC uses the paper UV metric as its constitutive rest metric.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads


def audit(root):
    root = Path(root).resolve()
    execution = load(root/'execution.json')
    if execution['returncode'] != 0 or execution['timed_out']:
        raise ValueError('completed native loader execution required')
    config = load(root/'config.json')
    raw_path = root/'observations/observations.jsonl'
    for path in (root/'config.json', raw_path):
        if file_digest(path) != execution['artifacts'][path.relative_to(root).as_posix()]:
            raise ValueError('archived probe inputs or native arrays changed')
    with raw_path.open() as stream:
        raw = loads(stream.readline())
        if stream.readline():
            raise ValueError('this audit requires exactly one initial snapshot, not a simulated deformation')
    source = Path(config['assets']['layer'])
    vertices, triangles = [], []
    for line in source.read_text().splitlines():
        fields = line.split()
        if fields and fields[0] == 'v':
            if len(fields) != 4:
                raise ValueError('known generated OBJ XYZ profile required')
            vertices.append([float(x) for x in fields[1:]])
        elif fields and fields[0] == 'f':
            if len(fields) != 4:
                raise ValueError('known triangulated OBJ required')
            triangles.append([int(x.split('/')[0])-1 for x in fields[1:]])
    component = next(c for c in raw['components'] if c['object_id'] == 'shell:1')
    start, elem_start, end, elem_end = component['range']
    nodes = raw['native_snapshot']['nodes'][start:end]
    actual_triangles = raw['native_snapshot']['triangles'][elem_start:elem_end]
    shift = config['free_layer_translations'][0]
    expected = [[x+s for x, s in zip(v, shift)] for v in vertices]
    checks = {
        'loaded_initial_time': raw['time'] == 0,
        'asset_hash': component['asset_sha256'] == file_digest(source),
        'vertex_count': len(nodes) == len(vertices),
        'continuous_native_ids': [n['id'] for n in nodes] == list(range(start, end)),
        'element_count': len(actual_triangles) == len(triangles),
        'world_positions': len(nodes) == len(expected) and all(abs(x-y) <= 1e-12
            for n, v in zip(nodes, expected) for x, y in zip(n['position'], v)),
        'connectivity_winding': actual_triangles == [[elem_start+i]+[start+j for j in f] for i, f in enumerate(triangles)],
        'zero_initial_velocity': all(n['velocity'] == [0,0,0] for n in nodes),
        'no_unintended_garment_DBC': not any(start <= c[1] < end for c in raw['native_snapshot']['constraints']),
    }
    return {'schema_version': 'generated-garment-native-load-audit-v1',
        'status': 'PASS' if all(checks.values()) else 'FAIL', 'checks': checks,
        'source_sha256': file_digest(source), 'raw_sha256': file_digest(raw_path),
        'audit_code_sha256': file_digest(__file__), 'vertex_count': len(vertices), 'triangle_count': len(triangles),
        'scope': 'Actual initial native XYZ/connectivity/component/velocity/DBC only. '
                 'Paper UV constitutive use and subsequent garment simulation NOT established.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    report = audit(args.probe)
    immutable_json(args.output, report)
    print(json.dumps(report))
    return 0 if report['status'] == 'PASS' else 2


if __name__ == '__main__':
    sys.exit(main())
