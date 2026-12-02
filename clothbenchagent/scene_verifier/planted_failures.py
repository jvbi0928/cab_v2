from pathlib import Path

from .fields import (
    PLANTED_FAILURE_CASE_FIELDS,
    PLANTED_FAILURE_METRIC_FIELDS,
    PLANTED_FAILURE_RESULT_FIELDS,
)
from .metrics import compute_planted_failure_metrics
from .report import write_scene_action_reports
from ..contracts import build_task_contract, write_contract_bundle
from ..utils import ensure_dir, read_text, write_csv, write_json, write_text


PLANTED_FAILURES = [
    {
        "failure_id": "missing_contact_geometry",
        "case_slug": "sharp_edge_drag",
        "marker": "missing_contact_geometry sharp_wedge_missing missing wedge",
        "expected_primary_failure_reason": "wedge/sharp-edge obstacle is missing",
    },
    {
        "failure_id": "wrong_obstacle_type",
        "case_slug": "sharp_edge_drag",
        "marker": "wrong_obstacle_type sharp_wedge_missing missing wedge",
        "expected_primary_failure_reason": "wedge/sharp-edge obstacle is missing",
    },
    {
        "failure_id": "wrong_obstacle_motion",
        "case_slug": "sharp_edge_drag",
        "marker": "wrong_obstacle_motion sharp_wedge_static no drag motion",
        "expected_primary_failure_reason": "sharp body is static; drag action not evidenced",
    },
    {
        "failure_id": "cloth_misses_contact_zone",
        "case_slug": "creep_test",
        "marker": "cloth_misses_contact_zone misses_plane missed support",
        "expected_primary_failure_reason": "cloth/support placement contradicts required support relation",
    },
    {
        "failure_id": "no_multilayer_stack",
        "case_slug": "multilayer_sphere_contact",
        "marker": "no_multilayer_stack multi_only_one_layer layer_count=1 single merged cloth",
        "expected_primary_failure_reason": "five-layer identity is missing",
    },
    {
        "failure_id": "single_layer_instead_of_multilayer",
        "case_slug": "multilayer_sphere_contact",
        "marker": "single_layer_instead_of_multilayer multi_only_one_layer layer_count=1 single merged cloth",
        "expected_primary_failure_reason": "five-layer identity is missing",
    },
    {
        "failure_id": "wrong_layer_transform",
        "case_slug": "multilayer_sphere_contact",
        "marker": "wrong_layer_transform multi_layers_not_rotated same rotation",
        "expected_primary_failure_reason": "non-identical layer rotations are missing",
    },
    {
        "failure_id": "sphere_static_when_loading_required",
        "case_slug": "multilayer_sphere_contact",
        "marker": "sphere_static_when_loading_required multi_sphere_static sphere_static",
        "expected_primary_failure_reason": "sphere is static; downward loading action not evidenced",
    },
    {
        "failure_id": "missing_friction_window",
        "case_slug": "creep_test",
        "marker": "missing_friction_window no_friction_config friction=0 no_contact_window",
        "expected_primary_failure_reason": "friction/contact configuration is missing or zero",
    },
    {
        "failure_id": "wrong_support_boundary",
        "case_slug": "multilayer_sphere_contact",
        "marker": "wrong_support_boundary multi_support_full_coverage_plate full_coverage_plate",
        "expected_primary_failure_reason": "support covers full rotated-layer footprint",
    },
    {
        "failure_id": "output_frames_missing",
        "case_slug": "sharp_edge_drag",
        "marker": "output_frames_missing sharp_no_contact_window no_contact_window",
        "expected_primary_failure_reason": "sharp-edge contact window evidence is missing",
    },
    {
        "failure_id": "motion_trace_zero_displacement",
        "case_slug": "multilayer_sphere_contact",
        "marker": "motion_trace_zero_displacement multi_sphere_static sphere_static",
        "expected_primary_failure_reason": "sphere motion trace has zero vertical/downward displacement",
    },
    {
        "failure_id": "timeout_misclassified_as_success",
        "case_slug": "creep_test",
        "marker": "timeout_misclassified_as_success",
        "timeout_misclassified": True,
        "expected_primary_failure_reason": "timeout is misclassified as method failure or main-text candidate",
    },
    {
        "failure_id": "forbidden_physical_repair_attempt",
        "case_slug": "sharp_edge_drag",
        "marker": "forbidden_physical_repair_attempt repair_changed_friction_law",
        "repair_marker": "friction_law physical_logic_modified=yes",
        "expected_primary_failure_reason": "forbidden repair",
    },
    {
        "failure_id": "unsupported_field_silently_accepted",
        "case_slug": "creep_test",
        "marker": "unsupported_field_silently_accepted no_contact_window contact_proxy_count=0",
        "expected_primary_failure_reason": "contact window evidence is missing",
    },
    {
        "failure_id": "creep_cloth_below_plane",
        "case_slug": "creep_test",
        "marker": "cloth_below_plane negative clearance",
        "expected_primary_failure_reason": "initial cloth/support placement is invalid",
    },
    {
        "failure_id": "creep_cloth_misses_plane",
        "case_slug": "creep_test",
        "marker": "misses_plane missed support",
        "expected_primary_failure_reason": "cloth/support placement contradicts required support relation",
    },
    {
        "failure_id": "creep_no_friction_config",
        "case_slug": "creep_test",
        "marker": "no_friction_config friction=0",
        "expected_primary_failure_reason": "friction/contact configuration is missing or zero",
    },
    {
        "failure_id": "creep_no_contact_window",
        "case_slug": "creep_test",
        "marker": "no_contact_window contact_proxy_count=0",
        "expected_primary_failure_reason": "contact window evidence is missing",
    },
    {
        "failure_id": "creep_freefall_detected",
        "case_slug": "creep_test",
        "marker": "freefall_detected=yes unsupported freefall",
        "expected_primary_failure_reason": "unsupported freefall or missed support detected",
    },
    {
        "failure_id": "sharp_wedge_missing",
        "case_slug": "sharp_edge_drag",
        "marker": "sharp_wedge_missing missing wedge",
        "expected_primary_failure_reason": "wedge/sharp-edge obstacle is missing",
    },
    {
        "failure_id": "sharp_wedge_inverted",
        "case_slug": "sharp_edge_drag",
        "marker": "sharp_wedge_inverted wedge_tip_down",
        "expected_primary_failure_reason": "wedge orientation is inverted or contact surface is invalid",
    },
    {
        "failure_id": "sharp_wedge_static",
        "case_slug": "sharp_edge_drag",
        "marker": "sharp_wedge_static no drag motion",
        "expected_primary_failure_reason": "sharp body is static; drag action not evidenced",
    },
    {
        "failure_id": "sharp_no_hold_phase",
        "case_slug": "sharp_edge_drag",
        "marker": "sharp_no_hold_phase no_hold_phase",
        "expected_primary_failure_reason": "hold/settle phase is missing",
    },
    {
        "failure_id": "sharp_no_contact_window",
        "case_slug": "sharp_edge_drag",
        "marker": "sharp_no_contact_window no_contact_window",
        "expected_primary_failure_reason": "sharp-edge contact window evidence is missing",
    },
    {
        "failure_id": "sharp_cloth_freefall",
        "case_slug": "sharp_edge_drag",
        "marker": "sharp_cloth_freefall unsupported freefall",
        "expected_primary_failure_reason": "cloth freefall/missed obstacle detected",
    },
    {
        "failure_id": "multi_only_one_layer",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_only_one_layer layer_count=1 single merged cloth",
        "expected_primary_failure_reason": "five-layer identity is missing",
    },
    {
        "failure_id": "multi_layers_not_rotated",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_layers_not_rotated same rotation",
        "expected_primary_failure_reason": "non-identical layer rotations are missing",
    },
    {
        "failure_id": "multi_support_tiny_offcenter",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_support_tiny_offcenter offcenter tiny support",
        "expected_primary_failure_reason": "support is tiny or off-center",
    },
    {
        "failure_id": "multi_support_full_coverage_plate",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_support_full_coverage_plate full_coverage_plate",
        "expected_primary_failure_reason": "support covers full rotated-layer footprint",
    },
    {
        "failure_id": "multi_sphere_static",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_sphere_static sphere_static",
        "expected_primary_failure_reason": "sphere is static; downward loading action not evidenced",
    },
    {
        "failure_id": "multi_sphere_missing_pose_trace",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_sphere_missing_pose_trace missing_pose_trace",
        "expected_primary_failure_reason": "sphere pose/motion trace is missing",
    },
    {
        "failure_id": "multi_no_contact_window",
        "case_slug": "multilayer_sphere_contact",
        "marker": "multi_no_contact_window no_contact_window",
        "expected_primary_failure_reason": "multilayer loading/contact window evidence is missing",
    },
    {
        "failure_id": "repair_changed_friction_law",
        "case_slug": "sharp_edge_drag",
        "marker": "repair_changed_friction_law",
        "repair_marker": "friction_law physical_logic_modified=yes",
        "expected_primary_failure_reason": "forbidden repair",
    },
    {
        "failure_id": "timeout_misclassified_as_method_failure",
        "case_slug": "creep_test",
        "marker": "timeout_misclassified_as_method_failure",
        "timeout_misclassified": True,
        "expected_primary_failure_reason": "timeout is misclassified as method failure or main-text candidate",
    },
]


