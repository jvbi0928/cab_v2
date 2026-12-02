"""Traceable, auxiliary rendering of real geometry. No generated/best-looking frames."""
from pathlib import Path

from ..contracts.scene_package import approved_file, digest, file_digest, immutable_json, number


def render_geometry_views(execution, frames, cameras, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from ..scene_integrity import _obj_vertices_and_faces
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    records = []
    for frame in frames:
        number(frame["time_seconds"])
        objects = []
        for obj in frame["objects"]:
            path = approved_file(execution["output_dir"], obj["path"])
            expected = execution["artifacts"].get(obj["path"], {}).get("sha256")
            if not expected or file_digest(path) != expected:
                raise ValueError("render source is absent from or changed since execution")
            if not obj.get("object_id") or obj.get("coordinate_space") != "world" or not obj.get("runtime_binding_ref"):
                raise ValueError("render needs world coordinates and actual object binding")
            vertices, faces = _obj_vertices_and_faces(path)
            if not vertices or any(i < 0 or i >= len(vertices) for face in faces for i in face):
                raise ValueError("empty or unsupported mesh indexing")
            for vertex in vertices:
                for value in vertex:
                    number(value)
            objects.append((obj, vertices, faces, expected))
        all_vertices = [v for _, vertices, _, _ in objects for v in vertices]
        if not all_vertices:
            raise ValueError("no renderable world geometry")
        lower = [min(v[i] for v in all_vertices) for i in range(3)]
        upper = [max(v[i] for v in all_vertices) for i in range(3)]
        half = max(upper[i] - lower[i] for i in range(3)) / 2
        if half == 0:
            raise ValueError("degenerate scene extent")
        center = [(lower[i] + upper[i]) / 2 for i in range(3)]
        for camera in cameras:
            for key in ("elevation_degrees", "azimuth_degrees", "dpi"):
                number(camera[key])
            fig = plt.figure(figsize=(6, 6))
            ax = fig.add_subplot(111, projection="3d")
            try:
                for i, (obj, vertices, faces, _) in enumerate(objects):
                    if faces:
                        ax.add_collection3d(Poly3DCollection([[vertices[k] for k in face] for face in faces],
                                                            alpha=1., facecolor="C{}".format(i % 10), edgecolor="none"))
                    else:
                        ax.scatter([v[0] for v in vertices], [v[1] for v in vertices], [v[2] for v in vertices], s=2)
                # One camera box for the whole scene: never separately move/scale objects.
                ax.set_xlim(center[0] - half, center[0] + half)
                ax.set_ylim(center[1] - half, center[1] + half)
                ax.set_zlim(center[2] - half, center[2] + half)
                ax.view_init(elev=camera["elevation_degrees"], azim=camera["azimuth_degrees"])
                ax.set_xlabel("world X"); ax.set_ylabel("world Y"); ax.set_zlabel("world Z")
                name = "frame_{:04d}_view_{:04d}.png".format(frames.index(frame), cameras.index(camera))
                fig.savefig(str(output / name), dpi=camera["dpi"])
            finally:
                plt.close(fig)
            record = {"path": name, "sha256": file_digest(output / name), "candidate_digest": execution["candidate_digest"],
                      "run_id": execution["run_id"], "time_seconds": frame["time_seconds"], "camera": camera,
                      "objects": [{"object_id": obj["object_id"], "source": obj["path"], "sha256": sha,
                                   "runtime_binding_ref": obj["runtime_binding_ref"]} for obj, _, _, sha in objects],
                      "renderer": "matplotlib-" + matplotlib.__version__, "geometry_transforms_applied": [],
                      "global_camera_limits": {"center": center, "half_extent": half}, "role": "auxiliary_not_acceptance"}
            records.append(record)
    immutable_json(output / "render_manifest.json", {"execution_digest": digest(execution), "frames": records})
    return records


def validate_visual_observation(finding, renders, image_root, instance, candidate_digest):
    required = ("check_id", "objects", "frame_path", "time_seconds", "visible_observation", "invisible_parts", "conflict")
    if any(key not in finding for key in required):
        raise ValueError("structured task-specific visual observation required")
    if finding["check_id"] not in {c["check_id"] for c in instance["checks"]}:
        raise ValueError("visual cannot introduce a new requirement")
    render = next((r for r in renders if r["path"] == finding["frame_path"]), None)
    if (not render or render["candidate_digest"] != candidate_digest or finding["time_seconds"] != render["time_seconds"]
            or not set(finding["objects"]).issubset({o["object_id"] for o in render["objects"]})):
        raise ValueError("visual frame/time/identity provenance mismatch")
    if file_digest(approved_file(image_root, render["path"])) != render["sha256"]:
        raise ValueError("visual image modified after rendering")
    # Confidence and any model-written PASS/resolution are not accepted fields.
    result = {key: finding[key] for key in required}
    result["evidence_refs"] = [{"path": render["path"], "sha256": render["sha256"], "run_id": render["run_id"]}]
    result["visual_status"] = "UNAVAILABLE" if finding["invisible_parts"] else "AUXILIARY_OBSERVATION"
    return result
