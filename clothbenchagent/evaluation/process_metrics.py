"""Extract construction-effort metrics from existing logs without estimation."""

import json
import re
import statistics
from datetime import datetime
from pathlib import Path

from .fields import (
    MASKED_EXPOSED_SUMMARY_FIELDS,
    PROCESS_METRIC_FIELDS,
)
from .process_funnel import write_stage_funnel
from ..utils import ensure_dir, read_csv, read_json, write_csv, write_json


PARSER_VERSION = "process-metrics-v1"


def _truth(value):
    return str(value).strip().lower() in {"1", "yes", "true", "pass"}


def _safe_json(path):
    try:
        return read_json(Path(path))
    except Exception:
        return {}


def _na_number(value):
    if value is None:
        return "NA"
    try:
        return str(int(value))
    except Exception:
        try:
            return "{:.6f}".format(float(value)).rstrip("0").rstrip(".")
        except Exception:
            return "NA"


def _agent_dir(root):
    candidates = sorted(Path(root).glob("workspace/agent_runs/*"))
    return next((path for path in candidates if path.is_dir()), None)


def _execution_attempts(root):
    root = Path(root)
    candidates = []
    candidates.extend(sorted(root.glob("runs/*/command_log.txt")))
    candidates.extend(sorted(root.glob("measured_run*/command_log.txt")))
    agent = _agent_dir(root)
    if agent:
        candidates.extend(sorted(agent.glob("probe_execution_log*.txt")))
        candidates.extend(sorted(agent.glob("execution_log*.txt")))
    unique = []
    seen = set()
    for path in candidates:
        resolved = str(path.resolve())
        if resolved not in seen and path.stat().st_size > 0:
            unique.append(path)
            seen.add(resolved)
    return len(unique) if unique else None, unique


def _invalid_intermediates(root):
    root = Path(root)
    count = 0
    sources = []
    correction = root / "human_correction_log.csv"
    if correction.exists():
        for row in read_csv(correction):
            text = " ".join(str(value) for value in row.values()).lower()
            if any(token in text for token in ["invalid", "nan", "failed", "incompatible"]):
                count += 1
        sources.append(correction)
    agent = _agent_dir(root)
    if agent:
        for path in sorted(agent.glob("scene_integrity_attempt_*.csv")):
            rows = read_csv(path)
            statuses = " ".join(" ".join(str(value) for value in row.values()) for row in rows).lower()
            if any(token in statuses for token in ["fail_scene_action", "fail_after_repair", ",fail,"]):
                count += 1
            sources.append(path)
    return count if sources else None, sources


def _repair_events(root):
    root = Path(root)
    count = 0
    sources = []
    correction = root / "human_correction_log.csv"
    if correction.exists():
        for row in read_csv(correction):
            text = " ".join(str(value) for value in row.values()).strip().lower()
            if text and not all(token in {"", "none"} for token in row.values()):
                if any(word in text for word in ["correct", "repair", "substitut", "rerun", "invalid"]):
                    count += 1
        sources.append(correction)
    agent = _agent_dir(root)
    if agent:
        for name in ["placement_repair_report.csv", "scene_repair_summary.csv"]:
            path = agent / name
            rows = read_csv(path)
            if rows:
                for row in rows:
                    value = str(
                        row.get("repair_performed")
                        or row.get("repair_action")
                        or row.get("attempt_count")
                        or ""
                    ).strip().lower()
                    if value not in {"", "no", "none", "0"}:
                        count += 1
                sources.append(path)
    return count if sources else None, sources


def _agent_steps(root):
    root = Path(root)
    logs = [
        root / "agent_stderr.txt",
        root / "agent_execution_stderr.txt",
    ]
    for path in logs:
        if not path.exists() or path.stat().st_size == 0:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        count = len(re.findall(r"^(?:exec|apply_patch|write_stdin|view_image)$", text, re.MULTILINE))
        if count:
            return count, path
    artifact = root / "artifact_pack"
    work_logs = sorted(artifact.glob("agent_work_logs/*_agent_work_log.json"))
    for path in work_logs:
        data = _safe_json(path)
        actions = data.get("agent_actions")
        if isinstance(actions, list):
            return len(actions), path
    return None, None


