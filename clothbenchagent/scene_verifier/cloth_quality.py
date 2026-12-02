"""Versioned, solver-independent geometry diagnostics, not acceptance thresholds.

Independent implementation informed by RA-L 2024, RGBench and 4D-DRESS.
See docs/implementation/benchmark_transfer_20260926.md for formulas and limits.
Inputs are identified world-space observations; no smoothing/filtering repairs
the input, no missing frame becomes zero, and no material parameter is tuned.
"""
import math

from ..contracts.scene_package import convert, number
from .predicates import EvidenceUnavailable


IDENTITY = "stable_material_vertex_ids"


def _norm(vector):
    return number(math.sqrt(sum(v*v for v in vector)))


def vertex_frame(row):
    if row.get("component_complete") is not True:
        raise EvidenceUnavailable("complete component geometry required", "partial_vertices")
    if row.get("vertex_identity") != IDENTITY or not row.get("identity_source_ref"):
        raise EvidenceUnavailable("source-audited material vertex identity required", "vertex_identity_unverified")
    points = row["value"]
    if not isinstance(points, dict) or not points:
        raise EvidenceUnavailable("empty component geometry", "empty_vertices")
    result = {}
    for key, value in points.items():
        if not isinstance(key, str) or not key.isdigit() or str(int(key)) != key:
            raise ValueError("canonical nonnegative material vertex IDs required")
        if not isinstance(value, list) or len(value) != 3:
            raise ValueError("three coordinates per vertex required")
        result[key] = [convert(number(v), row["unit"], "m") for v in value]
    return result


def _sequence(rows, minimum):
    if len(rows) < minimum:
        raise EvidenceUnavailable("at least {} complete frames required".format(minimum), "too_few_frames")
    times = [number(r["time"]) for r in rows]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("strictly increasing actual physical times required")
    if len({r["subjects"][0] for r in rows}) != 1:
        raise ValueError("one runtime component per sequence required")
    frames = [vertex_frame(r) for r in rows]
    if any(set(f) != set(frames[0]) for f in frames):
        raise EvidenceUnavailable("material membership changed; remesh correspondence needed", "topology_changed")
    if len({r["identity_source_ref"] for r in rows}) != 1:
        raise EvidenceUnavailable("material identity source changed", "vertex_identity_unverified")
    return times, frames


def temporal_motion(rows):
    """Nonuniform-time central acceleration and linear-interpolation residual.

    Acceleration is physical motion, NOT a numerical instability detector.
    Constant velocity gives zero even with irregular sampling. Free fall has
    nonzero acceleration and is not rejected. Interior samples use dual-time
    weights; this is a discrete diagnostic, not continuous-time certification.
    """
    times, frames = _sequence(rows, 3)
    samples = []
    for index in range(1, len(rows)-1):
        h0, h1 = times[index]-times[index-1], times[index+1]-times[index]
        accelerations, residuals = [], []
        for vertex in frames[0]:
            a, b, c = (frames[k][vertex] for k in (index-1, index, index+1))
            accelerations.append(_norm([2*((z-y)/h1-(y-x)/h0)/(h0+h1) for x,y,z in zip(a,b,c)]))
            residuals.append(_norm([(h1*x+h0*z)/(h0+h1)-y for x,y,z in zip(a,b,c)]))
        samples.append({"time_seconds": times[index], "dual_time_weight_seconds": (h0+h1)/2,
                        "mean_acceleration_m_s2": number(sum(accelerations)/len(accelerations)),
                        "max_acceleration_m_s2": max(accelerations),
                        "mean_linear_residual_m": number(sum(residuals)/len(residuals)),
                        "max_linear_residual_m": max(residuals)})
    weight = sum(s["dual_time_weight_seconds"] for s in samples)
    return {"definition": "nonuniform_central_acceleration_and_linear_residual_v1",
            "frame_count": len(rows), "vertex_count": len(frames[0]),
            "sample_times_seconds": times, "samples": samples,
            "time_weighted_mean_acceleration_m_s2": number(sum(s["mean_acceleration_m_s2"]*s["dual_time_weight_seconds"] for s in samples)/weight),
            "maximum_acceleration_m_s2": max(s["max_acceleration_m_s2"] for s in samples),
            "maximum_linear_residual_m": max(s["max_linear_residual_m"] for s in samples),
            "interpretation": "motion diagnostic only; contact impulses and gravity are not instability failures"}


def _edges(topology, vertices):
    if topology.get("complete") is not True:
        raise EvidenceUnavailable("complete runtime topology required", "partial_topology")
    if topology.get("tets"):
        raise EvidenceUnavailable("shell edge diagnostic does not measure volume strain", "unsupported_representation")
    faces = topology.get("faces")
    if not isinstance(faces, list) or not faces:
        raise EvidenceUnavailable("nonempty triangle mesh required", "missing_topology")
    edges, seen_faces = set(), set()
    for face in faces:
        if (not isinstance(face, list) or len(face) != 3 or any(type(i) is not int or str(i) not in vertices for i in face)
                or len(set(face)) != 3):
            raise ValueError("invalid triangle connectivity")
        identity = tuple(sorted(face))
        if identity in seen_faces:
            raise ValueError("duplicate triangle")
        seen_faces.add(identity)
        for a, b in ((face[0],face[1]),(face[1],face[2]),(face[2],face[0])):
            edges.add(tuple(sorted((str(a),str(b)))))
    return sorted(edges), seen_faces


