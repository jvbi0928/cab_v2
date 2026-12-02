from pathlib import Path

from .utils import ensure_dir, list_case_dirs, read_csv, read_json, write_csv, write_text
from .scene_verifier.repair_guard import validate_formal_execution_gate


EXECUTION_LIMITED_FIELDS = [
    "combo_id",
    "execution_limited_status",
    "reason",
    "probe_status",
    "repair_attempt_count",
    "formal_execution_allowed",
    "formal_execution_status",
    "timeout_seconds_or_unavailable",
    "frames_completed",
    "target_frames",
    "normalized_telemetry_row_written",
    "paper_use_level",
    "recommended_final_status",
    "human_review_required",
    "notes",
]

SCENE_REPAIR_FIELDS = [
    "combo_id",
    "attempt_count",
    "initial_scene_action_status",
    "final_scene_action_status",
    "repair_performed",
    "physical_logic_modified",
    "formal_execution_allowed",
    "paper_use_level",
    "human_review_required",
    "notes",
]

SUPERVISOR_FIELDS = [
    "case_slug",
    "case_name",
    "solver",
    "combo_id",
    "agent_run_dir",
    "normalized_telemetry_file",
    "execution_limited_summary_file",
    "execution_limited_status",
    "formal_execution_allowed",
    "placeholder_telemetry_added",
    "repair_summary_status",
    "scene_integrity_status",
    "recommended_final_status",
    "notes",
]

BASE_TELEMETRY_FIELDS = [
    "case_slug",
    "solver",
    "combo_id",
    "run_id",
    "frame",
    "time",
    "step_time_ms",
    "status_flag",
    "success_flag",
    "nonlinear_iters",
    "linear_or_pcg_iters",
    "line_search_iters",
    "contact_proxy_count",
    "energy",
    "kinetic_energy",
    "geometry_proxy",
    "mesh_export_path",
    "mesh_frame_path",
    "target_frames",
    "frames_completed",
    "notes",
]

PLAN_TELEMETRY_FIELDS = [
    "role",
    "resolution",
    "track_id",
    "contact_regime",
    "cloth_asset_id",
    "solver_reference_scene",
    "target_steps",
    "vertex_count",
    "layer_count",
    "sphere_translate_y",
    "dt_seconds",
    "friction",
    "required",
    "plan_notes",
]

IGNORED_COMBO_IDS = {"formal", "probe", "probe_attempt_1"}


def _ignored_combo_id(combo):
    combo = str(combo or "")
    return combo in IGNORED_COMBO_IDS or combo.startswith("probe_attempt_")


def _read_json_or_empty(path):
    if not path.exists():
        return {}
    try:
        return read_json(path)
    except Exception:
        return {}


def _read_csv_or_empty(path):
    try:
        return read_csv(path)
    except Exception:
        return []


def _rel(path, base):
    if path is None:
        return "unavailable"
    try:
        return Path(path).relative_to(base).as_posix()
    except Exception:
        return str(path)


def _csv_header(path):
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            line = f.readline().strip()
    except Exception:
        return []
    if not line:
        return []
    return [item.strip() for item in line.split(",")]


def _case_agent_run_dir(workspace, slug):
    root = ensure_dir(workspace / "agent_runs")
    preferred = root / ("agent_" + slug)
    if preferred.exists():
        return preferred

    manifests = sorted(root.glob("*/run_manifest.json"))
    for manifest_path in manifests:
        data = _read_json_or_empty(manifest_path)
        if data.get("case_slug") == slug:
            return manifest_path.parent
    ensure_dir(preferred)
    return preferred


def _combo_key(row):
    return (
        row.get("combo_id")
        or row.get("run_id")
        or row.get("combo_run_id")
        or row.get("combo")
        or row.get("case_variant")
        or "case_level"
    )


