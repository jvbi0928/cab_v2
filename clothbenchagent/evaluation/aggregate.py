from pathlib import Path

from .fields import (
    ABLATION_TABLE_FIELDS,
    BENCHMARK_SUMMARY_FIELDS,
    CONSTRUCTION_ERROR_FIELDS,
    CONSTRUCTION_METHOD_FIELDS,
    CONSTRUCTION_TASK_FIELDS,
    FRAMEWORK_COMPARISON_FIELDS,
)
from .render import evaluation_markdown
from ..utils import ensure_dir, read_csv, write_csv, write_json, write_text


def _float(value):
    try:
        return float(value)
    except Exception:
        return None


def _mean(rows, field):
    vals = [_float(row.get(field)) for row in rows]
    vals = [value for value in vals if value is not None]
    if not vals:
        return "unavailable"
    return "{:.3f}".format(sum(vals) / float(len(vals)))


def _basis_summary(rows):
    counts = {}
    for row in rows:
        basis = row.get("evidence_basis", "unavailable")
        counts[basis] = counts.get(basis, 0) + 1
    return "; ".join("{}={}".format(key, counts[key]) for key in sorted(counts)) or "unavailable"


def _comparison_rows(root):
    methods = read_csv(root / "construction_method_protocols.csv")
    registry = read_csv(root / "construction_run_registry.csv")
    scores = read_csv(root / "construction_quality_score.csv")
    errors = read_csv(root / "construction_error_taxonomy.csv")
    rows = []
    for method in methods:
        method_id = method.get("method_id")
        registered = [row for row in registry if row.get("method_id") == method_id]
        method_scores = [row for row in scores if row.get("method_id") == method_id]
        measured = [
            row for row in method_scores
            if row.get("evidence_basis") in ("measured_run", "measured_solver_run")
            and _float(row.get("overall_construction_score")) is not None
        ]
        method_errors = [row for row in errors if row.get("method_id") == method_id]
        rows.append(
            {
                "method_id": method_id,
                "num_tasks_registered": len(registered),
                "num_tasks_measured": len(measured),
                "mean_artifact_completeness_score": _mean(measured, "artifact_completeness_score"),
                "mean_claim_safety_score": _mean(measured, "claim_safety_score"),
                "mean_evidence_completeness_score": _mean(measured, "evidence_completeness_score"),
                "mean_overall_construction_score": _mean(measured, "overall_construction_score"),
                "num_scene_action_failures": len([row for row in measured if row.get("scene_action_status") == "FAIL"]),
                "num_forbidden_physical_modification_failures": len([row for row in measured if row.get("forbidden_physical_modification_status") == "FAIL"]),
                "num_blocked_main_claims": len([row for row in method_errors if row.get("error_type") == "typed_claim_blocked_main"]),
                "num_pending_author_decisions": len([row for row in method_errors if row.get("error_type") == "main_claim_pending_author_review"]),
                "num_local_path_leaks": len([row for row in method_errors if row.get("error_type") == "local_path_leakage"]),
                "primary_limitation": method.get("main_limitation", "unavailable"),
                "evidence_basis_summary": _basis_summary(registered),
            }
        )
    return rows


def _parse_actual_degradation(text):
    parts = {}
    for chunk in str(text or "").split(";"):
        if "=" in chunk:
            key, value = chunk.split("=", 1)
            parts[key.strip()] = value.strip()
    return parts


def _ablation_rows(root):
    rows = []
    for path in sorted(root.rglob("ablation_results.csv")):
        for row in read_csv(path):
            parsed = _parse_actual_degradation(row.get("actual_degradation"))
            before = parsed.get("before", "unavailable")
            after = parsed.get("after", "unavailable")
            delta = parsed.get("delta", "unavailable")
            component = row.get("removed_artifacts", "unavailable")
            rows.append(
                {
                    "ablation_id": row.get("ablation_id", "unavailable"),
                    "base_eval_run_id": row.get("base_eval_run_id", "unavailable"),
                    "ablation_mode": row.get("ablation_mode", "artifact_removal"),
                    "measured_reexecution": row.get("measured_reexecution", "no"),
                    "counterfactual_only": row.get("counterfactual_only", "yes"),
                    "interpretation_boundary": row.get("interpretation_boundary", "construction-quality counterfactual; not solver physics, not user study"),
                    "overall_score_before": before,
                    "overall_score_after": after,
                    "score_delta": delta,
                    "primary_degraded_component": component,
                    "paper_risk": row.get("paper_risk", "unavailable"),
                    "interpretation": row.get("expected_degradation", "unavailable"),
                }
            )
    return rows


