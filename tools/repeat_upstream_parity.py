"""Repeat an existing installation control without changing its physics.

This is maintenance evidence, not an autonomous scene or automatic admission.
The original control is read-only; new executions and comparisons are retained.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.cipc_solver_policy import require_runtime
from validate_upstream_observer import compare_exports


def run(control, output, repeats):
    control = Path(control).resolve()
    output = Path(output).absolute()
    if output != output.resolve() or output.exists() or repeats not in range(1, 5):
        raise ValueError('fresh canonical output and one to four repeats required')
    cfg = load(control/'config.json')
    runtime = require_runtime(cfg['repository'], cfg['build'])
    if runtime['binary_sha256'] != cfg['binary_sha256']:
        raise ValueError('control binary identity differs')
    original = {str(p): file_digest(p) for p in control.rglob('*') if p.is_file()}
    for field in ('cloth', 'solid'):
        if Path(cfg[field]).is_file():
            original[cfg[field]] = file_digest(cfg[field])
    output.mkdir()
    immutable_json(output/'plan.json', dict(control=str(control), repeats=repeats,
        sources=original, configuration=cfg, validator_sha256=file_digest(ROOT/'tools/validate_upstream_observer.py'),
        scope='External installation repeatability diagnosis; no admission or target evidence'))
    rows = []
    env = dict(os.environ, OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
    for index in range(repeats):
        folder = output/('repeat_%02d' % index)
        folder.mkdir()
        revised = dict(cfg, output=str(folder))
        immutable_json(folder/'config.json', revised)
        started = time.monotonic()
        with (folder/'stdout.txt').open('x') as log:
            proc = subprocess.run([runtime['python'], '-B', str(ROOT/'tools/validate_upstream_observer.py'),
                '--child', str(folder/'config.json')], cwd=str(folder), env=env,
                stdout=log, stderr=subprocess.STDOUT, timeout=900)
        row = dict(index=index, returncode=proc.returncode, seconds=time.monotonic()-started)
        if proc.returncode == 0:
            row['terminal'] = load(folder/'terminal.json')
            row['same_terminal'] = row['terminal'] == load(control/'terminal.json')
            try:
                row['comparison'] = compare_exports(control/'output/parity', folder/'output/parity')
            except ValueError as exc:
                row['comparison_error'] = str(exc)
        rows.append(row)
        immutable_json(folder/'comparison.json', row)
        print(json.dumps(row), flush=True)
    if any(file_digest(p) != sha for p, sha in original.items()):
        raise ValueError('original evidence changed during repetition')
    result = dict(scope='Installation repeatability only; never automatic admission',
        original_unchanged=True, binary_sha256=cfg['binary_sha256'], runs=rows)
    immutable_json(output/'report.json', result)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--control', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--repeats', type=int, default=2)
    a = p.parse_args()
    run(a.control, a.output, a.repeats)