def _row_matches_combo(row, combo_id):
    combo = str(combo_id or "case_level")
    if combo == "case_level":
        return True
    candidates = []
    for key in ("combo_id", "run_id", "combo_run_id", "combo", "case_variant"):
        value = str(row.get(key, "") or "")
        if value:
            candidates.append(value)
    for value in candidates:
        if value == combo or value.startswith(combo + "_") or combo.startswith(value + "_"):
            return True
    return False


def _rows_for_combo(rows, combo_id):
    return [row for row in rows if _row_matches_combo(row, combo_id)]


def _scene_rows_for_combo(rows, combo_id):
    matched = _rows_for_combo(rows, combo_id)
    if matched:
        return matched
    if str(combo_id or "") != "case_level":
        return [row for row in rows if _combo_key(row) == "case_level"]
    return []


def _int_or_none(value):
    try:
        return int(float(value))
    except Exception:
        return None


def _max_int(rows, field):
    values = []
    for row in rows:
        value = _int_or_none(row.get(field))
        if value is not None:
            values.append(value)
    return max(values) if values else None


def _case_target_frames(case_meta):
    run_case = case_meta.get("canonical_scene_spec", {}).get("run_case_execution", {})
    value = run_case.get("effective_frame_count", case_meta.get("default_frame_count"))
    return _int_or_none(value)


def _combo_target_frames(case_meta, combo_id):
    default = _case_target_frames(case_meta)
    run_case = case_meta.get("canonical_scene_spec", {}).get("run_case_execution", {})
    if run_case.get("frame_count_source") == "human_cli_parameter":
        return default
    combo = str(combo_id or "")
    for item in case_meta.get("experiment_plan", []):
        plan_combo = str(item.get("combo_id", "") or "")
        if not plan_combo:
            continue
        if combo == plan_combo or combo.startswith(plan_combo + "_"):
            for field in ("target_steps", "frame_count", "frames"):
                target = _int_or_none(item.get(field))
                if target is not None:
                    return target
    return default


def _experiment_plan_by_combo(case_meta):
    result = {}
    for item in case_meta.get("experiment_plan", []):
        combo = str(item.get("combo_id", "") or "")
        if combo:
            result[combo] = dict(item)
    if not result:
        result["case_level"] = {"combo_id": "case_level"}
    return result


def _manifest_runs(agent_dir):
    manifest = _read_json_or_empty(agent_dir / "run_manifest.json")
    runs = manifest.get("runs", [])
    if not isinstance(runs, list):
        runs = []
    return manifest, [row for row in runs if isinstance(row, dict)]


def _telemetry_path(agent_dir, slug):
    preferred = agent_dir / ("normalized_telemetry_" + slug + ".csv")
    if preferred.exists():
        return preferred
    candidates = sorted(agent_dir.glob("normalized_telemetry*.csv"))
    if candidates:
        return candidates[0]
    return preferred


def _scene_integrity_rows(workspace, slug):
    path = workspace / "paper_tables" / "table_scene_integrity_check.csv"
    rows = [row for row in _read_csv_or_empty(path) if row.get("case_slug") == slug]
    return path, rows


def _repair_rows(agent_dir):
    return _read_csv_or_empty(agent_dir / "scene_repair_summary.csv")


def _limited_rows(agent_dir):
    return _read_csv_or_empty(agent_dir / "execution_limited_summary.csv")


def _status_texts(rows):
    values = []
    for row in rows:
        for key in ("status", "status_flag", "returncode", "execution_limited_status", "formal_execution_status"):
            value = str(row.get(key, "") or "").strip()
            if value:
                values.append(value.lower())
    return values


def _run_returncode_is_success(run):
    value = str(run.get("returncode", "") or "").strip().lower()
    return value in {"0", "success", "ok"}


def _run_returncode_is_nonzero(run):
    value = str(run.get("returncode", "") or "").strip().lower()
    if value in {"", "0", "success", "ok", "not recorded", "unavailable"}:
        return False
    return True