def _benchmark_summary_rows(root):
    rows = []
    planted = read_csv(root / "scene_verification" / "planted_failures" / "planted_failure_metrics.csv")
    if planted:
        metric = planted[0]
        rows.append(
            {
                "benchmark_name": "scene_action_planted_failures",
                "num_cases": metric.get("num_cases", metric.get("cases", "unavailable")),
                "accuracy": metric.get("accuracy", "unavailable"),
                "detection_rate": metric.get("detection_rate", metric.get("recall", "unavailable")),
                "specificity": metric.get("specificity", "unavailable"),
                "false_allow": "unavailable",
                "false_block": "unavailable",
                "false_pass": metric.get("false_pass", "unavailable"),
                "false_positive": metric.get("false_positive", "unavailable"),
                "boundary_note": "synthetic planted failures evaluate verifier behavior, not solver physics",
            }
        )
    typed = read_csv(root / "typed_claim_benchmark_metrics.csv")
    if typed:
        metric = typed[0]
        rows.append(
            {
                "benchmark_name": "typed_claim_gate_benchmark",
                "num_cases": metric.get("num_cases", "unavailable"),
                "accuracy": metric.get("accuracy", "unavailable"),
                "detection_rate": metric.get("block_recall", "unavailable"),
                "specificity": "unavailable",
                "false_allow": metric.get("false_allow", "unavailable"),
                "false_block": metric.get("false_block", "unavailable"),
                "false_pass": "unavailable",
                "false_positive": "unavailable",
                "boundary_note": "synthetic claims evaluate claim-gate behavior, not solver physics",
            }
        )
    if not rows:
        rows.append(
            {
                "benchmark_name": "unavailable",
                "num_cases": "unavailable",
                "accuracy": "unavailable",
                "detection_rate": "unavailable",
                "specificity": "unavailable",
                "false_allow": "unavailable",
                "false_block": "unavailable",
                "false_pass": "unavailable",
                "false_positive": "unavailable",
                "boundary_note": "benchmark metrics unavailable",
            }
        )
    return rows


def aggregate_evaluation(evaluation_root):
    root = Path(evaluation_root)
    paper = ensure_dir(root / "paper_tables")
    registry = read_csv(root / "construction_run_registry.csv")
    scores = read_csv(root / "construction_quality_score.csv")
    errors = read_csv(root / "construction_error_taxonomy.csv")
    comparison = _comparison_rows(root)
    ablations = _ablation_rows(root)
    benchmark_rows = _benchmark_summary_rows(root)

    write_csv(paper / "table_framework_level_comparison.csv", FRAMEWORK_COMPARISON_FIELDS, comparison)
    write_csv(paper / "table_ablation_study.csv", ABLATION_TABLE_FIELDS, ablations)
    write_csv(paper / "table_construction_error_taxonomy.csv", CONSTRUCTION_ERROR_FIELDS, errors)
    write_csv(paper / "table_evaluation_task_suite.csv", CONSTRUCTION_TASK_FIELDS, read_csv(root / "construction_task_suite.csv"))
    write_csv(paper / "table_evaluation_protocols.csv", CONSTRUCTION_METHOD_FIELDS, read_csv(root / "construction_method_protocols.csv"))
    write_csv(paper / "table_claim_and_scene_benchmark_summary.csv", BENCHMARK_SUMMARY_FIELDS, benchmark_rows)

    summary = {
        "registered_runs": len(registry),
        "measured_runs": len([row for row in registry if row.get("evidence_basis") in ("measured_run", "measured_solver_run")]),
        "synthetic_fixtures": len([row for row in registry if row.get("evidence_basis") == "synthetic_fixture"]),
        "not_run_rows": len([row for row in registry if row.get("evidence_basis") == "not_run"]),
        "score_rows": len(scores),
        "error_rows": len(errors),
        "boundary": "scores benchmark-construction quality only; no physical correctness certification",
    }
    write_json(root / "evaluation_summary.json", summary)
    write_text(root / "evaluation_report.md", evaluation_markdown(summary, comparison, ablations, benchmark_rows))
    return {
        "summary": summary,
        "comparison_rows": comparison,
        "ablation_rows": ablations,
        "benchmark_rows": benchmark_rows,
    }
