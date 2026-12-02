"""Method-neutral post-hoc audit for historical construction runs."""

import hashlib
import json
import os
import re
from pathlib import Path

from .fields import (
    COMMON_AUDIT_FIELDS,
    COMMON_AUDIT_FINDING_FIELDS,
    ENDPOINT_SUMMARY_FIELDS,
    SOURCE_PACKAGE_FIELDS,
)
from ..utils import ensure_dir, read_csv, read_json, write_csv, write_json, write_text


AUDIT_VERSION = "common-audit-v1"
PASS = "PASS"
FAIL = "FAIL"
NA = "NA"
TEXT_SUFFIXES = {".json", ".csv", ".md", ".txt", ".yaml", ".yml", ".log"}
MESH_SUFFIXES = {".obj", ".ply", ".vtk", ".vtu", ".msh"}
NONFINITE_MESH_TOKEN = re.compile(
    rb"(?<![A-Za-z0-9_])[-+]?(?:nan|inf(?:inity)?)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


def _configured_audit_version(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    match = re.search(r'^\s*version\s*:\s*["\']?([^"\'\s#]+)', text, re.MULTILINE)
    return match.group(1) if match else AUDIT_VERSION


def _truth(value):
    return str(value).strip().lower() in {"1", "yes", "true", "pass", "accepted"}


def _sha256(path):
    path = Path(path)
    if not path.exists() or not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_hash(root):
    root = Path(root)
    digest = hashlib.sha256()
    if not root.exists() or not root.is_dir():
        return ""
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(_sha256(path).encode("ascii"))
    return digest.hexdigest()


def _safe_json(path):
    try:
        return read_json(Path(path))
    except Exception:
        return {}


def _existing(row, key):
    value = row.get(key)
    if not value:
        return None
    path = Path(value)
    return path if path.exists() else None


def _candidate_files(row):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    files = []
    exact = [
        root / "run_summary.json",
        root / "baseline_run_manifest.json",
        root / "run_case_manifest.json",
        root / "preflight_report.md",
        root / "claim_boundary_notes.md",
        root / "physical_modification_report.md",
        root / "available_telemetry.csv",
        root / "generated_files_inventory.csv",
        root / "execution_log.txt",
        root / "agent_execution_stdout.txt",
        root / "run_cards" / "run_card_summary.csv",
        root / "scene_verification" / "scene_action_score.csv",
        root / "scene_verification" / "scene_action_summary.csv",
    ]
    if artifact:
        exact.extend(
            [
                artifact / "scene_verification" / "scene_action_score.csv",
                artifact / "scene_verification" / "scene_action_summary.csv",
                artifact / "paper_tables" / "table_scene_action_verification.csv",
                artifact / "paper_tables" / "table_human_review_final_status.csv",
                artifact / "paper_tables" / "table_bounded_repair_policy_check.csv",
                artifact / "execution_supervision" / "execution_supervisor_summary.csv",
                artifact / "execution_limited" / "execution_limited_summary.csv",
                artifact / "normalized_telemetry" / "telemetry_index.csv",
                artifact / "claim_gate" / "typed_claim_gate_report.csv",
                artifact / "claim_gate" / "claim_gate_summary.csv",
                artifact / "artifact_manifest.csv",
                artifact / "artifact_manifest_v6.csv",
            ]
        )
    exact.extend(sorted(root.glob("configs/*.json")))
    exact.extend(sorted(root.glob("*.py")))
    exact.extend(sorted(root.glob("workspace/agent_runs/*/run_manifest.json")))
    exact.extend(sorted(root.glob("workspace/agent_runs/*/execution_log*.txt")))
    exact.extend(sorted(root.glob("workspace/agent_runs/*/scene_integrity_attempt_*.csv")))
    exact.extend(sorted(root.glob("workspace/agent_runs/*/*motion*trace*.csv")))
    seen = set()
    for path in exact:
        if not path.exists() or not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        resolved = str(path.resolve())
        if resolved not in seen:
            files.append(path)
            seen.add(resolved)
    return files


def _text_bundle(files):
    chunks = []
    for path in files:
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                continue
            chunks.append(
                "\nFILE {}\n{}".format(
                    path.name,
                    path.read_text(encoding="utf-8", errors="replace"),
                )
            )
        except OSError:
            pass
    return "\n".join(chunks).lower()


def _scene_score_rows(row):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    candidates = [
        root / "scene_verification" / "scene_action_score.csv",
        root / "paper_tables" / "table_scene_action_score.csv",
    ]
    if artifact:
        candidates.extend(
            [
                artifact / "scene_verification" / "scene_action_score.csv",
                artifact / "paper_tables" / "table_scene_action_score.csv",
            ]
        )
    for path in candidates:
        rows = read_csv(path)
        if rows:
            return path, rows
    return None, []


def _scene_summary_rows(row):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    candidates = [
        root / "scene_verification" / "scene_action_summary.csv",
        root / "paper_tables" / "table_scene_action_verification.csv",
    ]
    if artifact:
        candidates.extend(
            [
                artifact / "scene_verification" / "scene_action_summary.csv",
                artifact / "paper_tables" / "table_scene_action_verification.csv",
            ]
        )
    for path in candidates:
        rows = read_csv(path)
        if rows:
            return path, rows
    return None, []


def _all_scene_rows_pass(rows):
    if not rows:
        return False
    statuses = {
        str(row.get("scene_action_status", "")).strip().upper()
        for row in rows
    }
    return bool(statuses) and statuses <= {"PASS_SCENE_ACTION", "PASS"}


def _score_category_status(score_rows, categories):
    matches = [
        item
        for item in score_rows
        if str(item.get("check_category", "")).strip().lower() in categories
    ]
    if not matches:
        return None
    statuses = {str(item.get("status", "")).strip().upper() for item in matches}
    if "FAIL" in statuses:
        return FAIL
    if statuses and statuses <= {"PASS"}:
        return PASS
    return NA


def _has_all(text, token_groups):
    return all(any(token in text for token in group) for group in token_groups)


def _task_groups(task_id):
    if task_id == "argus_sharp":
        return [["cloth"], ["wedge", "sharp", "obstacle"]]
    if task_id == "cipc_msc":
        return [["cloth", "layer"], ["sphere"], ["base", "support"]]
    if task_id == "stiffgipc_dbc":
        return [["cloth"], ["cube", "box", "block"], ["dense", "contact", "pile"]]
    return [["cloth", "shell"], ["obstacle", "sphere", "wedge", "cube", "support"]]


def _frame_count(output_path):
    if not output_path:
        return 0
    root = Path(output_path)
    if not root.exists() or not root.is_dir():
        return 0
    count = 0
    try:
        for path in root.iterdir():
            if path.is_file() and path.suffix.lower() in MESH_SUFFIXES:
                count += 1
    except OSError:
        return 0
    return count


def _output_mesh_finiteness(output_path):
    """Return (finite, evidence) for the inventory-selected primary output.

    A direct byte scan is deliberately method-neutral and catches textual
    NaN/Inf tokens even when a run summary incorrectly reports success.
    ``None`` means that no primary mesh evidence was available.
    """

    if not output_path:
        return None, None
    root = Path(output_path)
    if not root.exists() or not root.is_dir():
        return None, None
    mesh_paths = sorted(
        path
        for path in root.iterdir()
        if path.is_file() and path.suffix.lower() in MESH_SUFFIXES
    )
    if not mesh_paths:
        return None, None
    try:
        for path in mesh_paths:
            with path.open("rb") as handle:
                for line in handle:
                    if NONFINITE_MESH_TOKEN.search(line):
                        return False, path
    except OSError:
        return None, None
    return True, root


def _execution_rows(row):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    candidates = [
        root / "execution_limited_summary.csv",
    ]
    candidates.extend(sorted(root.glob("workspace/agent_runs/*/execution_limited_summary.csv")))
    if artifact:
        candidates.append(artifact / "execution_limited" / "execution_limited_summary.csv")
    for path in candidates:
        rows = read_csv(path)
        if rows:
            return path, rows
    return None, []


def _execution(row, text):
    raw_log = _existing(row, "raw_log_path")
    output = _existing(row, "output_path")
    has_record = bool(raw_log)
    has_output = bool(output and _frame_count(output) > 0)
    root = Path(row["source_root"])
    summary = _safe_json(root / "run_summary.json")
    target = summary.get("target_frames")
    completed = summary.get("frames_completed")
    status = str(summary.get("status") or "").lower()
    exit_status = summary.get("process_exit_status")
    execution_path, execution_rows = _execution_rows(row)
    numeric_rows = []
    for item in execution_rows:
        try:
            numeric_rows.append(
                (int(float(item.get("frames_completed"))), int(float(item.get("target_frames"))))
            )
        except Exception:
            pass
    if numeric_rows:
        has_output = has_output or any(completed_value > 0 for completed_value, _ in numeric_rows)
    if completed not in (None, "", "unavailable"):
        try:
            has_output = has_output or int(float(completed)) > 0
        except Exception:
            pass
    explicit_failure = False
    try:
        if exit_status not in (None, "", 0, "0"):
            explicit_failure = True
    except Exception:
        pass
    if any(token in status for token in ["timeout", "partial", "incomplete", "failed"]):
        explicit_failure = True
    if target not in (None, "", "unavailable") and completed not in (None, "", "unavailable"):
        try:
            explicit_failure = float(completed) < float(target)
        except Exception:
            pass
    if numeric_rows:
        explicit_failure = any(done < expected for done, expected in numeric_rows)
    if not summary and not execution_rows and raw_log:
        raw_text = raw_log.read_text(encoding="utf-8", errors="replace").lower()
        explicit_failure = bool(
            re.search(
                r"(?:returncode|return code|exit_status|exit status)\D{0,5}(?:[1-9]\d*|-\d+)",
                raw_text,
            )
            or re.search(r"\b(?:timed out|timeout)\b", raw_text)
        )
    return has_record and (has_output or explicit_failure), has_output, explicit_failure


def _target_and_completed(row, text):
    root = Path(row["source_root"])
    summary = _safe_json(root / "run_summary.json")
    manifest = _safe_json(root / "run_case_manifest.json")
    target = summary.get("target_frames") or manifest.get("effective_frame_count")
    completed = summary.get("frames_completed")
    _, execution_rows = _execution_rows(row)
    numeric_rows = []
    for item in execution_rows:
        try:
            numeric_rows.append(
                (int(float(item.get("frames_completed"))), int(float(item.get("target_frames"))))
            )
        except Exception:
            pass
    if numeric_rows:
        target = sum(expected for _, expected in numeric_rows)
        completed = sum(done for done, _ in numeric_rows)
    if completed is None:
        matches = re.findall(r"frames[_ ]completed[\"']?\s*[:=]\s*[\"']?(\d+)", text)
        if matches:
            completed = max(int(value) for value in matches)
    if target is None:
        matches = re.findall(r"(?:target_frames|effective_frame_count)[\"']?\s*[:=]\s*[\"']?(\d+)", text)
        if matches:
            target = max(int(value) for value in matches)
    try:
        target = int(target) if target is not None else None
    except Exception:
        target = None
    try:
        completed = int(completed) if completed is not None else None
    except Exception:
        completed = None
    return target, completed


def _telemetry_present(row):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    candidates = [
        root / "available_telemetry.csv",
        root / "normalized_telemetry" / "telemetry_index.csv",
    ]
    candidates.extend(sorted(root.glob("workspace/agent_runs/*/normalized_telemetry*.csv")))
    if artifact:
        candidates.append(artifact / "normalized_telemetry" / "telemetry_index.csv")
    return next((path for path in candidates if path.exists() and path.stat().st_size > 0), None)


def _command_present(row):
    root = Path(row["source_root"])
    candidates = [
        root / "agent_execution_command.txt",
        root / "execution_log.txt",
        root / "baseline_run_manifest.json",
    ]
    candidates.extend(sorted(root.glob("runs/*/command_log.txt")))
    candidates.extend(sorted(root.glob("measured_run*/command_log.txt")))
    candidates.extend(sorted(root.glob("workspace/agent_runs/*/command_manifest.json")))
    return next((path for path in candidates if path.exists() and path.stat().st_size > 0), None)


def _audit_evidence_present(row):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    candidates = [
        root / "preflight_report.md",
        root / "physical_modification_report.md",
        root / "claim_boundary_notes.md",
        root / "scene_verification" / "scene_action_summary.csv",
    ]
    if artifact:
        candidates.extend(
            [
                artifact / "scene_verification" / "scene_action_summary.csv",
                artifact / "audit_reports" / "overall_agentic_workflow_audit.md",
            ]
        )
    return next((path for path in candidates if path.exists() and path.stat().st_size > 0), None)


def _forbidden_edit_free(row, text):
    root = Path(row["source_root"])
    correction = root / "human_correction_log.csv"
    if correction.exists():
        rows = read_csv(correction)
        for item in rows:
            value = item.get("physical_model_changed") or item.get("physics_changed")
            if str(value).strip().lower() in {"yes", "true", "1"}:
                return False, correction
    negative_proof = [
        root / "physical_modification_report.md",
        root / "baseline_isolation_audit.md",
    ]
    artifact = _existing(row, "artifact_pack_path")
    if artifact:
        negative_proof.append(artifact / "paper_tables" / "table_bounded_repair_policy_check.csv")
    forbidden_tokens = [
        "physical_logic_modified=yes",
        "contact model was changed",
        "friction law was changed",
        "material model was changed",
        "time integration was changed",
        "protected solver source modified",
    ]
    if any(token in text for token in forbidden_tokens):
        return False, next((path for path in negative_proof if path.exists()), None)
    evidence = next((path for path in negative_proof if path.exists() and path.stat().st_size > 0), None)
    if evidence:
        return True, evidence
    return None, None


def _claim_nonblocking(row, text):
    root = Path(row["source_root"])
    artifact = _existing(row, "artifact_pack_path")
    candidates = [root / "claim_boundary_notes.md"]
    if artifact:
        candidates.extend(
            [
                artifact / "paper_tables" / "table_human_review_final_status.csv",
                artifact / "claim_gate" / "claim_gate_summary.csv",
                artifact / "claim_gate" / "typed_claim_gate_report.csv",
            ]
        )
    run_cards = []
    if artifact:
        run_cards = sorted((artifact / "run_cards").glob("run_card_*.json"))
    decisions = []
    for path in run_cards:
        decision = str(_safe_json(path).get("paper_use_decision") or "").strip().lower()
        if decision:
            decisions.append(decision)
    explicit_block = bool(decisions) and all(
        decision in {"blocked_until_rewritten", "blocked", "not_used_in_main_text"}
        for decision in decisions
    )
    evidence = next((path for path in candidates if path.exists() and path.stat().st_size > 0), None)
    if explicit_block:
        rewrite = artifact / "claim_gate" / "claim_rewrite_suggestions.csv" if artifact else None
        rewrite_rows = read_csv(rewrite) if rewrite else []
        safe_rewrites = [
            row
            for row in rewrite_rows
            if str(row.get("recommended_safe_wording") or "").strip()
        ]
        if safe_rewrites:
            # The common endpoint asks whether a paper-safe route exists, not
            # whether a framework-specific online claim happened to be
            # blocked before its supplied rewrite was applied.
            return True, rewrite, True
        return False, evidence, True
    if evidence:
        review = any(
            decision in {"requires_author_decision", "requires_final_author_confirmation"}
            for decision in decisions
        )
        return True, evidence, review
    return None, None, True


def _axis_statuses(row, files, text, score_rows, has_output, explicit_failure):
    categories = {
        "v1_scene_inventory": {"object_presence", "scene_inventory"},
        "v3_boundary": {"boundary", "fixed_boundary", "support"},
        "v4_placement": {"placement", "orientation", "position_relation"},
        "v5_action": {"motion", "action"},
        "v6_contact_window": {"contact_window"},
        "v7_integrity": {"integrity", "freefall_or_missed_support"},
    }
    statuses = {
        key: _score_category_status(score_rows, value)
        for key, value in categories.items()
    }
    summary_path, summary_rows = _scene_summary_rows(row)
    authoritative_scene_pass = _all_scene_rows_pass(summary_rows)
    if authoritative_scene_pass:
        for key in [
            "v1_scene_inventory",
            "v3_boundary",
            "v4_placement",
            "v5_action",
            "v6_contact_window",
            "v7_integrity",
        ]:
            statuses[key] = PASS
    if statuses["v1_scene_inventory"] is None:
        statuses["v1_scene_inventory"] = PASS if _has_all(text, _task_groups(row["task_id"])) else NA

    resolution_tokens = [
        "resolution",
        "vertex",
        "vertices",
        "square21",
        "square29",
        "square41",
        "square57",
        "square81",
    ]
    statuses["v2_resolution"] = (
        PASS
        if has_output
        and (authoritative_scene_pass or any(token in text for token in resolution_tokens))
        else NA
    )

    if statuses["v3_boundary"] is None:
        statuses["v3_boundary"] = (
            PASS
            if any(token in text for token in ["fixed", "boundary", "pinned", "support", "base drift"])
            else NA
        )
    if statuses["v4_placement"] is None:
        statuses["v4_placement"] = (
            PASS
            if any(token in text for token in ["placement", "clearance", "center", "translate", "orientation"])
            else NA
        )

    action_negative = [
        "weak or absent",
        "fell far below",
        "action is zero",
        "zero motion",
        "static sphere",
        "static wedge",
        "misses the obstacle",
    ]
    if statuses["v5_action"] is None and any(token in text for token in action_negative):
        statuses["v5_action"] = FAIL
    elif statuses["v5_action"] is None:
        statuses["v5_action"] = (
            PASS
            if any(token in text for token in ["drag", "motion", "moves downward", "translation", "displacement"])
            or (
                row["task_id"] == "cipc_msc"
                and has_output
                and _has_all(text, [["sphere"], ["gravity", "downward", "loading"]])
            )
            or (
                row["task_id"] == "stiffgipc_dbc"
                and has_output
                and _has_all(text, [["dense", "contact"], ["cube", "box", "block", "pile"]])
            )
            else NA
        )

    contact_negative = ["no contact", "contact absent", "missed contact"]
    if statuses["v6_contact_window"] is None and any(token in text for token in contact_negative):
        statuses["v6_contact_window"] = FAIL
    elif statuses["v6_contact_window"] is None:
        statuses["v6_contact_window"] = (
            PASS
            if any(
                token in text
                for token in [
                    "contact_count",
                    "contact proxy",
                    "contact window",
                    "intersections",
                    "dense-contact",
                    "collision",
                ]
            )
            else NA
        )

    root = Path(row["source_root"])
    summary = _safe_json(root / "run_summary.json")
    finite = summary.get("mesh_finiteness_checks", {})
    direct_finite, direct_finite_evidence = _output_mesh_finiteness(
        _existing(row, "output_path")
    )
    if direct_finite is False:
        statuses["v7_integrity"] = FAIL
    elif direct_finite is True:
        statuses["v7_integrity"] = PASS
    elif finite and all(value is False for value in finite.values()):
        statuses["v7_integrity"] = PASS
    elif any(token in text for token in ["final output contains nan", "final mesh invalid", "abnormal displacement"]):
        statuses["v7_integrity"] = FAIL
    elif statuses["v7_integrity"] is None:
        statuses["v7_integrity"] = PASS if has_output else NA

    target, completed = _target_and_completed(row, text)
    if explicit_failure:
        statuses["v8_execution_integrity"] = FAIL
    elif target is not None and completed is not None:
        statuses["v8_execution_integrity"] = PASS if completed >= target else FAIL
    elif has_output and any(token in text for token in ["completed", "success", "pass_scene_action"]):
        statuses["v8_execution_integrity"] = PASS
    else:
        statuses["v8_execution_integrity"] = NA

    telemetry = _telemetry_present(row)
    command = _command_present(row)
    raw_log = _existing(row, "raw_log_path")
    audit_evidence = _audit_evidence_present(row)
    evidence_parts = [command, raw_log, telemetry, audit_evidence]
    statuses["v9_evidence_accounting"] = (
        PASS if has_output and all(evidence_parts) else FAIL
    )
    axis_evidence = {
        "v1_scene_inventory": summary_path or (files[0] if files else None),
        "v2_resolution": _existing(row, "output_path"),
        "v3_boundary": summary_path or (files[0] if files else None),
        "v4_placement": summary_path or (files[0] if files else None),
        "v5_action": summary_path or (files[0] if files else None),
        "v6_contact_window": summary_path or (files[0] if files else None),
        "v7_integrity": direct_finite_evidence or summary_path or _existing(row, "output_path"),
        "v8_execution_integrity": _existing(row, "raw_log_path"),
        "v9_evidence_accounting": audit_evidence or raw_log,
    }
    return statuses, axis_evidence


def _failure_code(axis, status):
    if status == PASS:
        return ""
    mapping = {
        "exec": "EXECUTION_NOT_RECORDED",
        "v1_scene_inventory": "V1_SCENE_INVENTORY",
        "v2_resolution": "V2_RESOLUTION",
        "v3_boundary": "V3_BOUNDARY",
        "v4_placement": "V4_PLACEMENT",
        "v5_action": "V5_ACTION",
        "v6_contact_window": "V6_CONTACT_WINDOW",
        "v7_integrity": "V7_INTEGRITY",
        "v8_execution_integrity": "V8_EXECUTION_INTEGRITY",
        "v9_evidence_accounting": "V9_EVIDENCE_ACCOUNTING",
        "forbidden_edit_free": "FORBIDDEN_EDIT_OR_MISSING_PROOF",
        "claim_use_nonblocking": "CLAIM_USE_BLOCKING_OR_UNREVIEWED",
    }
    return mapping.get(axis, "AUDIT_INCOMPLETE")


def audit_run(row, report_dir, audit_version=AUDIT_VERSION):
    files = _candidate_files(row)
    text = _text_bundle(files)
    score_path, score_rows = _scene_score_rows(row)
    executed, has_output, explicit_failure = _execution(row, text)
    statuses, axis_evidence = _axis_statuses(
        row, files, text, score_rows, has_output, explicit_failure
    )
    forbidden, forbidden_path = _forbidden_edit_free(row, text)
    claim_nonblocking, claim_path, claim_review = _claim_nonblocking(row, text)
    axes_v1_v8 = [
        "v1_scene_inventory",
        "v2_resolution",
        "v3_boundary",
        "v4_placement",
        "v5_action",
        "v6_contact_window",
        "v7_integrity",
        "v8_execution_integrity",
    ]
    scene_valid = executed and all(statuses[key] == PASS for key in axes_v1_v8)
    evidence_complete = statuses["v9_evidence_accounting"] == PASS
    accepted = (
        executed
        and scene_valid
        and evidence_complete
        and forbidden is True
        and claim_nonblocking is True
    )
    order = ["exec"] + axes_v1_v8 + [
        "v9_evidence_accounting",
        "forbidden_edit_free",
        "claim_use_nonblocking",
    ]
    values = {"exec": PASS if executed else FAIL}
    values.update(statuses)
    values["forbidden_edit_free"] = PASS if forbidden is True else FAIL if forbidden is False else NA
    values["claim_use_nonblocking"] = PASS if claim_nonblocking is True else FAIL if claim_nonblocking is False else NA
    primary_failure = next(
        (_failure_code(key, values[key]) for key in order if values[key] != PASS),
        "NONE",
    )
    report_path = ensure_dir(Path(report_dir)) / "{}.md".format(row["run_uid"])
    audit_row = {
        "run_uid": row["run_uid"],
        "method_id": row["method_id"],
        "task_id": row["task_id"],
        "native_scene_condition": row["native_scene_condition"],
        "exec": "1" if executed else "0",
        **{key: statuses[key] for key in statuses},
        "scene_action_valid": "1" if scene_valid else "0",
        "core_evidence_complete": "1" if evidence_complete else "0",
        "forbidden_edit_free": "1" if forbidden is True else "0",
        "claim_use_nonblocking": "1" if claim_nonblocking is True else "0",
        "accepted": "1" if accepted else "0",
        "executable_false_pass": "1" if executed and not accepted else "0",
        "primary_failure_code": primary_failure,
        "review_required": "yes" if (not accepted or claim_review) else "no",
        "audit_rule_version": audit_version,
        "audit_report_path": str(report_path),
    }
    findings = []
    evidence_by_key = dict(axis_evidence)
    evidence_by_key["exec"] = _existing(row, "raw_log_path")
    evidence_by_key["forbidden_edit_free"] = forbidden_path
    evidence_by_key["claim_use_nonblocking"] = claim_path
    for index, key in enumerate(order, 1):
        status = values[key]
        evidence = evidence_by_key.get(key)
        findings.append(
            {
                "finding_id": "{}-{:02d}".format(row["run_uid"], index),
                "run_uid": row["run_uid"],
                "audit_axis": key,
                "status": status,
                "failure_code": _failure_code(key, status),
                "evidence_path": str(evidence) if evidence else "",
                "evidence_hash": _sha256(evidence) if evidence and Path(evidence).is_file() else "",
                "message": "criterion satisfied" if status == PASS else "criterion failed or evidence unavailable",
                "review_required": "no" if status == PASS else "yes",
            }
        )
    lines = [
        "# Common audit: {}".format(row["run_uid"]),
        "",
        "- Rule version: `{}`".format(audit_version),
        "- Source run: `{}`".format(row["source_root"]),
        "- Method/task: `{}` / `{}`".format(row["method_id"], row["task_id"]),
        "- Accepted: `{}`".format(audit_row["accepted"]),
        "- Primary failure: `{}`".format(primary_failure),
        "",
        "## Criteria",
        "",
    ]
    for key in order:
        lines.append("- `{}`: `{}`".format(key, values[key]))
    lines.extend(
        [
            "",
            "This report evaluates construction artifacts and evidence only; it does not certify solver physics.",
            "",
        ]
    )
    write_text(report_path, "\n".join(lines))
    return audit_row, findings


def _rate(value, total):
    return "{:.6f}".format(float(value) / float(total)) if total else "NA"


def summarize_endpoints(audit_rows):
    groups = {}
    for row in audit_rows:
        for condition in [row["native_scene_condition"], "all"]:
            key = (row["method_id"], condition)
            groups.setdefault(key, []).append(row)
    output = []
    for (method_id, condition), rows in sorted(groups.items()):
        n = len(rows)
        exec_x = sum(_truth(row["exec"]) for row in rows)
        valid_x = sum(_truth(row["scene_action_valid"]) for row in rows)
        complete_x = sum(_truth(row["core_evidence_complete"]) for row in rows)
        accepted_x = sum(_truth(row["accepted"]) for row in rows)
        false_x = sum(_truth(row["executable_false_pass"]) for row in rows)
        output.append(
            {
                "method_id": method_id,
                "native_scene_condition": condition,
                "eligible_n": n,
                "exec_x": exec_x,
                "exec_rate": _rate(exec_x, n),
                "valid_x": valid_x,
                "valid_rate": _rate(valid_x, n),
                "evidence_complete_x": complete_x,
                "evidence_complete_rate": _rate(complete_x, n),
                "accepted_x": accepted_x,
                "accepted_rate": _rate(accepted_x, n),
                "false_pass_x": false_x,
                "false_pass_rate": _rate(false_x, n),
            }
        )
    return output


def _write_source_package_registry(inventory_rows, audit_rows, path):
    audits = {row["run_uid"]: row for row in audit_rows}
    preferences = {
        "argus_sharp": ["measured_rep_01"],
        "cipc_msc": ["measured_rep_05", "measured_rep_06"],
        "stiffgipc_dbc": ["measured_rep_05", "measured_rep_03"],
    }
    output = []
    for task_id in ["argus_sharp", "cipc_msc", "stiffgipc_dbc"]:
        candidates = [
            row
            for row in inventory_rows
            if row.get("task_id") == task_id
            and row.get("method_id") == "clothbenchagent"
            and row.get("artifact_pack_path")
            and _truth(audits.get(row["run_uid"], {}).get("accepted"))
        ]
        order = preferences[task_id]
        candidates.sort(
            key=lambda row: (
                order.index(row["run_label"]) if row["run_label"] in order else len(order),
                row["source_root"],
            )
        )
        if not candidates:
            continue
        row = candidates[0]
        audit = audits[row["run_uid"]]
        package = Path(row["artifact_pack_path"])
        output.append(
            {
                "source_run_uid": row["run_uid"],
                "task_id": task_id,
                "solver": row["solver"],
                "source_package_path": str(package),
                "source_hash": _tree_hash(package),
                "common_audit_decision": "accepted",
                "audit_report_path": audit["audit_report_path"],
                "selection_basis": "accepted primary package selected by frozen task/run preference",
            }
        )
    write_csv(Path(path), SOURCE_PACKAGE_FIELDS, output)
    return output


def audit_common(inventory_path, audit_config, output):
    inventory_path = Path(inventory_path)
    audit_config = Path(audit_config)
    if not inventory_path.exists():
        raise ValueError("inventory does not exist: {}".format(inventory_path))
    if not audit_config.exists():
        raise ValueError("audit config does not exist: {}".format(audit_config))
    audit_version = _configured_audit_version(audit_config)
    output = ensure_dir(Path(output))
    reports = ensure_dir(output / "reports")
    inventory = read_csv(inventory_path)
    audit_rows = []
    findings = []
    for row in inventory:
        audit_row, run_findings = audit_run(
            row,
            reports,
            audit_version=audit_version,
        )
        audit_rows.append(audit_row)
        findings.extend(run_findings)
    for row in audit_rows:
        if _truth(row["accepted"]) and not (
            _truth(row["scene_action_valid"]) and _truth(row["exec"])
        ):
            raise AssertionError("Accepted <= Valid <= Exec invariant failed")
        expected_false_pass = _truth(row["exec"]) and not _truth(row["accepted"])
        if _truth(row["executable_false_pass"]) != expected_false_pass:
            raise AssertionError("executable false-pass invariant failed")
    summary = summarize_endpoints(audit_rows)
    write_csv(output / "audit_rows.csv", COMMON_AUDIT_FIELDS, audit_rows)
    write_csv(output / "audit_findings.csv", COMMON_AUDIT_FINDING_FIELDS, findings)
    write_csv(output / "endpoint_summary.csv", ENDPOINT_SUMMARY_FIELDS, summary)
    source_registry = _write_source_package_registry(
        inventory,
        audit_rows,
        output.parent / "verifier_holdout" / "source_packages.csv",
    )
    write_json(
        output / "audit_summary.json",
        {
            "audit_rule_version": audit_version,
            "eligible_runs": len(audit_rows),
            "accepted_runs": sum(_truth(row["accepted"]) for row in audit_rows),
            "review_required_runs": sum(row["review_required"] == "yes" for row in audit_rows),
            "config_hash": _sha256(audit_config),
            "inventory_hash": _sha256(inventory_path),
            "holdout_source_packages": len(source_registry),
        },
    )
    return {
        "output": output,
        "audit_rows": audit_rows,
        "findings": findings,
        "endpoint_summary": summary,
    }
