import argparse
import csv
import math
from pathlib import Path


def _parse_vertex_index(token, vertex_count):
    raw = token.split("/")[0]
    if not raw:
        raise ValueError("empty OBJ face vertex token")
    index = int(raw)
    if index < 0:
        return vertex_count + index
    return index - 1


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _length(v):
    return math.sqrt(_dot(v, v))


def _normalize(v):
    length = _length(v)
    if length <= 0:
        return (0.0, 0.0, 0.0)
    return (v[0] / length, v[1] / length, v[2] / length)


def _fmt(v):
    return "({:.9g},{:.9g},{:.9g})".format(v[0], v[1], v[2])


def _axis_index(axis):
    axis = str(axis or "z").lower()
    if axis in {"x", "0"}:
        return 0
    if axis in {"y", "1"}:
        return 1
    return 2


def read_obj_vertices_and_faces(path):
    path = Path(path)
    vertices = []
    faces = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line_number, line in enumerate(f, 1):
            if line.startswith("v "):
                parts = line.split()
                if len(parts) >= 4:
                    vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif line.startswith("f "):
                tokens = line.split()[1:]
                if len(tokens) >= 3:
                    faces.append((line_number, tokens))
    return vertices, faces


def average_face_normal(path):
    records = face_normal_records(path)
    total = [0.0, 0.0, 0.0]
    skipped = 0
    for record in records["records"]:
        normal = record["area_vector"]
        total[0] += normal[0]
        total[1] += normal[1]
        total[2] += normal[2]
    skipped = records["skipped_faces"]
    return {
        "normal": _normalize(tuple(total)),
        "vertex_count": records["vertex_count"],
        "face_count": records["face_count"],
        "skipped_faces": skipped,
    }


def face_normal_records(path):
    vertices, faces = read_obj_vertices_and_faces(path)
    records = []
    skipped = 0
    for line_number, tokens in faces:
        try:
            indices = [_parse_vertex_index(token, len(vertices)) for token in tokens]
            points = [vertices[index] for index in indices]
        except (ValueError, IndexError):
            skipped += 1
            continue
        origin = points[0]
        for i in range(1, len(points) - 1):
            area_vector = _cross(_sub(points[i], origin), _sub(points[i + 1], origin))
            area = _length(area_vector)
            if area <= 0:
                skipped += 1
                continue
            centroid = (
                (origin[0] + points[i][0] + points[i + 1][0]) / 3.0,
                (origin[1] + points[i][1] + points[i + 1][1]) / 3.0,
                (origin[2] + points[i][2] + points[i + 1][2]) / 3.0,
            )
            records.append(
                {
                    "line_number": line_number,
                    "tokens": tokens,
                    "area_vector": area_vector,
                    "unit_normal": _normalize(area_vector),
                    "area2": area,
                    "centroid": centroid,
                }
            )
    return {
        "vertex_count": len(vertices),
        "face_count": len(faces),
        "skipped_faces": skipped,
        "records": records,
    }


def normal_axis_profile(path, up_axis="z"):
    records = face_normal_records(path)
    positive = [0.0, 0.0, 0.0]
    negative = [0.0, 0.0, 0.0]
    for record in records["records"]:
        normal = record["unit_normal"]
        area = record["area2"]
        for axis in range(3):
            component = normal[axis] * area
            if component >= 0:
                positive[axis] += component
            else:
                negative[axis] += -component
    labels = ["x", "y", "z"]
    signed = []
    for axis in range(3):
        signed.append(("+{}".format(labels[axis]), positive[axis]))
        signed.append(("-{}".format(labels[axis]), negative[axis]))
    dominant = max(signed, key=lambda item: item[1]) if signed else ("unavailable", 0.0)
    up = _axis_index(up_axis)
    return {
        "vertex_count": records["vertex_count"],
        "face_count": records["face_count"],
        "skipped_faces": records["skipped_faces"],
        "positive_axis_area": positive,
        "negative_axis_area": negative,
        "dominant_signed_axis": dominant[0] if dominant[1] > 0 else "unavailable",
        "dominant_signed_axis_area": dominant[1],
        "positive_up_area": positive[up],
        "negative_up_area": negative[up],
    }


