import math
import re
from pathlib import Path

from .utils import ensure_dir, list_case_dirs, read_csv, read_json, write_csv, write_text


SCENE_INTEGRITY_FIELDS = [
    "case_slug",
    "case_name",
    "solver",
    "combo_id",
    "scene_integrity_status",
    "scene_action_status",
    "execution_completed",
    "required_objects_present",
    "obstacle_output_available",
    "config_evidence_available",
    "scene_config_summary",
    "support_or_obstacle_configured",
    "friction_configured",
    "collision_or_contact_configured",
    "layer_count_evidence",
    "sphere_motion_evidence",
    "drag_motion_evidence",
    "motion_evidence",
    "max_contact_proxy",
    "freefall_detected",
    "vertical_drop",
    "first_frame_bbox",
    "last_frame_bbox",
    "obstacle_bbox",
    "scene_reference_alignment",
    "evidence_artifact",
    "recommended_final_status",
    "notes",
]


def _case_agent_run_dir(workspace, slug):
    preferred = workspace / "agent_runs" / ("agent_" + slug)
    if preferred.exists():
        return preferred
    root = workspace / "agent_runs"
    if not root.exists():
        return None
    candidates = sorted(root.glob("*/run_manifest.json"))
    for manifest in candidates:
        try:
            data = read_json(manifest)
        except Exception:
            continue
        if data.get("case_slug") == slug:
            return manifest.parent
    return candidates[0].parent if candidates else None


def _rel(path, base):
    if path is None:
        return "unavailable"
    try:
        return Path(path).relative_to(base).as_posix()
    except Exception:
        return str(path)


def _obj_bbox(path):
    vertices = _obj_vertices(path)
    if not vertices:
        return None
    return _bbox_from_vertices(vertices)


def _obj_vertices(path, limit=None):
    path = Path(path)
    if not path.exists():
        return []
    vertices = []
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not line.startswith("v "):
                    continue
                parts = line.split()
                if len(parts) < 4:
                    continue
                try:
                    x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                except Exception:
                    continue
                vertices.append((x, y, z))
                if limit and len(vertices) >= limit:
                    break
    except Exception:
        return []
    return vertices


def _obj_vertices_and_faces(path):
    path = Path(path)
    vertices = []
    faces = []
    if not path.exists():
        return vertices, faces
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.startswith("v "):
                    parts = line.split()
                    if len(parts) < 4:
                        continue
                    try:
                        vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
                    except Exception:
                        continue
                elif line.startswith("f "):
                    indices = []
                    for token in line.split()[1:]:
                        try:
                            indices.append(int(token.split("/")[0]) - 1)
                        except Exception:
                            pass
                    if len(indices) >= 3:
                        faces.append(indices)
    except Exception:
        return [], []
    return vertices, faces


def _bbox_from_vertices(vertices):
    if not vertices:
        return None
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    if not xs:
        return None
    return {
        "n": len(xs),
        "min_x": min(xs),
        "max_x": max(xs),
        "min_y": min(ys),
        "max_y": max(ys),
        "min_z": min(zs),
        "max_z": max(zs),
    }


def _bbox_center(bbox):
    if not bbox:
        return None
    return (
        0.5 * (bbox["min_x"] + bbox["max_x"]),
        0.5 * (bbox["min_y"] + bbox["max_y"]),
        0.5 * (bbox["min_z"] + bbox["max_z"]),
    )


def _format_bbox(bbox):
    if not bbox:
        return "unavailable"
    return "n={n}; x=[{min_x:.6g},{max_x:.6g}]; y=[{min_y:.6g},{max_y:.6g}]; z=[{min_z:.6g},{max_z:.6g}]".format(
        **bbox
    )


def _frame_index(path):
    name = Path(path).stem
    for pattern in (r"^(\d{6})_", r"^shell(\d+)$", r"^surface_(\d+)$"):
        match = re.match(pattern, name)
        if match:
            try:
                return int(match.group(1))
            except Exception:
                return None
    return None


def _frame_files(output_dir):
    files = []
    seen = set()
    candidates = list(Path(output_dir).glob("[0-9][0-9][0-9][0-9][0-9][0-9]_*.obj"))
    candidates.extend(Path(output_dir).glob("shell*.obj"))
    candidates.extend(Path(output_dir).glob("surface_*.obj"))
    for path in candidates:
        index = _frame_index(path)
        if index is not None and path not in seen:
            files.append((index, path))
            seen.add(path)
    return sorted(files, key=lambda item: (item[0], item[1].name))


def _max_contact_proxy(log_path):
    log_path = Path(log_path)
    if not log_path.exists():
        return None
    max_value = None
    try:
        with log_path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 6:
                    continue
                try:
                    float(parts[0])
                except Exception:
                    continue
                values = []
                for token in parts[2:6]:
                    try:
                        values.append(float(token))
                    except Exception:
                        pass
                if values:
                    row_max = max(values)
                    max_value = row_max if max_value is None else max(max_value, row_max)
    except Exception:
        return None
    return max_value