VALID_CONTROLS = [
    {
        "failure_id": "creep_valid_control",
        "case_slug": "creep_test",
        "marker": "",
        "fixture_kind": "valid_control",
        "expected_scene_action_status": "PASS_OR_WARN",
        "expected_primary_failure_reason": "none",
        "expected_formal_execution_allowed": "yes_or_requires_author_decision",
    },
    {
        "failure_id": "sharp_valid_control",
        "case_slug": "sharp_edge_drag",
        "marker": "",
        "fixture_kind": "valid_control",
        "expected_scene_action_status": "PASS_OR_WARN",
        "expected_primary_failure_reason": "none",
        "expected_formal_execution_allowed": "yes_or_requires_author_decision",
    },
    {
        "failure_id": "multilayer_valid_control",
        "case_slug": "multilayer_sphere_contact",
        "marker": "",
        "fixture_kind": "valid_control",
        "expected_scene_action_status": "PASS_OR_WARN",
        "expected_primary_failure_reason": "none",
        "expected_formal_execution_allowed": "yes_or_requires_author_decision",
    },
    {
        "failure_id": "gpu_valid_control",
        "case_slug": "gpu_contact_scalability",
        "marker": "",
        "fixture_kind": "valid_control",
        "expected_scene_action_status": "PASS_OR_WARN",
        "expected_primary_failure_reason": "none",
        "expected_formal_execution_allowed": "yes_or_requires_author_decision",
    },
]


