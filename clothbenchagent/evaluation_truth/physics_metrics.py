import math
from pathlib import Path

from .fields import METRIC_BOUNDARY, PHYSICS_METRIC_FIELDS, REQUIRED_PHYSICS_METRICS
from .trajectory_io import (
    extract_contact_proxy_columns,
    extract_energy_columns,
    extract_frame_count,
    extract_penetration_proxy_columns,
    extract_position_columns,
    extract_slip_columns,
    extract_strain_columns,
    extract_time_columns,
    find_trajectory_candidates,
    load_numeric_timeseries,
)


def _clean(values):
    return [value for value in values if value is not None]


def _mean(values):
    values = _clean(values)
    if not values:
        return None
    return sum(values) / float(len(values))


def _max(values):
    values = _clean(values)
    if not values:
        return None
    return max(values)


def _std(values):
    values = _clean(values)
    if len(values) < 2:
        return None
    avg = _mean(values)
    return math.sqrt(sum((value - avg) ** 2 for value in values) / float(len(values)))


def _fmt(value):
    if value is None:
        return "unavailable"
    if isinstance(value, int):
        return str(value)
    return "{:.8g}".format(float(value))


def _metric(metric_name, value, unit="unavailable", status=None, artifact="unavailable", notes="", solver="unavailable", case_slug="unavailable", combo_id="case_level", source_type="clothbenchagent_run"):
    metric_status = status or ("measured" if value is not None else "unavailable")
    row = {
        "metric_id": "{}_{}_{}_{}".format(solver, case_slug, combo_id, metric_name).replace(" ", "_"),
        "solver": solver,
        "case_slug": case_slug,
        "combo_id": combo_id,
        "source_type": source_type,
        "metric_name": metric_name,
        "metric_value": _fmt(value),
        "metric_unit": unit,
        "metric_status": metric_status,
        "evidence_artifact": str(artifact) if artifact else "unavailable",
        "interpretation_boundary": METRIC_BOUNDARY,
        "notes": notes,
    }
    return {field: row.get(field, "") for field in PHYSICS_METRIC_FIELDS}


def _position_displacements(series):
    groups = extract_position_columns(series)
    displacements = []
    max_displacements = []
    for name, cols in groups.items():
        keys = list(cols.keys())
        clean_cols = {key: _clean(cols[key]) for key in keys}
        if not all(clean_cols.values()):
            continue
        length = min(len(values) for values in clean_cols.values())
        if length < 2:
            continue
        if len(keys) == 1:
            values = clean_cols[keys[0]][:length]
            first = values[0]
            displacements.append(abs(values[-1] - first))
            max_displacements.append(max(abs(value - first) for value in values))
        else:
            first = [clean_cols[key][0] for key in keys]
            last = [clean_cols[key][length - 1] for key in keys]
            displacements.append(math.sqrt(sum((last[idx] - first[idx]) ** 2 for idx in range(len(keys)))))
            for i in range(length):
                point = [clean_cols[key][i] for key in keys]
                max_displacements.append(math.sqrt(sum((point[idx] - first[idx]) ** 2 for idx in range(len(keys)))))
    return displacements, max_displacements


def _total_energy_values(series):
    energy = extract_energy_columns(series)
    if "energy" in energy:
        return _clean(energy["energy"]), "energy"
    if "total_energy" in energy:
        return _clean(energy["total_energy"]), "total_energy"
    if "kinetic_energy" in energy and "potential_energy" in energy:
        kinetic = energy["kinetic_energy"]
        potential = energy["potential_energy"]
        length = min(len(kinetic), len(potential))
        values = []
        for idx in range(length):
            if kinetic[idx] is not None and potential[idx] is not None:
                values.append(kinetic[idx] + potential[idx])
        return values, "kinetic_plus_potential"
    if "kinetic_energy" in energy:
        return _clean(energy["kinetic_energy"]), "kinetic_energy_only"
    return [], "unavailable"


def compute_trajectory_metrics(series):
    rows = []
    frame_count = extract_frame_count(series)
    rows.append(("trajectory_frame_count", frame_count, "frames", "parsed frame/sample count"))
    time_cols = extract_time_columns(series)
    duration = None
    if time_cols:
        values = _clean(next(iter(time_cols.values())))
        if len(values) >= 2:
            duration = max(values) - min(values)
    rows.append(("trajectory_duration", duration, "seconds", "max(time)-min(time) when available"))
    displacements, max_displacements = _position_displacements(series)
    rows.append(("mean_position_displacement", _mean(displacements), "position_units", "mean first-to-last displacement over tracked position groups"))
    rows.append(("max_position_displacement", _max(max_displacements), "position_units", "max displacement from first position over tracked groups"))
    rows.append(("rms_trajectory_deviation_to_reference", None, "position_units", "requires reference trajectory comparison"))
    rows.append(("max_trajectory_deviation_to_reference", None, "position_units", "requires reference trajectory comparison"))
    return rows


def compute_contact_metrics(series):
    cols = extract_contact_proxy_columns(series)
    if not cols:
        return [("mean_contact_proxy", None, "proxy_units", "contact proxy unavailable"), ("max_contact_proxy", None, "proxy_units", "contact proxy unavailable"), ("contact_stability_index", None, "unitless", "contact proxy unavailable")]
    values = _clean(next(iter(cols.values())))
    diffs = [values[idx] - values[idx - 1] for idx in range(1, len(values))]
    stability = None
    if len(values) >= 3 and diffs:
        std = _std(diffs)
        if std is not None:
            stability = 1.0 / (1.0 + std)
    return [
        ("mean_contact_proxy", _mean(values), "proxy_units", "mean of contact proxy/contact count column"),
        ("max_contact_proxy", _max(values), "proxy_units", "max of contact proxy/contact count column"),
        ("contact_stability_index", stability, "unitless", "1/(1+std(diff(contact_proxy)))"),
    ]


