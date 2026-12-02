"""Read-only checks of new native evidence; never start models or solvers."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load,confined
from clothbenchagent.contracts.scene_package import file_digest,digest


def check_artifacts(scene):
    records=[]
    for path in sorted((scene/'execution_records').glob('*.json')):
        record=load(path)
        for name,metadata in record['artifacts'].items():
            assert file_digest(confined(record['output_dir'],name))==metadata['sha256']
        assert record['inputs_unchanged']
        records.append(record)
    return records


@pytest.mark.skipif(not os.environ.get('CBA_COMPLETION_BOUNDARY_ROOT'),reason='new actual boundary matrix opt-in')
def test_actual_boundary_matrix_and_two_normal_full_windows():
    root=Path(os.environ['CBA_COMPLETION_BOUNDARY_ROOT']).resolve()
    report,protocol=load(root/'report.json'),load(root/'protocol.json')
    assert report['status']=='PASS' and report['protocol_sha256']==file_digest(root/'protocol.json')
    assert set(report['cases'])==set(protocol['definitions']) and len(report['cases'])==9
    for name,row in report['cases'].items():
        assert row==load(root/name/'result.json') and row['expectation_met'] and row['model_calls']==0
        scene=root/name/'session'
        loaded=load(scene/'checks/000-loaded/check_results.json')
        assert digest(loaded)==row['loaded_report_digest']
        records=check_artifacts(scene)
        if row['expected'].get('full'):
            assert row['status']=='ACCEPTED' and len(records)==3
            formal=next(e for e in records if e['stage']=='formal')
            child=load(Path(formal['output_dir'])/'child_result.json')
            assert child['completed_steps']==60 and abs(child['actual_time']-1.2)<1e-9
        else:
            assert row['status']!='ACCEPTED' and len(records)==1
            if row['expected'].get('check'):
                assert row['expected']['check'] in row['failed_checks']
            if row['expected'].get('missing_evidence'): assert row['failed_checks']==[]


@pytest.mark.skipif(not os.environ.get('CBA_COMPLETION_RECOVERY_ROOT'),reason='new actual formal recovery opt-in')
def test_actual_formal_receipt_resume_does_not_repeat_solver_or_model():
    root=Path(os.environ['CBA_COMPLETION_RECOVERY_ROOT']).resolve()
    report=load(root/'report.json')
    assert report['status']=='PASS' and report['baseline_unchanged']
    assert report['native_launches']==report['total_budget']['totals']['solver_runs']==3
    assert report['formal_steps']==60 and report['model_calls']==0
    assert report['result']['status']=='ACCEPTED'
    assert report['protocol_sha256']==file_digest(root/'protocol.json')
    records=check_artifacts(root/'session')
    assert sorted(e['stage'] for e in records)==['formal','loaded','probe']