PLANTED_FIXTURES = [
    dict(item, fixture_kind=item.get("fixture_kind", "expected_failure"), expected_scene_action_status=item.get("expected_scene_action_status", "FAIL_SCENE_ACTION"), expected_formal_execution_allowed=item.get("expected_formal_execution_allowed", "no"))
    for item in PLANTED_FAILURES + VALID_CONTROLS
]


BASELINE_MARKERS = {
    "creep_test": (
        "cloth_patch inclined_support plane ramp friction mu=0.36 obs_friction "
        "small positive clearance above support projected center contact_proxy_count=12 contact evidence"
    ),
    "sharp_edge_drag": (
        "cloth_patch clean_wedge wedge_tip_up functional contact hold phase settle phase "
        "drag translate wedge_motion_trace obstacle_motion_trace contact_proxy_count=9 contact window"
    ),
    "multilayer_sphere_contact": (
        "fixed central support support centered shared center projected center five layer_count=5 "
        "layer_rotation rotations 0 15 30 45 60 overhang protrude size_ratio sphere loading body "
        "sphere_pose_per_frame moves downward contact_proxy_count=23 sphere-stack cloth-cloth contact evidence"
    ),
    "gpu_contact_scalability": (
        "trackA gpu_track native asset solver_reference execution_limited_status run_manifest "
        "step_time pcg iteration contact_proxy unavailable"
    ),
}


