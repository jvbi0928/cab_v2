"""Small, measured public-asset summaries, not checks or private references.

Never deliver complete meshes to the model. These coordinate/identity facts
help translate a public geometric selection; native selection still needs an
independent runtime check. The caller must authorize the asset's visibility.
"""
from pathlib import Path

from .asset_formats import inspect_mesh, read_mesh
from .contracts.scene_package import digest, file_digest


def mesh_briefing(path, expected_sha256, profile, units, frame):
    path = Path(path)
    if (not path.is_absolute() or any(p.is_symlink() for p in (path,) + tuple(path.parents)) or
            file_digest(path) != expected_sha256):
        raise ValueError("public asset missing, changed or redirected")
    if units != "m" or frame != "world":
        raise ValueError("this briefing profile requires explicit world-space meters")
    mesh = read_mesh(path, profile, max_bytes=8*1024**2)
    stats = inspect_mesh(mesh, "shell")
    extremes = []
    for axis in range(3):
        for side in ("min", "max"):
            coordinate = stats["bounds"][side][axis]
            ids = [i for i, v in enumerate(mesh["vertices"]) if v[axis] == coordinate]
            extremes.append({"axis": "xyz"[axis], "side": side, "coordinate": coordinate,
                "comparison": "exact coordinate in parsed asset; no tolerance or native selection inferred",
                "vertex_count": len(ids), "vertex_ids_sha256": digest(ids),
                "vertex_ids": ids if len(ids) <= 32 else None})
    return {"schema_version": "public-mesh-briefing-v1", "source_path": str(path),
        "source_sha256": mesh["sha256"], "profile": profile, "units": units, "frame": frame,
        "vertex_identity": "zero-based source vertex order, not a native identity guarantee",
        "vertex_count": stats["vertex_count"], "triangle_count": stats["triangle_count"],
        "components": stats["components"], "bounds": stats["bounds"],
        "topology_sha256": stats["topology_digest"], "coordinate_extrema": extremes,
        "role": "public construction evidence only; not expected geometry or a PASS verdict"}