def contact_surface_orientation(path, up_axis="z"):
    records = face_normal_records(path)
    items = records["records"]
    if not items:
        return {
            "status": "not available",
            "upper_positive_up_area": 0.0,
            "upper_negative_up_area": 0.0,
            "upper_face_count": 0,
            "notes": "no readable faces",
        }
    up = _axis_index(up_axis)
    coords = [record["centroid"][up] for record in items]
    lower = min(coords)
    upper = max(coords)
    threshold = lower + 0.5 * (upper - lower)
    pos = 0.0
    neg = 0.0
    count = 0
    for record in items:
        if record["centroid"][up] < threshold:
            continue
        count += 1
        component = record["unit_normal"][up] * record["area2"]
        if component >= 0:
            pos += component
        else:
            neg += -component
    if count == 0:
        status = "not available"
        notes = "no upper-half faces found"
    elif pos > neg and pos > 0:
        status = "contact_surface_up"
        notes = "upper-half contact candidate faces have positive up-axis normal balance"
    elif neg > pos and neg > 0:
        status = "opposite_contact_surface"
        notes = "upper-half contact candidate faces have negative up-axis normal balance"
    else:
        status = "ambiguous_contact_surface"
        notes = "upper-half contact candidate faces are balanced or degenerate"
    return {
        "status": status,
        "upper_positive_up_area": pos,
        "upper_negative_up_area": neg,
        "upper_face_count": count,
        "notes": notes,
    }


def wedge_tip_orientation(path, up_axis="z", tolerance=1e-8):
    records = face_normal_records(path)
    vertices, _ = read_obj_vertices_and_faces(path)
    if not vertices:
        return {
            "status": "not available",
            "tip_up_score": "unavailable",
            "top_vertex_count": 0,
            "bottom_vertex_count": 0,
            "notes": "no readable vertices",
        }
    up = _axis_index(up_axis)
    coords = [v[up] for v in vertices]
    lower = min(coords)
    upper = max(coords)
    top = [v for v in vertices if abs(v[up] - upper) <= tolerance]
    bottom = [v for v in vertices if abs(v[up] - lower) <= tolerance]
    if not top or not bottom or abs(upper - lower) <= tolerance:
        return {
            "status": "ambiguous_wedge_tip",
            "tip_up_score": "unavailable",
            "top_vertex_count": len(top),
            "bottom_vertex_count": len(bottom),
            "notes": "wedge up-axis extent is degenerate",
        }
    other_axes = [axis for axis in range(3) if axis != up]

    def footprint_span(points):
        span = 0.0
        for axis in other_axes:
            values = [p[axis] for p in points]
            span += max(values) - min(values)
        return span

    top_span = footprint_span(top)
    bottom_span = footprint_span(bottom)
    tip_up_score = bottom_span - top_span
    contact = contact_surface_orientation(path, up_axis=up_axis)
    if tip_up_score > tolerance:
        status = "wedge_tip_up"
    elif tip_up_score < -tolerance:
        status = "wedge_tip_down"
    else:
        status = "ambiguous_wedge_tip"
    if status == "wedge_tip_up" and contact["status"] == "opposite_contact_surface":
        status = "wedge_tip_up_but_contact_normals_opposite"
    return {
        "status": status,
        "tip_up_score": "{:.9g}".format(tip_up_score),
        "top_vertex_count": len(top),
        "bottom_vertex_count": len(bottom),
        "top_footprint_span": "{:.9g}".format(top_span),
        "bottom_footprint_span": "{:.9g}".format(bottom_span),
        "notes": "wedge check expects the narrow ridge/tip to be on the positive project up-axis",
    }


