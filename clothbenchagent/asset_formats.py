"""Explicit, data-only asset profiles and file-based geometric validation.

No extension guessing, pickle, repair-by-welding, implicit tetrahedralization or
vertex-order based shape metrics. Unsupported profiles fail explicitly.
"""
import math
from pathlib import Path
import zipfile

from .contracts.scene_package import file_digest, number, digest


def _bounded(path, max_bytes):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > max_bytes:
        raise ValueError("missing, redirected or oversized asset")
    return path


def read_mesh(path, profile, max_bytes=64 * 1024**2):
    path = _bounded(path, max_bytes)
    vertices, faces, tets, texcoords, face_uv = [], [], [], [], []
    native_fields = []
    if profile in ("obj-tri-v1", "arcsim-obj-geometry-v1"):
        for line in path.read_text(encoding="utf-8").splitlines():
            tokens = line.split()
            if not tokens or tokens[0].startswith("#"):
                continue
            if tokens[0] == "v":
                if len(tokens) != 4:
                    raise ValueError("OBJ profile requires XYZ vertices without homogeneous weights")
                vertices.append([number(float(v)) for v in tokens[1:]])
            elif tokens[0] == "f":
                if len(tokens) != 4:
                    raise ValueError("OBJ profile requires actual triangles; no silent triangulation")
                indices = [int(v.split("/")[0]) for v in tokens[1:]]
                if any(i == 0 for i in indices):
                    raise ValueError("OBJ vertex zero is invalid")
                faces.append([i-1 if i > 0 else len(vertices)+i for i in indices])
                uv = [v.split("/")[1] if "/" in v else "" for v in tokens[1:]]
                if any(uv) and not all(uv):
                    raise ValueError("partial face material coordinates")
                uv_ids = [int(v) for v in uv] if all(uv) else []
                if any(i == 0 for i in uv_ids):
                    raise ValueError("OBJ texture-coordinate zero is invalid")
                face_uv.append([i-1 if i > 0 else len(texcoords)+i for i in uv_ids])
            elif tokens[0] == "vt" or tokens[0] == "ms" and profile == "arcsim-obj-geometry-v1":
                if len(tokens) not in (3,4):
                    raise ValueError("explicit 2D/3D material coordinates required")
                texcoords.append([number(float(v)) for v in tokens[1:]])
            elif profile == "arcsim-obj-geometry-v1" and tokens[0] in ("ny", "nv", "nl", "e", "ea", "ed", "ep", "tm", "tp", "ts", "td", "vl"):
                counts = {"ny":3, "nv":3, "nl":1, "e":2, "ea":1, "ed":1, "ep":1, "tm":1, "tp":9, "ts":9, "td":1, "vl":1}
                if len(tokens)-1 != counts[tokens[0]]:
                    raise ValueError("malformed ARCSim native extra field")
                for value in tokens[1:]:
                    number(float(value))
                native_fields.append(tokens[0])
            elif tokens[0] not in ("vt", "vn", "o", "g", "s", "usemtl", "mtllib"):
                raise ValueError("unregistered OBJ record: " + tokens[0])
    elif profile == "vtk-legacy-ascii-tet4-v1":
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) < 4 or not lines[0].startswith("# vtk DataFile Version") or lines[2].strip() != "ASCII" or lines[3].strip() != "DATASET UNSTRUCTURED_GRID":
            raise ValueError("explicit legacy ASCII unstructured VTK required")
        tokens = iter(" ".join(lines[4:]).split())
        try:
            if next(tokens) != "POINTS":
                raise ValueError("VTK POINTS missing")
            count = int(next(tokens))
            if not 0 < count <= max_bytes//6 or next(tokens) not in ("float", "double"):
                raise ValueError("unsupported VTK point type/count")
            vertices = [[number(float(next(tokens))) for _ in range(3)] for _ in range(count)]
            if next(tokens) != "CELLS":
                raise ValueError("VTK CELLS missing")
            count, size = int(next(tokens)), int(next(tokens))
            if count <= 0 or size != count*5:
                raise ValueError("only linear four-node tetrahedra are accepted by this profile")
            for _ in range(count):
                if next(tokens) != "4":
                    raise ValueError("non-tet4 cell")
                tets.append([int(next(tokens)) for _ in range(4)])
            if next(tokens) != "CELL_TYPES" or int(next(tokens)) != count:
                raise ValueError("VTK cell types missing/mismatched")
            if any(int(next(tokens)) != 10 for _ in range(count)):
                raise ValueError("VTK cell type is not linear tetrahedron")
            if list(tokens):
                raise ValueError("VTK extra fields require an explicitly extended profile")
        except StopIteration:
            raise ValueError("truncated VTK mesh")
    elif profile == "gmsh-2-ascii-tet4-v1":
        lines = iter(path.read_text(encoding="utf-8").splitlines())
        node_map = {}
        try:
            if next(lines).strip() != "$MeshFormat" or next(lines).strip() != "2.2 0 8" or next(lines).strip() != "$EndMeshFormat":
                raise ValueError("Gmsh 2.2 ASCII profile required")
            if next(lines).strip() != "$Nodes":
                raise ValueError("Gmsh node block missing")
            for _ in range(int(next(lines))):
                row = next(lines).split()
                node_id = int(row[0])
                if len(row) != 4 or node_id <= 0 or node_id in node_map:
                    raise ValueError("duplicate/invalid Gmsh node ID")
                node_map[node_id] = len(vertices)
                vertices.append([number(float(v)) for v in row[1:]])
            if next(lines).strip() != "$EndNodes" or next(lines).strip() != "$Elements":
                raise ValueError("Gmsh element block missing")
            element_ids = set()
            for _ in range(int(next(lines))):
                row = [int(v) for v in next(lines).split()]
                if row[0] in element_ids or row[1] not in (2, 4) or row[2] < 0:
                    raise ValueError("unsupported/high-order or duplicate Gmsh element")
                element_ids.add(row[0])
                ids = row[3+row[2]:]
                if len(ids) != (3 if row[1] == 2 else 4):
                    raise ValueError("Gmsh node count mismatch")
                (faces if row[1] == 2 else tets).append([node_map[i] for i in ids])
            if next(lines).strip() != "$EndElements" or any(line.strip() for line in lines):
                raise ValueError("unregistered Gmsh trailing data")
        except (StopIteration, IndexError, KeyError):
            raise ValueError("truncated Gmsh or invalid explicit node reference")
    else:
        raise ValueError("unsupported mesh profile: " + profile)
    if any(not 0 <= i < len(texcoords) for uv in face_uv for i in uv):
        raise ValueError("material-coordinate index outside the actual array")
    return {"vertices": vertices, "faces": faces, "tets": tets, "texcoords": texcoords, "face_uv": face_uv,
            "sha256": file_digest(path), "format_profile": profile, "uninterpreted_native_fields": sorted(set(native_fields))}


