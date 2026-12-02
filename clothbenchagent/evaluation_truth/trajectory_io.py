import csv
from pathlib import Path

from ..utils import read_csv


TRAJECTORY_PATTERNS = [
    "normalized_telemetry*.csv",
    "trajectory*.csv",
    "motion_trace*.csv",
    "pose_trace*.csv",
    "sphere_pose*.csv",
    "wedge_motion*.csv",
    "mesh_frame_index.csv",
    "frame_index.csv",
]

EXCLUDED_TRAJECTORY_DIR_PARTS = {
    "evaluation",
    "evaluation_truth",
    "dashboard",
    "public_release",
    "paper_tables",
    "quality",
}

TRUSTED_INPUT_KEYWORDS = {
    "normalized_telemetry",
    "trajectory",
    "motion_trace",
    "pose_trace",
    "solver_output",
    "mesh_frame_index",
    "frame_index",
    "system_trajectory",
}

REJECTED_INPUT_KEYWORDS = {
    "evaluation",
    "comparison",
    "paper_table",
    "dashboard",
    "summary",
    "claim",
    "quality",
}

POSITION_GROUPS = [
    ("position", ["x", "y", "z"]),
    ("p", ["px", "py", "pz"]),
    ("sphere", ["sphere_x", "sphere_y", "sphere_z"]),
    ("wedge", ["wedge_x", "wedge_y", "wedge_z"]),
]

CONTACT_NAMES = ["contact_proxy", "contact_proxy_count", "geometry_proxy"]
PENETRATION_NAMES = ["penetration_proxy", "penetration_depth_proxy", "geometry_proxy", "intersection_proxy"]
ENERGY_NAMES = ["energy", "total_energy", "kinetic_energy", "potential_energy"]


def _norm(value):
    return str(value or "").strip().lower()


def _matches_trajectory_name(path):
    name = Path(path).name
    if name in {"mesh_frame_index.csv", "frame_index.csv"}:
        return True
    prefixes = [
        "normalized_telemetry",
        "trajectory",
        "motion_trace",
        "pose_trace",
        "sphere_pose",
        "wedge_motion",
    ]
    return any(name.startswith(prefix) and name.endswith(".csv") for prefix in prefixes)


def is_metric_input_candidate(path: Path, root: Path) -> bool:
    path = Path(path)
    root = Path(root)
    try:
        rel = path.relative_to(root)
        parts = set(rel.parts[:-1])
    except Exception:
        rel = path
        parts = set(path.parts[:-1])
    if parts & EXCLUDED_TRAJECTORY_DIR_PARTS:
        return False
    if not _matches_trajectory_name(path):
        return False
    rel_parts = rel.parts
    if len(rel_parts) == 1:
        return True
    if len(rel_parts) >= 3 and rel_parts[0] == "workspace" and rel_parts[1] == "agent_runs":
        return True
    return True


def _trusted_inventory_row(row):
    metadata_values = []
    for key in [
        "role",
        "artifact_type",
        "category",
        "name",
        "file_type",
        "source_type",
        "description",
        "notes",
    ]:
        metadata_values.append(_norm(row.get(key)))
    metadata_text = " ".join(metadata_values)
    if any(keyword in metadata_text for keyword in REJECTED_INPUT_KEYWORDS):
        return False
    if any(keyword in metadata_text for keyword in TRUSTED_INPUT_KEYWORDS):
        return True
    path_values = []
    for key in [
        "relative_path",
        "source_artifact_label",
        "source_artifact",
        "mesh_export_path",
    ]:
        path_values.append(_norm(row.get(key)))
    path_text = " ".join(path_values)
    if any(keyword in path_text for keyword in REJECTED_INPUT_KEYWORDS):
        return False
    return any(keyword in path_text for keyword in TRUSTED_INPUT_KEYWORDS)


