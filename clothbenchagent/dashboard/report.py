from pathlib import Path
import shutil

from .collect import (
    CLAIM_RISK_FIELDS,
    EVIDENCE_COVERAGE_FIELDS,
    ABLATION_SUMMARY_MATRIX_FIELDS,
    FRAMEWORK_COMPARISON_MATRIX_FIELDS,
    MANIFEST_FIELDS,
    PAPER_USE_DECISION_FIELDS,
    PHYSICS_METRIC_MATRIX_FIELDS,
    REFERENCE_REPLAY_MATRIX_FIELDS,
    SOLVER_CASE_MATRIX_FIELDS,
    collect_dashboard,
)
from .render import dashboard_html
from ..utils import LOCAL_PATH_TOKENS, ensure_dir, read_text, write_csv, write_json, write_text


def _public_safe(path):
    text = read_text(path, "") if Path(path).exists() else str(path)
    return "no" if any(token in text for token in LOCAL_PATH_TOKENS) else "yes"


def _copy_public_dashboard(out, public):
    target = ensure_dir(public / "dashboard")
    for path in sorted(out.iterdir()):
        if path.is_file():
            shutil.copy2(str(path), str(target / path.name))


def write_dashboard(artifact_pack, output=None, strict=False):
    artifact_pack = Path(artifact_pack)
    out = ensure_dir(Path(output) if output else artifact_pack / "dashboard")
    data = collect_dashboard(artifact_pack)
    write_text(out / "index.html", dashboard_html(data))
    write_json(out / "dashboard_summary.json", data["summary"])
    write_csv(out / "solver_case_matrix.csv", SOLVER_CASE_MATRIX_FIELDS, data["solver_case_matrix"])
    write_csv(out / "evidence_coverage_matrix.csv", EVIDENCE_COVERAGE_FIELDS, data["evidence_coverage_matrix"])
    write_csv(out / "claim_risk_summary.csv", CLAIM_RISK_FIELDS, data["claim_risk_summary"])
    write_csv(out / "paper_use_decision_matrix.csv", PAPER_USE_DECISION_FIELDS, data["paper_use_decision_matrix"])
    write_csv(out / "physics_metric_matrix.csv", PHYSICS_METRIC_MATRIX_FIELDS, data["physics_metric_matrix"])
    write_csv(out / "reference_replay_matrix.csv", REFERENCE_REPLAY_MATRIX_FIELDS, data["reference_replay_matrix"])
    write_csv(out / "ablation_summary_matrix.csv", ABLATION_SUMMARY_MATRIX_FIELDS, data["ablation_summary_matrix"])
    write_csv(out / "framework_comparison_matrix.csv", FRAMEWORK_COMPARISON_MATRIX_FIELDS, data["framework_comparison_matrix"])
    manifest_rows = []
    for path in sorted(out.iterdir()):
        if path.is_file():
            manifest_rows.append(
                {
                    "relative_path": path.relative_to(out).as_posix(),
                    "artifact_type": "dashboard",
                    "public_safe": _public_safe(path),
                    "notes": "offline static dashboard artifact",
                }
            )
    write_csv(out / "dashboard_manifest.csv", MANIFEST_FIELDS, manifest_rows)
    public = artifact_pack / "public_release"
    if public.exists():
        _copy_public_dashboard(out, public)
    local_leak = any(row.get("public_safe") == "no" for row in manifest_rows)
    return {"dashboard_dir": out, "data": data, "local_path_leakage": local_leak}
