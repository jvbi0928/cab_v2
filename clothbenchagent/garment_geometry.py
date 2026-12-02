"""Solver-independent geometry helpers for the isolated garment worker.

NumPy is required only in the worker. Section levels are declared landmarks,
not automatic anatomical recognition. Never infer seam matches by proximity.
"""
import numpy as np


def validate_curve_loop(curves):
    """Use mesher-space curves, never SVG/Y-flipped presentation curves.

    Analytic line/Bezier pair checks. Circular arcs use 0.001 cm chord-error
    sampling because upstream svgpathtools warns about arc intersection bugs.
    The final discretized mesh boundary is checked separately with CGAL.
    """
    import math
    import svgpathtools as svg
    if len(curves)<3: raise ValueError('closed curve loop required')
    parts=[]
    for i,curve in enumerate(curves):
        if abs(curve.end-curves[(i+1)%len(curves)].start)>1e-8 or curve.length()<=1e-8:
            raise ValueError('disconnected or collapsed paper curve')
        if isinstance(curve,svg.Arc):
            radius=max(abs(curve.radius.real),abs(curve.radius.imag))
            angle=2*math.acos(max(-1.,1.-.001/radius))
            count=max(2,int(math.ceil(abs(math.radians(curve.delta))/max(angle,1e-9))))
            if count>4096:raise ValueError('arc audit exceeds bounded profile')
            points=[curve.point(t) for t in np.linspace(0,1,count+1)]
            parts.extend(svg.Line(a,b) for a,b in zip(points[:-1],points[1:]))
        else:parts.append(curve)
    for i,a in enumerate(parts):
        for j in range(i+1,len(parts)):
            for u,v in a.intersect(parts[j]):
                joined=(j==i+1 and abs(u-1)<1e-7 and abs(v)<1e-7) or (
                    i==0 and j==len(parts)-1 and abs(u)<1e-7 and abs(v-1)<1e-7)
                if not joined:raise ValueError('self-intersecting material-space paper boundary')
    return dict(method='material-space analytic line/Bezier pairs, adaptive circular arcs',arc_chord_error_cm=.001)


def plane_loops(vertices, faces, axis, level, tolerance=1e-8):
    """Intersect a triangle surface with a nondegenerate coordinate plane.

    Refuse open/branched sections and cuts through vertices instead of silently
    manufacturing a circumference. Returned loops do not repeat the endpoint.
    """
    v = np.asarray(vertices, dtype=float)
    f = np.asarray(faces, dtype=int)
    if (v.ndim != 2 or v.shape[1] != 3 or not np.isfinite(v).all()
            or f.ndim != 2 or f.shape[1] != 3 or f.min() < 0 or f.max() >= len(v)
            or axis not in (0, 1, 2) or not np.isfinite(level) or tolerance <= 0):
        raise ValueError('finite indexed triangle surface and plane required')
    d = v[:, axis] - level
    cut = f[(d[f].min(1) < 0) & (d[f].max(1) > 0)]
    if not len(cut) or np.any(np.abs(d[np.unique(cut)]) <= tolerance):
        raise ValueError('empty or vertex-degenerate section; choose a declared nearby level')
    points, adj, edge_point = [], {}, {}
    # Shared mesh edge identity, not rounded spatial matching, joins segments.
    for tri in cut:
        ids = []
        for a, b in zip(tri, np.roll(tri, -1)):
            if d[a]*d[b] >= 0:
                continue
            edge = tuple(sorted((int(a), int(b))))
            if edge not in edge_point:
                edge_point[edge] = len(points)
                points.append(v[a] + d[a]/(d[a]-d[b])*(v[b]-v[a]))
            ids.append(edge_point[edge])
        if len(ids) != 2:
            raise ValueError('ambiguous section segment')
        a, b = ids
        adj.setdefault(a, []).append(b); adj.setdefault(b, []).append(a)
    if any(len(n) != 2 for n in adj.values()):
        raise ValueError('section is open or branched')
    unseen = set(adj); loops = []
    while unseen:
        first = min(unseen); loop = [first]; prev = None; cur = first
        while True:
            nxt = next(n for n in adj[cur] if n != prev)
            if nxt == first:
                break
            if nxt not in unseen or nxt in loop:
                raise ValueError('non-simple section topology')
            loop.append(nxt); prev, cur = cur, nxt
        unseen.difference_update(loop)
        loops.append(np.asarray([points[i] for i in loop]))
    return loops


def section_summary(loop):
    p = np.asarray(loop, dtype=float)
    return dict(perimeter_m=float(np.linalg.norm(np.roll(p, -1, axis=0)-p, axis=1).sum()),
                minimum_m=p.min(0).tolist(), maximum_m=p.max(0).tolist(), points=len(p))


