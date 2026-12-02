from pathlib import Path

from .fields import REPAIR_POLICY_FIELDS
from ..utils import read_csv, read_text, write_csv


ALLOWED_REPAIR_OPERATIONS = [
    "asset_path_or_supported_format_selection",
    "coordinate_axis_mapping",
    "mesh_face_winding_correction",
    "scale_translate_rotate_in_scene_adapter",
    "scene_adapter_field_name_binding",
    "runner_argument_binding",
    "fixed_handle_or_dbc_scene_mapping",
    "obstacle_sphere_wedge_plane_binding",
    "logging_export_parser_postprocess",
]

FORBIDDEN_REPAIR_OPERATIONS = [
    "contact_formulation",
    "friction_law",
    "material_model",
    "time_integration_scheme",
    "collision_response_logic",
    "solver_stopping_criteria",
]


def _norm(text):
    return str(text or "").lower().replace("-", "_").replace(" ", "_")


def _classify_operation(text, allowed_operations=None, forbidden_operations=None):
    norm = _norm(text)
    forbidden_operations = list(forbidden_operations or FORBIDDEN_REPAIR_OPERATIONS)
    allowed_operations = list(allowed_operations or ALLOWED_REPAIR_OPERATIONS)
    for item in forbidden_operations:
        if item in norm:
            return item, "forbidden"
    for item in allowed_operations:
        if item in norm:
            return item, "allowed"
    if "face" in norm and "winding" in norm:
        return "mesh_face_winding_correction", "allowed"
    if "axis" in norm or "coordinate" in norm:
        return "coordinate_axis_mapping", "allowed"
    if "translate" in norm or "rotate" in norm or "scale" in norm:
        return "scale_translate_rotate_in_scene_adapter", "allowed"
    if "logging" in norm or "export" in norm or "parser" in norm or "postprocess" in norm:
        return "logging_export_parser_postprocess", "allowed"
    return "unclassified", "unknown"


def _physical_logic(row_text):
    norm = _norm(row_text)
    if "physical_logic_modified" in norm and "yes" in norm:
        return "yes"
    if "requires_author_verification" in norm or "requires author verification" in norm:
        return "requires_author_verification"
    return "no"


def _rows_from_csv(path):
    rows = []
    for row in read_csv(path):
        text = " ".join(str(value) for value in row.values())
        rows.append((path.name, row.get("attempt") or row.get("attempt_id") or str(len(rows)), text, row))
    return rows


def check_repair_policy(run_dir, case_slug, solver, combo_id="case_level"):
    from .evidence import find_agent_run_dir, load_task_contract
    from .repair_guard import collect_repair_guard_policy_rows

    agent_dir = find_agent_run_dir(run_dir)
    contract = load_task_contract(run_dir)
    allowed_operations = contract.get("allowed_repair_operations", []) or ALLOWED_REPAIR_OPERATIONS
    forbidden_operations = contract.get("forbidden_repair_operations", []) or FORBIDDEN_REPAIR_OPERATIONS
    try:
        max_attempts = int((contract.get("execution_policy") or {}).get("max_repair_attempts", 3))
    except (TypeError, ValueError):
        max_attempts = 2
    inputs = []
    for name in ["scene_repair_summary.csv", "placement_repair_report.csv"]:
        path = agent_dir / name
        if path.exists():
            inputs.extend(_rows_from_csv(path))
    for path in sorted(agent_dir.glob("scene_adapter_patch_summary_attempt_*.csv")):
        inputs.extend(_rows_from_csv(path))
    for path in sorted(agent_dir.glob("scene_repair_diagnosis_attempt_*.md")):
        inputs.append((path.name, path.stem.split("_")[-1], read_text(path, ""), {}))

    rows = []
    for artifact, attempt, text, raw in inputs:
        category, kind = _classify_operation(text, allowed_operations, forbidden_operations)
        physical = raw.get("physical_logic_modified", "") or _physical_logic(text)
        try:
            attempt_number = int(str(attempt).strip())
        except (TypeError, ValueError):
            attempt_number = -1
        if attempt_number > max_attempts:
            status = "FAIL"
            decision = "repair attempt exceeds task-contract max_repair_attempts={}".format(max_attempts)
        elif kind == "forbidden" or _norm(physical) == "yes":
            status = "FAIL"
            decision = "forbidden physical repair operation or physical_logic_modified=yes detected"
        elif kind == "allowed" and _norm(physical) == "no":
            status = "PASS"
            decision = "repair operation stays within non-physical boundary"
        else:
            status = "WARN"
            decision = "repair operation category or physical-logic boundary requires author verification"
        rows.append(
            {
                "case_slug": case_slug,
                "solver": solver,
                "combo_id": combo_id,
                "attempt_id": attempt,
                "reported_repair_operation": text[:240],
                "operation_category": category,
                "status": status,
                "physical_logic_modified": physical or "requires_author_verification",
                "evidence_artifact": artifact,
                "decision": decision,
            }
        )
    rows.extend(collect_repair_guard_policy_rows(run_dir, case_slug, solver, combo_id=combo_id))
    return rows


def write_repair_policy_check(path, rows):
    write_csv(Path(path), REPAIR_POLICY_FIELDS, rows)
