"""Construction-stage funnel derived from inventory and common-audit rows."""

from pathlib import Path

from .fields import STAGE_FUNNEL_FIELDS
from ..utils import read_csv, write_csv


STAGES = {
    1: "S1 Repository inspected",
    2: "S2 Native entry discovered",
    3: "S3 Scene/config instantiated",
    4: "S4 Executable output",
    5: "S5 Scene/action verified",
    6: "S6 Evidence-complete package accepted",
}


def _truth(value):
    return str(value).strip().lower() in {"1", "yes", "true", "pass"}


def _native_entry_evidence(root):
    root = Path(root)
    candidates = [
        root / "selected_reference_driver.md",
        root / "reference_driver_discovery_report.md",
        root / "baseline_run_manifest.json",
    ]
    candidates.extend(sorted(root.glob("workspace/agent_runs/*/selected_reference_driver.md")))
    candidates.extend(sorted(root.glob("workspace/agent_runs/*/reference_driver_discovery_report.md")))
    candidates.extend(sorted(root.glob("scripts/*")))
    return next((path for path in candidates if path.exists() and path.is_file()), None)


def _scene_evidence(root):
    root = Path(root)
    candidates = [
        root / "canonical_scene_spec.yaml",
        root / "baseline_run_manifest.json",
    ]
    candidates.extend(sorted(root.glob("configs/*.json")))
    candidates.extend(sorted(root.glob("workspace/agent_runs/*/baseline_scene_adapter.json")))
    return next((path for path in candidates if path.exists() and path.is_file()), None)


def build_stage_funnel(inventory_rows, audit_rows):
    audit_by_uid = {row["run_uid"]: row for row in audit_rows}
    output = []
    for inventory in inventory_rows:
        audit = audit_by_uid.get(inventory["run_uid"], {})
        reached = 0
        evidence = Path(inventory["source_root"])
        if inventory.get("solver_repo_path"):
            reached = 1
            evidence = Path(inventory["solver_repo_path"])
        native = _native_entry_evidence(inventory["source_root"])
        if reached >= 1 and native:
            reached = 2
            evidence = native
        scene = _scene_evidence(inventory["source_root"])
        if reached >= 2 and scene:
            reached = 3
            evidence = scene
        if reached >= 3 and _truth(audit.get("exec")):
            reached = 4
            evidence = Path(inventory.get("raw_log_path") or inventory["source_root"])
        if reached >= 4 and _truth(audit.get("scene_action_valid")):
            reached = 5
            evidence = Path(audit.get("audit_report_path") or inventory["source_root"])
        if reached >= 5 and _truth(audit.get("accepted")):
            reached = 6
            evidence = Path(audit.get("audit_report_path") or inventory["source_root"])
        output.append(
            {
                "run_uid": inventory["run_uid"],
                "method_id": inventory["method_id"],
                "task_id": inventory["task_id"],
                "native_scene_condition": inventory["native_scene_condition"],
                "reached_stage": reached,
                "stage_label": STAGES.get(reached, "S0 Not started"),
                "construction_progress_score": "{:.3f}".format(float(reached) / 6.0),
                "evidence_path": str(evidence),
            }
        )
    return output


def write_stage_funnel(inventory_path, audit_path, output_path):
    rows = build_stage_funnel(read_csv(Path(inventory_path)), read_csv(Path(audit_path)))
    write_csv(Path(output_path), STAGE_FUNNEL_FIELDS, rows)
    return rows
