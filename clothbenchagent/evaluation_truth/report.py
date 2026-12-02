from pathlib import Path

from .compare import compare_system_to_reference
from .fields import (
    PHYSICS_METRIC_FIELDS,
    REFERENCE_REPLAY_FIELDS,
    TRAJECTORY_COMPARISON_FIELDS,
    TRUTH_SOURCE_FIELDS,
)
from .physics_metrics import compute_metrics_for_run
from .reference_replay import run_reference_replay
from .trajectory_io import find_trajectory_candidates, load_numeric_timeseries
from .validate_registry import validate_reference_registry
from ..utils import LOCAL_PATH_TOKENS, ensure_dir, read_csv, read_json, read_text, write_csv, write_json, write_text


def _sanitize_text(text):
    value = str(text or "")
    for token in LOCAL_PATH_TOKENS:
        value = value.replace(token, "artifact_label")
    return value


def _copy_public_tree(source, public_target):
    source = Path(source)
    public_target = ensure_dir(Path(public_target))
    for path in sorted(source.rglob("*")):
        if path.is_file():
            write_text(public_target / path.relative_to(source), _sanitize_text(read_text(path, "")))


def _first_existing(paths):
    for path in paths:
        if Path(path).exists():
            return Path(path)
    return None


def _metadata(root):
    root = Path(root)
    manifest_path = root / "run_case_manifest.json"
    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    cards = read_csv(root / "run_cards" / "run_card_summary.csv")
    scenes = read_csv(root / "scene_verification" / "scene_action_summary.csv")
    first_card = cards[0] if cards else {}
    first_scene = scenes[0] if scenes else {}
    return {
        "solver": first_card.get("solver") or first_scene.get("solver") or manifest.get("solver_name", manifest.get("solver", "unavailable")),
        "case_slug": first_card.get("case_slug") or first_scene.get("case_slug") or manifest.get("case", "unavailable"),
        "combo_id": first_card.get("combo_id") or first_scene.get("combo_id") or "case_level",
    }


def _available_trajectory(root):
    for path in find_trajectory_candidates(root):
        parsed = load_numeric_timeseries(path)
        if parsed.get("status") == "parsed":
            return path
    return None


def _artifact_label(path, root):
    if not path:
        return "unavailable"
    path = Path(path)
    try:
        return path.relative_to(root).as_posix()
    except Exception:
        return path.name


def _truth_row(source_id, source_type, solver, case_slug, combo_id, artifact, availability, measurement, supports, limitations, review, notes):
    row = {
        "truth_source_id": source_id,
        "source_type": source_type,
        "solver": solver,
        "case_slug": case_slug,
        "combo_id": combo_id,
        "source_artifact": str(artifact or "unavailable"),
        "availability_status": availability,
        "measurement_status": measurement,
        "supports": supports,
        "limitations": limitations,
        "human_review_required": review,
        "notes": notes,
    }
    return {field: row.get(field, "") for field in TRUTH_SOURCE_FIELDS}


def _truth_sources(root, meta, replay_row, comparison_row):
    root = Path(root)
    solver = meta["solver"]
    case_slug = meta["case_slug"]
    combo_id = meta["combo_id"]
    trajectory = _available_trajectory(root)
    telemetry = _first_existing([
        root / "normalized_telemetry" / "telemetry_index.csv",
        root / "normalized_telemetry.csv",
        root / "workspace" / "normalized_telemetry" / "telemetry_index.csv",
    ])
    scene = _first_existing([
        root / "scene_verification" / "scene_action_summary.csv",
        root / "paper_tables" / "table_scene_action_verification.csv",
    ])
    human = _first_existing([
        root / "paper_tables" / "table_human_review_final_status.csv",
        root / "human_review" / "agent_review_assist" / "author_decision_template.csv",
    ])
    rows = [
        _truth_row(
            "system_trajectory",
            "system_output",
            solver,
            case_slug,
            combo_id,
            _artifact_label(trajectory, root),
            "available" if trajectory else "unavailable",
            "measured" if trajectory else "unavailable",
            "diagnostic trajectory-derived metrics",
            "not a physical correctness ground truth",
            "yes",
            "parsed system trajectory/telemetry when available",
        ),
        _truth_row(
            "normalized_telemetry",
            "normalized_telemetry",
            solver,
            case_slug,
            combo_id,
            _artifact_label(telemetry, root),
            "available" if telemetry else "unavailable",
            "measured_or_summary" if telemetry else "unavailable",
            "metric extraction and missing-field audit",
            "missing values remain unavailable",
            "yes",
            "summary-level telemetry is acceptable when full timeseries is unavailable",
        ),
        _truth_row(
            replay_row.get("reference_id", "reference_replay"),
            "reference_replay",
            solver,
            case_slug,
            combo_id,
            replay_row.get("trajectory_artifact", "unavailable"),
            replay_row.get("availability_status", "unavailable"),
            replay_row.get("execution_status", "not_run"),
            "optional comparison against registered reference trajectory",
            "dry-run or unavailable reference does not imply solver failure",
            "yes",
            replay_row.get("notes", ""),
        ),
        _truth_row(
            "trajectory_comparison",
            "comparison",
            solver,
            case_slug,
            combo_id,
            comparison_row.get("reference_trajectory", "unavailable"),
            comparison_row.get("comparison_status", "unavailable"),
            comparison_row.get("comparison_status", "unavailable"),
            "diagnostic deviation fields",
            "comparison is not physical validation",
            "yes",
            comparison_row.get("notes", ""),
        ),
        _truth_row(
            "scene_action_gate",
            "scene_action_verification",
            solver,
            case_slug,
            combo_id,
            _artifact_label(scene, root),
            "available" if scene else "unavailable",
            "gate_summary" if scene else "unavailable",
            "intended scene/action evidence",
            "coarse action evidence only",
            "yes",
            "scene/action gate cannot certify exact physical validity",
        ),
        _truth_row(
            "human_review",
            "human_review",
            solver,
            case_slug,
            combo_id,
            _artifact_label(human, root),
            "available" if human else "unavailable",
            "author_decision_or_template" if human else "unavailable",
            "final paper interpretation boundary",
            "must be completed by author before final physical claims",
            "yes",
            "Agent recommendations are not final scientific decisions",
        ),
    ]
    return rows


