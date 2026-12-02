"""Independent read-only checks of the separate real translation repair pilot."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest
from tools.report_msc_reliability import token_usage
from tools.msc_completion_study import treatment_evidence
from .test_msc_completion_evidence import check_artifacts


@pytest.mark.skipif(not os.environ.get('CBA_TRANSLATION_EXTENSION_ROOT'),reason='separate actual translation pilot opt-in')
def test_actual_translation_repair_keeps_original_model_and_native_evidence():
    root=Path(os.environ['CBA_TRANSLATION_EXTENSION_ROOT']).resolve()
    report,protocol=load(root/'report.json'),load(root/'protocol.json')
    assert set(report['cases'])=={'on','off'} and len(protocol['allowed_fields'])==21
    assert protocol['checks_changed'] is False
    assert protocol['capability_authorship']==report['capability_authorship']
    assert file_digest(Path(__file__).resolve().parents[1]/'tools/msc_translation_extension.py')==protocol['code_sha256']
    assert load(root/'arm_on/initial_config.json')==load(root/'arm_off/initial_config.json')
    for arm,row in report['cases'].items():
        folder=root/('arm_'+arm)
        assert row['tokens']==token_usage(folder)
        assert treatment_evidence(folder,arm)
        assert row['detected']
        records=check_artifacts(folder/'session')
        initial=load(folder/'session/checks/000-loaded/check_results.json')
        assert any(c['check_id']==protocol['expected_initial_check'] and c['status']=='FAIL' for c in initial['checks'])
        if row['success']:
            assert row['status']=='ACCEPTED' and row['tokens']['complete'] and row['tokens']['total_tokens']>0
            assert row['mandatory_status_counts']['PASS']==51
            assert row['changed_fields']==['/translations/volume:0/0']
            formal=next(r for r in records if r['stage']=='formal')
            child=load(Path(formal['output_dir'])/'child_result.json')
            assert child['completed_steps']==60 and abs(child['actual_time']-1.2)<1e-9
    assert report['total_tokens']==sum(row['tokens']['total_tokens'] for row in report['cases'].values())