def _sub(a, b):
    return [x-y for x, y in zip(a, b)]


def _cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def inspect_mesh(mesh, representation, tolerance=0.):
    if representation not in ("shell", "rigid_surface", "kinematic_surface", "tet") or number(tolerance) < 0:
        raise ValueError("registered representation and nonnegative degeneracy tolerance required")
    vertices, faces, tets = mesh["vertices"], mesh["faces"], mesh["tets"]
    if not vertices or any(len(v) != 3 or any(not math.isfinite(number(x)) for x in v) for v in vertices):
        raise ValueError("finite nonempty vertex array required")
    cells = faces+tets
    if not cells or any(len(set(cell)) != len(cell) or any(type(i) is not int or not 0 <= i < len(vertices) for i in cell) for cell in cells):
        raise ValueError("invalid or repeated cell index")
    if len({tuple(sorted(cell)) for cell in cells}) != len(cells):
        raise ValueError("duplicate cell")
    if representation == "tet" and not tets or representation != "tet" and tets:
        raise ValueError("mechanical representation does not match actual cell type")
    surface = {}
    total_volume = 0.
    for cell in tets:
        a, b, c, d = [vertices[i] for i in cell]
        volume = sum(x*y for x, y in zip(_sub(b, a), _cross(_sub(c, a), _sub(d, a))))/6.
        if volume <= tolerance:
            raise ValueError("inverted or degenerate tetrahedron")
        total_volume += volume
        for face in ((cell[0], cell[2], cell[1]), (cell[0], cell[1], cell[3]), (cell[0], cell[3], cell[2]), (cell[1], cell[2], cell[3])):
            surface.setdefault(tuple(sorted(face)), []).append(face)
    if any(len(v) > 2 for v in surface.values()):
        raise ValueError("nonmanifold tetrahedral face")
    if tets:
        boundary = [list(v[0]) for v in surface.values() if len(v) == 1]
        if faces and {tuple(sorted(f)) for f in faces} != {tuple(sorted(f)) for f in boundary}:
            raise ValueError("supplied surface does not match tetrahedral boundary")
        faces = boundary
    edges = {}
    for cell in faces:
        a, b, c = [vertices[i] for i in cell]
        if math.sqrt(sum(v*v for v in _cross(_sub(b, a), _sub(c, a))))/2 <= tolerance:
            raise ValueError("degenerate triangle")
        for edge in ((cell[0], cell[1]), (cell[1], cell[2]), (cell[2], cell[0])):
            edges.setdefault(tuple(sorted(edge)), []).append(edge)
    if any(len(e) > 2 for e in edges.values()):
        raise ValueError("nonmanifold surface edge")
    if any(len(e) == 2 and e[0] == e[1] for e in edges.values()):
        raise ValueError("inconsistent adjacent triangle orientation")
    boundary_edges = sum(len(e) == 1 for e in edges.values())
    if representation in ("tet", "rigid_surface", "kinematic_surface") and boundary_edges:
        raise ValueError("closed body surface has open edges")
    parent = list(range(len(vertices)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for cell in cells:
        for i in cell[1:]:
            parent[root(i)] = root(cell[0])
    bounds = {"min": [min(v[k] for v in vertices) for k in range(3)], "max": [max(v[k] for v in vertices) for k in range(3)]}
    return {"vertex_count": len(vertices), "triangle_count": len(faces), "tet_count": len(tets),
            "components": len({root(i) for i in range(len(vertices))}), "boundary_edges": boundary_edges,
            "bounds": bounds, "volume": total_volume if tets else None,
            "topology_digest": digest({"faces": mesh["faces"], "tets": tets}),
            "surface_faces": faces, "geometric_vertex_multiset_digest": digest(sorted(vertices))}


def read_motion(path, profile, max_bytes=64 * 1024**2):
    import numpy as np
    path = _bounded(path, max_bytes)
    profiles = {"rigid-pose-npz-v1": {"time", "translation", "rotation_axis", "angle"},
                "fixed-topology-npz-v1": {"time", "positions", "vertex_ids", "faces"}}
    if profile not in profiles:
        raise ValueError("unsupported motion profile")
    with zipfile.ZipFile(str(path)) as archive:
        entries = archive.infolist()
        if len({e.filename for e in entries}) != len(entries) or sum(e.file_size for e in entries) > max_bytes:
            raise ValueError("duplicate or oversized uncompressed array payload")
        if {e.filename for e in entries} != {key+".npy" for key in profiles[profile]}:
            raise ValueError("NPZ keys differ from the declared profile")
    with np.load(str(path), allow_pickle=False) as archive:
        arrays = {key: archive[key] for key in archive.files}
    if any(a.dtype.kind not in "fiu" or not np.isfinite(a).all() for a in arrays.values()):
        raise ValueError("numeric finite non-object arrays required")
    times = arrays["time"]
    if times.ndim != 1 or len(times) < 2 or times[0] < 0 or not np.all(np.diff(times) > 0):
        raise ValueError("strictly increasing physical times required")
    if profile == "rigid-pose-npz-v1":
        if (arrays["translation"].shape != (len(times), 3) or arrays["angle"].shape != (len(times),) or
                arrays["rotation_axis"].shape != (3,) or not np.isclose(np.linalg.norm(arrays["rotation_axis"]), 1, atol=1e-10, rtol=0)):
            raise ValueError("rigid pose shapes/unit axis invalid")
    else:
        ids, positions, faces = arrays["vertex_ids"], arrays["positions"], arrays["faces"]
        if (ids.ndim != 1 or ids.dtype.kind not in "iu" or not len(ids) or len(np.unique(ids)) != len(ids) or np.any(ids < 0) or
                positions.shape != (len(times), len(ids), 3) or faces.ndim != 2 or faces.shape[1] != 3 or faces.dtype.kind not in "iu" or
                not len(faces) or np.any(faces < 0) or np.any(faces >= len(ids))):
            raise ValueError("fixed-topology IDs/shape/connectivity mismatch")
    return {"sha256": file_digest(path), "format_profile": profile, "frames": len(times),
            "start": float(times[0]), "end": float(times[-1]), "shapes": {k: list(v.shape) for k, v in arrays.items()}}


def remap_region(region, old_hash, new_hash, permutation):
    if region["asset_sha256"] != old_hash or sorted(permutation) != list(range(len(permutation))) or any(type(i) is not int for i in permutation):
        raise ValueError("current asset and bijective old-to-new index mapping required")
    if any(type(i) is not int or not 0 <= i < len(permutation) for i in region["indices"]):
        raise ValueError("region index outside original mesh")
    return dict(region, asset_sha256=new_hash, indices=sorted(permutation[i] for i in region["indices"]),
                remap_digest=digest(permutation), previous_asset_sha256=old_hash)