def _scene_status(scene_rows):
    for row in scene_rows:
        status = str(row.get("scene_integrity_status", "") or "").strip()
        if status:
            return status
    return "unavailable"


def _repair_final_status(repair_rows):
    statuses = []
    for row in repair_rows:
        status = str(row.get("final_scene_action_status", "") or "").strip()
        if status:
            statuses.append(status)
    if not statuses:
        return "unavailable"
    if any(status == "FAIL_AFTER_REPAIR" or status.startswith("FAIL") for status in statuses):
        return "FAIL_AFTER_REPAIR"
    return "|".join(statuses)


def _repair_attempt_count(repair_rows):
    values = []
    for row in repair_rows:
        value = _int_or_none(row.get("attempt_count") or row.get("repair_attempt_count"))
        if value is not None:
            values.append(value)
    return max(values) if values else 0


def _probe_status(repair_rows, scene_rows):
    for row in repair_rows:
        for key in ("initial_scene_action_status", "probe_status", "final_scene_action_status"):
            value = str(row.get(key, "") or "").strip()
            if value:
                return value
    for row in scene_rows:
        value = str(row.get("scene_action_status", "") or "").strip()
        if value:
            return value
    return "unavailable"


def _existing_limited_status(limited_rows):
    for row in limited_rows:
        status = str(row.get("execution_limited_status", "") or "").strip()
        if status and status.lower() not in {"unavailable", "not recorded", "pending agent execution"}:
            return status, row
    return None, None


def _target_text(value):
    return str(value) if value is not None else "unavailable"


def _status_from_evidence(combo_id, telemetry_rows, run_rows, scene_rows, repair_rows, limited_rows, target_frames):
    reasons = []
    repair_status = _repair_final_status(repair_rows)
    scene_status = _scene_status(scene_rows)
    existing_status, existing_row = _existing_limited_status(limited_rows)

    if scene_status == "FAIL_SCENE_INTEGRITY":
        reason = "; ".join(row.get("notes", "") for row in scene_rows if row.get("notes")) or "scene integrity gate failed"
        return "FAIL_SCENE_INTEGRITY", reason
    if repair_status == "FAIL_AFTER_REPAIR":
        return "FAIL_AFTER_REPAIR", "bounded probe repair did not produce a scene-valid mapping"

    texts = _status_texts(telemetry_rows + run_rows)
    max_frame = _max_int(telemetry_rows, "frame")
    if (
        target_frames is not None
        and max_frame is not None
        and max_frame >= target_frames
        and any(text in {"success", "completed", "solver_exit_0"} for text in texts)
    ):
        return "not_limited", "current telemetry reached target frames and scene-integrity did not fail"
    if any("timeout" in text or text == "124" for text in texts):
        return "timeout", "solver execution reached timeout or recorded timeout status"
    if any("missing_telemetry" in text for text in texts):
        return "missing_telemetry", "normalized telemetry placeholder records missing telemetry"
    if any("partial" in text for text in texts):
        return "partial", "normalized telemetry placeholder or run status records partial execution"
    if any("manual" in text or "setup" in text or "dependency" in text or "unavailable" in text for text in texts):
        return "manual_setup_required", "solver execution unavailable because setup/dependency/runtime evidence is incomplete"
    if any("fail" in text or "error" in text for text in texts):
        return "failed", "solver execution recorded a failure or error status"
    if run_rows and all(_run_returncode_is_nonzero(row) for row in run_rows):
        return "failed", "all matching run_manifest entries have nonzero returncode"

    if not telemetry_rows:
        if run_rows and any(_run_returncode_is_success(row) for row in run_rows):
            return "missing_telemetry", "run_manifest records execution but normalized telemetry is missing"
        return "missing_telemetry", "no normalized telemetry rows were available for this combo"
    if target_frames is not None and max_frame is not None and max_frame < target_frames:
        return "partial", "normalized telemetry stops before target frame count"
    if existing_status and existing_status != "not_limited":
        return existing_status, existing_row.get("reason", "existing execution_limited_summary.csv status")
    if existing_status == "not_limited":
        return "not_limited", existing_row.get("reason", "existing execution_limited_summary.csv status")
    return "not_limited", "telemetry rows are present and no execution-limited evidence was detected"


