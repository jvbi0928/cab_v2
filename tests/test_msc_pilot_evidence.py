"""Audit completed real on/off pilot; no new inference or native execution."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest
from tools.msc_completion_study import verify_lock,trial_folder,treatment_evidence
from tools.report_msc_reliability import token_usage


@pytest.mark.skipif(not os.environ.get('CBA_COMPLETION_PILOT_REPORT'),reason='completed real MSC pilot report required')
def test_real_paired_pilot_retains_all_trials_treatments_and_actual_usage():
    path=Path(os.environ['CBA_COMPLETION_PILOT_REPORT']).resolve()
    root=path.parent
    report=load(path)
    plan=verify_lock(root)
    assert report['all_trials_concluded'] and report['code_lock_digest']==plan['code_lock']['digest']
    assert len(report['trials'])==len(plan['trials'])==12
    assert {r['id'] for r in report['trials']}=={r['id'] for r in plan['trials']}
    for row in report['trials']:
        folder=trial_folder(root,row)
        usage=token_usage(folder)
        assert usage==row['tokens']
        assert treatment_evidence(folder,row['skill'])==row['treatment_evidence']
        assert row['dispatch']['log_sha256']==file_digest(root/'dispatch'/row['id']/'stdout.log')
        assert row['status']!='NOT_RUN'
        if row['success']:
            assert row['status']=='ACCEPTED' and usage['total_tokens']>0 and usage['complete']
            if row['kind']=='fresh':
                assert row['proof']['engineering_full_flow_success']
                assert not row['proof']['external_mesh_inputs'] and len(row['proof']['new_assets'])==7
            else:
                assert row['proof']['real_model_repair_succeeded']
                assert row['proof']['model_invoked'] is True
    for name,group in report['summary'].items():
        kind,arm=name.split('_')
        selected=[r for r in report['trials'] if r['kind']==kind and r['skill']==arm]
        assert group['planned']==3 and group['not_run']==0
        assert group['successful']==sum(r['success'] for r in selected)
        assert group['total_tokens']==sum(r['tokens']['total_tokens'] for r in selected)
    assert report['total_tokens']==sum(r['tokens']['total_tokens'] for r in report['trials'])
    # Both arms begin from the same actual planted input and same frozen task.
    for case in ('repair_01','repair_02','repair_03'):
        a,b=root/'faults_on'/case,root/'faults_off'/case
        for name in ('initial_config.json','instance.json','fault_manifest.json'):
            assert load(a/name)==load(b/name)
        pa,pb=load(a/'plan.json'),load(b/'plan.json')
        assert pa['repair_policy']==pb['repair_policy']
        assert pa['execution_budget']['limits']==pb['execution_budget']['limits']
