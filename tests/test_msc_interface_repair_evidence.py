"""Opt-in audit of real artifacts; no model/solver launched by this test."""
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.strict_io import load
from clothbenchagent.capability_graph.operations import CONTRACT, MODE_OPERATION
from tools.report_msc_from_zero import audit as audit_fresh
from tools.report_msc_reliability import audit_repair
from tools.msc_interface_repair_study import verify_history


@pytest.mark.skipif(not os.environ.get('CBA_INTERFACE_REPAIR_ROOT'), reason='completed real interface repair study opt-in')
def test_new_build_and_three_genuine_model_repairs_with_old_failures_retained():
    root=Path(os.environ['CBA_INTERFACE_REPAIR_ROOT']).resolve()
    verify_history(root)
    fresh=audit_fresh(root/'fresh_01')
    assert fresh['engineering_full_flow_success']
    assert len(fresh['new_assets'])==7 and fresh['new_formal_completed']
    declaration=load(root/'fresh_01/construction/construction_record.json')['candidate']['mapping']
    assert declaration['capability_contract_version']==CONTRACT
    assert all(MODE_OPERATION in b['verified_operations'] for b in declaration['roles'].values())
    for name in ('repair_01','repair_02','repair_03'):
        proof=audit_repair(root/'faults_v2'/name, root/'fresh_01')
        assert proof['real_model_repair_succeeded'] and proof['model_invoked']
        assert proof['repair_attempts']>=1 and proof['tokens']['total_tokens']>0
        current=load(root/'faults_v2'/name/'result.json')
        old_path=root/'faults'/name/'result.json'
        if old_path.exists():
            old=audit_repair(root/'faults'/name,root/'fresh_01')
            assert old['repair_outcome']=='BLOCKED_BEFORE_MODEL' and old['tokens']['total_tokens']==0
            previous=load(old_path)
            assert previous['proposal_budget']['totals']['calls']+current['proposal_budget']['totals']['calls']<=4
            assert previous['execution_budget']['totals']['solver_runs']+current['execution_budget']['totals']['solver_runs']<=6
