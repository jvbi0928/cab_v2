"""Historical v1 study evidence, including failures, must stay honestly labelled.

These opt-in checks audit stored real runs; they do not invoke a model or solver.
Future fixes must not rewrite this study to manufacture successful repairs.
"""
import os
from pathlib import Path
import pytest

from clothbenchagent.contracts.strict_io import load
from tools.report_msc_reliability import audit


@pytest.mark.skipif(not os.environ.get('CBA_RELIABILITY_V1_ROOT'),reason='explicit completed real reliability study v1 required')
def test_historical_study_preserves_failure_and_zero_model_invocations():
    root=Path(os.environ['CBA_RELIABILITY_V1_ROOT']).resolve()
    report=audit(root)
    assert report==load(root/'study_report.json')
    assert report['baseline_unchanged']
    assert (report['fresh_successes'],report['fresh_trials'])==(1,2)
    assert (report['faults_detected'],report['faults_repaired'],report['fault_trials'])==(3,0,3)
    for name in ('repair_01','repair_02','repair_03'):
        case=report['cases'][name]
        assert case['detection_succeeded'] and not case['real_model_repair_succeeded']
        assert not case['model_invoked'] and case['repair_outcome']=='BLOCKED_BEFORE_MODEL'
        assert case['agent_calls']==case['repair_attempts']==case['tokens']['total_tokens']==0
    usage=report['token_accounting']
    assert usage['complete'] and usage['total_tokens']==usage['input_tokens']+usage['output_tokens']
    assert usage['total_tokens']==sum(c['tokens']['total_tokens'] for c in report['cases'].values())
    assert len(report['cases']['fresh_01']['tokens']['calls'])==3
    assert len(report['cases']['fresh_02']['tokens']['calls'])==2
