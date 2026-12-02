from pathlib import Path
import math

from .fields import TRAJECTORY_COMPARISON_FIELDS
from .trajectory_io import (
    extract_contact_proxy_columns,
    extract_energy_columns,
    extract_position_columns,
    find_trajectory_candidates,
    load_numeric_timeseries,
)


def _clean(values):
    return [value for value in values if value is not None]


def _fmt(value):
    if value is None:
        return "unavailable"
    if isinstance(value, int):
        return str(value)
    return "{:.8g}".format(float(value))


def _row(solver, case_slug, combo_id, system_trajectory, reference_trajectory, status, frame_overlap, rms, max_error, mean_contact_delta, max_contact_delta, energy_delta, notes):
    row = {
        "comparison_id": "{}_{}_{}_trajectory_comparison".format(solver, case_slug, combo_id).replace(" ", "_"),
        "solver": solver,
        "case_slug": case_slug,
        "combo_id": combo_id,
        "system_trajectory": str(system_trajectory or "unavailable"),
        "reference_trajectory": str(reference_trajectory or "unavailable"),
        "comparison_status": status,
        "frame_overlap_count": str(frame_overlap) if frame_overlap is not None else "unavailable",
        "rms_position_error": _fmt(rms),
        "max_position_error": _fmt(max_error),
        "mean_contact_proxy_delta": _fmt(mean_contact_delta),
        "max_contact_proxy_delta": _fmt(max_contact_delta),
        "energy_drift_delta": _fmt(energy_delta),
        "notes": notes,
    }
    return {field: row.get(field, "") for field in TRAJECTORY_COMPARISON_FIELDS}


def _label(path, root):
    if not path or str(path) == "unavailable":
        return "unavailable"
    path = Path(path)
    try:
        return path.relative_to(root).as_posix()
    except Exception:
        return path.name


def _first_parsed_candidate(root):
    for path in find_trajectory_candidates(root):
        series = load_numeric_timeseries(path)
        if series.get("status") == "parsed":
            return path, series
    return None, None


def _position_sequence(series):
    groups = extract_position_columns(series)
    if not groups:
        return []
    selected = None
    for _, cols in sorted(groups.items()):
        if len(cols) >= 3:
            selected = cols
            break
    if selected is None:
        selected = next(iter(groups.values()))
    keys = sorted(selected)
    values = {key: _clean(selected[key]) for key in keys}
    if not keys or not all(values[key] for key in keys):
        return []
    length = min(len(values[key]) for key in keys)
    return [[values[key][idx] for key in keys] for idx in range(length)]


def _rms_and_max(system_series, reference_series):
    system = _position_sequence(system_series)
    reference = _position_sequence(reference_series)
    length = min(len(system), len(reference))
    if length == 0:
        return 0, None, None
    distances = []
    dim = min(len(system[0]), len(reference[0]))
    if dim == 0:
        return 0, None, None
    for idx in range(length):
        distances.append(math.sqrt(sum((system[idx][j] - reference[idx][j]) ** 2 for j in range(dim))))
    rms = math.sqrt(sum(value * value for value in distances) / float(len(distances)))
    return length, rms, max(distances)


def _first_values(extractor, series):
    cols = extractor(series)
    if not cols:
        return []
    return _clean(next(iter(cols.values())))


def _contact_delta(system_series, reference_series):
    system = _first_values(extract_contact_proxy_columns, system_series)
    reference = _first_values(extract_contact_proxy_columns, reference_series)
    length = min(len(system), len(reference))
    if length == 0:
        return None, None
    deltas = [abs(system[idx] - reference[idx]) for idx in range(length)]
    return sum(deltas) / float(len(deltas)), max(deltas)


def _energy_drift(series):
    cols = extract_energy_columns(series)
    values = []
    if "energy" in cols:
        values = _clean(cols["energy"])
    elif "total_energy" in cols:
        values = _clean(cols["total_energy"])
    elif "kinetic_energy" in cols and "potential_energy" in cols:
        k = cols["kinetic_energy"]
        p = cols["potential_energy"]
        values = [k[idx] + p[idx] for idx in range(min(len(k), len(p))) if k[idx] is not None and p[idx] is not None]
    if len(values) < 2:
        return None
    return abs(values[-1] - values[0]) / max(abs(values[0]), 1e-12)


def compare_system_to_reference(root, solver, case_slug, combo_id, reference_trajectory):
    root = Path(root)
    system_path, system_series = _first_parsed_candidate(root)
    if system_series is None:
        return _row(solver, case_slug, combo_id, "unavailable", reference_trajectory, "unavailable", None, None, None, None, None, None, "system trajectory or telemetry unavailable")
    if not reference_trajectory or reference_trajectory == "unavailable":
        return _row(solver, case_slug, combo_id, _label(system_path, root), "unavailable", "reference_unavailable", None, None, None, None, None, None, "reference trajectory unavailable; no physical truth comparison is claimed")
    ref_path = Path(reference_trajectory)
    if not ref_path.is_absolute():
        ref_path = root / ref_path
    reference_series = load_numeric_timeseries(ref_path)
    if reference_series.get("status") != "parsed":
        return _row(solver, case_slug, combo_id, _label(system_path, root), _label(ref_path, root), "reference_unavailable", None, None, None, None, None, None, "reference trajectory could not be parsed")
    overlap, rms, max_error = _rms_and_max(system_series, reference_series)
    contact_mean, contact_max = _contact_delta(system_series, reference_series)
    system_energy = _energy_drift(system_series)
    reference_energy = _energy_drift(reference_series)
    energy_delta = None
    if system_energy is not None and reference_energy is not None:
        energy_delta = abs(system_energy - reference_energy)
    status = "compared" if overlap else "unavailable"
    notes = "diagnostic trajectory comparison only; it does not certify physical correctness"
    if not overlap:
        notes = "no overlapping position samples available for comparison"
    return _row(solver, case_slug, combo_id, _label(system_path, root), _label(ref_path, root), status, overlap, rms, max_error, contact_mean, contact_max, energy_delta, notes)
