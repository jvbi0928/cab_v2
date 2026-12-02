from pathlib import Path
import subprocess

from .fields import REFERENCE_REPLAY_FIELDS
from .replay_registry import find_reference_for_case
from .trajectory_io import load_numeric_timeseries


def _row(reference_id, solver, case_slug, combo_id, backend, command, availability, execution, returncode, attempted, command_enabled, trajectory_available, telemetry_available, comparison_eligible, trajectory, telemetry, notes):
    row = {
        "reference_id": reference_id,
        "solver": solver,
        "case_slug": case_slug,
        "combo_id": combo_id,
        "reference_backend": backend,
        "command": command,
        "availability_status": availability,
        "execution_status": execution,
        "returncode": returncode,
        "reference_execution_attempted": attempted,
        "reference_command_enabled": command_enabled,
        "reference_trajectory_available": trajectory_available,
        "reference_telemetry_available": telemetry_available,
        "comparison_eligible": comparison_eligible,
        "trajectory_artifact": trajectory,
        "telemetry_artifact": telemetry,
        "notes": notes,
    }
    return {field: row.get(field, "") for field in REFERENCE_REPLAY_FIELDS}


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "enabled"}


def _resolve_path(root, value):
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = Path(root) / path
    return path


def _path_status(root, value):
    path = _resolve_path(root, value)
    if path is None:
        return "unavailable"
    if not path.exists():
        return "unavailable"
    try:
        return path.relative_to(root).as_posix()
    except Exception:
        return path.name


def _yesno(value):
    return "yes" if value else "no"


def _comparison_eligible(root, value):
    path = _resolve_path(root, value)
    if path is None or not path.exists():
        return False
    return load_numeric_timeseries(path).get("status") == "parsed"


def run_reference_replay(root, solver, case_slug, combo_id, dry_run=True):
    root = Path(root)
    ref = find_reference_for_case(root, solver, case_slug, combo_id)
    if not ref:
        return _row(
            "unavailable_{}_{}_{}".format(solver, case_slug, combo_id).replace(" ", "_"),
            solver,
            case_slug,
            combo_id,
            "unavailable",
            "unavailable",
            "unavailable",
            "not_run",
            "unavailable",
            "no",
            "no",
            "no",
            "no",
            "no",
            "unavailable",
            "unavailable",
            "no reference registry entry found",
        )
    reference_id = ref.get("reference_id", "reference_{}_{}_{}".format(solver, case_slug, combo_id).replace(" ", "_"))
    backend = ref.get("backend", ref.get("reference_backend", "registered_external"))
    command = ref.get("command", "unavailable")
    trajectory = _path_status(root, ref.get("expected_trajectory"))
    telemetry = _path_status(root, ref.get("expected_telemetry"))
    enabled = _as_bool(ref.get("enabled", False))
    command_enabled = enabled and bool(command) and command != "unavailable"
    trajectory_available = trajectory != "unavailable"
    telemetry_available = telemetry != "unavailable"
    comparison_eligible = _comparison_eligible(root, ref.get("expected_trajectory"))
    if dry_run or not enabled or not command or command == "unavailable":
        availability = "available" if trajectory != "unavailable" else "manual_setup_required" if ref else "unavailable"
        return _row(
            reference_id,
            solver,
            case_slug,
            combo_id,
            backend,
            command,
            availability,
            "not_run",
            "unavailable",
            "no",
            _yesno(command_enabled),
            _yesno(trajectory_available),
            _yesno(telemetry_available),
            _yesno(comparison_eligible),
            trajectory,
            telemetry,
            "dry_run=True or registry entry disabled; reference command not executed",
        )
    cwd = _resolve_path(root, ref.get("cwd") or ".") or root
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd),
            shell=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=int(ref.get("timeout", 300)),
        )
        trajectory = _path_status(root, ref.get("expected_trajectory"))
        telemetry = _path_status(root, ref.get("expected_telemetry"))
        trajectory_available = trajectory != "unavailable"
        telemetry_available = telemetry != "unavailable"
        comparison_eligible = _comparison_eligible(root, ref.get("expected_trajectory"))
        return _row(
            reference_id,
            solver,
            case_slug,
            combo_id,
            backend,
            command,
            "available" if trajectory != "unavailable" else "manual_setup_required",
            "completed" if result.returncode == 0 else "failed",
            str(result.returncode),
            "yes",
            _yesno(command_enabled),
            _yesno(trajectory_available),
            _yesno(telemetry_available),
            _yesno(comparison_eligible),
            trajectory,
            telemetry,
            "reference command executed by explicit request; stdout/stderr not embedded in paper tables",
        )
    except subprocess.TimeoutExpired:
        return _row(reference_id, solver, case_slug, combo_id, backend, command, "manual_setup_required", "timeout", "timeout", "yes", _yesno(command_enabled), _yesno(trajectory_available), _yesno(telemetry_available), _yesno(comparison_eligible), trajectory, telemetry, "reference replay timed out")
    except Exception as exc:
        return _row(reference_id, solver, case_slug, combo_id, backend, command, "manual_setup_required", "failed", "unavailable", "yes", _yesno(command_enabled), _yesno(trajectory_available), _yesno(telemetry_available), _yesno(comparison_eligible), trajectory, telemetry, "reference replay failed: {}".format(exc))
