"""Opt-in evidence from actual long MSC controls, not a physical truth oracle."""
import os
from pathlib import Path

import pytest

from tools.report_msc_contact_calibration import report


def test_actual_completed_msc_window_and_retained_history():
    selected = os.environ.get("CBA_FULL_WINDOW_ROOT")
    if not selected:
        pytest.skip("requires explicit completed long-run native MSC controls")
    result = report(Path(selected))
    assert result["planned_case_count"] == result["attempt_reservation_count"] == result["complete_window_count"] == 2
    cases = {c["case_id"]:c for c in result["cases"]}
    assert all(c["execution_succeeded"] and c["child_completed_planned_window"] for c in cases.values())
    normal = cases["normal_on"]
    assert normal["parser_error"] is None
    assert len(normal["geometry_diagnostics"]["sample_times_seconds"]) == 61
    assert normal["target_contact"]["positive_sample_count"] > 0
    assert not normal["target_contact"]["missing_planned_times_seconds"]
    assert len(normal["pair_coverage"]) == 21
    assert all(not p["missing_planned_times_seconds"] for p in normal["pair_coverage"])
    assert normal["volume_diagnostics"]["status"] == "MEASURED_PLANNED_WINDOW"
    assert normal["volume_diagnostics"]["values"]["tetrahedron_count"] == 6851
    assert normal["volume_diagnostics"]["values"]["frame_count"] == 61
    assert result["observation_on_off_comparison"]["status"] == "IDENTICAL_STORED_STATE_AND_EXPORTS"
    history = result["execution_history"]
    assert history["status"] == "AUDITED" and history["cumulative_attempt_count"] == 6
    assert history["prior_attempt_count"] == 4 and history["cumulative_successful_exit_count"] == 3
    assert sum(r["termination_reason"] == "wall_budget_exhausted" for r in history["prior_executions"]) == 2
    assert not result["formal_msc_accepted"] and result["empirical_false_positive_rate"] is None