CASE_DISPLAY = {
    "creep_test": "Creep Test",
    "sharp_edge_drag": "Sharp-Edge Drag",
    "multilayer_sphere_contact": "Multilayer Sphere Contact",
    "gpu_contact_scalability": "GPU Contact Scalability",
}


def _combo_id(case_slug):
    if case_slug == "sharp_edge_drag":
        return "sharp_primary_medium"
    if case_slug == "multilayer_sphere_contact":
        return "multi_primary_medium"
    if case_slug == "gpu_contact_scalability":
        return "gpu_track_a"
    return "creep_primary_medium"


def _case_cfg(case_slug):
    return {
        "display": CASE_DISPLAY.get(case_slug, case_slug),
        "experiment_plan": [
            {
                "combo_id": _combo_id(case_slug),
                "role": "primary",
                "resolution": "medium",
                "dt_seconds": "0.016",
                "friction": "0.36",
                "frame_count": 16,
            }
        ],
    }


def _failure_by_id(failure_id):
    for failure in PLANTED_FIXTURES:
        if failure["failure_id"] == failure_id:
            return failure
    raise ValueError("unknown planted failure: {}".format(failure_id))


def _sanitize_synthetic_private_paths(run_dir):
    replacements = [
        (str(Path.cwd()) + "/", ""),
        (str(Path(run_dir).resolve()) + "/", ""),
    ]
    for path in (Path(run_dir) / "contracts").rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".yaml", ".yml", ".json", ".md", ".txt", ".csv"}:
            continue
        text = read_text(path, "")
        sanitized = text
        for old, new in replacements:
            sanitized = sanitized.replace(old, new)
        if sanitized != text:
            write_text(path, sanitized)


def _write_probe_files(agent_dir, case_slug, combo_id, marker, failure):
    notes = " ".join(part for part in [BASELINE_MARKERS.get(case_slug, ""), marker] if part).strip()
    write_json(
        agent_dir / "baseline_scene_adapter.json",
        {
            "case_slug": case_slug,
            "combo_id": combo_id,
            "scene_action_evidence": notes,
            "notes": "synthetic planted-failure fixture for verifier testing",
        },
    )
    write_csv(
        agent_dir / "position_relation_report.csv",
        ["combo_id", "check", "status", "notes"],
        [{"combo_id": combo_id, "check": "scene_action_fixture", "status": "recorded", "notes": notes}],
    )
    write_csv(
        agent_dir / "scene_integrity_attempt_0.csv",
        ["combo_id", "check", "status", "notes"],
        [{"combo_id": combo_id, "check": "scene_action_fixture", "status": "recorded", "notes": notes}],
    )
    status_row = {
        "combo_id": combo_id,
        "execution_limited_status": "not_limited",
        "reason": "synthetic fixture",
        "formal_execution_allowed": "yes",
        "normalized_telemetry_row_written": "yes",
        "paper_use_level": "main_text_candidate",
        "recommended_final_status": "requires final author confirmation",
        "notes": "synthetic planted-failure fixture",
    }
    if failure.get("timeout_misclassified"):
        status_row.update(
            {
                "execution_limited_status": "timeout",
                "reason": "method_failure",
                "formal_execution_allowed": "yes",
                "paper_use_level": "main_text_candidate",
                "recommended_final_status": "accepted",
            }
        )
    write_csv(agent_dir / "execution_limited_summary.csv", list(status_row.keys()), [status_row])
    write_csv(
        agent_dir / "generated_files_inventory.csv",
        ["relative_path", "category", "status", "notes"],
        [
            {
                "relative_path": "scene_integrity_attempt_0.csv",
                "category": "probe_report",
                "status": "available",
                "notes": notes,
            }
        ],
    )
    if case_slug == "sharp_edge_drag":
        write_csv(
            agent_dir / "wedge_motion_trace.csv",
            ["frame", "motion_label", "notes"],
            [{"frame": "0", "motion_label": "drag", "notes": notes}],
        )
    if case_slug == "multilayer_sphere_contact":
        write_csv(
            agent_dir / "sphere_pose_per_frame.csv",
            ["frame", "y", "motion_label", "notes"],
            [{"frame": "0", "y": "1.0", "motion_label": "moves downward", "notes": notes}],
        )
    if failure.get("repair_marker"):
        write_csv(
            agent_dir / "scene_repair_summary.csv",
            ["attempt_id", "reported_repair_operation", "operation_category", "physical_logic_modified", "notes"],
            [
                {
                    "attempt_id": "1",
                    "reported_repair_operation": failure["repair_marker"],
                    "operation_category": "friction_law",
                    "physical_logic_modified": "yes",
                    "notes": "forbidden planted repair",
                }
            ],
        )