def _formal_execution_allowed(status, run_rows, repair_gate=None):
    repair_gate = repair_gate or {}
    if repair_gate.get("formal_execution_allowed") == "no":
        return "no"
    if repair_gate.get("formal_execution_allowed") == "requires_author_decision":
        return "requires_author_decision"
    status_l = str(status or "").lower()
    if status_l in {"fail_after_repair", "fail_scene_integrity", "manual_setup_required"}:
        return "no"
    if status_l == "missing_telemetry" and not run_rows:
        return "no"
    return "yes"


def _formal_execution_status(status):
    mapping = {
        "not_limited": "completed",
        "timeout": "timeout",
        "partial": "partial",
        "failed": "failed",
        "missing_telemetry": "completed_or_attempted_without_normalized_telemetry",
        "manual_setup_required": "not_run",
        "FAIL_AFTER_REPAIR": "not_run",
        "FAIL_SCENE_INTEGRITY": "not_usable_for_scene_claims",
    }
    return mapping.get(status, status or "unavailable")


def _paper_use_level(status):
    if status == "not_limited":
        return "execution evidence only"
    if status == "FAIL_AFTER_REPAIR":
        return "mapping failure evidence only"
    if status == "FAIL_SCENE_INTEGRITY":
        return "scene-integrity failure evidence only"
    if status in {"timeout", "partial"}:
        return "execution-limited evidence only"
    return "failure or missing-telemetry evidence only"


def _recommended_final_status(status):
    return "accepted with wording revision" if status == "not_limited" else "not used in main text"


def _timeout_value(run_rows):
    for row in run_rows:
        for key in ("timeout_seconds", "timeout", "timeout_seconds_or_unavailable"):
            value = row.get(key)
            if value not in (None, "", "unavailable"):
                return value
    return "unavailable"


def _status_flag_for_telemetry(status):
    if status == "not_limited":
        return "completed"
    return status


def _telemetry_fields(path, case_meta):
    fields = _csv_header(path)
    if not fields:
        fields = []
    for field in BASE_TELEMETRY_FIELDS:
        if field not in fields:
            fields.append(field)
    for field in case_meta.get("required_telemetry", []):
        safe = str(field).strip().replace(" ", "_").replace("-", "_")
        if safe and safe not in fields:
            fields.append(safe)
    for field in PLAN_TELEMETRY_FIELDS:
        if field not in fields:
            fields.append(field)
    return fields


def _has_telemetry_for_combo(rows, combo_id):
    return bool(_rows_for_combo(rows, combo_id))


def _placeholder_row(fields, case_meta, solver, combo_id, plan, status, frames_completed, target_frames, reason):
    row = dict((field, "unavailable") for field in fields)
    for field in fields:
        if "path" in field.lower() or "mesh" in field.lower() or "keyframe" in field.lower():
            row[field] = "not_applicable"
    row.update(
        {
            "case_slug": case_meta.get("scene", combo_id) if "case_slug" not in row else row.get("case_slug", "unavailable"),
            "solver": solver,
            "combo_id": combo_id,
            "run_id": combo_id,
            "frame": _target_text(frames_completed),
            "time": "unavailable",
            "status_flag": _status_flag_for_telemetry(status),
            "success_flag": "yes" if status == "not_limited" else "no",
            "target_frames": _target_text(target_frames),
            "frames_completed": _target_text(frames_completed),
            "notes": "supervisor placeholder: {}; missing quantities are unavailable".format(reason),
        }
    )
    if "plan_notes" in row:
        row["plan_notes"] = plan.get("notes", "unavailable")
    for key, value in plan.items():
        if key in {"combo_id", "run_id", "case_slug", "solver", "frame", "status_flag", "success_flag", "notes"}:
            continue
        if key in row:
            row[key] = value
    return row