def edge_deformation(rows, topologies):
    """Unique undirected edges relative to actual phase-start geometry.

    mean_squared_edge_length_change_m2 matches the 4D-DRESS Eq.(8) form;
    the reference here is loaded phase-start, NOT its canonical garment template.
    Also report relative edge strain for scale-aware interpretation. Neither is
    constitutive strain energy in Joules or proof of no intersections.
    """
    times, frames = _sequence(rows, 2)
    if [r["time"] for r in topologies] != times:
        raise EvidenceUnavailable("topology and geometry times must match", "unsynchronized_topology")
    if any(r["subjects"] != rows[0]["subjects"] for r in topologies):
        raise ValueError("topology component mismatch")
    edges, faces = _edges(topologies[0]["value"], frames[0])
    for row, frame in zip(topologies[1:], frames[1:]):
        if _edges(row["value"], frame) != (edges, faces):
            raise EvidenceUnavailable("connectivity changed; remesh mapping required", "topology_changed")
    lengths = [_norm([a-b for a,b in zip(frames[0][u],frames[0][v])]) for u,v in edges]
    if any(length <= 0 for length in lengths):
        raise ValueError("zero reference edge length")
    samples = []
    for time, frame in zip(times, frames):
        differences, strains = [], []
        for (u,v), reference in zip(edges,lengths):
            length = _norm([a-b for a,b in zip(frame[u],frame[v])])
            differences.append(length-reference)
            strains.append(length/reference-1)
        samples.append({"time_seconds": time,
                        "mean_squared_edge_length_change_m2": number(sum(v*v for v in differences)/len(edges)),
                        "rms_relative_edge_strain": number(math.sqrt(sum(v*v for v in strains)/len(edges))),
                        "maximum_absolute_relative_edge_strain": number(max(abs(v) for v in strains)),
                        "minimum_edge_ratio": number(1+min(strains)), "maximum_edge_ratio": number(1+max(strains))})
    return {"definition": "unique_shell_edges_relative_to_phase_start_v1", "reference_time_seconds": times[0],
            "reference_is_constitutive_rest_state": False, "edge_count": len(edges), "frame_count": len(rows),
            "samples": samples, "maximum_absolute_relative_edge_strain": max(s["maximum_absolute_relative_edge_strain"] for s in samples),
            "maximum_mean_squared_edge_length_change_m2": max(s["mean_squared_edge_length_change_m2"] for s in samples),
            "interpretation": "geometry diagnostic, not Joules, material calibration, inversion or collision test"}


def point_cloud_distances(source, target, norm):
    """Explicit directional CD/HD; input points must already be in world meters.

    KD trees avoid an NxM allocation. No clipping, registration, outlier removal,
    or sampling is done here. Point density and partial visibility still matter.
    squared_l2 uses symmetric SUM (4D-DRESS Eq.(7)), not the mean of directions.
    """
    import numpy as np
    from scipy.spatial import cKDTree
    if norm not in ("l1", "l2", "squared_l2"):
        raise ValueError("explicit l1/l2/squared_l2 norm required")
    arrays = []
    for points in (source, target):
        arr = np.asarray(points)
        if arr.size == 0:
            raise EvidenceUnavailable("nonempty Nx3 point cloud required", "empty_point_cloud")
        if arr.ndim != 2 or arr.shape[1] != 3:
            raise ValueError("Nx3 point cloud required")
        if arr.dtype.kind not in "iuf" or not np.isfinite(arr).all():
            raise ValueError("finite numeric point cloud required; invalid points are not filtered")
        arrays.append(arr.astype(np.float64))
    p = 1 if norm == "l1" else 2
    forward = cKDTree(arrays[1]).query(arrays[0], k=1, p=p)[0]
    reverse = cKDTree(arrays[0]).query(arrays[1], k=1, p=p)[0]
    if norm == "squared_l2":
        forward, reverse = forward**2, reverse**2
    cd_a, cd_b = number(float(forward.mean())), number(float(reverse.mean()))
    hd_a, hd_b = number(float(forward.max())), number(float(reverse.max()))
    return {"norm": norm, "unit": "m2" if norm == "squared_l2" else "m", "source_count": len(arrays[0]), "target_count": len(arrays[1]),
            "chamfer_source_to_target": cd_a, "chamfer_target_to_source": cd_b,
            "chamfer_symmetric_sum": number(cd_a+cd_b), "hausdorff_source_to_target": hd_a,
            "hausdorff_target_to_source": hd_b, "hausdorff_symmetric_max": max(hd_a,hd_b),
            "interpretation": "point-set discrepancy only; not topology, collision or physical correctness"}