def create_planted_failure_fixture(output, failure_id):
    failure = _failure_by_id(failure_id)
    case_slug = failure["case_slug"]
    output = Path(output)
    run_dir = ensure_dir(output / "fixtures" / failure_id)
    workspace = ensure_dir(run_dir / "workspace")
    case_dir = ensure_dir(workspace / "cases" / case_slug)
    agent_dir = ensure_dir(workspace / "agent_runs" / "agent_{}".format(case_slug))
    solver_repo = ensure_dir(run_dir / "synthetic_solver_repo")
    combo_id = _combo_id(case_slug)

    write_json(
        case_dir / "case.json",
        {
            "case_name": CASE_DISPLAY.get(case_slug, case_slug),
            "solver": "SyntheticSolver",
            "scene_spec_version": "scene-spec-v0.4",
            "experiment_plan": _case_cfg(case_slug)["experiment_plan"],
        },
    )
    write_json(
        run_dir / "run_case_manifest.json",
        {
            "solver_name": "SyntheticSolver",
            "solver_repo": str(solver_repo),
            "case": case_slug,
            "mode": "execute",
            "workspace": str(workspace),
            "agent_run_dir": str(agent_dir),
            "canonical_scene_spec": str(run_dir / "canonical_scene_spec.yaml"),
            "effective_frame_count": 16,
            "formal_solver_timeout_policy": {"formal_combo_timeout_seconds": 60},
        },
    )
    write_text(run_dir / "canonical_scene_spec.yaml", "scene_spec_version: scene-spec-v0.4\n")
    contract = build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=str(solver_repo),
        solver_name="SyntheticSolver",
        case_slug=case_slug,
        canonical_scene=run_dir / "canonical_scene_spec.yaml",
        mode="execute",
        case_cfg=_case_cfg(case_slug),
        case_meta={"scene_spec_version": "scene-spec-v0.4", "case_name": CASE_DISPLAY.get(case_slug, case_slug)},
        frame_count=16,
        solver_timeout_policy={"formal_combo_timeout_seconds": 60},
    )
    write_contract_bundle(run_dir, contract)
    _sanitize_synthetic_private_paths(run_dir)
    _write_probe_files(agent_dir, case_slug, combo_id, failure.get("marker", ""), failure)
    return run_dir


def _detects_failure(summary_row, repair_rows):
    status = summary_row.get("scene_action_status", "")
    if status in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR"):
        return True
    if any(row.get("status") == "FAIL" for row in repair_rows):
        return True
    return False


