"""Opt-in actual MSC evidence; unknown service usage is never made exact."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.provider_service import verified_service_error
from tools.build_handoff_evidence import code_lock
from tools.report_msc_asset_revision import audit

pytestmark=pytest.mark.skipif(not os.environ.get('CBA_SERVICE_REPLICATION_ROOT'),
    reason='new service-resilient MSC native replication opt-in')


def trial():
    return Path(os.environ['CBA_SERVICE_REPLICATION_ROOT']).resolve()


def test_native_completion_and_billing_completeness_are_distinct_and_truthful():
    root=trial(); report=audit(root/'revision_1')
    assert report['native_full_flow_success'] and report['mandatory_status_counts']=={'PASS':51}
    assert report['new_assets']==7 and report['new_formal_completed'] and report['old_failure_preserved']
    assert report['fault_assets']==['base'] and report['new_package_version']=='0.1.1'
    assert report['execution_totals']['production_runs']==2 and report['execution_totals']['solver_runs']==4
    assert report['recipe_and_candidate_match_actual_model'] and not report['intervention_records']
    usage=report['actual_model_usage']
    assert report['engineering_full_flow_success']==usage['complete']
    assert usage['confirmed_total_tokens']==(usage['total_tokens'] if usage['complete'] else None)
    unknown=[]
    for c in usage['calls']:
        if c['complete']: continue
        version=root/('initial' if c['version']=='predecessor' else 'revision_1')
        folder=version/(c['stage']+'_ledger')/c['call']; receipt=load(folder/'receipt.json')
        error=verified_service_error(folder/'output',receipt['delivered_context_digest'],receipt['returncode'],64*1024**2)
        assert receipt['status']=='SERVICE_UNAVAILABLE' and error.diagnostic==receipt['service_error']
        unknown.append(c)
    assert bool(unknown)==(not usage['complete'])


def test_live_replication_retains_frozen_code_retry_counts_and_backoff_receipts():
    root=trial(); pre=load(root.parent/(root.name+'_preregistration.json'))
    lock=load(pre['source_lock'])
    assert file_digest(pre['source_lock'])==pre['source_lock_sha256']
    assert code_lock(Path(__file__).resolve().parents[1])['digest']==lock['digest']==pre['source_digest']
    assert not (root/'pipeline_error.json').exists()
    assert load(root/'result.json')==load(root/'revision_1/result.json')
    assert not (root/'revision_fixed').exists()
    assert not list(root.glob('*amendment*.json')) and not list(root.glob('*reconciliation*.json'))
    waits=[]
    for parent in (root/'proposal_budget',root/'revision_1/proposal_budget'):
        campaign=load(parent/'campaign.json')
        assert campaign['service_retry']['max_attempts']==3
        assert campaign['service_retry']['backoff_seconds']==[30,60]
        for path in parent.glob('call_*/binding.json'):
            binding=load(path)
            if 'service_retry' not in binding: continue
            plan=binding['service_retry']
            assert 2<=plan['attempt']<=3
            assert plan['delay_seconds']==campaign['service_retry']['backoff_seconds'][plan['attempt']-2]
            assert load(path.parent/'service_backoff.json')==plan
            elapsed=load(path.parent/'service_backoff_elapsed.json')['seconds']
            assert elapsed>=plan['delay_seconds']
            waits.append(elapsed)
    total=load(root/'result.json')['execution_budget']
    assert total['totals']['active_seconds']>=sum(waits)
    assert total['totals']['proposal_calls']<=total['authority']['limits']['proposal_calls']==8
    assert all(r['status']!='RESERVED' for r in total['work'])
    for path,sha in load(root/'protocol.json')['baseline_files'].items(): assert file_digest(path)==sha