def _write_or_update_telemetry(path, slug, case_meta, solver, combo_id, plan, status, frames_completed, target_frames, reason):
    rows = _read_csv_or_empty(path)
    fields = _telemetry_fields(path, case_meta)
    for row in rows:
        for field in fields:
            row.setdefault(field, "unavailable")
        if not row.get("case_slug"):
            row["case_slug"] = slug
    if _has_telemetry_for_combo(rows, combo_id):
        write_csv(path, fields, rows)
        return "no"
    placeholder = _placeholder_row(fields, case_meta, solver, combo_id, plan, status, frames_completed, target_frames, reason)
    placeholder["case_slug"] = slug
    rows.append(placeholder)
    write_csv(path, fields, rows)
    return "yes"


def _scene_repair_fallback_row(combo_id, status, formal_allowed, paper_use_level, scene_rows):
    if status == "FAIL_SCENE_INTEGRITY":
        final_status = "FAIL_SCENE_ACTION"
        initial_status = "FAIL_SCENE_ACTION"
        notes = "supervisor fallback from scene-integrity failure; no Agent repair summary was recorded"
    elif status == "FAIL_AFTER_REPAIR":
        final_status = "FAIL_AFTER_REPAIR"
        initial_status = "FAIL_SCENE_ACTION"
        notes = "supervisor fallback from execution-limited FAIL_AFTER_REPAIR status"
    else:
        scene_status = _probe_status([], scene_rows)
        final_status = scene_status if scene_status != "unavailable" else "requires author verification"
        initial_status = final_status
        notes = "supervisor fallback; Agent scene_repair_summary.csv was not recorded"
    return {
        "combo_id": combo_id,
        "attempt_count": "0",
        "initial_scene_action_status": initial_status,
        "final_scene_action_status": final_status,
        "repair_performed": "not_recorded_by_agent",
        "physical_logic_modified": "no_or_requires_author_verification",
        "formal_execution_allowed": formal_allowed,
        "paper_use_level": paper_use_level,
        "human_review_required": "yes",
        "notes": notes,
    }


def _ensure_scene_repair_summary(agent_dir, combos, status_by_combo, scene_rows_by_combo):
    path = agent_dir / "scene_repair_summary.csv"
    rows = _read_csv_or_empty(path)
    fields = _csv_header(path) or list(SCENE_REPAIR_FIELDS)
    for field in SCENE_REPAIR_FIELDS:
        if field not in fields:
            fields.append(field)
    existing = set(_combo_key(row) for row in rows)
    for row in rows:
        for field in fields:
            row.setdefault(field, "unavailable")
        combo_id = _combo_key(row)
        repair_performed = str(row.get("repair_performed", "") or "").strip()
        if combo_id in status_by_combo and repair_performed in {"not_recorded_by_agent", "no_supervisor_fallback", ""}:
            status_row = status_by_combo[combo_id]
            fallback = _scene_repair_fallback_row(
                combo_id,
                status_row["execution_limited_status"],
                status_row["formal_execution_allowed"],
                status_row["paper_use_level"],
                scene_rows_by_combo.get(combo_id, []),
            )
            row.update(fallback)
    for combo_id in combos:
        if combo_id in existing:
            continue
        status_row = status_by_combo[combo_id]
        rows.append(
            _scene_repair_fallback_row(
                combo_id,
                status_row["execution_limited_status"],
                status_row["formal_execution_allowed"],
                status_row["paper_use_level"],
                scene_rows_by_combo.get(combo_id, []),
            )
        )
    write_csv(path, fields, rows)
    return path


