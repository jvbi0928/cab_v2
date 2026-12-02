"""Reusable geometry/selection checks over identified runtime vertices.

No solver names, task dimensions or acceptance tolerances are baked in.
"""
import math

from ..contracts.scene_package import convert, number


def selector_ids(selector, bindings):
    if not isinstance(selector, dict) or set(selector) != {"role", "index"}:
        raise ValueError("selector requires exactly role and index")
    index = selector["index"]
    ids = bindings.get(selector["role"], {}).get("object_ids", [])
    if type(index) is not int or index < 0 or index >= len(ids):
        raise ValueError("selector index outside the bound role")
    return [ids[index]]


def combine(statuses):
    if not statuses:
        raise ValueError("empty comparison is not a passing check")
    return "FAIL" if "FAIL" in statuses else "UNAVAILABLE" if "UNAVAILABLE" in statuses else "PASS"


def evaluate_reference_shape(p, groups, bindings, samples, phase):
    """Frozen task reference, never populated from the candidate after loading.

    Requires stable component-local material numbering and complete topology.
    This tests initial placement/shape, not dynamic similarity or material truth.
    """
    from .predicates import EvidenceUnavailable, _vector, _error, _distance_limit
    if phase["start"] != phase["end"]:
        raise ValueError("reference shape is an instantaneous loaded-state check")
    expected_ids = [oid for group in groups for oid in group]
    ids = [selector_ids(ref["selector"], bindings)[0] for ref in p["references"]]
    if len(set(ids)) != len(ids) or set(ids) != set(expected_ids):
        raise ValueError("reference shapes must cover all subjects exactly once")
    results, statuses = [], []
    for oid, ref in zip(ids, p["references"]):
        row = samples("vertex_positions", [oid])[0]
        topology = samples("mesh_topology", [oid])[0]
        if (row.get("component_complete") is not True or topology["value"].get("complete") is not True or
                row.get("vertex_identity") != "stable_material_vertex_ids" or not row.get("identity_source_ref")):
            raise EvidenceUnavailable("complete stable material geometry required")
        points = row["value"]
        counts_match = set(points) == {str(i) for i in range(len(ref["vertices"]))}
        def cells_equal(key):
            actual, expected = topology["value"][key], ref[key]
            return sorted(tuple(sorted(cell)) for cell in actual) == sorted(tuple(sorted(cell)) for cell in expected)
        topology_match = cells_equal("faces") and cells_equal("tets")
        displacement = None
        status = "FAIL"
        if counts_match:
            displacement = max(math.sqrt(sum((a-b)**2 for a,b in zip(
                _vector(dict(row, value=points[str(i)]), p["unit"]), target))) for i,target in enumerate(ref["vertices"]))
            status = _distance_limit(displacement, p["tolerance"], _error(row, p["unit"])) if topology_match else "FAIL"
        statuses.append(status)
        results.append({"object_id": oid, "vertex_count_matches": counts_match, "topology_matches": topology_match,
                        "maximum_material_vertex_error": displacement, "unit": p["unit"]})
    return combine(statuses), results