def _as_float(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except Exception:
        return None


def _get_path(data, path):
    value = data
    for part in path.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return None
    return value


def _numeric_path_summary(config, paths):
    values = []
    for path in paths:
        value = _as_float(_get_path(config, path))
        if value is not None:
            values.append((path, value))
    if not values:
        return "unavailable", False
    summary = "; ".join("{}={:.6g}".format(path, value) for path, value in values)
    return summary, any(value > 0.0 for _, value in values)


def _friction_summary(config):
    return _numeric_path_summary(
        config or {},
        [
            "mu",
            "friction",
            "obs_friction",
            "magic.friction_coeff",
            "friction_coefficient",
        ],
    )


def _collision_summary(config):
    config = config or {}
    evidence = []
    if config.get("withCollision") is True:
        evidence.append("withCollision=true")
    if isinstance(config.get("obstacles"), list) and config.get("obstacles"):
        evidence.append("obstacles={}".format(len(config.get("obstacles"))))
    if isinstance(config.get("handles"), list) and config.get("handles"):
        evidence.append("handles={}".format(len(config.get("handles"))))
    for key in ("magic.collision_stiffness", "magic.self_contact", "ipc_thickness"):
        value = _get_path(config, key)
        if isinstance(value, bool) and value:
            evidence.append("{}=true".format(key))
        else:
            numeric = _as_float(value)
            if numeric is not None and numeric > 0:
                evidence.append("{}={:.6g}".format(key, numeric))
    if not evidence:
        return "unavailable", False
    return "; ".join(evidence), True


def _support_summary(case_slug, config):
    config = config or {}
    evidence = []
    if isinstance(config.get("obstacles"), list) and config.get("obstacles"):
        evidence.append("obstacles={}".format(len(config.get("obstacles"))))
    if config.get("floor_mesh"):
        evidence.append("floor_mesh={}".format(config.get("floor_mesh")))
    if config.get("base_fixed") is True:
        evidence.append("base_fixed=true")
    base_constrained = _as_float(config.get("base_constrained_vertex_count"))
    if base_constrained is not None and base_constrained > 0:
        evidence.append("base_constrained_vertex_count={:.6g}".format(base_constrained))
    if config.get("base_component_vertex_range"):
        evidence.append("base_component_vertex_range={}".format(config.get("base_component_vertex_range")))
    if isinstance(config.get("handles"), list) and config.get("handles"):
        evidence.append("handles={}".format(len(config.get("handles"))))
    if config.get("support_board") or config.get("ground") or config.get("plane"):
        evidence.append("support primitive configured")
    if case_slug == "creep_test":
        angle = _as_float(config.get("angle_deg"))
        if angle is not None:
            evidence.append("angle_deg={:.6g}".format(angle))
        for body in config.get("cloths", []) if isinstance(config.get("cloths"), list) else []:
            rotate = _get_path(body, "transform.rotate")
            if isinstance(rotate, list) and rotate:
                numeric = _as_float(rotate[0])
                if numeric is not None:
                    evidence.append("body_rotate_angle={:.6g}".format(numeric))
                    break
    if not evidence:
        return "unavailable", False
    return "; ".join(evidence), True


def _motion_summary(config):
    config = config or {}
    motions = config.get("motions")
    if not isinstance(motions, list) or not motions:
        velocity = config.get("drag_velocity")
        if isinstance(velocity, list) and len(velocity) >= 3:
            norm = math.sqrt(sum((_as_float(x) or 0.0) ** 2 for x in velocity[:3]))
            if norm > 1.0e-12:
                return "drag_velocity_norm={:.6g}".format(norm), True
        return "unavailable", False
    summaries = []
    any_motion = False
    for index, motion in enumerate(motions):
        points = motion.get("points") if isinstance(motion, dict) else motion
        if not isinstance(points, list) or len(points) < 2:
            continue
        first = _get_path(points[0], "transform.translate")
        last = _get_path(points[-1], "transform.translate")
        if not (isinstance(first, list) and isinstance(last, list) and len(first) >= 3 and len(last) >= 3):
            continue
        fvec = [(_as_float(x) or 0.0) for x in first[:3]]
        lvec = [(_as_float(x) or 0.0) for x in last[:3]]
        delta = [lvec[i] - fvec[i] for i in range(3)]
        norm = math.sqrt(sum(x * x for x in delta))
        summaries.append(
            "motion{} delta=[{:.6g},{:.6g},{:.6g}] norm={:.6g}".format(index, delta[0], delta[1], delta[2], norm)
        )
        if norm > 1.0e-8:
            any_motion = True
    if not summaries:
        return "unavailable", False
    return "; ".join(summaries[:3]), any_motion


def _config_layer_rotation_summary(config):
    config = config or {}

    def flatten_numbers(value):
        values = []
        if isinstance(value, dict):
            for item in value.values():
                values.extend(flatten_numbers(item))
        elif isinstance(value, (list, tuple)):
            # A 3-vector/4-vector can represent one transform; keep it as one tuple
            # when the parent collector handles per-layer values.
            for item in value:
                values.extend(flatten_numbers(item))
        else:
            parsed = _as_float(value)
            if parsed is not None:
                values.append(parsed)
        return values

    explicit_keys = [
        "canonical_free_layer_rotation_degrees",
        "free_layer_rotation_degrees",
        "layer_rotation_degrees",
        "layer_rotation_schedule",
        "layer_rotations",
        "free_layer_rotations",
    ]
    for key in explicit_keys:
        value = config.get(key)
        if value is None:
            continue
        values = flatten_numbers(value)
        if len(values) >= 5:
            rounded = sorted({round(v, 3) for v in values[:5]})
            return "configured_layer_rotations={}".format(values[:5]), len(rounded) >= 5

    layer_count = _as_float(config.get("layer_count"))
    rotation_max = _as_float(config.get("rotation_max_deg"))
    if layer_count is not None and layer_count >= 5 and rotation_max is not None and abs(rotation_max) > 1.0e-8:
        count = int(layer_count)
        schedule = [(i + 1) * rotation_max / (count + 1) for i in range(count)]
        rounded = sorted({round(v, 3) for v in schedule[:5]})
        return "computed_rotation_schedule={}".format([round(v, 6) for v in schedule[:5]]), len(rounded) >= 5

    cloths = config.get("cloths")
    if isinstance(cloths, list) and len(cloths) >= 5:
        transforms = []
        for cloth in cloths:
            if not isinstance(cloth, dict):
                continue
            for key in ("rotation_deg", "angle_deg", "rotate_angle", "rotation"):
                if key in cloth:
                    transforms.append(str(cloth.get(key)))
                    break
            else:
                rotate = _get_path(cloth, "transform.rotate")
                if rotate is not None:
                    transforms.append(str(rotate))
        if len(transforms) >= 5:
            return "cloth_transform_rotations={}".format(transforms[:5]), len(set(transforms[:5])) >= 5

    return "unavailable", False


def _cluster_vertices_by_axis(vertices, axis_index, tolerance=0.035, min_cluster_size=8):
    indexed = sorted((vertex[axis_index], index) for index, vertex in enumerate(vertices))
    if not indexed:
        return []
    clusters = []
    current = [indexed[0]]
    for value, index in indexed[1:]:
        if abs(value - current[-1][0]) > tolerance:
            if len(current) >= min_cluster_size:
                clusters.append(current)
            current = [(value, index)]
        else:
            current.append((value, index))
    if len(current) >= min_cluster_size:
        clusters.append(current)
    return clusters


def _geometry_layer_rotation_summary(first_frame):
    if not first_frame:
        return "unavailable", False
    vertices, faces = _obj_vertices_and_faces(first_frame)
    if not vertices or not faces:
        return "unavailable", False
    best = None
    for axis_index, axis_name in enumerate(("x", "y", "z")):
        clusters = _cluster_vertices_by_axis(vertices, axis_index)
        if len(clusters) < 5:
            continue
        layer_by_vertex = {}
        for layer_id, cluster in enumerate(clusters):
            for _, vertex_index in cluster:
                layer_by_vertex[vertex_index] = layer_id
        projected_axes = [i for i in range(3) if i != axis_index]
        angles_by_layer = [[] for _ in clusters]
        for face in faces:
            for i, a in enumerate(face):
                b = face[(i + 1) % len(face)]
                if layer_by_vertex.get(a) != layer_by_vertex.get(b):
                    continue
                layer_id = layer_by_vertex.get(a)
                if layer_id is None:
                    continue
                va = vertices[a]
                vb = vertices[b]
                dx = vb[projected_axes[0]] - va[projected_axes[0]]
                dy = vb[projected_axes[1]] - va[projected_axes[1]]
                if dx * dx + dy * dy < 1.0e-16:
                    continue
                angle = math.degrees(math.atan2(dy, dx)) % 90.0
                if angle > 45.0:
                    angle = 90.0 - angle
                angles_by_layer[layer_id].append(round(angle, 1))
        layer_angles = []
        for values in angles_by_layer[:5]:
            if not values:
                continue
            counts = {}
            for value in values:
                counts[value] = counts.get(value, 0) + 1
            layer_angles.append(max(counts.items(), key=lambda item: item[1])[0])
        if len(layer_angles) >= 5:
            distinct = len({round(value, 1) for value in layer_angles[:5]})
            candidate = (distinct, axis_name, layer_angles[:5])
            if best is None or candidate[0] > best[0]:
                best = candidate
    if best is None:
        return "unavailable", False
    distinct, axis_name, layer_angles = best
    return "geometry_layer_rotations_axis_{}={}".format(axis_name, layer_angles), distinct >= 5


def _layer_rotation_summary(config, first_frame):
    config_summary, config_ok = _config_layer_rotation_summary(config)
    geometry_summary, geometry_ok = _geometry_layer_rotation_summary(first_frame)
    parts = []
    if config_summary != "unavailable":
        parts.append(config_summary)
    if geometry_summary != "unavailable":
        parts.append(geometry_summary)
    if not parts:
        return "layer_rotation_evidence=unavailable", False
    return "; ".join(parts), bool(config_ok or geometry_ok)


def _csv_motion_summary(path, combo_id=None):
    path = Path(path)
    if not path.exists():
        return "unavailable", False
    rows = []
    try:
        rows = read_csv(path)
    except Exception:
        rows = []
    if not rows:
        return "unavailable", False
    if combo_id:
        filtered = []
        for row in rows:
            ids = [row.get("combo_id", ""), row.get("run_id", ""), row.get("combo_run_id", "")]
            if combo_id in ids or any(combo_id.startswith(x) for x in ids if x):
                filtered.append(row)
        if filtered:
            rows = filtered
    candidate_fields = [
        ("x", "y", "z"),
        ("center_x", "center_y", "center_z"),
        ("sphere_x", "sphere_y", "sphere_z"),
        ("sphere_center_x", "sphere_center_y", "sphere_center_z"),
        ("centroid_x", "centroid_y", "centroid_z"),
        ("tx", "ty", "tz"),
        ("target_ball_x", "target_ball_y", "target_ball_z"),
    ]
    for fields in candidate_fields:
        values = []
        for row in rows:
            triple = [_as_float(row.get(field)) for field in fields]
            if all(value is not None for value in triple):
                values.append(triple)
        if len(values) >= 2:
            delta = [values[-1][i] - values[0][i] for i in range(3)]
            norm = math.sqrt(sum(value * value for value in delta))
            return "{} delta=[{:.6g},{:.6g},{:.6g}] norm={:.6g}".format(
                path.name, delta[0], delta[1], delta[2], norm
            ), norm > 1.0e-8
    return "{} has no recognized xyz pose columns".format(path.name), False


def _moving_sphere_frame_summary(out_dir):
    out_dir = Path(out_dir)
    candidates = []
    for pattern in ("sphere_*.obj", "sphere_frames/*.obj", "motion_applied_sphere/*.obj"):
        candidates.extend(sorted(out_dir.glob(pattern)))
    if len(candidates) < 2:
        return "unavailable", False
    first_bbox = _obj_bbox(candidates[0])
    last_bbox = _obj_bbox(candidates[-1])
    if not (first_bbox and last_bbox):
        return "unavailable", False
    first_center = _bbox_center(first_bbox)
    last_center = _bbox_center(last_bbox)
    if not (first_center and last_center):
        return "unavailable", False
    delta = [last_center[i] - first_center[i] for i in range(3)]
    norm = math.sqrt(sum(value * value for value in delta))
    return "motion_applied_sphere_frames={} delta=[{:.6g},{:.6g},{:.6g}] norm={:.6g}".format(
        len(candidates), delta[0], delta[1], delta[2], norm
    ), norm > 1.0e-8


def _sphere_loading_summary(config, agent_dir, out_dir, combo_id):
    config = config or {}
    trace_candidates = []
    for directory in [Path(out_dir)]:
        for name in ("sphere_motion_trace.csv", "sphere_pose_per_frame.csv", "sphere_pose_trace.csv"):
            candidate = directory / name
            if candidate.exists():
                trace_candidates.append(candidate)
    if agent_dir is not None:
        for name in ("sphere_motion_trace.csv", "sphere_pose_per_frame.csv", "sphere_pose_trace.csv"):
            trace_candidates.extend(sorted(Path(agent_dir).glob("**/{}".format(name))))
    seen = set()
    for path in trace_candidates:
        if path in seen:
            continue
        seen.add(path)
        summary, ok = _csv_motion_summary(path, combo_id=combo_id)
        if ok:
            return summary, True

    frame_summary, frame_ok = _moving_sphere_frame_summary(out_dir)
    if frame_ok:
        return frame_summary, True

    if agent_dir is not None:
        telemetry_path = Path(agent_dir) / "normalized_telemetry_multilayer_sphere_contact.csv"
        summary, ok = _csv_motion_summary(telemetry_path, combo_id=combo_id)
        if ok:
            return "normalized_telemetry {}".format(summary), True

    motion_summary, motion_ok = _motion_summary(config)
    dynamic_fields = []
    for key in ("sphere_density", "sphere_E", "sphere_nu"):
        value = _as_float(config.get(key))
        if value is not None and value > 0:
            dynamic_fields.append("{}={:.6g}".format(key, value))
    if motion_ok:
        return "{}; per_frame_pose_trace=missing".format(motion_summary), False
    if len(dynamic_fields) >= 3:
        return "{}; per_frame_pose_trace=missing".format("; ".join(dynamic_fields)), False
    return "unavailable", False


def _planar_dimensions_and_center(bbox):
    if not bbox:
        return None
    axes = [
        ("x", bbox["max_x"] - bbox["min_x"], 0.5 * (bbox["max_x"] + bbox["min_x"])),
        ("y", bbox["max_y"] - bbox["min_y"], 0.5 * (bbox["max_y"] + bbox["min_y"])),
        ("z", bbox["max_z"] - bbox["min_z"], 0.5 * (bbox["max_z"] + bbox["min_z"])),
    ]
    axes = sorted(axes, key=lambda item: item[1], reverse=True)
    return axes[:2]


def _support_candidate_bbox(obstacle_files, first_frame=None, config=None):
    best = None
    for path in obstacle_files or []:
        bbox = _obj_bbox(path)
        if not bbox:
            continue
        dims = [
            bbox["max_x"] - bbox["min_x"],
            bbox["max_y"] - bbox["min_y"],
            bbox["max_z"] - bbox["min_z"],
        ]
        sorted_dims = sorted(dims, reverse=True)
        planar_area = sorted_dims[0] * sorted_dims[1]
        thickness = sorted_dims[2]
        # Prefer broad, flat obstacle meshes as the fixed support.
        score = planar_area / max(thickness, 1.0e-9)
        if best is None or score > best[0]:
            best = (score, path, bbox)
    if best is not None:
        return best[1], best[2]
    config = config or {}
    vertex_range = config.get("base_component_vertex_range")
    if first_frame and isinstance(vertex_range, list) and len(vertex_range) == 2:
        try:
            start, end = int(vertex_range[0]), int(vertex_range[1])
        except Exception:
            start, end = -1, -1
        vertices = _obj_vertices(first_frame)
        if 0 <= start < end <= len(vertices):
            bbox = _bbox_from_vertices(vertices[start:end])
            if bbox:
                label = Path("{}[base_component]".format(Path(first_frame).name))
                return label, bbox
    return None


def _multilayer_stack_bbox(first_frame, config):
    if not first_frame:
        return None
    vertices = _obj_vertices(first_frame)
    if not vertices:
        return None
    config = config or {}
    sphere_range = config.get("sphere_component_vertex_range")
    if isinstance(sphere_range, list) and len(sphere_range) == 2:
        try:
            start, end = int(sphere_range[0]), int(sphere_range[1])
        except Exception:
            start, end = -1, -1
        if 0 <= start < end <= len(vertices):
            vertices = vertices[:start] + vertices[end:]
    return _bbox_from_vertices(vertices)


def _multilayer_support_overhang_summary(first_bbox, obstacle_files, first_frame=None, config=None):
    support = _support_candidate_bbox(obstacle_files, first_frame=first_frame, config=config)
    if not (first_bbox and support):
        return "support_overhang=unavailable", False
    support_path, support_bbox = support
    stack_planar = _planar_dimensions_and_center(first_bbox)
    support_planar = _planar_dimensions_and_center(support_bbox)
    if not (stack_planar and support_planar):
        return "support_overhang=unavailable", False
    stack_dims = [item[1] for item in stack_planar]
    support_dims = [item[1] for item in support_planar]
    stack_centers = [item[2] for item in stack_planar]
    support_centers = [item[2] for item in support_planar]
    overhangs = [stack_dims[i] - support_dims[i] for i in range(2)]
    center_deltas = [abs(stack_centers[i] - support_centers[i]) for i in range(2)]
    size_ratios = [support_dims[i] / max(stack_dims[i], 1.0e-9) for i in range(2)]
    center_tolerances = [max(0.03, 0.08 * max(support_dims[i], 1.0e-9)) for i in range(2)]
    # The central support should be aligned with the stack center and should be
    # comparable to the unrotated cloth footprint. It is smaller than the full
    # rotated-layer bounding footprint because upper layers rotate, not because
    # the support was shrunk into a tiny pedestal.
    margin = 0.05
    centered = all(center_deltas[i] <= center_tolerances[i] for i in range(2))
    protrudes = all(value > margin for value in overhangs)
    not_tiny = all(value >= 0.60 for value in size_ratios)
    summary = (
        "support_overhang stack_planar=[{:.6g},{:.6g}] support_planar=[{:.6g},{:.6g}] "
        "overhang=[{:.6g},{:.6g}] center_delta=[{:.6g},{:.6g}] "
        "size_ratio=[{:.6g},{:.6g}] center_tolerance=[{:.6g},{:.6g}] support={}"
    ).format(
        stack_dims[0],
        stack_dims[1],
        support_dims[0],
        support_dims[1],
        overhangs[0],
        overhangs[1],
        center_deltas[0],
        center_deltas[1],
        size_ratios[0],
        size_ratios[1],
        center_tolerances[0],
        center_tolerances[1],
        support_path.name,
    )
    return summary, bool(centered and protrudes and not_tiny)


def _config_summary(config):
    if not config:
        return "unavailable"
    parts = []
    for key in ("frame_time", "dt", "frame_dt", "end_frame", "frame_num", "layer_count", "angle_deg"):
        value = config.get(key)
        if value is not None:
            parts.append("{}={}".format(key, value))
    if isinstance(config.get("cloths"), list):
        parts.append("cloths={}".format(len(config.get("cloths"))))
    if isinstance(config.get("obstacles"), list):
        parts.append("obstacles={}".format(len(config.get("obstacles"))))
    if isinstance(config.get("handles"), list):
        parts.append("handles={}".format(len(config.get("handles"))))
    return "; ".join(parts) if parts else "config present"


def _find_config(agent_dir, out_dir):
    candidates = [out_dir / "conf.json", out_dir / "run_configuration.json"]
    if agent_dir is not None:
        candidates.extend(
            [
                agent_dir / "scene_adapter" / "configs" / "{}.json".format(out_dir.name),
                agent_dir / "scenes" / "{}.json".format(out_dir.name),
            ]
        )
    for path in candidates:
        if path.exists():
            try:
                return path, read_json(path)
            except Exception:
                return path, {}
    return None, {}


def _max_telemetry_contact(agent_dir, case_slug, combo_name):
    if agent_dir is None:
        return None, None
    path = agent_dir / "normalized_telemetry_{}.csv".format(case_slug)
    if not path.exists():
        return None, None
    max_value = None
    fields = [
        "contact_proxy_count",
        "contact_count",
        "contacts",
        "num_contacts",
        "argus_contact_before",
        "argus_intersections_before",
        "argus_intersections_after",
    ]
    for row in read_csv(path):
        ids = [
            row.get("combo_id", ""),
            row.get("run_id", ""),
            row.get("combo_run_id", ""),
        ]
        if combo_name not in ids and not any(combo_name.startswith(x) for x in ids if x):
            continue
        for field in fields:
            value = _as_float(row.get(field))
            if value is not None:
                max_value = value if max_value is None else max(max_value, value)
    return max_value, path


def _max_contact_trace(agent_dir, out_dir, combo_name):
    candidates = [Path(out_dir) / "contact_proxy_trace.csv"]
    if agent_dir is not None:
        candidates.append(Path(agent_dir) / "contact_proxy_trace.csv")
    for path in candidates:
        if not path.exists():
            continue
        max_value = None
        for row in read_csv(path):
            row_combo = row.get("combo_id", "")
            if combo_name and row_combo and row_combo != combo_name:
                continue
            value = _as_float(row.get("contact_proxy_count"))
            if value is not None:
                max_value = value if max_value is None else max(max_value, value)
        if max_value is not None:
            return max_value, path
    return None, None


def _combine_contact_values(*values):
    valid = [value for value in values if value is not None]
    if not valid:
        return None
    return max(valid)


def _combo_id_from_output_dir(agent_dir, out_dir):
    out_dir = Path(out_dir)
    for name in ("run_configuration.json", "conf.json", "phase_result.json"):
        path = out_dir / name
        if path.exists():
            try:
                combo_id = read_json(path).get("combo_id")
            except Exception:
                combo_id = None
            if combo_id:
                return combo_id
    if agent_dir is None:
        return out_dir.name
    agent_dir = Path(agent_dir)
    for root_name in ("outputs", "solver_outputs", "output", "formal"):
        root = agent_dir / root_name
        try:
            parts = out_dir.relative_to(root).parts
        except Exception:
            continue
        if not parts:
            return out_dir.name
        if parts[0] == "formal" and len(parts) > 1:
            return parts[1]
        if parts[-1] in {"formal", "probe", "attempt_0", "attempt0", "attempt_1", "attempt1"} and len(parts) > 1:
            return parts[0]
        if "_formal_" in parts[-1]:
            return parts[-1].split("_formal_", 1)[0]
        return parts[0]
    return out_dir.parent.name if out_dir.name == "formal" else out_dir.name


def _execution_limited_by_combo(agent_dir):
    if agent_dir is None:
        return {}
    path = Path(agent_dir) / "execution_limited_summary.csv"
    if not path.exists():
        return {}
    return {row.get("combo_id", ""): row for row in read_csv(path) if row.get("combo_id")}


def _estimate_layer_count_from_obj(path, axis="z", tolerance=0.035, min_cluster_size=8):
    axis_index = {"x": 0, "y": 1, "z": 2}[axis]
    coords = sorted(v[axis_index] for v in _obj_vertices(path))
    if not coords:
        return None
    clusters = []
    current = [coords[0]]
    for value in coords[1:]:
        if abs(value - current[-1]) > tolerance:
            if len(current) >= min_cluster_size:
                clusters.append(current)
            current = [value]
        else:
            current.append(value)
    if len(current) >= min_cluster_size:
        clusters.append(current)
    return len(clusters) if clusters else None


def _layer_count_summary(config, first_frame):
    config = config or {}
    configured = _as_float(config.get("layer_count"))
    if configured is None:
        heights = config.get("free_layer_heights_y")
        if isinstance(heights, list):
            configured = len(heights)
    if configured is not None:
        configured = int(configured)
    estimated = _estimate_layer_count_from_obj(first_frame) if first_frame else None
    parts = []
    if configured is not None:
        parts.append("configured_layer_count={}".format(configured))
    if estimated is not None:
        parts.append("estimated_z_layer_bands={}".format(estimated))
    if not parts:
        return "unavailable", False
    ok = (configured == 5) if configured is not None else (estimated is not None and estimated >= 5)
    return "; ".join(parts), ok


def _drop_metrics(first_bbox, last_bbox):
    if not (first_bbox and last_bbox):
        return None, "unavailable"
    drops = {
        "y": first_bbox["min_y"] - last_bbox["min_y"],
        "z": first_bbox["min_z"] - last_bbox["min_z"],
    }
    axis, value = max(drops.items(), key=lambda item: item[1])
    return value, "{}:{:.6g}".format(axis, value)


def _output_dirs(agent_dir):
    if agent_dir is None:
        return []
    dirs = []
    for root_name in ("outputs", "solver_outputs", "output", "formal"):
        root = agent_dir / root_name
        if root.exists():
            root_dirs = []
            candidates = [root] + sorted(path for path in root.rglob("*") if path.is_dir())
            for path in candidates:
                has_direct_frames = bool(_frame_files(path))
                has_execution_artifact = any(
                    (path / name).exists()
                    for name in ("conf.json", "log.txt", "run_configuration.json", "phase_result.json")
                )
                if has_direct_frames or has_execution_artifact:
                    root_dirs.append(path)
            formal_dirs = []
            for path in root_dirs:
                try:
                    parts = path.relative_to(root).parts
                except Exception:
                    parts = ()
                if root_name == "formal" or (parts and parts[0] == "formal") or "_formal_" in path.name:
                    formal_dirs.append(path)
            dirs.extend(formal_dirs if formal_dirs else root_dirs)
    return dirs


def _assess_case(
    case_slug,
    agent_dir,
    out_dir,
    combo_id,
    frames,
    first_path,
    first_bbox,
    last_bbox,
    obstacle_files,
    max_contact,
    config,
    execution_limited_status="unavailable",
):
    notes = []
    required_objects = "yes"
    status = "PASS_WITH_AUTHOR_REVIEW"
    action_status = "PASS_WITH_AUTHOR_REVIEW"
    execution_limited_status = str(execution_limited_status or "unavailable")
    is_timeout_limited = "timeout" in execution_limited_status.lower()
    obstacle_available = "yes" if obstacle_files else "no"
    vertical_drop, vertical_drop_summary = _drop_metrics(first_bbox, last_bbox)
    freefall = "yes" if vertical_drop is not None and vertical_drop > 5.0 else "no"
    config_available = "yes" if config else "no"
    friction_summary, friction_ok = _friction_summary(config)
    collision_summary, collision_ok = _collision_summary(config)
    support_summary, support_ok = _support_summary(case_slug, config)
    obstacle_config_ok = support_ok or collision_ok
    motion_summary, motion_ok = _motion_summary(config)
    if case_slug == "multilayer_sphere_contact":
        layer_count_summary, layer_count_ok = _layer_count_summary(config, first_path)
        layer_rotation_summary, layer_rotation_ok = _layer_rotation_summary(config, first_path)
        stack_bbox = _multilayer_stack_bbox(first_path, config) or first_bbox
        support_overhang_summary, support_overhang_ok = _multilayer_support_overhang_summary(
            stack_bbox,
            obstacle_files,
            first_frame=first_path,
            config=config,
        )
        support_summary = "{}; {}".format(support_summary, support_overhang_summary)
        layer_summary = "{}; {}; {}".format(layer_count_summary, layer_rotation_summary, support_overhang_summary)
        layer_ok = layer_count_ok and layer_rotation_ok and support_overhang_ok
        sphere_motion_summary, sphere_motion_ok = _sphere_loading_summary(config, agent_dir, out_dir, combo_id)
    else:
        layer_summary, layer_ok = ("not required", True)
        sphere_motion_summary, sphere_motion_ok = ("not required", True)
    drag_motion_summary = motion_summary if case_slug == "sharp_edge_drag" else "not required"
    motion_evidence = "center displacement unavailable"
    if first_bbox and last_bbox:
        first_center = _bbox_center(first_bbox)
        last_center = _bbox_center(last_bbox)
        if first_center and last_center:
            delta = [last_center[i] - first_center[i] for i in range(3)]
            norm = math.sqrt(sum(x * x for x in delta))
            motion_evidence = "bbox_center_delta=[{:.6g},{:.6g},{:.6g}] norm={:.6g}".format(
                delta[0], delta[1], delta[2], norm
            )

    if case_slug in ("creep_test", "sharp_edge_drag", "multilayer_sphere_contact") and not obstacle_files and not obstacle_config_ok:
        required_objects = "no"
        status = "FAIL_SCENE_INTEGRITY"
        action_status = "FAIL_SCENE_ACTION"
        notes.append("required obstacle output or config evidence is unavailable")

    if case_slug == "creep_test":
        if not support_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("inclined support/plane configuration is unavailable")
        if not friction_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("nonzero friction configuration is unavailable")
        if not collision_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("contact/collision configuration evidence is unavailable")
        if max_contact is None or max_contact <= 0:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("no effective cloth-plane contact proxy recorded after the settling/contact window")
        if freefall == "yes":
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("cloth shows large downward drift instead of supported inclined-plane creep")
    elif case_slug == "multilayer_sphere_contact":
        if not layer_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("five-layer stack identity, distinct layer-rotation, or support-overhang evidence is unavailable or inconsistent")
        if not support_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("fixed base/support evidence is unavailable")
        if not friction_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("nonzero friction configuration is unavailable")
        if not collision_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("cloth-cloth or sphere-cloth contact configuration evidence is unavailable")
        if not sphere_motion_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("visible sphere/downward loading motion evidence is unavailable")
        if max_contact is None or max_contact <= 0:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("no sphere/stack or cloth-cloth contact proxy recorded in the loading/contact window")
        if freefall == "yes":
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("cloth stack shows large downward drift; support/contact mapping is not scene-valid")
    elif case_slug == "sharp_edge_drag":
        if not support_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("sharp-edge/wedge obstacle configuration is unavailable")
        if not friction_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("nonzero friction configuration is unavailable")
        if not motion_ok and is_timeout_limited:
            status = "EXECUTION_LIMITED_TIMEOUT"
            action_status = "ACTION_EVIDENCE_UNAVAILABLE_DUE_TO_TIMEOUT"
            notes.append("formal run timed out before drag-phase action evidence became available")
        elif not motion_ok:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("drag motion evidence is unavailable")
        if (max_contact is None or max_contact <= 0) and is_timeout_limited:
            status = "EXECUTION_LIMITED_TIMEOUT"
            action_status = "ACTION_EVIDENCE_UNAVAILABLE_DUE_TO_TIMEOUT"
            notes.append("formal run timed out before reliable cloth-wedge contact evidence became available")
        elif max_contact is None or max_contact <= 0:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("no cloth-wedge contact proxy recorded in the expected hold/drag contact window")

    if not frames:
        if is_timeout_limited:
            status = "EXECUTION_LIMITED_TIMEOUT"
            action_status = "ACTION_EVIDENCE_UNAVAILABLE_DUE_TO_TIMEOUT"
            notes.append("no frame OBJ output detected before timeout")
        else:
            status = "FAIL_SCENE_INTEGRITY"
            action_status = "FAIL_SCENE_ACTION"
            notes.append("no frame OBJ output detected")

    if is_timeout_limited and status != "FAIL_SCENE_INTEGRITY":
        status = "EXECUTION_LIMITED_TIMEOUT"
        action_status = "ACTION_EVIDENCE_LIMITED_BY_TIMEOUT"
        notes.append("scene mapping evidence is present but formal execution timed out before complete action evidence")

    if status != "FAIL_SCENE_INTEGRITY" and not notes:
        if case_slug == "creep_test":
            notes.append("inclined-plane creep action evidence is present at proxy level; author review still required")
        elif case_slug == "multilayer_sphere_contact":
            notes.append("five-layer sphere-contact action evidence is present at proxy level; author review still required")
        elif case_slug == "sharp_edge_drag":
            notes.append("sharp-edge drag action evidence is present at proxy level; author review still required")
        else:
            notes.append("coarse scene-integrity checks did not trigger a blocking failure; author review still required")

    if case_slug == "creep_test":
        reference_alignment = "canonical scene contract checked: fixed inclined support, angle/friction/time mapping, cloth-plane contact proxy"
    elif case_slug == "sharp_edge_drag":
        reference_alignment = "canonical scene contract checked: cloth settles on clean wedge or solver-equivalent sharp body, hold-then-drag motion, friction, contact proxy"
    elif case_slug == "multilayer_sphere_contact":
        reference_alignment = "canonical scene contract checked: fixed base support, five distinguishable free layers, sphere/loading-body motion, friction, contact proxy"
    else:
        reference_alignment = "not required"

    return {
        "status": status,
        "action_status": action_status,
        "required_objects": required_objects,
        "obstacle_available": obstacle_available,
        "config_available": config_available,
        "scene_config_summary": _config_summary(config),
        "support_or_obstacle_configured": support_summary,
        "friction_configured": friction_summary,
        "collision_or_contact_configured": collision_summary,
        "layer_count_evidence": layer_summary,
        "sphere_motion_evidence": sphere_motion_summary,
        "drag_motion_evidence": drag_motion_summary,
        "motion_evidence": motion_evidence,
        "freefall": freefall,
        "vertical_drop": vertical_drop_summary,
        "scene_reference_alignment": reference_alignment,
        "recommended_final_status": "not used in main text" if status in {"FAIL_SCENE_INTEGRITY", "EXECUTION_LIMITED_TIMEOUT"} else "accepted with wording revision",
        "notes": "; ".join(notes),
    }


def _rows_for_case(workspace, case_dir):
    case_meta = read_json(case_dir / "case.json")
    case_slug = case_dir.name
    case_name = case_meta.get("case_name", case_slug)
    solver = case_meta.get("solver", "unavailable")
    agent_dir = _case_agent_run_dir(workspace, case_slug)
    limited_by_combo = _execution_limited_by_combo(agent_dir)
    rows = []
    for out_dir in _output_dirs(agent_dir):
        combo_id = _combo_id_from_output_dir(agent_dir, out_dir)
        frames = _frame_files(out_dir)
        first = frames[0][1] if frames else None
        last = frames[-1][1] if frames else None
        first_bbox = _obj_bbox(first) if first else None
        last_bbox = _obj_bbox(last) if last else None
        obstacle_files = sorted(out_dir.glob("obs_*.obj"))
        obstacle_bbox = _obj_bbox(obstacle_files[0]) if obstacle_files else None
        log_contact = _max_contact_proxy(out_dir / "log.txt")
        telemetry_contact, telemetry_path = _max_telemetry_contact(agent_dir, case_slug, combo_id)
        trace_contact, trace_path = _max_contact_trace(agent_dir, out_dir, combo_id)
        max_contact = _combine_contact_values(log_contact, telemetry_contact, trace_contact)
        config_path, config = _find_config(agent_dir, out_dir)
        limited_row = limited_by_combo.get(combo_id, {})
        assessment = _assess_case(
            case_slug,
            agent_dir,
            out_dir,
            combo_id,
            frames,
            first,
            first_bbox,
            last_bbox,
            obstacle_files,
            max_contact,
            config,
            execution_limited_status=limited_row.get("execution_limited_status", "unavailable"),
        )
        evidence = _rel(out_dir, workspace)
        if config_path is not None:
            evidence += "; config={}".format(_rel(config_path, workspace))
        if telemetry_path is not None:
            evidence += "; telemetry={}".format(_rel(telemetry_path, workspace))
        if trace_path is not None:
            evidence += "; contact_trace={}".format(_rel(trace_path, workspace))
        rows.append(
            {
                "case_slug": case_slug,
                "case_name": case_name,
                "solver": solver,
                "combo_id": combo_id,
                "scene_integrity_status": assessment["status"],
                "scene_action_status": assessment["action_status"],
                "execution_completed": "yes" if frames else "no",
                "required_objects_present": assessment["required_objects"],
                "obstacle_output_available": assessment["obstacle_available"],
                "config_evidence_available": assessment["config_available"],
                "scene_config_summary": assessment["scene_config_summary"],
                "support_or_obstacle_configured": assessment["support_or_obstacle_configured"],
                "friction_configured": assessment["friction_configured"],
                "collision_or_contact_configured": assessment["collision_or_contact_configured"],
                "layer_count_evidence": assessment["layer_count_evidence"],
                "sphere_motion_evidence": assessment["sphere_motion_evidence"],
                "drag_motion_evidence": assessment["drag_motion_evidence"],
                "motion_evidence": assessment["motion_evidence"],
                "max_contact_proxy": "unavailable" if max_contact is None else "{:.6g}".format(max_contact),
                "freefall_detected": assessment["freefall"],
                "vertical_drop": assessment["vertical_drop"],
                "first_frame_bbox": _format_bbox(first_bbox),
                "last_frame_bbox": _format_bbox(last_bbox),
                "obstacle_bbox": _format_bbox(obstacle_bbox),
                "scene_reference_alignment": assessment["scene_reference_alignment"],
                "evidence_artifact": evidence,
                "recommended_final_status": assessment["recommended_final_status"],
                "notes": assessment["notes"],
            }
        )
    if not rows:
        rows.append(
            {
                "case_slug": case_slug,
                "case_name": case_name,
                "solver": solver,
                "combo_id": "case_level",
                "scene_integrity_status": "FAIL_SCENE_INTEGRITY",
                "scene_action_status": "FAIL_SCENE_ACTION",
                "execution_completed": "no",
                "required_objects_present": "unavailable",
                "obstacle_output_available": "unavailable",
                "config_evidence_available": "unavailable",
                "scene_config_summary": "unavailable",
                "support_or_obstacle_configured": "unavailable",
                "friction_configured": "unavailable",
                "collision_or_contact_configured": "unavailable",
                "layer_count_evidence": "unavailable",
                "sphere_motion_evidence": "unavailable",
                "drag_motion_evidence": "unavailable",
                "motion_evidence": "unavailable",
                "max_contact_proxy": "unavailable",
                "freefall_detected": "unavailable",
                "vertical_drop": "unavailable",
                "first_frame_bbox": "unavailable",
                "last_frame_bbox": "unavailable",
                "obstacle_bbox": "unavailable",
                "scene_reference_alignment": "unavailable",
                "evidence_artifact": _rel(agent_dir, workspace),
                "recommended_final_status": "not used in main text",
                "notes": "no solver output directories detected for scene-integrity checking",
            }
        )
    return rows


def build_scene_integrity_report(workspace: Path):
    workspace = Path(workspace)
    rows = []
    for case_dir in list_case_dirs(workspace):
        rows.extend(_rows_for_case(workspace, case_dir))
    out = ensure_dir(workspace / "scene_integrity")
    write_csv(out / "scene_integrity_check_report.csv", SCENE_INTEGRITY_FIELDS, rows)
    ensure_dir(workspace / "paper_tables")
    write_csv(workspace / "paper_tables" / "table_scene_integrity_check.csv", SCENE_INTEGRITY_FIELDS, rows)
    fail_count = sum(1 for row in rows if row["scene_integrity_status"] == "FAIL_SCENE_INTEGRITY")
    lines = [
        "# Scene Integrity Check Report",
        "",
        "This check verifies required scene objects, solver-side config evidence, basic scene-action evidence, contact proxy evidence, and coarse freefall behavior. It does not certify physical correctness.",
        "",
        "- rows: {}".format(len(rows)),
        "- FAIL_SCENE_INTEGRITY: {}".format(fail_count),
        "",
        "## Findings",
    ]
    for row in rows:
        lines.append(
            "- [{status}; {action}] {case} / {combo}: {notes}".format(
                status=row["scene_integrity_status"],
                action=row["scene_action_status"],
                case=row["case_slug"],
                combo=row["combo_id"],
                notes=row["notes"],
            )
        )
    write_text(out / "scene_integrity_check_report.md", "\n".join(lines) + "\n")
    return rows
