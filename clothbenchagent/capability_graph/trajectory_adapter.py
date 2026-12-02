"""Verified rigid-sequence conversion, not an invented free-body simulator."""
from pathlib import Path

from ..contracts.scene_package import convert, file_digest, number


def classify_motion_adaptation(requirement, capability):
    """Capability status and physical mismatch are different from file-format mismatch."""
    if not capability or capability.get("status") in (None, "uninvestigated"):
        return {"status": "UNAVAILABLE", "route": "inspect_native_driver", "reason": "interface not yet established"}
    if capability.get("status") == "unsupported":
        return {"status": "UNSUPPORTED", "route": "capability_gap", "reason": capability.get("gap", "confirmed interface gap")}
    mode = requirement["mode"]
    if mode not in capability.get("modes", []):
        return {"status": "UNSUPPORTED", "route": "separate_physics_authorization" if mode == "free_dynamics" else "driver_gap",
                "reason": "prescribed motion is not free-body two-way dynamics" if mode == "free_dynamics" else "required mode unavailable"}
    if requirement.get("deforming_sequence") and not capability.get("deforming_sequence"):
        return {"status": "UNSUPPORTED", "route": "representation_gap", "reason": "rigid transform cannot preserve deforming sequence"}
    if requirement.get("staged") and "staged_motion" not in capability.get("features", []):
        return {"status": "UNAVAILABLE", "route": "inspect_phase_composition", "reason": "phase composition not established; not proof of missing physics"}
    return {"status": "ADAPT_SUPPORTED", "route": "native_driver_conversion",
            "reason": "preserve identity, clock, units and interpolation; runtime validation still required"}


def rigid_sequence_to_transforms(frames, source_unit, target_unit, basis, tolerance, tolerance_source,
                                 interpolation, destination_capability, body_mode="prescribed"):
    import numpy as np
    from ..scene_integrity import _obj_vertices_and_faces
    if body_mode != "prescribed":
        raise ValueError("a trajectory conversion cannot satisfy free dynamics")
    if not tolerance_source or number(tolerance) < 0:
        raise ValueError("confirmed rigid-fit tolerance and source required")
    if destination_capability.get("status") != "supported" or interpolation not in destination_capability.get("interpolations", []):
        raise ValueError("native driver must preserve the explicitly specified interpolation")
    if interpolation not in ("linear", "rigid_pose_slerp_shortest"):
        raise ValueError("interpolation semantics need a dedicated conversion (Hermite derivatives/winding cannot be inferred from OBJ keys)")
    if "prescribed" not in destination_capability.get("modes", []):
        raise ValueError("destination lacks a prescribed-motion interface")
    change_basis = np.asarray(basis, dtype=float)
    if change_basis.shape != (3, 3) or not np.isfinite(change_basis).all() or not np.allclose(change_basis.T.dot(change_basis), np.eye(3), atol=1e-12):
        raise ValueError("orthonormal coordinate basis required")
    if len(frames) < 2 or any(number(b["time_seconds"]) <= number(a["time_seconds"]) for a, b in zip(frames, frames[1:])):
        raise ValueError("at least two strictly ordered, explicitly timed frames required")
    first_vertices, topology = _obj_vertices_and_faces(frames[0]["path"])
    reference = np.asarray(first_vertices, dtype=float)
    if reference.ndim != 2 or reference.shape[0] < 3 or reference.shape[1] != 3 or not np.isfinite(reference).all():
        raise ValueError("finite nondegenerate reference geometry required")
    reference_center = reference.mean(axis=0)
    centered = reference - reference_center
    if np.linalg.matrix_rank(centered) < 2:
        raise ValueError("degenerate geometry cannot determine a unique rigid rotation")
    scale = convert(1., source_unit, target_unit)
    transforms = []
    previous_rotation = None
    for frame in frames:
        vertices, faces = _obj_vertices_and_faces(frame["path"])
        current = np.asarray(vertices, dtype=float)
        if current.shape != reference.shape or faces != topology or not np.isfinite(current).all():
            raise ValueError("sequence topology/vertex correspondence changed")
        center = current.mean(axis=0)
        u, _, vt = np.linalg.svd(centered.T.dot(current - center))
        rotation = vt.T.dot(u.T)
        if np.linalg.det(rotation) < 0:
            vt[-1, :] *= -1
            rotation = vt.T.dot(u.T)
        translation = center - rotation.dot(reference_center)
        residual = float(np.max(np.linalg.norm(reference.dot(rotation.T) + translation - current, axis=1)))
        if residual > tolerance:
            raise ValueError("deforming sequence cannot be replaced by rigid transforms")
        if previous_rotation is not None:
            relative = previous_rotation.T.dot(rotation)
            angle = float(np.arccos(np.clip((np.trace(relative) - 1) / 2, -1, 1)))
            if interpolation == "linear" and not np.allclose(previous_rotation, rotation, atol=1e-10, rtol=0):
                raise ValueError("vertex-linear rotation keys do not preserve intermediate geometry under a rigid rotation driver")
            if interpolation == "rigid_pose_slerp_shortest" and abs(angle - np.pi) < 1e-8:
                raise ValueError("180-degree interpolation direction is ambiguous without explicit winding/axis metadata")
        previous_rotation = rotation
        transforms.append({"time_seconds": frame["time_seconds"], "rotation_matrix": change_basis.dot(rotation).dot(change_basis.T).tolist(),
                           "translation": (change_basis.dot(translation) * scale).tolist(), "fit_error_source_units": residual,
                           "source_frame_sha256": file_digest(frame["path"])})
    return {"mode": "prescribed", "representation": "rigid_transforms", "reference_asset_sha256": file_digest(frames[0]["path"]),
            "source_unit": source_unit, "target_unit": target_unit, "coordinate_basis": basis,
            "interpolation": interpolation, "fit_tolerance": tolerance, "tolerance_source": tolerance_source,
            "interpolation_scope": "within registered key range; extrapolation/hold rules need separate driver binding",
            "transforms": transforms, "validation_level": "conversion_only_native_execution_not_verified"}
