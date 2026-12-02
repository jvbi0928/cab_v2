"""Synthetic diagnosis/routing tests, not native physics evidence."""
import copy
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.scene_verifier.checks import (build_diagnostic_feedback, evaluate_checks,
                                                  inventory_mode_mismatches)
from clothbenchagent.scene_verifier.skill_handoff import select_procedures
from tests.test_scene_package_pipeline import instance_fixture, mapping_fixture, observations_fixture


def mode_failure(stage="loaded"):
    instance = instance_fixture()
    instance["checks"][0]["stage"] = stage
    instance["checks"][0]["phase_ref"] = stage
    instance.pop("instance_digest")
    instance["instance_digest"] = digest(instance)
    mapping = mapping_fixture(instance)
    observations = observations_fixture(instance, mapping)
    for row in observations["observations"]:
        if row["kind"] == "object_state" and row["subjects"] == ["cloth-runtime"]:
            row["value"]["mode"] = "static"
    return evaluate_checks(instance, observations, mapping, stage), mapping


def inventory_issue(report):
    return next(i for i in build_diagnostic_feedback(report)["issues"] if i["check_id"] == "objects")


@pytest.mark.parametrize("stage", ["loaded", "probe", "formal"])
def test_mode_only_failure_can_investigate_without_passing_gate(stage):
    report, mapping = mode_failure(stage)
    before = copy.deepcopy(report)
    issue = inventory_issue(report)
    assert report == before
    assert issue["family"] == "objects" and issue["investigation_family"] == "motion"
    assert issue["diagnostic_scope"] == "runtime_mode_only"
    assert issue["root_cause"] == "not_established"
    assert issue["mode_mismatches"] == [{"role": "cloth", "object_id": "cloth-runtime",
        "expected_mode": "free_dynamics", "observed_modes": ["static"]}]
    assert issue["status"] == "FAIL" and report["summary"]["stage_pass"] is False
    assert next(r for r in report["checks"] if r["check_id"] == "alignment")["reason"] == "dependency_not_established"
    selection = select_procedures({"issues": [issue]}, mapping)[0]
    assert selection["selected_skill_ids"] == ["mapping.motion_binding@1.1"]


@pytest.mark.parametrize("problem", ["absent", "bad_representation", "unknown_mode", "missing_mode", "missing_row",
    "extra_row", "wrong_count", "duplicate_id", "aliased_identity", "missing_expected", "missing_evidence",
    "wrong_evidence", "gap", "insufficient", "unavailable", "error", "pass", "unknown_version", "binding_mode"])
def test_other_inventory_faults_are_not_disguised_as_mode_only(problem):
    report, mapping = mode_failure()
    row = next(r for r in report["checks"] if r["check_id"] == "objects")
    state = row["observed"][0]["state"]
    if problem == "absent": state["present"] = False
    elif problem == "bad_representation": state["representation"] = "rigid"
    elif problem == "unknown_mode": state["mode"] = "unknown"
    elif problem == "missing_mode": state.pop("mode")
    elif problem == "missing_row": row["observed"].pop(0)
    elif problem == "extra_row": row["observed"].append({"object_id": "other", "state": copy.deepcopy(state)})
    elif problem == "wrong_count": row["inventory_expectations"][0]["count"] = 2
    elif problem == "duplicate_id": row["binding_refs"][0]["object_ids"] *= 2
    elif problem == "aliased_identity": row["binding_refs"][1]["object_ids"] = row["binding_refs"][0]["object_ids"][:]
    elif problem == "missing_expected": row.pop("inventory_expectations")
    elif problem == "missing_evidence": row["evidence_refs"] = []
    elif problem == "wrong_evidence": row["observed_evidence_kinds"] = ["position"]
    elif problem == "gap": row["evidence_gaps"] = [{"code": "incomplete"}]
    elif problem == "insufficient": row["sufficiency"] = "insufficient"
    elif problem in ("unavailable", "error", "pass"): row["status"] = problem.upper()
    elif problem == "unknown_version": row["predicate_version"] = "99"
    elif problem == "binding_mode": row["binding_refs"][0]["mode"] = "static"
    assert inventory_mode_mismatches(row) == []
    # Even forged routing metadata cannot bypass re-derived prerequisites.
    issue = dict(row, family="objects", route="investigate_mapping", investigation_family="motion",
                 diagnostic_scope="runtime_mode_only")
    assert not select_procedures({"issues": [issue]}, mapping)[0]["eligible"]


def test_source_capability_is_still_required():
    report, mapping = mode_failure()
    issue = inventory_issue(report)
    issue["binding_refs"][0]["verified_features"] = ["world_transform"]
    assert not select_procedures({"issues": [issue]}, mapping)[0]["eligible"]


def test_passing_inventory_has_no_repair_issue():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    report = evaluate_checks(instance, observations_fixture(instance, mapping), mapping, "loaded")
    assert report["summary"]["stage_pass"]
    assert not build_diagnostic_feedback(report)["issues"]


def test_old_report_does_not_gain_a_new_route_without_frozen_context():
    report, mapping = mode_failure()
    row = next(r for r in report["checks"] if r["check_id"] == "objects")
    row.pop("inventory_expectations")
    issue = inventory_issue(report)
    assert "investigation_family" not in issue
    assert not select_procedures({"issues": [issue]}, mapping)[0]["eligible"]


@pytest.mark.skipif(not os.environ.get('CBA_MODE_REPAIR_ROOT'), reason='completed independent native mode repair required')
def test_real_mode_repair_preserves_failure_and_completes_full_regression():
    from tools.report_msc_mode_repair import audit
    report = audit(Path(os.environ['CBA_MODE_REPAIR_ROOT']))
    assert report['previous_failure']['status'] == 'FAIL'
    assert report['previous_failure']['repair_attempts'] == report['previous_failure']['agent_calls'] == 0
    assert report['previous_failure']['preserved_files'] > 0
    result = report['result']
    assert result['status'] == 'ACCEPTED' and result['repair_attempts'] == result['agent_calls'] == 1
    assert result['solver_executions'] == 4
    assert result['stages'][-1]['mandatory_status_counts']['PASS'] == 51
    assert report['frozen_task_and_initial_fault_unchanged'] and report['initial_check_summary_unchanged']
    assert report['skill_unchanged'] and report['checker_code_changed']
    assert report['final_native_fixed_vertex_counts']['shell:0'] == 441
    assert report['final_native_fixed_vertex_counts']['shell:1'] == 0
    assert report['independent_geometry_comparison']['identical_files'] == 123