def _files_touched(root):
    root = Path(root)
    candidates = [root / "generated_files_inventory.csv"]
    agent = _agent_dir(root)
    if agent:
        candidates.append(agent / "generated_files_inventory.csv")
    artifact = root / "artifact_pack"
    candidates.extend(sorted(artifact.glob("agent_work_logs/*_agent_work_log.json")))
    for path in candidates:
        if not path.exists() or path.stat().st_size == 0:
            continue
        if path.suffix == ".csv":
            rows = read_csv(path)
            names = {
                row.get("relative_path") or row.get("path")
                for row in rows
                if row.get("relative_path") or row.get("path")
            }
            if names:
                return len(names), path
        else:
            data = _safe_json(path)
            names = set(data.get("files_created", []) + data.get("files_modified", []))
            if names:
                return len(names), path
    return None, None


def _human_review_events(root):
    root = Path(root)
    files = []
    correction = root / "human_correction_log.csv"
    if correction.exists():
        rows = read_csv(correction)
        meaningful = [
            row
            for row in rows
            if any(str(value).strip().lower() not in {"", "none"} for value in row.values())
        ]
        files.append(correction)
        if meaningful:
            return len(meaningful), files
    agent = _agent_dir(root)
    if agent:
        for path in sorted(agent.glob("*human_review*")):
            if path.is_file() and path.stat().st_size > 0:
                files.append(path)
    return (len(files), files) if files else (None, [])


def _parse_timestamp(value):
    value = str(value or "").strip().replace("Z", "")
    if not value:
        return None
    for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"]:
        try:
            return datetime.strptime(value[:19], fmt)
        except ValueError:
            pass
    return None


def _agent_wall_time(root):
    path = Path(root) / "run_progress.csv"
    rows = read_csv(path)
    times = [
        _parse_timestamp(row.get("timestamp"))
        for row in rows
        if row.get("stage") in {"agent_execution", "finalize"}
    ]
    times = [value for value in times if value]
    if len(times) >= 2:
        return (max(times) - min(times)).total_seconds(), path
    return None, None


def _solver_wall_time(root):
    root = Path(root)
    summary_path = root / "run_summary.json"
    summary = _safe_json(summary_path)
    for key in [
        "wall_clock_seconds_reported_by_solver",
        "solver_wall_time_s",
        "runtime_seconds",
    ]:
        value = summary.get(key)
        try:
            if value is not None:
                return float(value), summary_path
        except Exception:
            pass
    telemetry = root / "available_telemetry.csv"
    for row in read_csv(telemetry):
        name = str(row.get("telemetry") or row.get("telemetry_name") or "").lower()
        if "total" in name and "time" in name:
            value = row.get("value_or_range") or row.get("mean") or row.get("last")
            try:
                return float(value), telemetry
            except Exception:
                pass
    return None, None


def _unsupported_fields(root):
    root = Path(root)
    agent = _agent_dir(root)
    candidates = []
    if agent:
        candidates.append(agent / "capability_graph_guided_adapter_check.csv")
    candidates.extend(sorted((root / "artifact_pack").glob("capability_graph/*/capability_graph_guided_adapter_check.csv")))
    count = 0
    used = []
    for path in candidates:
        rows = read_csv(path)
        if not rows:
            continue
        used.append(path)
        count += sum(
            str(row.get("status", "")).strip().lower()
            in {"unsupported", "fail", "rejected"}
            for row in rows
        )
    return (count, used) if used else (None, [])


def extract_run_process_metrics(inventory, audit):
    root = Path(inventory["source_root"])
    source_files = []
    attempts, paths = _execution_attempts(root)
    source_files.extend(paths)
    invalid, paths = _invalid_intermediates(root)
    source_files.extend(paths)
    repairs, paths = _repair_events(root)
    source_files.extend(paths)
    steps, path = _agent_steps(root)
    if path:
        source_files.append(path)
    files, path = _files_touched(root)
    if path:
        source_files.append(path)
    reviews, paths = _human_review_events(root)
    source_files.extend(paths)
    agent_time, path = _agent_wall_time(root)
    if path:
        source_files.append(path)
    solver_time, path = _solver_wall_time(root)
    if path:
        source_files.append(path)
    if agent_time is None or solver_time is None or agent_time < solver_time:
        # The protocol forbids reporting an orchestration time when the
        # solver share cannot be separated from the same wall-clock interval.
        agent_time = None
        if solver_time is None:
            solver_time = None
    else:
        agent_time = agent_time - solver_time
    unsupported, paths = _unsupported_fields(root)
    source_files.extend(paths)
    first_exec = attempts if attempts is not None and _truth(audit.get("exec")) else None
    first_valid = attempts if attempts is not None and _truth(audit.get("scene_action_valid")) else None
    return {
        "run_uid": inventory["run_uid"],
        "method_id": inventory["method_id"],
        "task_id": inventory["task_id"],
        "native_scene_condition": inventory["native_scene_condition"],
        "attempts_to_first_exec": _na_number(first_exec),
        "attempts_to_first_valid": _na_number(first_valid),
        "agent_steps": _na_number(steps),
        "files_touched": _na_number(files),
        "repair_events": _na_number(repairs),
        "invalid_intermediates": _na_number(invalid),
        "human_review_events": _na_number(reviews),
        "agent_wall_time_s": _na_number(agent_time),
        "solver_wall_time_s": _na_number(solver_time),
        "unsupported_field_attempts": _na_number(unsupported),
        "source_files": ";".join(sorted({str(path) for path in source_files})),
        "parser_version": PARSER_VERSION,
    }


