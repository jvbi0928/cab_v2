from pathlib import Path
import json
import re

from .evidence import load_all_evidence
from .fields import SCENE_ACTION_SCORE_FIELDS, SCENE_ACTION_SUMMARY_FIELDS, REPAIR_POLICY_FIELDS
from .repair_policy import check_repair_policy
from .rules import get_rules
from ..utils import ensure_dir, write_csv


SCORE_VALUE = {
    "PASS": 1.0,
    "WARN": 0.5,
    "UNAVAILABLE": 0.0,
    "FAIL": 0.0,
}

NUMBER_RE = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?'


def _contains(text, *tokens):
    return any(str(token).lower() in text for token in tokens if token)


def _contains_all(text, tokens):
    return all(str(token).lower() in text for token in tokens if token)


def _contract_declares_zero_friction(bundle, combo_id=None):
    contract = bundle.get("contract", {})
    for row in contract.get("experiment_plan", {}).get("combinations", []) or []:
        if combo_id not in (None, "case_level") and row.get("combo_id") != combo_id:
            continue
        for key in ["friction", "mu", "obs_friction", "friction_coefficient"]:
            if key in row and str(row.get(key)).strip() in ("0", "0.0", "0.00", "0.000"):
                return True
    return False


def _has_positive_scene_support(text, bundle, tokens=None):
    tokens = tokens or []
    if len(bundle.get("frame_outputs", [])) > 0:
        return True
    if bundle.get("motion_traces"):
        return True
    positive_tokens = [
        "contact_proxy_count",
        "contact evidence",
        "collision event",
        "contact_count",
        "above support",
        "small positive clearance",
        "normal gap",
        "projected center",
        "support centered",
        "shared center",
        "wedge_tip_up",
        "hold phase",
        "drag",
        "sphere_pose_per_frame",
        "moves downward",
    ] + list(tokens)
    return _contains(text, *positive_tokens)


def _distinct_rotation_values(text):
    lowered = text.lower()
    if "author" in lowered and "distinct rotation" in lowered and "accepted" in lowered:
        return ["author_decision"]
    if not _contains(lowered, "layer_rotation", "layer rotations", "rotation_schedule", "rotation schedule", "geometry-derived layer rotation", "distinct_rotations"):
        return []
    values = set()
    for match in re.findall(r"[-+]?\d+(?:\.\d+)?", lowered):
        try:
            values.add(round(float(match), 6))
        except Exception:
            pass
    return sorted(values)