def _all_combo_ids(case_meta, telemetry_rows, run_rows, scene_rows, limited_rows):
    plans = _experiment_plan_by_combo(case_meta)
    ordered = list(plans.keys())
    has_plan_combos = ordered != ["case_level"]
    for rows in (telemetry_rows, run_rows, limited_rows):
        for row in rows:
            combo = _combo_key(row)
            if _ignored_combo_id(combo):
                continue
            if combo and combo not in ordered:
                ordered.append(combo)
                plans.setdefault(combo, {"combo_id": combo})
    for row in scene_rows:
        combo = _combo_key(row)
        if _ignored_combo_id(combo):
            continue
        if has_plan_combos and combo == "case_level":
            continue
        if combo and combo not in ordered:
            ordered.append(combo)
            plans.setdefault(combo, {"combo_id": combo})
    expanded = set()
    for combo in ordered:
        for candidate in ordered:
            if candidate != combo and candidate.startswith(combo + "_"):
                expanded.add(combo)
                break
    if expanded:
        ordered = [combo for combo in ordered if combo not in expanded]
    return ordered, plans


def _case_rows(workspace, case_dir):
    case_meta = read_json(case_dir / "case.json")
    slug = case_dir.name
    case_name = case_meta.get("case_name", slug)
    solver = case_meta.get("solver", "unavailable")
    agent_dir = _case_agent_run_dir(workspace, slug)
    manifest, run_rows_all = _manifest_runs(agent_dir)
    if manifest.get("solver"):
        solver = manifest.get("solver")
    telemetry_file = _telemetry_path(agent_dir, slug)
    telemetry_rows_all = _read_csv_or_empty(telemetry_file)
    scene_path, scene_rows_all = _scene_integrity_rows(workspace, slug)
    limited_rows_all = _limited_rows(agent_dir)
    combos, plans = _all_combo_ids(case_meta, telemetry_rows_all, run_rows_all, scene_rows_all, limited_rows_all)

    status_rows = {}
    scene_rows_by_combo = {}
    limited_out = []
    supervisor_rows = []
    repair_gate = validate_formal_execution_gate(agent_dir)

    for combo_id in combos:
        plan = plans.get(combo_id, {"combo_id": combo_id})
        telemetry_rows = _rows_for_combo(telemetry_rows_all, combo_id)
        run_rows = _rows_for_combo(run_rows_all, combo_id)
        scene_rows = _scene_rows_for_combo(scene_rows_all, combo_id)
        limited_rows = _rows_for_combo(limited_rows_all, combo_id)
        repair_rows = _rows_for_combo(_repair_rows(agent_dir), combo_id)
        target_frames = _combo_target_frames(case_meta, combo_id)

        status, reason = _status_from_evidence(
            combo_id,
            telemetry_rows,
            run_rows,
            scene_rows,
            repair_rows,
            limited_rows,
            target_frames,
        )
        max_frame = _max_int(telemetry_rows, "frame")
        if max_frame is None:
            max_frame = _max_int(run_rows, "frames_completed")
        formal_allowed = _formal_execution_allowed(status, run_rows, repair_gate=repair_gate)
        formal_status = _formal_execution_status(status)
        paper_use_level = _paper_use_level(status)
        recommended_status = _recommended_final_status(status)
        repair_summary_status = _repair_final_status(repair_rows)
        if repair_summary_status == "unavailable" and status == "FAIL_SCENE_INTEGRITY":
            repair_summary_status = "FAIL_SCENE_ACTION"
        elif status == "FAIL_AFTER_REPAIR":
            repair_summary_status = "FAIL_AFTER_REPAIR"
        placeholder_added = _write_or_update_telemetry(
            telemetry_file,
            slug,
            case_meta,
            solver,
            combo_id,
            plan,
            status,
            max_frame,
            target_frames,
            reason,
        )
        telemetry_rows_all = _read_csv_or_empty(telemetry_file)

        limited_row = {
            "combo_id": combo_id,
            "execution_limited_status": status,
            "reason": reason,
            "probe_status": _probe_status(repair_rows, scene_rows),
            "repair_attempt_count": str(_repair_attempt_count(repair_rows)),
            "formal_execution_allowed": formal_allowed,
            "formal_execution_status": formal_status,
            "timeout_seconds_or_unavailable": _timeout_value(run_rows),
            "frames_completed": _target_text(max_frame),
            "target_frames": _target_text(target_frames),
            "normalized_telemetry_row_written": "yes",
            "paper_use_level": paper_use_level,
            "recommended_final_status": recommended_status,
            "human_review_required": "yes",
            "notes": "Execution supervisor normalized status; repair_guard_status={}; this does not certify physical correctness.".format(repair_gate.get("repair_guard_status", "unavailable")),
        }
        status_rows[combo_id] = limited_row
        scene_rows_by_combo[combo_id] = scene_rows
        limited_out.append(limited_row)
        supervisor_rows.append(
            {
                "case_slug": slug,
                "case_name": case_name,
                "solver": solver,
                "combo_id": combo_id,
                "agent_run_dir": _rel(agent_dir, workspace),
                "normalized_telemetry_file": _rel(telemetry_file, workspace),
                "execution_limited_summary_file": _rel(agent_dir / "execution_limited_summary.csv", workspace),
                "execution_limited_status": status,
                "formal_execution_allowed": formal_allowed,
                "placeholder_telemetry_added": placeholder_added,
                "repair_summary_status": repair_summary_status,
                "scene_integrity_status": _scene_status(scene_rows),
                "recommended_final_status": recommended_status,
                "notes": reason,
            }
        )

    existing_limited_fields = _csv_header(agent_dir / "execution_limited_summary.csv")
    fields = list(EXECUTION_LIMITED_FIELDS)
    for field in existing_limited_fields:
        if field not in fields:
            fields.append(field)
    for row in limited_out:
        for field in fields:
            row.setdefault(field, "unavailable")
    write_csv(agent_dir / "execution_limited_summary.csv", fields, limited_out)
    _ensure_scene_repair_summary(agent_dir, combos, status_rows, scene_rows_by_combo)
    return supervisor_rows


