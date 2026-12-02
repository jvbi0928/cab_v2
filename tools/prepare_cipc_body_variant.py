"""Create an explicit body-component variant and matching native motion poses."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from clothbenchagent.cipc_body_variant import create, verify


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('repository', 'body', 'expected-body-sha256', 'output'):
        p.add_argument('--'+key, required=True)
    p.add_argument('--remove-component-seed', type=int, action='append', required=True)
    p.add_argument('--sequence', choices=['Kick', 'Rumba_Dancing'], action='append', required=True)
    p.add_argument('--frames', type=int, default=80)
    a = p.parse_args()
    r = create(a.repository, a.body, a.expected_body_sha256, a.remove_component_seed, a.sequence, a.frames, a.output)
    for sequence in a.sequence:
        verify(Path(a.output)/'body_motion_bundle.json', Path(a.output)/'body.obj', sequence, a.frames, a.repository)
    print(json.dumps(dict(bundle=str(Path(a.output)/'body_motion_bundle.json'),vertices=r['vertices'],
        triangles=r['triangles'],removed_vertices=r['source_vertices']-r['vertices'],
        sequences={k:len(v) for k,v in r['sequences'].items()},simulated=False,motion_retargeted=False)))