def validate_panel_mesh(rest, placed, faces, boundary_chains):
    """Audit un-welded material triangles and every declared boundary segment."""
    r, p, original_faces = np.asarray(rest, float), np.asarray(placed, float), np.asarray(faces)
    if original_faces.dtype.kind not in ('i','u'):
        raise ValueError('integer triangle indices required')
    f = original_faces.astype(int)
    if (r.ndim != 2 or r.shape[1] != 2 or p.shape != (len(r), 3)
            or f.ndim != 2 or f.shape[1] != 3 or not len(f)
            or not np.isfinite(r).all() or not np.isfinite(p).all()
            or f.min() < 0 or f.max() >= len(r)):
        raise ValueError('invalid finite panel mesh')
    area2 = np.cross(r[f[:, 1]]-r[f[:, 0]], r[f[:, 2]]-r[f[:, 0]])
    a3 = np.linalg.norm(np.cross(p[f[:, 1]]-p[f[:, 0]], p[f[:, 2]]-p[f[:, 0]]), axis=1)
    if (np.any(abs(area2) <= 1e-14) or np.any(a3 <= 1e-14)
            or not (np.all(area2 > 0) or np.all(area2 < 0))):
        raise ValueError('degenerate or inconsistently oriented material triangles')
    counts = {}
    for tri in f:
        for a, b in zip(tri, np.roll(tri, -1)):
            edge = tuple(sorted((int(a), int(b))))
            counts[edge] = counts.get(edge, 0)+1
    actual = {edge for edge, n in counts.items() if n == 1}
    declared = []
    for chain in boundary_chains:
        if len(chain) < 2 or len(set(chain)) != len(chain):
            raise ValueError('invalid boundary chain')
        declared.extend(tuple(sorted((a, b))) for a, b in zip(chain[:-1], chain[1:]))
    if len(set(declared)) != len(declared) or set(declared) != actual or max(counts.values()) > 2:
        raise ValueError('triangulation changed the declared boundary')
    if len(np.unique(f)) != len(r) or len(r)-len(counts)+len(f) != 1:
        raise ValueError('panel is not a fully used triangulated disk')
    neighbors = {i:set() for i in range(len(r))}
    for a,b in counts:
        neighbors[a].add(b); neighbors[b].add(a)
    seen = {0}; pending = [0]
    while pending:
        for nxt in neighbors[pending.pop()]-seen:
            seen.add(nxt); pending.append(nxt)
    if len(seen) != len(r): raise ValueError('disconnected panel mesh')
    edges = np.asarray(list(counts))
    lens = np.linalg.norm(r[edges[:, 0]]-r[edges[:, 1]], axis=1)
    physical = np.linalg.norm(p[edges[:, 0]]-p[edges[:, 1]], axis=1)
    if not np.allclose(lens, physical, atol=1e-10, rtol=1e-8):
        raise ValueError('initial panel placement must preserve material lengths')
    return dict(vertices=len(r), triangles=len(f), material_area_m2=float(abs(area2).sum()/2),
                edge_length_min_m=float(lens.min()), edge_length_median_m=float(np.median(lens)),
                edge_length_max_m=float(lens.max()))


def paired_stitches(chain_a, chain_b, allow_shared_endpoints=False):
    """CIPC endpoint-to-edge constraints from an explicit ordered seam.

    Equal counts come from GarmentCode's shared seam discretization. Repeated
    corner constraints across different seams are retained with their identity;
    do not weld nearby but unrelated cloth vertices.
    """
    shared=set(chain_a)&set(chain_b)
    permitted={chain_a[i] for i in (0,-1) if chain_a and chain_b and chain_a[i]==chain_b[i]}
    if (len(chain_a) != len(chain_b) or len(chain_a) < 2 or
            len(set(chain_a))!=len(chain_a) or len(set(chain_b))!=len(chain_b) or
            (shared and (not allow_shared_endpoints or shared!=permitted))):
        raise ValueError('distinct matched seam chains required')
    rows = []
    for i, a in enumerate(chain_a):
        # A dart apex already is the SAME material vertex. No self-constraint
        # and no weld is needed; all distinct seam pairs remain constrained.
        if a==chain_b[i]:continue
        j = min(i, len(chain_b)-2)
        rows.append([a, chain_b[j], chain_b[j+1], float(i-j)])
    if not rows:raise ValueError('seam has no distinct vertices to constrain')
    return rows


def sewn_vertex_classes(positions, stitches, closure_tolerance_m):
    """Logical adjacency ONLY from explicit, sufficiently closed endpoint seams.

    Fractional point-to-edge seams need a richer topology contract and are not
    merged. Geometric proximity without a declared stitch never joins vertices.
    This classifies adjacency; it is not a physical vertex weld.
    """
    p=np.asarray(positions,float);parent=list(range(len(p)));unsupported=0
    def find(a):
        while parent[a]!=a:parent[a]=parent[parent[a]];a=parent[a]
        return a
    if not np.isfinite(closure_tolerance_m) or closure_tolerance_m<0:raise ValueError('finite closure tolerance required')
    for ids,t in stitches:
        a,b,c=ids
        if any(type(i) is not int or not 0<=i<len(p) for i in ids) or not np.isfinite(t) or not 0<=t<=1:
            raise ValueError('invalid explicit seam')
        if t not in (0,1):unsupported+=1;continue
        target=b if t==0 else c
        if np.linalg.norm(p[a]-p[target])<=closure_tolerance_m:
            parent[find(a)]=find(target)
    return [find(i) for i in range(len(p))],unsupported