def _numeric(rows, field):
    values = []
    for row in rows:
        try:
            if row.get(field) != "NA":
                values.append(float(row[field]))
        except Exception:
            pass
    return values


def _median_iqr(values):
    if not values:
        return "NA"
    if len(values) == 1:
        return "{:g} [case-level n=1]".format(values[0])
    values = sorted(values)
    median = statistics.median(values)
    lower = values[: len(values) // 2]
    upper = values[(len(values) + 1) // 2 :]
    q1 = statistics.median(lower) if lower else values[0]
    q3 = statistics.median(upper) if upper else values[-1]
    return "{:g} [{:g}, {:g}]".format(median, q1, q3)


def summarize_masked_exposed(process_rows, audit_rows):
    audit_by_uid = {row["run_uid"]: row for row in audit_rows}
    groups = {}
    for row in process_rows:
        if row["task_id"] not in {"cipc_msc", "stiffgipc_dbc"}:
            continue
        if row["native_scene_condition"] not in {"masked", "exposed"}:
            continue
        key = (row["task_id"], row["native_scene_condition"], row["method_id"])
        groups.setdefault(key, []).append(row)
    output = []
    for key, rows in sorted(groups.items()):
        audits = [audit_by_uid[row["run_uid"]] for row in rows if row["run_uid"] in audit_by_uid]
        output.append(
            {
                "task_id": key[0],
                "native_scene_condition": key[1],
                "method_id": key[2],
                "n": len(rows),
                "exec_x": sum(_truth(row.get("exec")) for row in audits),
                "valid_x": sum(_truth(row.get("scene_action_valid")) for row in audits),
                "accepted_x": sum(_truth(row.get("accepted")) for row in audits),
                "attempts_to_first_valid_median_iqr": _median_iqr(_numeric(rows, "attempts_to_first_valid")),
                "agent_steps_median_iqr": _median_iqr(_numeric(rows, "agent_steps")),
                "files_touched_median_iqr": _median_iqr(_numeric(rows, "files_touched")),
                "repairs_median_iqr": _median_iqr(_numeric(rows, "repair_events")),
                "invalid_intermediates_median_iqr": _median_iqr(_numeric(rows, "invalid_intermediates")),
            }
        )
    return output


def extract_process_metrics(inventory_path, audit_path, output):
    inventory_path = Path(inventory_path)
    audit_path = Path(audit_path)
    output = ensure_dir(Path(output))
    inventory_rows = read_csv(inventory_path)
    audit_rows = read_csv(audit_path)
    audits = {row["run_uid"]: row for row in audit_rows}
    rows = [
        extract_run_process_metrics(row, audits.get(row["run_uid"], {}))
        for row in inventory_rows
    ]
    summary = summarize_masked_exposed(rows, audit_rows)
    write_csv(output / "run_process_metrics.csv", PROCESS_METRIC_FIELDS, rows)
    write_csv(
        output / "masked_exposed_summary.csv",
        MASKED_EXPOSED_SUMMARY_FIELDS,
        summary,
    )
    funnel = write_stage_funnel(
        inventory_path,
        audit_path,
        output / "stage_funnel.csv",
    )
    write_json(
        output / "process_metrics_summary.json",
        {
            "parser_version": PARSER_VERSION,
            "runs": len(rows),
            "masked_exposed_cells": len(summary),
            "stage_counts": {
                str(stage): sum(int(row["reached_stage"]) == stage for row in funnel)
                for stage in range(7)
            },
            "missing_values_are_not_estimated": True,
        },
    )
    return {
        "output": output,
        "process_rows": rows,
        "summary_rows": summary,
        "funnel_rows": funnel,
    }
