"""Retained actual native load recovery; no new dynamic/model inference claim."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load, confined
from clothbenchagent.contracts.scene_package import digest, file_digest


@pytest.mark.skipif(not os.environ.get('CBA_MSC_RECOVERY_ROOT'), reason='actual native recovery evidence required')
def test_actual_native_receipt_recovery_has_one_load_and_no_dynamics():
    root = Path(os.environ['CBA_MSC_RECOVERY_ROOT'])
    report = load(root/'report.json')
    assert report['status'] == 'PASS'
    assert report['protocol_sha256'] == file_digest(root/'protocol.json')
    assert report['native_launches'] == 1 and report['dynamic_steps'] == report['extra_model_api_calls'] == 0
    execution = report['execution']
    assert execution['stage'] == 'loaded' and execution['returncode'] == 0
    for name, entry in execution['artifacts'].items():
        assert file_digest(confined(execution['output_dir'], name)) == entry['sha256']
    child = load(Path(execution['output_dir'])/'child_result.json')
    assert child['completed_steps'] == 0 and child['actual_time'] == 0
    assert len(list((root/'session/executions').iterdir())) == 1
    events = [load(p) for p in sorted((root/'session/events').glob('*.json'))]
    assert sum(e['event'] == 'execution_started' for e in events) == 1
    assert sum(e['event'] == 'execution_reconciled' for e in events) == 1
    checks = load(root/'session/checks/000-loaded/check_results.json')
    assert checks['summary']['stage_pass'] and digest(checks) == report['report_digest']
    assert report['total_budget']['totals']['solver_runs'] == 1
    row = report['total_budget']['work'][0]
    assert row['charged']['active_seconds'] == row['reserved']['active_seconds']
    assert row['status'] == 'COMPLETE'
    assert load(root/'session/run_card.json')['status'] == 'UNAVAILABLE'