def compute_penetration_metrics(series):
    cols = extract_penetration_proxy_columns(series)
    if not cols:
        return [("penetration_proxy_max", None, "proxy_units", "explicit penetration/geometry proxy unavailable"), ("penetration_proxy_mean", None, "proxy_units", "explicit penetration/geometry proxy unavailable")]
    values = _clean(next(iter(cols.values())))
    return [
        ("penetration_proxy_max", _max(values), "proxy_units", "uses explicit penetration/geometry/intersection proxy only"),
        ("penetration_proxy_mean", _mean(values), "proxy_units", "uses explicit penetration/geometry/intersection proxy only"),
    ]


def compute_energy_metrics(series):
    values, source = _total_energy_values(series)
    initial = values[0] if values else None
    final = values[-1] if values else None
    drift = None
    if initial is not None and final is not None:
        drift = abs(final - initial) / max(abs(initial), 1e-12)
    return [
        ("energy_initial", initial, "energy_units", "energy source: {}".format(source)),
        ("energy_final", final, "energy_units", "energy source: {}".format(source)),
        ("energy_drift_ratio", drift, "unitless", "abs(final-initial)/max(abs(initial),1e-12)"),
    ]


def compute_strain_metrics(series):
    cols = extract_strain_columns(series)
    if not cols:
        return [("strain_violation_rate", None, "rate", "strain violation column unavailable")]
    values = _clean(next(iter(cols.values())))
    if not values:
        return [("strain_violation_rate", None, "rate", "strain violation values unavailable")]
    violation_rate = sum(1 for value in values if value > 0) / float(len(values))
    return [("strain_violation_rate", violation_rate, "rate", "fraction of frames with strain violation count > 0")]


def compute_friction_proxy_metrics(series):
    cols = extract_slip_columns(series)
    if not cols:
        return [("friction_slip_proxy_mean", None, "proxy_units", "slip/friction proxy column unavailable")]
    values = _clean(next(iter(cols.values())))
    return [("friction_slip_proxy_mean", _mean(values), "proxy_units", "mean of slip/friction proxy column")]


def compute_temporal_smoothness_metrics(series):
    groups = extract_position_columns(series)
    values = None
    for cols in groups.values():
        if len(cols) >= 3:
            keys = list(cols.keys())
            clean_cols = {key: _clean(cols[key]) for key in keys}
            length = min(len(v) for v in clean_cols.values()) if clean_cols else 0
            if length >= 4:
                seq = []
                for idx in range(length):
                    seq.append([clean_cols[key][idx] for key in keys])
                values = []
                for idx in range(3, length):
                    third = [
                        seq[idx][j] - 3 * seq[idx - 1][j] + 3 * seq[idx - 2][j] - seq[idx - 3][j]
                        for j in range(len(keys))
                    ]
                    values.append(math.sqrt(sum(v * v for v in third)))
                break
    jerk = _mean(values) if values else None
    return [("temporal_smoothness_jerk_proxy", jerk, "position_units_per_frame3", "mean norm of third finite difference")]


def _rows_from_tuples(metric_tuples, solver, case_slug, combo_id, artifact):
    rows = []
    for metric_name, value, unit, notes in metric_tuples:
        rows.append(_metric(metric_name, value, unit=unit, artifact=artifact, notes=notes, solver=solver, case_slug=case_slug, combo_id=combo_id))
    return rows


def _unavailable_rows(solver, case_slug, combo_id, artifact="unavailable", note="telemetry or trajectory unavailable"):
    return [
        _metric(name, None, status="unavailable", artifact=artifact, notes=note, solver=solver, case_slug=case_slug, combo_id=combo_id)
        for name in REQUIRED_PHYSICS_METRICS
    ]


def compute_metrics_for_run(root, solver, case_slug, combo_id):
    root = Path(root)
    candidates = find_trajectory_candidates(root)
    chosen = None
    series = None
    for path in candidates:
        current = load_numeric_timeseries(path)
        if current.get("status") == "parsed":
            chosen = path
            series = current
            break
    if series is None:
        return _unavailable_rows(solver, case_slug, combo_id)
    try:
        artifact_label = chosen.relative_to(root).as_posix()
    except Exception:
        artifact_label = chosen.name
    metric_tuples = []
    metric_tuples.extend(compute_trajectory_metrics(series))
    metric_tuples.extend(compute_contact_metrics(series))
    metric_tuples.extend(compute_penetration_metrics(series))
    metric_tuples.extend(compute_energy_metrics(series))
    metric_tuples.extend(compute_strain_metrics(series))
    metric_tuples.extend(compute_friction_proxy_metrics(series))
    metric_tuples.extend(compute_temporal_smoothness_metrics(series))
    rows = _rows_from_tuples(metric_tuples, solver, case_slug, combo_id, artifact_label)
    by_name = {row["metric_name"]: row for row in rows}
    for name in REQUIRED_PHYSICS_METRICS:
        if name not in by_name:
            by_name[name] = _metric(name, None, status="unavailable", artifact=artifact_label, notes="metric not derivable from parsed trajectory", solver=solver, case_slug=case_slug, combo_id=combo_id)
    return [by_name[name] for name in REQUIRED_PHYSICS_METRICS]