def _coverage(rows, field, measured_values):
    total = len(rows)
    measured = len([row for row in rows if row.get(field) in measured_values])
    if total == 0:
        return "unavailable"
    return "{:.3f}".format(measured / float(total))


def _report_text(summary):
    return """# Evaluation Truth Report

## Scope
This layer records diagnostic physics metrics, optional reference replay status, and trajectory-comparison availability for ClothBenchAgent evidence packages.

It does not certify physical correctness, strict non-penetration, exact friction validity, or solver superiority.

## Summary
- solver: {solver}
- case: {case_slug}
- combo: {combo_id}
- physics metric coverage: {physics_metric_coverage}
- reference replay status: {reference_replay_status}
- trajectory comparison status: {trajectory_comparison_status}
- dry run: {dry_run}

## Boundary
Missing reference or telemetry fields are written as unavailable. Human review remains required for final physical interpretation.
""".format(**summary)


def write_evaluation_truth_package(run_dir=None, artifact_pack=None, output=None, dry_run=True, execute_reference=False):
    root = Path(run_dir or artifact_pack)
    out = ensure_dir(Path(output) if output else root / "evaluation_truth")
    paper = ensure_dir(root / "paper_tables")
    meta = _metadata(root)
    dry = bool(dry_run and not execute_reference)
    registry_validation = validate_reference_registry(root)
    replay_row = run_reference_replay(root, meta["solver"], meta["case_slug"], meta["combo_id"], dry_run=dry)
    metrics = compute_metrics_for_run(root, meta["solver"], meta["case_slug"], meta["combo_id"])
    comparison_row = compare_system_to_reference(root, meta["solver"], meta["case_slug"], meta["combo_id"], replay_row.get("trajectory_artifact"))
    truth_rows = _truth_sources(root, meta, replay_row, comparison_row)
    write_csv(out / "truth_source_inventory.csv", TRUTH_SOURCE_FIELDS, truth_rows)
    write_csv(out / "reference_replay_manifest.csv", REFERENCE_REPLAY_FIELDS, [replay_row])
    write_csv(out / "physics_metrics.csv", PHYSICS_METRIC_FIELDS, metrics)
    write_csv(out / "trajectory_comparison.csv", TRAJECTORY_COMPARISON_FIELDS, [comparison_row])
    write_csv(paper / "table_truth_source_inventory_paper_safe.csv", TRUTH_SOURCE_FIELDS, truth_rows)
    write_csv(paper / "table_physics_metrics_paper_safe.csv", PHYSICS_METRIC_FIELDS, metrics)
    write_csv(paper / "table_reference_replay_paper_safe.csv", REFERENCE_REPLAY_FIELDS, [replay_row])
    write_csv(paper / "table_trajectory_comparison_paper_safe.csv", TRAJECTORY_COMPARISON_FIELDS, [comparison_row])
    summary = {
        "solver": meta["solver"],
        "case_slug": meta["case_slug"],
        "combo_id": meta["combo_id"],
        "physics_metric_count": len(metrics),
        "physics_metric_coverage": _coverage(metrics, "metric_status", {"measured"}),
        "reference_replay_status": replay_row.get("availability_status", "unavailable"),
        "trajectory_comparison_status": comparison_row.get("comparison_status", "unavailable"),
        "reference_registry_validation_status": registry_validation.get("status", "unavailable"),
        "dry_run": "yes" if dry else "no",
        "boundary": "diagnostic evaluation-truth layer only; no physical correctness certification",
    }
    write_json(out / "evaluation_truth_summary.json", summary)
    write_text(out / "evaluation_truth_report.md", _report_text(summary))
    public = root / "public_release"
    if public.exists():
        _copy_public_tree(out, public / "evaluation_truth")
        for name in [
            "table_truth_source_inventory_paper_safe.csv",
            "table_physics_metrics_paper_safe.csv",
            "table_reference_replay_paper_safe.csv",
            "table_trajectory_comparison_paper_safe.csv",
        ]:
            src = paper / name
            if src.exists():
                write_text(public / "paper_tables" / name, _sanitize_text(read_text(src, "")))
    return {
        "root": root,
        "output": out,
        "summary": summary,
        "truth_sources": truth_rows,
        "metrics": metrics,
        "reference_replay": replay_row,
        "comparison": comparison_row,
        "reference_registry_validation": registry_validation,
    }