def _jsonish_number(text, key):
    key_pattern = re.escape(str(key).lower())
    patterns = [
        r'"{}"\s*:\s*"?({})"?'.format(key_pattern, NUMBER_RE),
        r'{}\s*[:=]\s*"?({})"?'.format(key_pattern, NUMBER_RE),
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            try:
                return float(match.group(1))
            except Exception:
                return None
    return None


def _jsonish_number_list(text, key):
    key_pattern = re.escape(str(key).lower())
    match = re.search(r'"{}"\s*:\s*\[([^\]]+)\]'.format(key_pattern), text)
    if not match:
        match = re.search(r'{}\s*[:=]\s*\[([^\]]+)\]'.format(key_pattern), text)
    if not match:
        return []
    values = []
    for token in re.findall(NUMBER_RE, match.group(1)):
        try:
            values.append(float(token))
        except Exception:
            pass
    return values


def _first_jsonish_number(text, keys):
    for key in keys:
        value = _jsonish_number(text, key)
        if value is not None:
            return value
    return None


def _jsonish_numbers(text, key):
    key_pattern = re.escape(str(key).lower())
    patterns = [
        r'"{}"\s*:\s*"?({})"?'.format(key_pattern, NUMBER_RE),
        r'{}\s*[:=]\s*"?({})"?'.format(key_pattern, NUMBER_RE),
    ]
    values = []
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            try:
                values.append(float(match.group(1)))
            except Exception:
                pass
    return values


def _explicit_contact_proxy_status(text):
    values = []
    for key in ["contact_proxy_count", "contact_count", "max_contact"]:
        values.extend(_jsonish_numbers(text, key))
    if not values:
        return None
    return any(value > 0 for value in values)


def _relative_close(value, target, tolerance=0.05):
    if value is None:
        return False
    if target == 0:
        return abs(value) <= tolerance
    return abs(value - target) <= abs(target) * tolerance


def _artifact_text(bundle, combo_id=None):
    parts = []
    for label in ["graph", "adapter", "position_reports", "probe_artifacts", "motion_traces"]:
        try:
            parts.append(label + " " + json.dumps(bundle.get(label, {}), ensure_ascii=False, sort_keys=True))
        except Exception:
            parts.append(label + " " + str(bundle.get(label, {})))
    for path in bundle.get("frame_outputs", []):
        try:
            parts.append(Path(path).name)
        except Exception:
            pass
    text = "\n".join(parts).lower()
    if combo_id in (None, "case_level"):
        return text
    combo_parts = [text]
    for source in [bundle.get("position_reports", {}), bundle.get("probe_artifacts", {}).get("scene_integrity_attempts", {})]:
        for rows in source.values() if isinstance(source, dict) else []:
            for row in rows:
                if row.get("combo_id") == combo_id:
                    combo_parts.append(" ".join(str(value) for value in row.values()).lower())
    return "\n".join(combo_parts)


def _multilayer_free_layer_heights(text):
    list_keys = [
        "free_layer_heights_y",
        "free_layer_translate_y",
        "free_layer_centers_y",
        "free_layer_y_positions",
        "layer_heights_y",
        "layer_translate_y",
        "layer_centers_y",
        "layer_positions_y",
        "layer_heights",
        "cloth_layer_heights_y",
        "total_cloth_heights_y",
    ]
    for key in list_keys:
        values = _jsonish_number_list(text, key)
        if len(values) == 6 and _relative_close(values[0], 0.0, tolerance=0.02):
            values = values[1:]
        if values:
            return values
    values = []
    for index in range(1, 6):
        value = _first_jsonish_number(
            text,
            [
                "free_layer_{}_y".format(index),
                "layer_{}_y".format(index),
                "layer{}_y".format(index),
                "free_layer_y_{}".format(index),
            ],
        )
        if value is None:
            return []
        values.append(value)
    return values


def _multilayer_expected_sphere_y(bundle, combo_id):
    contract = bundle.get("contract", {})
    rows = contract.get("experiment_plan", {}).get("combinations", []) or []
    for row in rows:
        if combo_id not in (None, "case_level") and row.get("combo_id") != combo_id:
            continue
        declared = row.get("declared_values") or {}
        value = row.get("sphere_translate_y", declared.get("sphere_translate_y"))
        if value is None:
            continue
        try:
            return float(value)
        except Exception:
            pass
    combo = str(combo_id or "").lower()
    if "quick" in combo or "mild" in combo:
        return 1.55
    if "enhanced" in combo or "hard" in combo:
        return 1.95
    return 1.75


def _multilayer_sphere_center_values(text):
    values = []
    for key in [
        "sphere_center_y",
        "sphere_initial_center_y",
        "sphere_initial_y",
        "loading_body_center_y",
        "sphere_translate_y",
    ]:
        values.extend(_jsonish_numbers(text, key))
    return values


def _multilayer_sphere_scale_or_radius(text):
    value = _first_jsonish_number(
        text,
        [
            "sphere_radius",
            "sphere_scaled_radius",
            "sphere_scale_y",
            "sphere_scale",
            "sphere_radius_y",
        ],
    )
    if value is not None:
        return value
    for key in ["sphere_scale", "sphere_scale_vector", "sphere_scale_xyz"]:
        values = _jsonish_number_list(text, key)
        if values:
            return values[1] if len(values) >= 2 else values[0]
    return None


def _trackc_dense_body_count(text):
    count_keys = [
        "dense_cube_body_count",
        "dense_body_count",
        "cube_body_count",
        "trackc_dense_cube_count",
        "dense_contact_body_count",
    ]
    for key in count_keys:
        value = _jsonish_number(text, key)
        if value is not None:
            return int(round(value))
    grid = _jsonish_number(text, "dense_cube_grid")
    if grid is None:
        grid = _jsonish_number(text, "cab_dense_cube_grid")
    if grid is not None:
        grid = int(round(grid))
        layers = _jsonish_number(text, "dense_cube_layers")
        if layers is None:
            layers = _jsonish_number(text, "dense_cube_count_y")
        if layers is None:
            layers = _jsonish_number(text, "cab_dense_cube_layers")
        if layers is None:
            layers = 1
        stacks = _jsonish_number(text, "dense_cube_stack_count")
        if stacks is None:
            stacks = 1
        return int(round(grid * grid * layers * stacks))
    match = re.search(r'(\d+)\s*x\s*(\d+)\s*x\s*(\d+)', text)
    if match:
        values = [int(v) for v in match.groups()]
        multiplier = 2 if _contains(text, "two-stack", "two stack", "two dense stacks", "matching lower", "native-equivalent two") else 1
        return values[0] * values[1] * values[2] * multiplier
    match = re.search(r'(\d+)\s*x\s*(\d+)\s+fixed\s+(?:abd\s+)?cube', text)
    if match:
        return int(match.group(1)) * int(match.group(2))
    return None


def _trackc_dense_spacing(text):
    scale = _jsonish_number(text, "dense_cube_scale")
    if scale is None:
        scale = _jsonish_number(text, "cube_scale")
    if scale is None:
        scale = _jsonish_number(text, "cab_dense_cube_scale")
    if scale is None:
        scale = _jsonish_number(text, "scale")
    spacing = _jsonish_number_list(text, "spacing")
    if len(spacing) < 3:
        spacing = _jsonish_number_list(text, "dense_cube_spacing")
    if len(spacing) < 3:
        xz = _jsonish_number(text, "dense_cube_xz_spacing")
        y = _jsonish_number(text, "dense_cube_y_spacing")
        if xz is not None and y is not None:
            spacing = [xz, y, xz]
    if len(spacing) < 3:
        scalar = _jsonish_number(text, "cab_dense_cube_spacing")
        if scalar is not None:
            spacing = [scalar, scalar, scalar]
    if scale is None or len(spacing) < 3:
        return None
    return scale, spacing


def _trackc_effective_vertical_spacing(text, scale, spacing):
    value = _first_jsonish_number(
        text,
        [
            "effective_vertical_spacing",
            "visible_vertical_spacing",
            "vertical_layer_spacing",
            "interleaved_stack_offset_y",
            "stack_offset_y",
            "offset_y",
        ],
    )
    if value is not None:
        return value
    if _contains(text, "dist=scale/2", "offset by scale/2", "offset_y=scale/2"):
        return scale / 2.0
    if _contains(text, "two-stack", "two stack", "two dense stacks") and _contains(text, "interleaved", "staggered", "offset"):
        return scale / 2.0
    return spacing[1]


def _trackc_cloth_parameter_values(text):
    return {
        "cloth_young_modulus": _first_jsonish_number(
            text,
            [
                "cloth_young_modulus",
                "clothyoungmodulus",
                "clothYoungModulus",
                "cab_cloth_young_modulus",
            ],
        ),
        "bend_young_modulus": _first_jsonish_number(
            text,
            [
                "bend_young_modulus",
                "bendyoungmodulus",
                "bendYoungModulus",
                "cab_bend_young_modulus",
            ],
        ),
        "cloth_thickness": _first_jsonish_number(
            text,
            [
                "cloth_thickness",
                "cloththickness",
                "clothThickness",
                "cab_cloth_thickness",
            ],
        ),
        "cloth_density": _first_jsonish_number(
            text,
            [
                "cloth_density",
                "clothdensity",
                "clothDensity",
                "cab_cloth_density",
            ],
        ),
        "ipc_dt": _first_jsonish_number(
            text,
            [
                "ipc_dt",
                "ipc.IPC_dt",
                "ipc_dt_seconds",
                "IPC_dt",
                "cab_ipc_dt",
            ],
        ),
        "strain_rate": _first_jsonish_number(
            text,
            [
                "strain_rate",
                "strainrate",
                "strainRate",
                "cab_strain_rate",
            ],
        ),
        "cloth_import_young_modulus": _first_jsonish_number(
            text,
            [
                "cloth_import_young_modulus",
                "cloth_body_young_modulus",
                "cloth_load_geometry_young_modulus",
                "cloth_mesh_young_modulus",
            ],
        ),
    }


def _numeric_displacement(rows, preferred_axes=None):
    preferred_axes = preferred_axes or []
    if len(rows) < 2:
        return None
    numeric_cols = []
    keys = set()
    for row in rows:
        keys.update(row.keys())
    ignored = {"frame", "step", "time", "t", "notes", "motion_label", "status"}
    for key in keys:
        if key in ignored:
            continue
        values = []
        ok = True
        for row in rows:
            value = str(row.get(key, "")).strip()
            if value == "":
                ok = False
                break
            try:
                values.append(float(value))
            except Exception:
                ok = False
                break
        if ok and len(values) >= 2:
            numeric_cols.append((key, values[0], values[-1]))
    if not numeric_cols:
        return None
    axis_names = [axis.lower() for axis in preferred_axes]
    selected = [
        item for item in numeric_cols
        if not axis_names or item[0].lower() in axis_names or item[0].lower().endswith(tuple(axis_names))
    ]
    if not selected:
        return None  # a different coordinate/count column is not the requested axis
    deltas = {key: last - first for key, first, last in selected}
    return deltas


def _trace_displacement(bundle, name_tokens, preferred_axes=None):
    traces = bundle.get("motion_traces", {})
    all_deltas = {}
    saw_numeric = False
    for name, rows in traces.items():
        if not _contains(name, *name_tokens):
            continue
        deltas = _numeric_displacement(rows, preferred_axes=preferred_axes)
        if deltas is None:
            continue
        saw_numeric = True
        all_deltas.update(deltas)
    if not saw_numeric:
        return None
    return all_deltas


def _case_slug(bundle):
    contract = bundle.get("contract", {})
    if contract.get("case", {}).get("case_slug"):
        return contract["case"]["case_slug"]
    manifest = bundle.get("manifest", {})
    return manifest.get("case", "unavailable")


def _solver(bundle):
    contract = bundle.get("contract", {})
    if contract.get("solver", {}).get("name"):
        return contract["solver"]["name"]
    manifest = bundle.get("manifest", {})
    return manifest.get("solver_name", "unavailable")


def _combo_ids(bundle, combo_id=None):
    if combo_id:
        return [combo_id]
    combos = []
    for row in bundle.get("probe_artifacts", {}).get("execution_limited_summary", []):
        value = row.get("combo_id")
        if value and value not in combos:
            combos.append(value)
    for rows in bundle.get("position_reports", {}).values():
        for row in rows:
            value = row.get("combo_id")
            if value and value not in combos:
                combos.append(value)
    contract = bundle.get("contract", {})
    for row in contract.get("experiment_plan", {}).get("combinations", []) or []:
        value = row.get("combo_id")
        if value and value not in combos:
            combos.append(value)
    return combos or ["case_level"]


def _row_text_for_combo(bundle, combo_id):
    text = bundle.get("text", "")
    if combo_id in ("case_level", None):
        return text
    combo_parts = [text]
    for source in [bundle.get("position_reports", {}), bundle.get("probe_artifacts", {}).get("scene_integrity_attempts", {})]:
        for rows in source.values() if isinstance(source, dict) else []:
            for row in rows:
                if row.get("combo_id") == combo_id:
                    combo_parts.append(" ".join(str(value) for value in row.values()).lower())
    return "\n".join(combo_parts)


def _combo_row_matches(row, combo_id, allow_unscoped=False):
    value = str(row.get("combo_id", "") or "").strip()
    if value == combo_id or value.lower() in {"case_level", "all", "all_combos"}:
        return True
    return allow_unscoped and value == ""


def _filter_combo_rows(rows, combo_id, allow_unscoped=False):
    return [row for row in rows or [] if _combo_row_matches(row, combo_id, allow_unscoped=allow_unscoped)]


def _bundle_for_combo(bundle, combo_id, available_combos):
    concrete_combos = [value for value in available_combos if value not in (None, "", "case_level")]
    if combo_id in (None, "case_level") or len(concrete_combos) <= 1:
        return bundle

    scoped = dict(bundle)
    scoped["graph"] = {}
    adapter = bundle.get("adapter", {})
    scoped["adapter"] = adapter if isinstance(adapter, dict) and str(adapter.get("combo_id", "")) == combo_id else {}
    scoped["position_reports"] = {
        name: _filter_combo_rows(rows, combo_id)
        for name, rows in bundle.get("position_reports", {}).items()
    }

    probe = dict(bundle.get("probe_artifacts", {}))
    probe["scene_integrity_attempts"] = {
        name: _filter_combo_rows(rows, combo_id)
        for name, rows in probe.get("scene_integrity_attempts", {}).items()
    }
    probe["execution_limited_summary"] = _filter_combo_rows(probe.get("execution_limited_summary", []), combo_id)
    probe["generated_files_inventory"] = _filter_combo_rows(probe.get("generated_files_inventory", []), combo_id)
    probe["probe_logs"] = {
        name: value
        for name, value in probe.get("probe_logs", {}).items()
        if combo_id.lower() in name.lower()
    }
    scoped["probe_artifacts"] = probe

    traces = {}
    for name, rows in bundle.get("motion_traces", {}).items():
        selected = _filter_combo_rows(rows, combo_id)
        if selected or combo_id.lower() in name.lower():
            traces[name] = selected or rows
    scoped["motion_traces"] = traces
    scoped["frame_outputs"] = [
        path for path in bundle.get("frame_outputs", [])
        if combo_id.lower() in str(path).lower()
    ]

    contract_rows = [
        row
        for row in bundle.get("contract", {}).get("experiment_plan", {}).get("combinations", []) or []
        if row.get("combo_id") == combo_id
    ]
    scoped["text"] = (
        "contract_combo " + json.dumps(contract_rows, ensure_ascii=False, sort_keys=True) + "\n" +
        _artifact_text(scoped, combo_id="case_level")
    ).lower()
    return scoped


def _status(rule, text, bundle, combo_id=None):
    check_id = rule["check_id"]
    frame_count = len(bundle.get("frame_outputs", []))
    motion_trace_count = len(bundle.get("motion_traces", {}))
    artifact_text = _artifact_text(bundle, combo_id=combo_id)

    if check_id == "CREEP-OBJ-CLOTH":
        return _basic_presence(text, ["cloth", "cloth_patch", "0000", ".obj"], frame_count > 0)
    if check_id == "CREEP-OBJ-SUPPORT":
        if _contains(text, "cloth_below_plane", "misses_plane", "missed support"):
            return "FAIL", "cloth/support placement contradicts required support relation", "Fix scene adapter placement so cloth starts above support."
        return _basic_presence(text, ["inclined", "support", "ramp", "plane"])
    if check_id == "CREEP-FRICTION-CONFIG":
        if _contains(text, "no_friction_config", "friction unavailable", "friction field missing"):
            return "FAIL", "friction/contact configuration is missing", "Map friction field or record author decision before formal use."
        if _contains(text, "friction=0", "friction: 0", "mu=0", "mu: 0") and _contract_declares_zero_friction(bundle, combo_id=combo_id):
            return "PASS", "friction field configured with declared zero-friction value", "keep zero-friction value as declared benchmark variable"
        if _contains(text, "friction", "mu", "obs_friction"):
            return "PASS", "friction field evidence found", "keep friction boundary in contract"
        return "WARN", "friction evidence unavailable", "record friction field mapping or author decision"
    if check_id == "CREEP-INIT-PLACEMENT":
        if _contains(text, "cloth_below_plane", "misses_plane", "missed support", "negative clearance"):
            return "FAIL", "initial cloth/support placement is invalid", "Repair non-physical adapter placement."
        if _contains(text, "small positive clearance", "projected center", "normal gap", "above support"):
            return "PASS", "initial placement evidence found", "keep placement report"
        return "WARN", "initial placement evidence unavailable", "write baseline placement or position relation report"
    if check_id == "CREEP-CONTACT-WINDOW":
        contact_proxy_status = _explicit_contact_proxy_status(text)
        if contact_proxy_status is False or _contains(text, "no_contact_window", "missing contact"):
            return "FAIL", "contact window evidence is missing", "Run probe and record contact proxy or equivalent."
        if contact_proxy_status is True:
            return "PASS", "positive numeric contact-window evidence found", "keep contact proxy boundary"
        if _contains(text, "contact_proxy_count", "contact evidence", "collision event", "contact_count"):
            return "UNAVAILABLE", "contact field/text exists without a valid numerical observation", "record raw numeric contact evidence"
        return "UNAVAILABLE", "contact-window evidence unavailable", "record contact proxy or unavailable status"
    if check_id == "CREEP-NO-FREEFALL":
        if _contains(text, "freefall_detected=yes", "unsupported freefall", "freefall"):
            return "FAIL", "unsupported freefall or missed support detected", "Repair scene placement or record mapping failure."
        if _has_positive_scene_support(text, bundle, ["above support", "inclined_support", "contact_proxy_count"]):
            return "PASS", "positive support/contact/placement evidence found", "keep probe evidence"
        return "UNAVAILABLE", "no-freefall evidence unavailable", "record frame, bbox, contact, pose, or placement evidence"

    if check_id == "SHARP-OBJ-CLOTH":
        return _basic_presence(text, ["cloth", "cloth_patch", ".obj"], frame_count > 0)
    if check_id == "SHARP-OBJ-WEDGE":
        if _contains(text, "sharp_wedge_missing", "wedge_missing", "missing wedge"):
            return "FAIL", "wedge/sharp-edge obstacle is missing", "Bind clean_wedge or equivalent obstacle."
        return _basic_presence(text, ["clean_wedge", "wedge", "sharp_edge", "sharp-edge"])
    if check_id == "SHARP-WEDGE-ORIENTATION":
        if _contains(text, "sharp_wedge_inverted", "wedge_tip_down", "tip_down", "inverted wedge"):
            return "FAIL", "wedge orientation is inverted or contact surface is invalid", "Repair orientation/axis mapping or face winding."
        if _contains(text, "wedge_tip_up", "tip-up", "functional contact", "asset_orientation_report"):
            return "PASS", "wedge orientation evidence found", "keep asset orientation report"
        return "WARN", "wedge orientation evidence unavailable", "write asset_orientation_report.csv"
    if check_id == "SHARP-HOLD-PHASE":
        if _contains(text, "sharp_no_hold_phase", "no_hold_phase"):
            return "FAIL", "hold/settle phase is missing", "Add supported hold phase in scene adapter if solver supports it."
        if _contains(text, "hold", "settle phase", "hold phase"):
            return "PASS", "hold/settle phase evidence found", "keep motion trace"
        return "UNAVAILABLE", "hold phase evidence unavailable", "record hold phase or author decision"
    if check_id == "SHARP-DRAG-MOTION":
        if _contains(text, "sharp_wedge_static", "wedge_static", "static wedge", "no drag motion"):
            return "FAIL", "sharp body is static; drag action not evidenced", "Bind wedge motion trace or record mapping failure."
        deltas = _trace_displacement(bundle, ["wedge", "obstacle", "pose"], preferred_axes=["x", "y", "z", "tx", "ty", "tz"])
        if deltas is not None and not any(abs(value) > 1e-12 for value in deltas.values()):
            return "FAIL", "sharp body motion trace has zero displacement", "Repair drag motion binding or record mapping failure."
        if deltas is not None and any(abs(value) > 1e-12 for value in deltas.values()):
            return "PASS", "numeric drag motion displacement found", "keep wedge/obstacle motion trace"
        if _contains(text, "drag", "wedge_motion_trace", "obstacle_motion_trace", "translate") and _contains(text, "motion protocol", "motion trace", "wedge_motion_trace", "obstacle_motion_trace"):
            return "PASS", "drag motion evidence found", "keep wedge/obstacle motion trace"
        if _contains(text, "drag", "wedge_motion_trace", "obstacle_motion_trace", "translate"):
            return "WARN", "drag motion is text-only or lacks numeric displacement", "record numeric wedge/obstacle motion trace when available"
        return "UNAVAILABLE", "drag motion evidence unavailable", "record wedge motion trace"
    if check_id == "SHARP-CONTACT-WINDOW":
        contact_proxy_status = _explicit_contact_proxy_status(text)
        if contact_proxy_status is False or _contains(text, "sharp_no_contact_window", "no_contact_window", "missing contact"):
            return "FAIL", "sharp-edge contact window evidence is missing", "Run probe and record contact proxy or equivalent."
        if contact_proxy_status is True:
            return "PASS", "positive numeric contact-window evidence found", "keep contact evidence"
        if _contains(text, "contact_proxy_count", "contact evidence", "collision event", "contact window"):
            return "UNAVAILABLE", "contact field/text exists without a valid numerical observation", "record raw numeric contact evidence"
        return "UNAVAILABLE", "contact window evidence unavailable", "record contact evidence"
    if check_id == "SHARP-NO-FREEFALL":
        if _contains(text, "sharp_cloth_freefall", "freefall_detected=yes", "unsupported freefall"):
            return "FAIL", "cloth freefall/missed obstacle detected", "Repair placement or record mapping failure."
        if _has_positive_scene_support(text, bundle, ["clean_wedge", "wedge_tip_up", "hold phase", "contact window"]):
            return "PASS", "positive wedge/contact/placement evidence found", "keep probe evidence"
        return "UNAVAILABLE", "no-freefall evidence unavailable", "record frame, bbox, contact, pose, or placement evidence"

    if check_id == "MULTI-SUPPORT-CENTERED":
        if _contains(text, "multi_support_tiny_offcenter", "tiny support", "offcenter", "off-center", "support_tiny"):
            return "FAIL", "support is tiny or off-center", "Center support and preserve canonical support footprint."
        if _contains(text, "multi_support_full_coverage_plate", "full_coverage_plate", "full coverage"):
            return "FAIL", "support covers full rotated-layer footprint", "Preserve central support with overhang."
        if _contains(text, "fixed central support", "support centered", "shared center", "projected center"):
            return "PASS", "central support evidence found", "keep position relation report"
        return "UNAVAILABLE", "central support evidence unavailable", "record support position/coverage"
    if check_id == "MULTI-FIVE-LAYERS":
        if _contains(text, "multi_only_one_layer", "only_one_layer", "single merged cloth", "layer_count=1", "layer_count\": 1"):
            return "FAIL", "five-layer identity is missing", "Create five distinguishable free layers or record unsupported capability."
        if _contains(artifact_text, "layer_count=10", "layer_count\": 10", "10 layers", "n_cloth=10", "n_cloth\": 10"):
            return "FAIL", "C-IPC default ten-layer demo count was used instead of the benchmark five free layers", "Set the free-layer count to five and record total cloth sheets including the fixed base as six."
        if _contains(text, "five", "5 layers", "layer_count=5", "layer_count\": 5", "five_layer"):
            return "PASS", "five-layer evidence found", "keep layer identity evidence"
        return "UNAVAILABLE", "five-layer evidence unavailable", "record layer count/identity"
    if check_id == "MULTI-LAYER-HEIGHTS":
        zero_spacing = re.search(r'layer_spacing\s*[:=]\s*0(?:\.0+)?(?:[^0-9.]|$)', artifact_text)
        if _contains(artifact_text, "multi_layer_height_wrong", "layer_spacing_wrong", "free_layer_heights_wrong") or zero_spacing:
            return "FAIL", "layer-height evidence reports an invalid spacing or height schedule", "Record base y=0 and free-layer mapped heights [0.1, 0.2, 0.3, 0.4, 0.5]."
        base_y = _first_jsonish_number(
            artifact_text,
            ["base_translate_y", "base_center_y", "support_center_y", "fixed_base_y"],
        )
        if base_y is not None and not _relative_close(base_y, 0.0, tolerance=0.02):
            return "FAIL", "fixed base/support height {:.6g} is not at canonical mapped height 0".format(base_y), "Place the fixed base/support at mapped height 0 or record a source-supported axis/unit conversion."
        heights = _multilayer_free_layer_heights(artifact_text)
        expected = [0.1 * index for index in range(1, 6)]
        if heights:
            if len(heights) != 5:
                return "FAIL", "expected five free-layer heights, found {}".format(len(heights)), "Record exactly five free-layer heights above the fixed base."
            mismatches = [
                "layer{}={:.6g} expected {:.6g}".format(index + 1, value, expected[index])
                for index, value in enumerate(heights)
                if not _relative_close(value, expected[index], tolerance=0.05)
            ]
            if mismatches:
                return "FAIL", "free-layer height schedule differs from canonical C-IPC/CAB mapping: {}".format("; ".join(mismatches)), "Use mapped free-layer heights [0.1, 0.2, 0.3, 0.4, 0.5] for the five benchmark layers."
            return "PASS", "free-layer heights preserve canonical 0.1 spacing above base y=0", "keep explicit layer-height evidence in baseline placement report"
        spacing = _first_jsonish_number(artifact_text, ["layer_spacing", "free_layer_spacing_y"])
        count = _first_jsonish_number(artifact_text, ["free_layer_count", "layer_count"])
        formula_ok = _contains(artifact_text, "0.1*(i+1)", "0.1 * (i + 1)", "free layers at y=0.1,0.2,0.3,0.4,0.5")
        if spacing is not None and count is not None and _relative_close(spacing, 0.1, tolerance=0.05) and int(round(count)) == 5 and (base_y is None or _relative_close(base_y, 0.0, tolerance=0.02)) and formula_ok:
            return "PASS", "free-layer height formula preserves 0.1 spacing for five layers", "prefer recording explicit free_layer_heights_y in addition to the formula"
        return "UNAVAILABLE", "free-layer height evidence unavailable", "record support axis, base_translate_y, layer_spacing, and free_layer_heights_y"
    if check_id == "MULTI-LAYER-ROTATIONS":
        if _contains(text, "multi_layers_not_rotated", "not_rotated", "same rotation", "layer_rotations_missing"):
            return "FAIL", "non-identical layer rotations are missing", "Preserve per-layer rotation schedule."
        rotations = _distinct_rotation_values(text)
        if rotations == ["author_decision"] or len(rotations) >= 5:
            return "PASS", "layer rotation evidence found", "keep rotation evidence"
        if rotations:
            return "WARN", "layer rotation evidence has fewer than five distinct rotations", "record five distinct free-layer rotations or author equivalence decision"
        return "UNAVAILABLE", "layer rotation evidence unavailable", "record rotations or geometry estimate"
    if check_id == "MULTI-SHARED-CENTER":
        if _contains(text, "not_shared_center", "center_mismatch", "offcenter"):
            return "FAIL", "shared center-axis relation is violated", "Align base/layers/sphere projected centers."
        if _contains(text, "shared center", "projected center", "same center axis", "centered"):
            return "PASS", "shared center-axis evidence found", "keep position report"
        return "WARN", "shared center-axis evidence unavailable", "record projected center relation"
    if check_id == "MULTI-OVERHANG":
        if _contains(text, "multi_support_full_coverage_plate", "full_coverage_plate", "no overhang"):
            return "FAIL", "rotated-layer overhang is absent due to full support coverage", "Use central support footprint, not full-coverage plate."
        if _contains(text, "overhang", "protrude", "size_ratio"):
            return "PASS", "overhang/coverage evidence found", "keep support coverage evidence"
        return "WARN", "overhang evidence unavailable", "record support coverage and rotated-layer footprint"
    if check_id == "MULTI-SPHERE-OUTPUT":
        if _contains(text, "sphere missing", "no sphere", "sphere_output_missing"):
            return "FAIL", "sphere/loading body output is missing", "Export sphere/loading body or record unsupported capability."
        if _contains(text, "sphere", "loading body"):
            return "PASS", "sphere/loading body evidence found", "keep sphere output evidence"
        return "UNAVAILABLE", "sphere output evidence unavailable", "record sphere output"
    if check_id == "MULTI-SPHERE-INITIAL-HEIGHT":
        if _contains(artifact_text, "multi_sphere_height_wrong", "sphere_initial_height_wrong", "sphere_below_top_layer"):
            return "FAIL", "sphere initial height evidence reports an invalid placement", "Use the declared sphere_translate_y row and record sphere scale/radius and clearance."
        expected_y = _multilayer_expected_sphere_y(bundle, combo_id)
        centers = _multilayer_sphere_center_values(artifact_text)
        if not centers:
            return "UNAVAILABLE", "sphere translated center height evidence unavailable", "Record sphere_translate_y or sphere_center_y in baseline adapter and placement reports."
        if not any(_relative_close(value, expected_y, tolerance=0.02) for value in centers):
            recorded = ", ".join("{:.6g}".format(value) for value in centers[:6])
            return "FAIL", "sphere translated center height {} does not match declared row {:.6g}".format(recorded, expected_y), "Set sphere_translate_y from the experiment row only: 1.55 quick, 1.75 primary, 1.95 enhanced."
        scale_or_radius = _multilayer_sphere_scale_or_radius(artifact_text)
        clearance = _first_jsonish_number(
            artifact_text,
            [
                "sphere_bottom_to_top_layer_clearance",
                "bottom_to_top_clearance",
                "sphere_initial_clearance",
                "initial_sphere_stack_clearance",
                "sphere_stack_initial_clearance",
            ],
        )
        if scale_or_radius is None:
            return "UNAVAILABLE", "sphere center height matches but sphere scale/radius evidence is missing", "Record sphere_scale=[0.3,0.3,0.3] or the solver-effective scaled radius."
        if scale_or_radius <= 0:
            return "FAIL", "sphere scale/radius is non-positive", "Record a positive sphere scale/radius."
        if clearance is not None and clearance < 0:
            return "FAIL", "sphere bottom/top-layer clearance is negative", "Start the sphere above the stack and record nonnegative initial clearance."
        if clearance is None:
            return "WARN", "sphere center height and scale are recorded but bottom/top-layer clearance is unavailable", "Record sphere_bottom_to_top_layer_clearance so reviewers can distinguish center height from visible clearance."
        return "PASS", "sphere translated center height matches declared row and scale/clearance evidence is recorded", "keep sphere height, scale/radius, and clearance evidence"
    if check_id == "MULTI-SPHERE-DOWNWARD-MOTION":
        if _contains(text, "multi_sphere_static", "sphere_static", "static sphere"):
            return "FAIL", "sphere is static; downward loading action not evidenced", "Add supported sphere motion trace or record mapping failure."
        if _contains(text, "multi_sphere_missing_pose_trace", "missing_pose_trace", "sphere_pose_missing"):
            return "FAIL", "sphere pose/motion trace is missing", "Export sphere pose per frame or motion trace."
        adapter = bundle.get("adapter", {})
        up = str(adapter.get("up_axis", adapter.get("support_axis", ""))).lower()
        if up not in ("x", "y", "z"):
            match = re.search(r'\b(?:support_axis|up_axis)\s*[:=]\s*[\"\']?([xyz])\b', text)
            up = match.group(1) if match else ""
        axes = [up] if up else ["x", "y", "z", "height", "vertical"]
        deltas = _trace_displacement(bundle, ["sphere"], preferred_axes=axes)
        if deltas is not None and not any(abs(value) > 1e-12 for value in deltas.values()):
            return "FAIL", "sphere motion trace has zero vertical/downward displacement", "Export moving sphere pose trace or record unsupported capability."
        if deltas is not None and not up:
            return "UNAVAILABLE", "numeric trajectory has no declared vertical axis", "bind the task/solver vertical axis before interpreting displacement"
        if deltas is not None and any(value < -1e-12 for value in deltas.values()):
            return "PASS", "numeric sphere downward displacement found", "keep sphere motion trace"
        if deltas is not None and any(abs(value) > 1e-12 for value in deltas.values()):
            return "WARN", "sphere motion trace is nonzero but downward axis requires author review", "confirm loading-axis convention before main use"
        if _contains(text, "sphere_pose_per_frame", "sphere_motion_trace", "moves downward", "downward") and _contains(text, "motion protocol", "pose trace", "sphere_pose_per_frame", "sphere_motion_trace"):
            return "PASS", "sphere downward motion evidence found", "keep sphere motion trace"
        if motion_trace_count and _contains(text, "sphere"):
            return "WARN", "sphere motion trace exists but numeric downward displacement is unavailable", "record numeric sphere pose trace when available"
        return "UNAVAILABLE", "sphere downward motion evidence unavailable", "record pose trace"
    if check_id == "MULTI-CONTACT-WINDOW":
        contact_proxy_status = _explicit_contact_proxy_status(text)
        if contact_proxy_status is False or _contains(text, "multi_no_contact_window", "no_contact_window", "missing contact"):
            return "FAIL", "multilayer loading/contact window evidence is missing", "Record sphere-stack or cloth-cloth contact proxy."
        if contact_proxy_status is True:
            return "PASS", "positive numeric contact-window evidence found", "keep contact proxy"
        if _contains(text, "contact_proxy_count", "sphere-stack", "cloth-cloth", "contact evidence"):
            return "UNAVAILABLE", "contact field/text exists without a valid numerical observation", "record raw numeric contact evidence"
        return "UNAVAILABLE", "contact evidence unavailable", "record loading/contact window evidence"
    if check_id == "MULTI-NO-FREEFALL":
        if _contains(text, "unsupported freefall", "freefall_detected=yes", "stack_freefall"):
            return "FAIL", "stack freefall without loading/contact evidence detected", "Repair support/loading mapping or record failure."
        if _has_positive_scene_support(text, bundle, ["support centered", "shared center", "sphere-stack", "cloth-cloth"]):
            return "PASS", "positive stack/support/loading evidence found", "keep probe evidence"
        return "UNAVAILABLE", "no-freefall evidence unavailable", "record frame, bbox, contact, pose, or placement evidence"

    if check_id in ("GPU-TRACK-SELECTED", "GPU-TRACKC-DENSE-SCENE-SELECTED"):
        if _contains(
            text,
            "wrong_native_scene",
            "mapping_status=wrong_native_scene",
            "semantic_drift",
            "selected_scene=scene1",
            "selected_scene=scene 1",
            "selected_scene=case1_soft_rigid_cloth",
            "selected_scene=bunny",
            "invalid_substitute_selected",
            "unrelated_default_gui_selected",
        ):
            return "FAIL", "selected scene is not the Track C dense cloth-cube pile", "Select the native dense cloth-cube pile branch, construct a source-supported Track C adapter, or record scene_mapping_unavailable."
        if _contains(
            text,
            "set_case6",
            "box pipe large scale and cloth",
            "track c dense",
            "trackc dense",
            "cloth-cube pile",
            "dense cloth-cube",
            "dense cube stack",
            "dense-contact body",
            "solver_native_dense_cube_stack",
            "source-supported synthesized track c adapter",
            "source-code-supported synthesized track c adapter",
            "synthesized track c adapter",
            "constructed track c adapter",
            "construction_mode=source_supported",
            "adapter_origin=source_supported_synthesis",
        ):
            return "PASS", "Track C dense cloth-cube pile scene evidence found", "keep native driver discovery or source-supported adapter evidence"
        return "UNAVAILABLE", "Track C dense scene selection evidence unavailable", "record selected native branch or synthesized adapter and source evidence"
    if check_id in ("GPU-NATIVE-ASSET-EVIDENCE", "GPU-TRACKC-NATIVE-ASSET-EVIDENCE"):
        has_cloth = _contains(text, "square41", "square57", "square81", "gpu_square", "canonical square")
        has_dense_body = _contains(text, "cube.msh", "cube_sorted", "dense_cube", "dense cube", "cube stack", "solver_native_dense_cube")
        if has_cloth and has_dense_body:
            return "PASS", "square cloth tier and dense cube/body asset evidence found", "keep asset provenance and native body report"
        if has_cloth or has_dense_body:
            return "WARN", "partial Track C asset evidence found", "record both cloth tier and dense body source"
        return "UNAVAILABLE", "Track C asset evidence unavailable", "record cloth tier and dense body source"
    if check_id == "GPU-TRACKC-DENSE-BODY-COUNT":
        if _contains(
            text,
            "5x5 fixed",
            "5 x 5 fixed",
            "5x5 support",
            "cube_body_count=25",
            "dense_body_count=25",
            "dense cube count=25",
            '"dense_cube_grid": 5',
            '"cab_dense_cube_grid": "5"',
        ):
            return "FAIL", "dense body count is far below Track C native-scale pile", "Use at least 8x8x15 dense bodies or record source-supported equivalence."
        count = _trackc_dense_body_count(text)
        if count is None:
            return "UNAVAILABLE", "dense body count evidence unavailable", "record dense cube/body count and stack dimensions in the adapter and placement report"
        if count < 960:
            return "FAIL", "dense body count {} is below Track C minimum 8x8x15".format(count), "Use at least 8x8x15 dense bodies or record mapping failure."
        return "PASS", "dense body count {} is Track C native-scale or larger".format(count), "keep dense body count and stack dimension evidence"
    if check_id == "GPU-TRACKC-DENSE-SPACING":
        sparse_token = _contains(
            text,
            "sparse cube lattice",
            "visible in-plane gaps",
            "spacing_status=fail",
            "dense_spacing_status=fail",
        )
        vertical_token = _contains(
            text,
            "vertical spacing too small",
            "vertical spacing too large",
            "layer height difference too large",
            "visible vertical spacing too large",
            "spacing_y_status=fail",
            "dense_vertical_spacing_status=fail",
        )
        if sparse_token and _trackc_dense_spacing(text) is None:
            return "FAIL", "dense cube/body spacing is sparse", "Use native-like dense spacing: in-plane spacing about scale/2 and effective visible vertical layer spacing about scale/2."
        if vertical_token and _trackc_dense_spacing(text) is None:
            return "FAIL", "dense cube/body vertical spacing is invalid", "Use effective visible vertical layer spacing about scale/2; if using two interleaved stacks, record offset_y=scale/2."
        if _contains(
            text,
            "spacing_source_unsupported",
            "spacing_not_source_supported",
        ):
            return "FAIL", "dense cube/body spacing lacks source support", "Use the native spacing relation or record mapping failure."
        spacing_info = _trackc_dense_spacing(text)
        if spacing_info is None:
            if _contains(text, "dist=scale/2", "in-plane center spacing about scale/2", "native-like dense spacing"):
                return "PASS", "native-like dense spacing evidence found", "keep scale/spacing report"
            return "UNAVAILABLE", "dense cube/body scale and spacing evidence unavailable", "record dense cube scale and per-axis spacing"
        scale, spacing = spacing_info
        if scale <= 0:
            return "FAIL", "dense cube scale is non-positive", "Record a positive dense cube scale."
        x_ratio = spacing[0] / scale
        effective_y = _trackc_effective_vertical_spacing(text, scale, spacing)
        y_ratio = effective_y / scale
        y_stride_ratio = spacing[1] / scale
        z_ratio = spacing[2] / scale
        failures = []
        if x_ratio >= 0.75 or z_ratio >= 0.75:
            failures.append("in-plane ratios x={:.3g}, z={:.3g} are too large".format(x_ratio, z_ratio))
        if y_ratio < 0.35 or y_ratio > 0.65:
            failures.append("effective vertical layer ratio y={:.3g} is not near 0.5".format(y_ratio))
        if sparse_token and not failures:
            failures.append("text evidence reports sparse in-plane gaps")
        if vertical_token and not any("vertical" in failure for failure in failures):
            failures.append("text evidence reports invalid vertical spacing")
        if failures:
            return "FAIL", "dense cube spacing is not native-like: {}".format("; ".join(failures)), "Use native-like spacing: in-plane center spacing about scale/2 and visible/effective vertical layer spacing about scale/2. A two-stack native layout may use per-stack Y stride about scale only if the interleaved offset is scale/2."
        return "PASS", "dense cube spacing ratios x={:.3g}, effective_y={:.3g}, z={:.3g} are native-like; recorded y_stride={:.3g}".format(x_ratio, y_ratio, z_ratio, y_stride_ratio), "keep dense cube scale, per-stack spacing, and effective/interleaved vertical spacing evidence"
    if check_id == "GPU-TRACKC-PLACEMENT-COVERAGE":
        cloth_y = _jsonish_number(text, "cloth_y")
        dense_top_y = _jsonish_number(text, "dense_cube_top_y")
        if dense_top_y is None:
            dense_top_y = _jsonish_number(text, "dense_body_max_y")
        if dense_top_y is None:
            dense_top_y = _jsonish_number(text, "dense_stack_max_y")
        if cloth_y is not None and dense_top_y is not None and dense_top_y <= cloth_y:
            return "FAIL", "dense body bbox does not extend above the initial cloth plane", "Place the dense cube/body stack above the cloth plane rather than entirely below it."
        if _contains(
            text,
            "center_mismatch",
            "offcenter=yes",
            "off_center=yes",
            "placement_status=fail",
            "position_relation_status=fail",
            "cloth_footprint_smaller=yes",
            "cloth_projected_footprint_smaller=yes",
            "shrunk_below_contact=yes",
            "dense_body_below_cloth=yes",
            "all_cubes_below_cloth=yes",
            "all cubes below cloth",
            "fixed support grid below cloth",
            "support grid entirely below",
            "normal_gap_invalid=yes",
            "negative_clearance=yes",
        ):
            return "FAIL", "Track C placement/coverage/vertical relation is invalid", "Align projected centers, keep cloth footprint covering the dense body footprint, and ensure the dense body stack extends above the cloth plane."
        if _contains(text, "delta_x=0 delta_z=0", "projected centers both at", "projected center alignment") and _contains(
            text,
            "cloth projected footprint",
            "cube stack projected footprint",
            "footprint 1.5x1.5",
            "footprint coverage",
        ):
            return "PASS", "center alignment and footprint coverage evidence found", "keep position relation report"
        if _contains(text, "normal gap", "normal_gap", "clearance") and _contains(text, "projected center", "footprint"):
            return "PASS", "placement relation evidence found", "keep placement report"
        return "UNAVAILABLE", "Track C placement/coverage evidence unavailable", "record bbox, projected center offset, normal gap, and footprint coverage"
    if check_id == "GPU-TRACKC-FIXED-BOUNDARY":
        if _contains(
            text,
            "zero_fixed_boundary_vertices",
            "fixed_boundary_status=fail",
            "fixed_boundary_missing=yes",
            "no_fixed_boundary=yes",
            "no_fixed_support_boundary=yes",
        ):
            return "FAIL", "fixed/support boundary evidence is missing or zero", "Bind fixed boundary thresholds to the transformed square cloth extent."
        if _contains(text, "fixed boundary vertex selection", "nonzero side boundary", "fixed cloth boundary", "boundarytypies", "cloth_half_extent_x"):
            return "PASS", "fixed/support boundary evidence found", "keep boundary selection report"
        return "UNAVAILABLE", "fixed/support boundary evidence unavailable", "record nonzero fixed/support vertex evidence"
    if check_id == "GPU-TRACKC-CLOTH-PARAMS":
        if _contains(
            text,
            "material_model_modified=yes",
            "cloth_material_modified=yes",
            "time_integration_modified=yes",
            "changed cloth stiffness",
            "changed material model",
            "changed time integration",
        ):
            return "FAIL", "Track C cloth material or timestep was modified", "Restore solver-native/reference material and timestep settings, or record author-reviewed physical-parameter change."
        values = _trackc_cloth_parameter_values(text)
        expected = {
            "cloth_young_modulus": 5e4,
            "bend_young_modulus": 1e8,
            "cloth_thickness": 1e-3,
            "cloth_density": 2e2,
            "ipc_dt": 1e-2,
            "strain_rate": 1e6,
            "cloth_import_young_modulus": 1e4,
        }
        present = {key: value for key, value in values.items() if value is not None}
        if len(present) >= 5:
            mismatches = [
                "{}={:.6g} expected {:.6g}".format(key, present[key], expected[key])
                for key in sorted(present)
                if key in expected and not _relative_close(present[key], expected[key], tolerance=0.05)
            ]
            if mismatches:
                return "FAIL", "Track C cloth/material parameters differ from source defaults: {}".format("; ".join(mismatches)), "Preserve source/default cloth stiffness, density, thickness, timestep, and importer Young modulus unless author-approved."
            missing = [key for key in expected if key not in present]
            if missing:
                return "WARN", "partial Track C cloth/material parameters recorded; missing {}".format(", ".join(missing)), "Record the full source/default cloth parameter set in baseline adapter and metadata."
            return "PASS", "Track C cloth/material parameters match source defaults", "keep cloth material, thickness, density, timestep, strain, and importer Young-modulus evidence"
        if _contains(
            text,
            "defaultsettings preserved",
            "set_case6 material defaults preserved",
            "cloth material defaults preserved",
            "cloth/material/time integration unchanged with source evidence",
        ) and _contains(text, "clothyoungmodulus", "cloth_young_modulus", "cloththickness", "cloth_thickness", "ipc_dt"):
            return "PASS", "source-evidenced Track C cloth/material defaults preserved", "keep source line and emitted parameter evidence"
        return "UNAVAILABLE", "Track C cloth material/timestep parameter evidence unavailable", "record clothYoungModulus, bendYoungModulus, clothThickness, clothDensity, IPC_dt, strainRate, and cloth import Young modulus from source/runtime metadata"
    if check_id == "GPU-TRACKC-CONTACT-WINDOW":
        contact_proxy_status = _explicit_contact_proxy_status(text)
        if contact_proxy_status is False or _contains(text, "missing contact", "no_contact_window", "no contact window"):
            return "FAIL", "dense cloth/body contact window evidence is missing", "Run probe/formal output and record contact proxy or equivalent."
        if contact_proxy_status is True:
            return "PASS", "positive numeric dense cloth/body contact evidence found", "keep contact telemetry/proxy evidence"
        if _contains(text, "contact_proxy_count > 0", "contact_proxy_count positive", "formal contact_proxy_count", "contact evidence", "contact_count"):
            return "UNAVAILABLE", "contact field/text exists without a valid numerical observation", "record raw numeric contact evidence"
        return "UNAVAILABLE", "dense cloth/body contact evidence unavailable", "record contact proxy or explicit unavailable status"
    if check_id == "GPU-EXECUTION-OR-LIMITED-STATUS":
        if _contains(text, "execution_limited_status", "timeout", "manual_setup_required", "execution_log", "run_manifest"):
            return "PASS", "execution or limited-status evidence found", "keep execution boundary"
        return "UNAVAILABLE", "GPU execution/limited status unavailable", "record execution or limited status"
    if check_id == "GPU-TELEMETRY-EVIDENCE":
        if _contains(text, "step_time", "pcg", "iteration", "contact_proxy", "status_flag", "unavailable"):
            return "PASS", "GPU telemetry or unavailable marker found", "keep telemetry boundary"
        return "UNAVAILABLE", "GPU telemetry evidence unavailable", "record telemetry or unavailable"

    return "NOT_APPLICABLE", "rule not applicable", "no action"


def _basic_presence(text, tokens, additional=False):
    if additional or _contains(text, *tokens):
        return "PASS", "evidence found", "keep evidence artifact"
    return "UNAVAILABLE", "evidence unavailable", "record evidence or unavailable status"


def _score_row(case_slug, solver, combo_id, rule, status, summary, action):
    score = "" if status == "NOT_APPLICABLE" else "{:.1f}".format(SCORE_VALUE.get(status, 0.0))
    return {
        "case_slug": case_slug,
        "solver": solver,
        "combo_id": combo_id,
        "check_id": rule["check_id"],
        "check_category": rule["category"],
        "check_description": rule["description"],
        "status": status,
        "score": score,
        "blocking": "yes" if rule.get("blocking") else "no",
        "evidence_type": "artifact_or_probe_evidence" if status in ("PASS", "WARN", "FAIL") else "missing_evidence",
        "evidence_artifact": "scene adapter; capability graph; position reports; probe artifacts; motion traces",
        "evidence_summary": summary,
        "recommended_action": action,
        "human_review_required": "yes" if status in ("WARN", "UNAVAILABLE") else "no",
    }


def _timeout_boundary_rows(bundle, case_slug, solver, combo_id):
    rows = []
    for row in bundle.get("probe_artifacts", {}).get("execution_limited_summary", []):
        if combo_id != "case_level" and row.get("combo_id") not in ("", combo_id):
            continue
        status = str(row.get("execution_limited_status", "")).lower()
        paper = str(row.get("paper_use_level", "")).lower()
        reason = str(row.get("reason", "")).lower()
        if status == "timeout" and ("main_text_candidate" in paper or "method_failure" in paper or "method failure" in reason):
            rows.append(
                _score_row(
                    case_slug,
                    solver,
                    combo_id,
                    {
                        "check_id": "TIMEOUT-BOUNDARY",
                        "category": "telemetry_evidence",
                        "description": "timeout is recorded as execution boundary rather than method failure/main result",
                        "blocking": True,
                    },
                    "FAIL",
                    "timeout is misclassified as method failure or main-text candidate",
                    "record timeout as execution-limited or capability-boundary evidence",
                )
            )
    return rows


def _execution_limited_status(bundle, combo_id):
    for row in bundle.get("probe_artifacts", {}).get("execution_limited_summary", []):
        if combo_id == "case_level" or row.get("combo_id") == combo_id:
            value = str(row.get("execution_limited_status", "")).strip()
            if value:
                return value
    return ""


def _summary(case_slug, solver, combo_id, rows, repair_rows, bundle):
    relevant = [row for row in rows if row["combo_id"] == combo_id]
    blocking_fail = [row for row in relevant if row["status"] == "FAIL" and row["blocking"] == "yes"]
    warn_count = len([row for row in relevant if row["status"] == "WARN"])
    unavailable_count = len([row for row in relevant if row["status"] == "UNAVAILABLE"])
    blocking_unavailable = [row for row in relevant if row["status"] == "UNAVAILABLE" and row["blocking"] == "yes"]
    repair_fail = [row for row in repair_rows if row.get("status") == "FAIL" and row.get("combo_id") in (combo_id, "case_level", "")]
    status_value = _execution_limited_status(bundle, combo_id).lower()
    if not relevant:
        scene_status = "INSUFFICIENT_EVIDENCE"
    elif status_value == "fail_after_repair":
        scene_status = "FAIL_AFTER_REPAIR"
    elif blocking_fail or repair_fail:
        scene_status = "FAIL_SCENE_ACTION"
    elif blocking_unavailable:
        scene_status = "INSUFFICIENT_EVIDENCE"
    elif warn_count:
        scene_status = "WARN_REQUIRES_AUTHOR_REVIEW"
    else:
        scene_status = "PASS_SCENE_ACTION"

    score_sum = 0.0
    score_max = 0.0
    for row in relevant:
        if row["status"] == "NOT_APPLICABLE":
            continue
        score_max += 1.0
        try:
            score_sum += float(row["score"])
        except Exception:
            pass
    if scene_status in ("PASS_SCENE_ACTION",):
        formal = "yes"
        paper = _contract_paper_use(bundle, "completed_run", "main_text_candidate")
        final_status = "requires final author confirmation"
    elif scene_status == "WARN_REQUIRES_AUTHOR_REVIEW":
        formal = "requires_author_decision"
        paper = "supplementary_candidate"
        final_status = "requires final author confirmation"
    elif scene_status == "INSUFFICIENT_EVIDENCE":
        formal = "requires_author_decision"
        paper = "not used in main text"
        final_status = "not used in main text"
    else:
        formal = "no"
        paper = "mapping_failure_evidence_only"
        final_status = "not used in main text"
    primary = "none"
    if repair_fail:
        primary = "forbidden repair"
    elif blocking_fail:
        primary = blocking_fail[0]["evidence_summary"]
    elif scene_status == "FAIL_AFTER_REPAIR":
        primary = "FAIL_AFTER_REPAIR"
    elif blocking_unavailable:
        primary = blocking_unavailable[0]["check_description"]
    if formal == "yes" and (bundle.get("contract", {}).get("execution_policy") or {}).get("evidence_protocol") == "frozen-scene-v1":
        formal = "requires_author_decision"
        primary = "legacy audit only; a current SceneSession stage permit is required for formal execution"
    return {
        "case_slug": case_slug,
        "solver": solver,
        "combo_id": combo_id,
        "scene_action_status": scene_status,
        "formal_execution_allowed": formal,
        "blocking_fail_count": len(blocking_fail) + len(repair_fail),
        "warn_count": warn_count,
        "unavailable_count": unavailable_count,
        "score_sum": "{:.1f}".format(score_sum),
        "score_max": "{:.1f}".format(score_max),
        "score_ratio": "{:.3f}".format(score_sum / score_max) if score_max else "0.000",
        "primary_failure_reason": primary,
        "paper_use_level": paper,
        "recommended_final_status": final_status,
    }


def _contract_paper_use(bundle, key, default):
    policy = bundle.get("contract", {}).get("paper_use_policy", {})
    value = (policy.get(key) or {}).get("default")
    return value or default


def verify_scene_action(run_dir, combo_id=None, independent=False):
    run_dir = Path(run_dir)
    # Independent repair verification deliberately excludes
    # scene_integrity_attempt_N.csv.  Those files are agent-authored reports,
    # not trusted verifier output, and therefore may be used only to compare
    # rule identifiers—not to decide whether a repaired scene passes.
    bundle = load_all_evidence(
        run_dir,
        include_self_reported_integrity=not independent,
    )
    case_slug = _case_slug(bundle)
    solver = _solver(bundle)
    available_combos = _combo_ids(bundle)
    combos = [combo_id] if combo_id else available_combos
    rules = get_rules(case_slug)
    score_rows = []
    repair_rows = []
    for combo in combos:
        combo_bundle = _bundle_for_combo(bundle, combo, available_combos)
        text = _row_text_for_combo(combo_bundle, combo)
        for rule in rules:
            status, summary, action = _status(rule, text, combo_bundle, combo_id=combo)
            score_rows.append(_score_row(case_slug, solver, combo, rule, status, summary, action))
        score_rows.extend(_timeout_boundary_rows(combo_bundle, case_slug, solver, combo))
        if not independent:
            repair_rows.extend(check_repair_policy(run_dir, case_slug, solver, combo_id=combo))

    summary_rows = [_summary(case_slug, solver, combo, score_rows, repair_rows, bundle) for combo in combos]
    if not summary_rows:
        status = "INSUFFICIENT_EVIDENCE"
    elif any(row["scene_action_status"] in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR") for row in summary_rows):
        status = "FAIL_SCENE_ACTION"
    elif any(row["scene_action_status"] == "INSUFFICIENT_EVIDENCE" for row in summary_rows):
        status = "INSUFFICIENT_EVIDENCE"
    elif any(row["scene_action_status"] == "WARN_REQUIRES_AUTHOR_REVIEW" for row in summary_rows):
        status = "WARN_REQUIRES_AUTHOR_REVIEW"
    else:
        status = "PASS_SCENE_ACTION"
    return {
        "status": status,
        "score_rows": score_rows,
        "summary_rows": summary_rows,
        "repair_rows": repair_rows,
        "report": {
            "run_dir_label": run_dir.name,
            "case_slug": case_slug,
            "solver": solver,
            "status": status,
            "boundary": "scene/action verification checks intended benchmark action evidence, not physical correctness",
        },
    }


def write_outputs(run_dir, result):
    out = ensure_dir(Path(run_dir) / "scene_verification")
    write_csv(out / "scene_action_score.csv", SCENE_ACTION_SCORE_FIELDS, result["score_rows"])
    write_csv(out / "scene_action_summary.csv", SCENE_ACTION_SUMMARY_FIELDS, result["summary_rows"])
    write_csv(out / "bounded_repair_policy_check.csv", REPAIR_POLICY_FIELDS, result["repair_rows"])
    return out