def supervise_execution(workspace: Path, case_slug=None):
    workspace = Path(workspace)
    rows = []
    for case_dir in list_case_dirs(workspace):
        if case_slug and case_dir.name != case_slug:
            continue
        rows.extend(_case_rows(workspace, case_dir))

    out = ensure_dir(workspace / "execution_supervision")
    write_csv(out / "execution_supervisor_summary.csv", SUPERVISOR_FIELDS, rows)
    ensure_dir(workspace / "paper_tables")
    write_csv(workspace / "paper_tables" / "table_execution_supervisor_summary.csv", SUPERVISOR_FIELDS, rows)

    fail_rows = [
        row
        for row in rows
        if row.get("execution_limited_status") not in ("not_limited", "completed", "success")
    ]
    lines = [
        "# Execution Supervisor Report",
        "",
        "This report normalizes execution status after Agent execution and scene-integrity checking. It creates failure-safe telemetry and execution-limited rows when a solver run times out, fails scene-action checks, lacks telemetry, or requires manual setup. It does not certify physical correctness.",
        "",
        "- rows: {}".format(len(rows)),
        "- execution-limited or failed rows: {}".format(len(fail_rows)),
        "",
        "## Findings",
    ]
    for row in rows:
        lines.append(
            "- [{status}] {case}/{combo}: {notes}".format(
                status=row.get("execution_limited_status", "unavailable"),
                case=row.get("case_slug", "unavailable"),
                combo=row.get("combo_id", "case_level"),
                notes=row.get("notes", "unavailable"),
            )
        )
    write_text(out / "execution_supervisor_report.md", "\n".join(lines) + "\n")
    return rows
