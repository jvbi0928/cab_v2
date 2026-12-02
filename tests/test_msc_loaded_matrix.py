"""Retained new native loads, not new dynamics or a model benchmark."""
import os
from pathlib import Path
import pytest

from clothbenchagent.contracts.strict_io import load, confined
from clothbenchagent.contracts.scene_package import digest, file_digest


@pytest.mark.skipif(not os.environ.get('CBA_LOADED_MATRIX_ROOT'), reason='actual loaded-only matrix evidence required')
@pytest.mark.parametrize('case', ['nominal', 'center_within_tolerance', 'center_outside_tolerance', 'wrong_gravity', 'wrong_friction', 'extra_fixed_ball'])
def test_real_loaded_matrix_preserves_tolerance_and_detects_native_faults(case):
    root = Path(os.environ['CBA_LOADED_MATRIX_ROOT']).absolute()
    report, protocol = load(root/'report.json'), load(root/'protocol.json')
    assert report['status'] == 'PASS'
    assert report['protocol_sha256'] == file_digest(root/'protocol.json')
    row = report['cases'][case]
    assert row == load(root/case/'result.json')
    checks = load(root/case/'session/checks/000-loaded/check_results.json')
    assert digest(checks) == row['report_digest']
    assert checks['summary']['stage_pass'] == protocol['definitions'][case]['pass']
    target = protocol['definitions'][case]['fail_check']
    if target:
        assert next(c for c in checks['checks'] if c['check_id'] == target)['status'] == 'FAIL'
    execution = load(row['raw_execution_record'])
    assert execution['stage'] == 'loaded' and execution['returncode'] == 0 and execution['inputs_unchanged']
    assert execution['instance_digest'] == protocol['instance_digest'] == row['instance_digest']
    for name, meta in execution['artifacts'].items():
        assert file_digest(confined(execution['output_dir'], name)) == meta['sha256']
    child = load(Path(execution['output_dir'])/'child_result.json')
    assert child['completed_steps'] == row['actual_steps'] == 0
    assert child['actual_time'] == row['actual_time'] == 0
    assert row['native_loads'] == 1 and row['model_calls'] == row['repair_attempts'] == 0
    assert load(root/case/'session/run_card.json')['status'] != 'ACCEPTED'
