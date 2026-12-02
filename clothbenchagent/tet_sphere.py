"""Bounded, deterministic solid-sphere generator; no mesh input or external mesher.

A regular cube is split into six consistently oriented tetrahedra per cell.
Its vertices are mapped to a ball by the symmetric polynomial/square-root map
below. Squared radius is 1-(1-x*x)*(1-y*y)*(1-z*z), so cube-boundary vertices
lie on the unit sphere. Straight tet faces approximate the curved boundary;
this is NOT an exact curved-element ball or a general-purpose volume mesher.
"""
import itertools
import math

from .asset_formats import inspect_mesh
from .contracts.scene_package import number


PROFILE = "spherified-cube-tet4-v1"


def validate_parameters(radius, subdivisions):
    if not 1e-6 <= number(radius) <= 1e3:
        raise ValueError("sphere radius must be within the explicit 1e-6..1e3 meter profile")
    if type(subdivisions) is not int or not 2 <= subdivisions <= 24 or subdivisions % 2:
        raise ValueError("sphere subdivisions must be an even integer from 2 through 24")


def generate_tet_sphere(radius, subdivisions):
    validate_parameters(radius, subdivisions)
    n = subdivisions
    coordinates = [(2*i-n)/n for i in range(n+1)]
    vertices = []
    for z, y, x in itertools.product(coordinates, repeat=3):
        vertices.append([
            radius*x*math.sqrt(1-y*y/2-z*z/2+y*y*z*z/3),
            radius*y*math.sqrt(1-z*z/2-x*x/2+z*z*x*x/3),
            radius*z*math.sqrt(1-x*x/2-y*y/2+x*x*y*y/3)])
    tets = []
    for k, j, i in itertools.product(range(n), repeat=3):
        for permutation in itertools.permutations(range(3)):
            point = [i, j, k]
            cell = [i+(n+1)*(j+(n+1)*k)]
            for axis in permutation:
                point[axis] += 1
                cell.append(point[0]+(n+1)*(point[1]+(n+1)*point[2]))
            # Correct the known cube-template orientation, not a posteriori
            # "repair" of a folded mapped cell. The audit rejects mapped folds.
            inversions = sum(permutation[a] > permutation[b] for a in range(3) for b in range(a+1, 3))
            if inversions % 2:
                cell[1], cell[2] = cell[2], cell[1]
            tets.append(cell)
    mesh = {"vertices": vertices, "faces": [], "tets": tets}
    audit_tet_sphere(mesh, radius, n)
    return mesh


def audit_tet_sphere(mesh, radius, subdivisions):
    """Check actual coordinates/topology independently of the generating loops.

    No simulation result or candidate-dependent threshold enters this audit.
    Element quality and polygonal volume deficit are measurements, not evidence
    of physical accuracy, convergence or continuous collision-freedom.
    """
    validate_parameters(radius, subdivisions)
    n = subdivisions
    stats = inspect_mesh(mesh, "tet")
    if (stats["vertex_count"] != (n+1)**3 or stats["tet_count"] != 6*n**3 or
            stats["triangle_count"] != 12*n*n or stats["components"] != 1 or stats["boundary_edges"]):
        raise ValueError("generated sphere count/connectivity/closed-boundary mismatch")
    vertices, cells, boundary = mesh["vertices"], mesh["tets"], stats["surface_faces"]
    boundary_ids = {i for face in boundary for i in face}
    if len(boundary_ids) != (n+1)**3-(n-1)**3:
        raise ValueError("sphere surface vertex count mismatch")
    tolerance = radius*1e-10
    radial_errors = []
    for i, point in enumerate(vertices):
        distance = math.sqrt(sum(v*v for v in point))
        if i in boundary_ids:
            radial_errors.append(abs(distance-radius))
        elif distance >= radius:
            raise ValueError("interior sphere node outside the spherical boundary")
    if max(radial_errors) > tolerance or any(abs(stats["bounds"][side][k]-sign*radius) > tolerance
            for side, sign in (("min", -1), ("max", 1)) for k in range(3)):
        raise ValueError("generated sphere radius/bounds mismatch")
    edges = {tuple(sorted((f[a], f[(a+1) % 3]))) for f in boundary for a in range(3)}
    if len(boundary_ids)-len(edges)+len(boundary) != 2:
        raise ValueError("sphere boundary Euler characteristic is not two")
    oriented_faces, qualities, volumes = {}, [], []
    for cell in cells:
        a, b, c, d = [vertices[i] for i in cell]
        u, v, w = [[q-p for p, q in zip(a, point)] for point in (b, c, d)]
        volume = sum(u[k]*(v[(k+1) % 3]*w[(k+2) % 3]-v[(k+2) % 3]*w[(k+1) % 3]) for k in range(3))/6
        volumes.append(volume)
        lengths_squared = sum(sum((vertices[i][k]-vertices[j][k])**2 for k in range(3))
                              for i, j in itertools.combinations(cell, 2))
        qualities.append(12*(3*volume)**(2/3)/lengths_squared)  # one for a regular tet
        for face in ((cell[0], cell[2], cell[1]), (cell[0], cell[1], cell[3]),
                     (cell[0], cell[3], cell[2]), (cell[1], cell[2], cell[3])):
            key = tuple(sorted(face))
            oriented_faces.setdefault(key, []).append(min(face[i:]+face[:i] for i in range(3)))
    if any(len(faces) == 2 and faces[0] == faces[1] for faces in oriented_faces.values()):
        raise ValueError("adjacent tetrahedra disagree on interior face orientation")
    analytic_volume = 4*math.pi*radius**3/3
    if not 0 < stats["volume"] < analytic_volume:
        raise ValueError("sphere polyhedral volume is outside the analytic ball volume")
    return {"profile": PROFILE, "radius_m": radius, "subdivisions": n,
            "vertex_count": len(vertices), "tet_count": len(cells), "boundary_triangles": len(boundary),
            "boundary_vertices": len(boundary_ids), "interior_vertices": len(vertices)-len(boundary_ids),
            "components": stats["components"], "boundary_edges": stats["boundary_edges"],
            "minimum_signed_tet_volume_m3": min(volumes), "minimum_mean_ratio_quality": min(qualities),
            "maximum_boundary_radius_error_m": max(radial_errors), "polyhedral_volume_m3": stats["volume"],
            "analytic_sphere_volume_m3": analytic_volume,
            "relative_volume_deficit": 1-stats["volume"]/analytic_volume,
            "mesh_inputs": [], "motion_sequence": False,
            "scope": "initial finite-element mesh geometry only; not physical trajectory accuracy"}