def _safe_float(value):
    text = str(value or "").strip()
    if not text or text.lower() in {"unavailable", "not recorded", "nan", "none", "null"}:
        return None
    try:
        return float(text)
    except Exception:
        return None


def _dedupe(paths):
    seen = set()
    out = []
    for path in paths:
        path = Path(path)
        key = path.resolve() if path.exists() else path
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def find_trajectory_candidates(root):
    root = Path(root)
    candidates = []
    if not root.exists():
        return []
    for pattern in TRAJECTORY_PATTERNS:
        candidates.extend(path for path in root.rglob(pattern) if is_metric_input_candidate(path, root))
    for inventory in [
        root / "generated_files_inventory.csv",
        root / "run_cards" / "run_card_artifact_links.csv",
        root / "paper_tables" / "table_visual_evidence_index.csv",
    ]:
        for row in read_csv(inventory):
            if not _trusted_inventory_row(row):
                continue
            for key in ["relative_path", "source_artifact_label", "source_artifact", "mesh_export_path"]:
                value = row.get(key)
                if value and str(value).endswith(".csv"):
                    candidate = root / value
                    if candidate.exists():
                        candidates.append(candidate)
    return [path for path in _dedupe(candidates) if path.is_file()]


def load_numeric_timeseries(path):
    path = Path(path)
    result = {"path": path, "status": "missing", "columns": {}, "headers": [], "row_count": 0}
    if not path.exists():
        return result
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []
            result["headers"] = headers
            columns = {header: [] for header in headers}
            row_count = 0
            for row in reader:
                row_count += 1
                for header in headers:
                    columns[header].append(_safe_float(row.get(header)))
            result["row_count"] = row_count
            numeric = {}
            for header, values in columns.items():
                clean = [value for value in values if value is not None]
                if clean:
                    numeric[header] = values
            result["columns"] = numeric
            result["status"] = "parsed" if numeric else "no_numeric_columns"
    except Exception as exc:
        result["status"] = "failed_to_parse"
        result["error"] = str(exc)
    return result


def _clean(values):
    return [value for value in values if value is not None]


def extract_frame_count(series):
    if not series or series.get("status") not in {"parsed", "no_numeric_columns"}:
        return None
    for name in ["frame", "step"]:
        if name in series.get("columns", {}):
            return len(_clean(series["columns"][name]))
    return series.get("row_count") or None


def extract_position_columns(series):
    columns = series.get("columns", {}) if series else {}
    out = {}
    for group, names in POSITION_GROUPS:
        if all(name in columns for name in names):
            out[group] = {name: columns[name] for name in names}
    scalar_candidates = [name for name in ["x", "y", "z", "px", "py", "pz", "sphere_y", "wedge_x"] if name in columns]
    if not out and scalar_candidates:
        name = scalar_candidates[0]
        out["scalar_" + name] = {name: columns[name]}
    return out


def extract_contact_proxy_columns(series):
    columns = series.get("columns", {}) if series else {}
    return {name: columns[name] for name in CONTACT_NAMES if name in columns}


def extract_penetration_proxy_columns(series):
    columns = series.get("columns", {}) if series else {}
    return {name: columns[name] for name in PENETRATION_NAMES if name in columns}


def extract_energy_columns(series):
    columns = series.get("columns", {}) if series else {}
    return {name: columns[name] for name in ENERGY_NAMES if name in columns}


def extract_time_columns(series):
    columns = series.get("columns", {}) if series else {}
    for name in ["time", "t"]:
        if name in columns:
            return {name: columns[name]}
    return {}


def extract_strain_columns(series):
    columns = series.get("columns", {}) if series else {}
    return {name: values for name, values in columns.items() if "strain_violation" in name}


def extract_slip_columns(series):
    columns = series.get("columns", {}) if series else {}
    needles = ["slip_proxy", "sliding_speed", "relative_tangential_velocity", "friction_slip"]
    return {name: values for name, values in columns.items() if any(needle in name for needle in needles)}
