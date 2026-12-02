"""Opt-in audit of a completed real-model, freshly generated MSC trial.

This test never invokes a model or solver and never manufactures evidence.
"""
import os
from pathlib import Path

import pytest

from tools.report_msc_from_zero import audit


@pytest.mark.skipif(not os.environ.get('CBA_FROM_ZERO_ROOT'),reason='explicit completed real-model MSC evidence required')
def test_real_model_fresh_assets_native_full_window_and_token_accounting():
    report=audit(Path(os.environ['CBA_FROM_ZERO_ROOT']).resolve())
    assert report['engineering_full_flow_success']
    assert len(report['new_assets'])==7 and not report['external_mesh_inputs']
    assert report['model_recipe_unchanged'] and report['frozen_instance_unchanged']
    assert report['current_candidate_matches_model_files']
    assert report['new_formal_completed']
    assert {'production','construction'}.issubset({c['stage'] for c in report['model_calls']})
    assert all(c['delivered_context_bytes']<=128*1024 for c in report['model_calls'])
    assert any(c['removed_geometry_arrays']>0 for c in report['model_calls'] if c['stage']=='construction')
    accounting=report['model_token_accounting']
    assert accounting['all_calls_complete']
    assert accounting['total_tokens']==accounting['input_tokens']+accounting['output_tokens']
    assert accounting['total_tokens']==accounting['framework_accounted_tokens']
    assert accounting['total_tokens']==report['execution_budget']['tokens']
    assert 0<=accounting['cached_input_tokens_already_included']<=accounting['input_tokens']
    final=[s for s in report['stages'] if s['stage']=='formal'][-1]
    assert final['final_accepted'] and not final['blocking_check_ids']
    assert final['mandatory_status_counts']['FAIL']==0