def evaluate_geometry(predicate, p, groups, bindings, samples, phase):
    from .predicates import EvidenceUnavailable, _vector, _error, _range, _distance_limit
    observed, statuses = [], []
    if predicate == "spatial.ordered_stack":
        if phase["start"] != phase["end"]:
            raise ValueError("ordered_stack is an instantaneous geometry check")
        selected = [selector_ids(s, bindings) for s in p["order"]]
        if len(selected) < 2 or len({s[0] for s in selected}) != len(selected):
            raise ValueError("ordered stack needs distinct explicit layer identities")
        axis = "xyz".index(p["axis"])
        rows = [samples("bounds", ids)[0] for ids in selected]
        for lower, upper in zip(rows, rows[1:]):
            if p["sign"] == 1:
                gap = convert(upper["value"]["min"][axis], upper["unit"], p["unit"]) - convert(lower["value"]["max"][axis], lower["unit"], p["unit"])
            else:
                gap = convert(lower["value"]["min"][axis], lower["unit"], p["unit"]) - convert(upper["value"]["max"][axis], upper["unit"], p["unit"])
            statuses.append(_range(gap, p["minimum"], p["maximum"], _error(lower, p["unit"]) + _error(upper, p["unit"])))
            observed.append({"lower": lower["subjects"][0], "upper": upper["subjects"][0], "signed_gap": gap})
    elif predicate in ("boundary.component_selection", "boundary.component_stationary"):
        for ids in groups:
            for oid in ids:
                geometry = samples("vertex_positions", [oid])
                for row in geometry:
                    if row.get("component_complete") is not True:
                        raise EvidenceUnavailable("complete component vertex inventory required")
                first = geometry[0]["value"]
                if not first or any(set(r["value"]) != set(first) for r in geometry):
                    raise EvidenceUnavailable("component vertex membership changed or is empty")
                if predicate.endswith("selection"):
                    constraints = samples("constraint", [oid])
                    if [r["time"] for r in constraints] != [r["time"] for r in geometry]:
                        raise EvidenceUnavailable("constraint and geometry samples are not synchronized")
                    for row in constraints:
                        value = row["value"]
                        if value.get("complete") is not True:
                            raise EvidenceUnavailable("complete actual constraint set required")
                        selected = value["vertex_ids"]
                        if len(selected) != len(set(selected)):
                            raise ValueError("duplicate constraint IDs")
                        expected = set(first) if p["selection"] == "all" else set()
                        ok = {str(v) for v in selected} == expected and value["constraint_type"] == p["constraint_type"]
                        statuses.append("PASS" if ok else "FAIL")
                        observed.append({"object_id": oid, "time": row["time"], "selected": len(selected), "expected": len(expected)})
                else:
                    drift, error = 0., 0.
                    for row in geometry:
                        for vid, initial in first.items():
                            a = _vector(dict(geometry[0], value=initial), p["unit"])
                            b = _vector(dict(row, value=row["value"][vid]), p["unit"])
                            drift = max(drift, math.sqrt(sum((x-y)**2 for x, y in zip(a, b))))
                        error = max(error, _error(geometry[0], p["unit"]) + _error(row, p["unit"]))
                    statuses.append(_distance_limit(drift, p["tolerance"], error))
                    observed.append({"object_id": oid, "maximum_vertex_drift": drift, "unit": p["unit"]})
    elif predicate == "spatial.landmark_frame":
        if phase["start"] != phase["end"]:
            raise ValueError("landmark frame is an instantaneous loaded geometry check")
        # Stable component-local IDs identify the same material points across
        # loading. Ordered edge directions avoid PCA/symmetric-square ambiguity.
        for ids in groups:
            for oid in ids:
                row = samples("vertex_positions", [oid])[0]
                vertices = row["value"]
                vectors, lengths = [], []
                for edge in p["edges"]:
                    if any(str(vid) not in vertices for vid in edge):
                        raise EvidenceUnavailable("required material landmark missing")
                    a, b = [_vector(dict(row, value=vertices[str(v)]), p["unit"]) for v in edge]
                    vector = [y-x for x,y in zip(a,b)]
                    length = math.sqrt(sum(v*v for v in vector))
                    if length <= 2 * _error(row, p["unit"]):
                        raise EvidenceUnavailable("landmark edge is degenerate or unresolved")
                    lengths.append(length)
                    vectors.append([v/length for v in vector])
                cross = [vectors[0][1]*vectors[1][2]-vectors[0][2]*vectors[1][1],
                         vectors[0][2]*vectors[1][0]-vectors[0][0]*vectors[1][2],
                         vectors[0][0]*vectors[1][1]-vectors[0][1]*vectors[1][0]]
                if sum(v*v for v in cross) < 1e-20:
                    raise EvidenceUnavailable("landmarks do not determine a plane")
                for index, (vector, expected, length) in enumerate(zip(vectors, p["directions"], lengths)):
                    norm = math.sqrt(sum(number(v)**2 for v in expected))
                    angle = math.degrees(math.acos(max(-1., min(1., sum(a*b/norm for a,b in zip(vector, expected))))))
                    e = 2 * _error(row, p["unit"])
                    angular_error = math.degrees(math.asin(min(1., e / length)))
                    statuses.extend([_distance_limit(angle, p["angle_tolerance_deg"], angular_error),
                                     _range(length, p["length_minima"][index], p["length_maxima"][index], e)])
                observed.append({"object_id": oid, "edge_lengths": lengths, "directions": vectors,
                                 "basis": "ordered_material_landmarks_not_bbox_or_PCA"})
    elif predicate == "physics.parameter_range":
        for ids in groups:
            for oid in ids:
                for row in samples("effective_parameter", [oid], p["parameter"]):
                    if row.get("basis") != "runtime_effective":
                        raise EvidenceUnavailable("effective runtime value required, not config declaration")
                    from ..contracts.scalar_samples import scalar_bounds
                    bounds=[convert(v,row['unit'],p['unit']) for v in scalar_bounds(row['value'])]
                    statuses.extend(_range(v,p['minimum'],p['maximum'],_error(row,p['unit'])) for v in bounds)
                    observed.append({"object_id":oid,"time":row['time'],"value":bounds[0] if bounds[0]==bounds[1] else bounds,"unit":p['unit']})
    else:
        raise ValueError("unknown geometry predicate")
    return combine(statuses), observed
def evaluate_runtime_mesh(p, groups, samples):
    from ..asset_formats import inspect_mesh
    from .predicates import EvidenceUnavailable, _vector
    statuses, results = [], []
    for oid in [oid for group in groups for oid in group]:
        try:
            topologies = samples("mesh_topology", [oid])
            coordinates = {row["time"]:row for row in samples("vertex_positions", [oid])}
            for row in topologies:
                positions = coordinates.get(row["time"])
                if row["value"].get("complete") is not True or positions is None or positions.get("component_complete") is not True:
                    raise EvidenceUnavailable("synchronized complete runtime topology and node inventory required")
                points = positions["value"]
                if set(points) != {str(i) for i in range(len(points))}:
                    raise ValueError("ambiguous component-local vertex numbering")
                mesh = {"vertices": [_vector(dict(positions, value=points[str(i)]), p["unit"]) for i in range(len(points))],
                        "faces": row["value"]["faces"], "tets": row["value"]["tets"]}
                try:
                    metrics = inspect_mesh(mesh, p["representation"])
                    metrics.pop("surface_faces")
                    statuses.append("PASS")
                    results.append({"object_id": oid, "time": row["time"], "geometry": metrics, "status": "PASS"})
                except ValueError as exc:
                    # Well-parsed actual invalid geometry is a physical result,
                    # not a parser error and not automatic permission to repair.
                    statuses.append("FAIL")
                    results.append({"object_id": oid, "time": row["time"], "status": "FAIL", "reason": str(exc)})
        except EvidenceUnavailable as exc:
            statuses.append("UNAVAILABLE")
            results.append({"object_id": oid, "status": "UNAVAILABLE", "reason": str(exc)})
    return ("FAIL" if "FAIL" in statuses else "UNAVAILABLE" if "UNAVAILABLE" in statuses else "PASS"), results