def functional_orientation_status(path, role="unavailable", up_axis="z"):
    role_text = str(role or "").lower()
    if "wedge" in role_text:
        wedge = wedge_tip_orientation(path, up_axis=up_axis)
        contact = contact_surface_orientation(path, up_axis=up_axis)
        return {
            "status": wedge["status"],
            "upper_positive_up_area": contact["upper_positive_up_area"],
            "upper_negative_up_area": contact["upper_negative_up_area"],
            "upper_face_count": contact["upper_face_count"],
            "notes": "{}; {}".format(wedge["notes"], contact["notes"]),
        }
    if any(token in role_text for token in ["wedge", "obstacle", "support", "plane", "sphere"]):
        return contact_surface_orientation(path, up_axis=up_axis)
    profile = normal_axis_profile(path, up_axis=up_axis)
    if profile["positive_up_area"] > profile["negative_up_area"] and profile["positive_up_area"] > 0:
        status = "positive_up_normal_balance"
    elif profile["negative_up_area"] > profile["positive_up_area"] and profile["negative_up_area"] > 0:
        status = "negative_up_normal_balance"
    else:
        status = "ambiguous_normal_balance"
    return {
        "status": status,
        "upper_positive_up_area": profile["positive_up_area"],
        "upper_negative_up_area": profile["negative_up_area"],
        "upper_face_count": profile["face_count"],
        "notes": "normal-axis profile used for non-obstacle role",
    }


def orientation_relation(reference_path, candidate_path, tolerance=1e-6):
    reference = average_face_normal(reference_path)
    candidate = average_face_normal(candidate_path)
    dot = _dot(reference["normal"], candidate["normal"])
    if reference["face_count"] == 0 or candidate["face_count"] == 0:
        status = "not available"
    elif dot < -tolerance:
        status = "opposite"
    elif dot > tolerance:
        status = "aligned"
    else:
        status = "orthogonal or degenerate"
    return {
        "reference_normal": reference["normal"],
        "candidate_normal": candidate["normal"],
        "normal_dot": dot,
        "orientation_status": status,
        "reference_vertex_count": reference["vertex_count"],
        "reference_face_count": reference["face_count"],
        "candidate_vertex_count": candidate["vertex_count"],
        "candidate_face_count": candidate["face_count"],
        "reference_skipped_faces": reference["skipped_faces"],
        "candidate_skipped_faces": candidate["skipped_faces"],
    }


def flip_obj_face_winding(src, dst):
    src = Path(src)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("r", encoding="utf-8", errors="replace") as inp, dst.open("w", encoding="utf-8") as out:
        for line in inp:
            if line.startswith("f "):
                tokens = line.split()[1:]
                if len(tokens) >= 3:
                    out.write("f " + " ".join([tokens[0]] + list(reversed(tokens[1:]))) + "\n")
                else:
                    out.write(line)
            else:
                out.write(line)


ASSET_ORIENTATION_REPORT_FIELDS = [
    "asset_id",
    "role",
    "orientation_reference_mode",
    "project_up_axis",
    "reference_asset",
    "candidate_asset",
    "reference_normal",
    "candidate_normal_before",
    "normal_dot_before",
    "orientation_status_before",
    "candidate_dominant_axis_before",
    "contact_surface_status_before",
    "upper_positive_up_area_before",
    "upper_negative_up_area_before",
    "face_winding_flipped",
    "fixed_asset",
    "candidate_normal_after",
    "normal_dot_after",
    "orientation_status_after",
    "candidate_dominant_axis_after",
    "contact_surface_status_after",
    "upper_positive_up_area_after",
    "upper_negative_up_area_after",
    "physical_logic_modified",
    "requires_author_verification",
    "notes",
]