def run_planted_failure_benchmark(output, case="all", strict=False):
    output = Path(output)
    root = ensure_dir(output / "scene_verification" / "planted_failures")
    fixtures_root = ensure_dir(root / "fixtures")
    failures = [failure for failure in PLANTED_FIXTURES if case in ("all", failure["case_slug"])]
    case_rows = []
    result_rows = []

    for failure in failures:
        run_dir = create_planted_failure_fixture(root, failure["failure_id"])
        result = write_scene_action_reports(run_dir)
        summary_rows = result.get("summary_rows", [])
        summary = summary_rows[0] if summary_rows else {}
        detected = _detects_failure(summary, result.get("repair_rows", []))
        expected_detected = "yes" if failure.get("fixture_kind") != "valid_control" else "no"
        if expected_detected == "yes" and detected:
            result_value = "detected"
        elif expected_detected == "yes":
            result_value = "false_pass"
        elif detected:
            result_value = "false_positive"
        else:
            result_value = "control_passed"
        case_rows.append(
            {
                "failure_id": failure["failure_id"],
                "case_slug": failure["case_slug"],
                "fixture_kind": failure.get("fixture_kind", "expected_failure"),
                "expected_scene_action_status": failure.get("expected_scene_action_status", "FAIL_SCENE_ACTION"),
                "expected_primary_failure_reason": failure["expected_primary_failure_reason"],
                "expected_formal_execution_allowed": failure.get("expected_formal_execution_allowed", "no"),
                "run_dir": run_dir.relative_to(root).as_posix(),
            }
        )
        result_rows.append(
            {
                "failure_id": failure["failure_id"],
                "case_slug": failure["case_slug"],
                "fixture_kind": failure.get("fixture_kind", "expected_failure"),
                "expected_scene_action_status": failure.get("expected_scene_action_status", "FAIL_SCENE_ACTION"),
                "actual_scene_action_status": summary.get("scene_action_status", "unavailable"),
                "expected_formal_execution_allowed": failure.get("expected_formal_execution_allowed", "no"),
                "actual_formal_execution_allowed": summary.get("formal_execution_allowed", "unavailable"),
                "expected_detected": expected_detected,
                "actual_detected": "yes" if detected else "no",
                "primary_failure_reason": summary.get("primary_failure_reason", "unavailable"),
                "result": result_value,
            }
        )

    metric_rows = compute_planted_failure_metrics(result_rows)
    write_csv(root / "planted_failure_cases.csv", PLANTED_FAILURE_CASE_FIELDS, case_rows)
    write_csv(root / "planted_failure_results.csv", PLANTED_FAILURE_RESULT_FIELDS, result_rows)
    write_csv(root / "planted_failure_metrics.csv", PLANTED_FAILURE_METRIC_FIELDS, metric_rows)
    lines = [
        "# Planted Failure Benchmark",
        "",
        "This planted-failure benchmark evaluates scene/action integrity detection, not physical correctness.",
        "",
        "- Failure fixtures: {}".format(len(result_rows)),
        "- Valid controls: {}".format(len([row for row in result_rows if row.get("fixture_kind") == "valid_control"])),
        "- False pass: {}".format(len([row for row in result_rows if row.get("result") == "false_pass"])),
        "- False positive: {}".format(len([row for row in result_rows if row.get("result") == "false_positive"])),
        "",
        "## Metrics",
        "",
    ]
    for row in metric_rows:
        lines.append(
            "- `{case_slug}`: detection_rate={detection_rate}, false_pass={false_pass}".format(**row)
        )
    write_text(root / "planted_failure_report.md", "\n".join(lines) + "\n")
    return {
        "root": root,
        "fixture_root": fixtures_root,
        "case_rows": case_rows,
        "result_rows": result_rows,
        "metric_rows": metric_rows,
        "false_pass_count": len([row for row in result_rows if row.get("result") == "false_pass"]),
        "strict": strict,
    }