def build_report_row(
    asset_id,
    role,
    reference_asset,
    candidate_asset,
    fixed_asset="not_applicable",
    orientation_reference_mode="same-role reference or project convention",
    project_up_axis="z",
):
    before = orientation_relation(reference_asset, candidate_asset)
    before_profile = normal_axis_profile(candidate_asset, up_axis=project_up_axis)
    semantic_role = "{} {}".format(asset_id, role)
    before_functional = functional_orientation_status(candidate_asset, role=semantic_role, up_axis=project_up_axis)
    face_winding_flipped = "no"
    after = before
    after_profile = before_profile
    after_functional = before_functional
    should_flip = before["orientation_status"] == "opposite" or before_functional["status"] in {
        "opposite_contact_surface",
        "wedge_tip_up_but_contact_normals_opposite",
    }
    if fixed_asset and fixed_asset != "not_applicable" and should_flip:
        flip_obj_face_winding(candidate_asset, fixed_asset)
        after = orientation_relation(reference_asset, fixed_asset)
        after_profile = normal_axis_profile(fixed_asset, up_axis=project_up_axis)
        after_functional = functional_orientation_status(fixed_asset, role=semantic_role, up_axis=project_up_axis)
        face_winding_flipped = "yes"
    requires_author_verification = "no"
    if after_functional["status"] in {
        "not available",
        "ambiguous_contact_surface",
        "ambiguous_normal_balance",
        "ambiguous_wedge_tip",
        "wedge_tip_down",
        "wedge_tip_up_but_contact_normals_opposite",
    }:
        requires_author_verification = "yes"
    return {
        "asset_id": asset_id,
        "role": role,
        "orientation_reference_mode": orientation_reference_mode,
        "project_up_axis": project_up_axis,
        "reference_asset": str(reference_asset),
        "candidate_asset": str(candidate_asset),
        "reference_normal": _fmt(before["reference_normal"]),
        "candidate_normal_before": _fmt(before["candidate_normal"]),
        "normal_dot_before": "{:.9g}".format(before["normal_dot"]),
        "orientation_status_before": before["orientation_status"],
        "candidate_dominant_axis_before": before_profile["dominant_signed_axis"],
        "contact_surface_status_before": before_functional["status"],
        "upper_positive_up_area_before": "{:.9g}".format(before_functional["upper_positive_up_area"]),
        "upper_negative_up_area_before": "{:.9g}".format(before_functional["upper_negative_up_area"]),
        "face_winding_flipped": face_winding_flipped,
        "fixed_asset": str(fixed_asset),
        "candidate_normal_after": _fmt(after["candidate_normal"]),
        "normal_dot_after": "{:.9g}".format(after["normal_dot"]),
        "orientation_status_after": after["orientation_status"],
        "candidate_dominant_axis_after": after_profile["dominant_signed_axis"],
        "contact_surface_status_after": after_functional["status"],
        "upper_positive_up_area_after": "{:.9g}".format(after_functional["upper_positive_up_area"]),
        "upper_negative_up_area_after": "{:.9g}".format(after_functional["upper_negative_up_area"]),
        "physical_logic_modified": "no",
        "requires_author_verification": requires_author_verification,
        "notes": "OBJ face winding and functional contact-surface orientation check for solver-specific asset adapter; no solver source or physical model was modified.",
    }


def _main(argv=None):
    parser = argparse.ArgumentParser(description="Check and optionally repair OBJ face-winding orientation.")
    parser.add_argument("--asset-id", default="unavailable")
    parser.add_argument("--role", default="unavailable")
    parser.add_argument("--reference", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--fixed-output", default="not_applicable")
    parser.add_argument("--reference-mode", default="same-role reference or project convention")
    parser.add_argument("--up-axis", default="z")
    args = parser.parse_args(argv)
    row = build_report_row(
        args.asset_id,
        args.role,
        args.reference,
        args.candidate,
        fixed_asset=args.fixed_output,
        orientation_reference_mode=args.reference_mode,
        project_up_axis=args.up_axis,
    )
    writer = csv.DictWriter(__import__("sys").stdout, fieldnames=ASSET_ORIENTATION_REPORT_FIELDS)
    writer.writeheader()
    writer.writerow(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
