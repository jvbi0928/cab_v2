"""Small, versioned numerical predicate registry. No candidate text is evidence."""
import math

from ..contracts.scene_package import convert, number


class EvidenceUnavailable(ValueError):
    def __init__(self, message, code="evidence_unavailable"):
        super().__init__(message)
        self.code = code


class PredicateUnsupported(ValueError):
    pass


def _card(family, kind, parameters, measurement, boundary):
    return {"version": "1.0", "family": family, "kind": kind,
            "parameters": parameters, "measurement": measurement, "boundary": boundary,
            "identity": "harness-validated runtime object IDs, including explicit component IDs",
            "sampling": "frozen phase bounds, time tolerance and maximum sample gap",
            "units": "explicit convertible observation units; no inferred up axis",
            "tolerance_source": "frozen check source_refs and parameter provenance",
            "unknown": "missing identity, observation, window, sampling or bounded-error basis",
            "unsupported": "unregistered representation, quantity, units or predicate version",
            "error": "malformed/nonfinite/contradictory raw data or parser exception",
            "tests": "tests/test_scene_package_pipeline.py (synthetic, not solver validation)"}


PREDICATES = {
    'geometry.parametric_surface': _card('spatial','vertex_positions',['references','tolerance','unit'],'registered parameterized template and native geometry/topology fidelity','template conformance, not independent garment design truth; no candidate-derived oracle'),
    'boundary.surface_fixed': _card('boundary','constraint_dofs',['references','boxes','geometry_tolerance','stationary_tolerance','unit'],'initial-world support selection versus actual native DOFs and drift','compact surface reference; selection fixed in material identity throughout time'),
    'boundary.rectangular_fixed': _card('boundary','constraint_dofs',['references','regions','geometry_tolerance','stationary_tolerance','unit'],'geometrically declared partial grid pins versus all actual DOFs, targets and sampled drift','compact material regions; exact missing/extra DOFs; initial geometry independently checked'),
    "physics.mesh_mass": _card("physics", "effective_parameter", ["representation", "density", "thickness", "relative_tolerance", "absolute_tolerance_kg"], "native rest geometry times declared density/thickness versus native nodal mass", "initial state only; independent original geometry checks remain mandatory"),
    "object.scene_inventory": _card("objects", "object_state", ["count"], "complete native component inventory including unmapped objects", "never infer closed-world completeness from role mappings"),
    "geometry.solid_sphere": _card("spatial", "vertex_positions", ["radius", "subdivisions", "centers", "tolerance", "unit"], "native tetrahedra, boundary radius, interior containment and complete counts", "instantaneous volume shape; mesh validity is separate"),
    "execution.stage_policy": _card("execution", "execution_state", [], "native completed-step clock, full integration-state restart identity and stage-local exports", "only explicitly sourced obligations; partial-state hash cannot certify restart"),
    "evidence.effective_quantities": _card("evidence", None, ["quantities"], "required canonical effective quantities over their declared observation windows", "initial velocity at phase initial state; other quantities throughout the sampled window"),
    "physics.vector_parameter": _card("physics", "effective_vector", ["parameter", "expected", "tolerance", "unit", "frame"], "every component of a runtime-effective vector using complete native extrema", "initial velocity only at each phase initial state; gravity over the full sampled window; never observed acceleration"),
    "geometry.rectangular_grid": _card("spatial", "vertex_positions", ["references", "tolerance", "unit"], "every stable material vertex and cell connectivity against compact frozen grid dimensions and basis", "instantaneous full geometry; row-major v then u numbering; explicit per-cell diagonal policy"),
    "geometry.analytic_surface": _card("spatial", "vertex_positions", ["shape", "center", "rotation", "size", "radius", "vertex_count", "tolerance", "unit"], "loaded vertices against an independent analytic surface and local extents", "vertex count, surface residual and extent errors; mesh quality is checked separately"),
    "geometry.reference_shape": _card("spatial", "vertex_positions", ["references", "tolerance", "unit"], "complete indexed loaded geometry and connectivity against a frozen independent reference", "all material vertices within tolerance; topology agrees; instantaneous only"),
    "spatial.ordered_stack": _card("spatial", "bounds", ["order", "axis", "sign", "minimum", "maximum", "unit"], "adjacent signed gaps in frozen semantic order, never height-sorted", "every adjacent pair within inclusive bounds"),
    "boundary.component_selection": _card("boundary", "constraint", ["selection", "constraint_type"], "actual constraints versus full runtime component membership", "all or none of the component; complete inventory required"),
    "boundary.component_stationary": _card("boundary", "vertex_positions", ["tolerance", "unit"], "maximum drift of every actual component vertex", "stable complete membership throughout the sampled window"),
    "spatial.landmark_frame": _card("spatial", "vertex_positions", ["edges", "directions", "length_minima", "length_maxima", "angle_tolerance_deg", "unit"], "two ordered material edges establish lengths and orientation", "angle and length bounds; no symmetric PCA frame inference"),
    "physics.parameter_range": _card("physics", "effective_parameter", ["parameter", "minimum", "maximum", "unit"], "actual effective runtime parameter, not requested config", "inclusive bounds on source-bound runtime quantity"),
    "physics.collision_policy": _card("physics", "effective_parameter", ["enabled", "required_scope"], "actual per-scope collision capability flags, not contact occurrence or a global configuration switch", "exact enabled state for each required scope throughout the sampled window; unlisted scopes unconstrained"),
    "object.inventory": _card("objects", "object_state", [], "count observed runtime identities; verify mode and allowed representation", "exact count and allowed membership"),
    "spatial.transverse_alignment": _card("spatial", "position", ["axis", "center_definition", "tolerance", "unit"], "maximum initial center separation projected perpendicular to specified up axis", "distance <= tolerance; uncertainty straddling boundary is unavailable"),
    "spatial.order_gap": _card("spatial", "bounds", ["axis", "sign", "minimum", "maximum", "unit"], "signed lower surface of upper object minus upper surface of lower object", "minimum <= gap <= maximum"),
    "boundary.selection": _card("boundary", "constraint", ["vertex_ids", "constraint_type"], "actual selected stable vertex IDs and type", "exact set equality; no field-presence shortcut"),
    "boundary.stationary": _card("boundary", "vertex_positions", ["vertex_ids", "tolerance", "unit"], "maximum tracked-vertex displacement from phase start", "all specified vertices <= tolerance over sampled window"),
    "motion.mode": _card("motion", "object_state", [], "actual runtime mode and representation versus role definition", "prescribed and free_dynamics are never implicit equivalents"),
    "motion.displacement": _card("motion", "position", ["axis", "sign", "minimum", "maximum", "unit", "reduction", "center_definition"], "signed net displacement or maximum excursion within one frozen phase", "inclusive bounds, only specified axis; full sampling required"),
    "interaction.contact_occurrence": _card("interaction", "contact", ["metric", "threshold", "scope"], "target-pair native contact metric at all required sample points", "some value > threshold; absence with complete samples FAIL, otherwise unavailable"),
    "interaction.contact_fraction": _card("interaction", "contact", ["metric", "threshold", "minimum_fraction", "scope"], "fraction of observed sample points above threshold for exact pair", "sampled fraction >= minimum_fraction; not continuous-time guarantee"),
    "evidence.coverage": _card("evidence", None, ["kind"], "object/time/maximum-gap coverage of specified evidence", "all requested subjects have complete frozen window"),
    "evidence.pair_coverage": _card("evidence", "contact", ["pairs", "metric"], "exact pair/time coverage including explicit zero observations", "missing pair is unresolved, zero contact is valid coverage"),
    "boundary.effective_dofs": _card("boundary", "constraint_dofs", ["expected", "allowed", "target_tolerance", "unit"], "required minus effective and effective minus allowed per object/node/axis/kind/target/time", "complete runtime inventory; no extra restrictions on free objects"),
    "geometry.mesh_validity": _card("measurement", "mesh_topology", ["representation", "unit"], "actual runtime topology plus synchronized complete node coordinates", "valid indices, nondegenerate oriented elements, volume representation and surface consistency"),
    "numerical.finite_state": _card("measurement", "numerical_state", ["fields"], "finite values in explicitly declared native exporter fields", "a source-bound nonfinite witness fails; PASS requires full sampled coverage; parser errors remain TOOL_ERROR"),
    "metric.range": _card("measurement", "metric", ["metric", "minimum", "maximum", "unit"], "registered numerical simulation-quality quantity", "inclusive bounds; failure is not automatically a mapping repair"),
}

# Evidence dependencies belong to the registered predicate, not to individual
# scene authors guessing what its implementation happens to read.
for _name,_kinds in {
    'geometry.parametric_surface':['vertex_positions','mesh_topology'],
    'boundary.surface_fixed':['constraint_dofs','vertex_positions'],
    'boundary.rectangular_fixed':['constraint_dofs','vertex_positions'],
    'boundary.component_selection':['constraint','vertex_positions'],
    'geometry.rectangular_grid':['vertex_positions','mesh_topology'],
    'geometry.reference_shape':['vertex_positions','mesh_topology'],
    'geometry.mesh_validity':['vertex_positions','mesh_topology'],
    'geometry.solid_sphere':['vertex_positions','mesh_topology'],
    'physics.mesh_mass':['vertex_positions','mesh_topology','effective_parameter'],
}.items():
    PREDICATES[_name]['required_evidence_kinds']=_kinds

PREDICATES['geometry.rectangular_grid']['reference_contract'] = {
    'fields':['selector','size','segments','center','basis_u','basis_v','triangulation'],
    'selector':'{role: declared subject role, index: nonnegative component index}',
    'size':'two positive full lengths, in check unit',
    'segments':'two positive integer cell counts nu,nv; vertices=(nu+1)*(nv+1)',
    'center':'world 3-vector, in check unit',
    'basis_u':'world unit 3-vector for increasing column, perpendicular to basis_v',
    'basis_v':'world unit 3-vector for increasing row; vertex ID=row*(nu+1)+column',
    'triangulation':['forward','backward','either_per_cell'],
    'diagonal_convention':'forward connects lower-left to upper-right in index coordinates; backward connects the other corners; winding/mesh validity is a separate check',
    'boundary':'each reference is a frozen protocol declaration, never inferred from runtime observations'}

# New packages may select 1.1 explicitly. Retain 1.0's full-window semantics
# for frozen historical tasks; never silently upgrade their acceptance rule.
PREDICATES["interaction.contact_occurrence"].update(
    version="1.1", supported_versions=["1.0", "1.1"],
    measurement="native target-pair contact: 1.1 accepts a reliable in-window witness; 1.0 requires complete sampling",
    boundary="1.1: witness PASS; complete sampled absence FAIL; otherwise unavailable; first-event anchor needs prefix coverage",
    version_semantics={"1.0": "complete_window_required", "1.1": "existential_witness_with_separate_event_anchor"})
PREDICATES["interaction.contact_fraction"].update(
    version="1.1", supported_versions=["1.0", "1.1"],
    version_semantics={"1.0": "sample_count_fraction", "1.1": "physical_duration_bounds_previous_hold"},
    measurement="1.1 integrates declared previous-hold intervals in physical seconds, retaining uncertainty bounds")


def predicate_versions():
    return {key: card.get("supported_versions", [card["version"]]) for key,card in PREDICATES.items()}


def validate_check(check):
    card = PREDICATES.get(check.get("predicate_id"))
    if not card or check.get("predicate_version") not in card.get("supported_versions", [card["version"]]):
        raise PredicateUnsupported("predicate/version unavailable")
    params = check.get("parameters", {})
    missing = set(card["parameters"]) - set(params)
    if missing:
        raise ValueError("{} missing predicate parameters: {}".format(check["check_id"], sorted(missing)))
    if check['predicate_id'] in ('geometry.parametric_surface','boundary.surface_fixed'):
        from .parametric_surface import validate_parameters
        validate_parameters(params,check['subjects'],check['predicate_id']=='boundary.surface_fixed')
    if check['predicate_id']=='boundary.rectangular_fixed':
        from .rectangular_fixed import validate_parameters
        validate_parameters(params,check['subjects'])
    if check['predicate_id']=='physics.mesh_mass':
        from .mesh_mass import validate_parameters
        validate_parameters(params)
    if check['predicate_id']=='geometry.solid_sphere':
        from .solid_sphere import validate_parameters
        validate_parameters(params)
    if check['predicate_id']=='object.scene_inventory':
        if set(params)!={'count'} or type(params['count']) is not int or params['count']<1:
            raise ValueError('explicit positive complete scene count required')
    if check['predicate_id'] == 'geometry.analytic_surface':
        from .analytic_surface import validate_parameters
        validate_parameters(params)
    if check['predicate_id'] == 'geometry.rectangular_grid':
        from .rectangular_grid import validate_parameters
        validate_parameters(params, check['subjects'])
    if check["predicate_id"] == "interaction.contact_fraction" and check["predicate_version"] == "1.1":
        if params.get("interpolation") != "previous":
            raise ValueError("duration fraction requires explicit previous-hold interpolation")
    if check["predicate_id"] == "boundary.effective_dofs":
        from .temporal_checks import validate_dof_parameters
        validate_dof_parameters(params, check["subjects"])
    if check['predicate_id']=='physics.collision_policy':
        from .collision_policy import validate_parameters
        validate_parameters(params)
    if check['predicate_id']=='physics.vector_parameter':
        from .vector_parameters import validate_parameters
        validate_parameters(params)
    if check['predicate_id']=='execution.stage_policy':
        from .execution_state import validate_parameters
        validate_parameters(params)
    if check['predicate_id']=='evidence.effective_quantities':
        from .effective_quantities import validate_parameters, required_kinds
        validate_parameters(params)
        if 'evidence_requirements' in check and not required_kinds(params).issubset(check['evidence_requirements']):
            raise ValueError('effective quantities require all corresponding vector/scalar evidence kinds')
    if check["predicate_id"] == "numerical.finite_state":
        fields = params["fields"]
        if (not isinstance(fields, list) or not fields or any(not isinstance(k, str) or not k for k in fields)
                or len(set(fields)) != len(fields)):
            raise ValueError("explicit distinct numeric fields required")
    if check["predicate_id"] == "geometry.mesh_validity" and params["representation"] not in ("shell", "rigid_surface", "kinematic_surface", "tet"):
        raise PredicateUnsupported("unregistered mesh representation")
    if check["predicate_id"] == "geometry.reference_shape":
        refs = params["references"]
        if not isinstance(refs, list) or not refs:
            raise ValueError("nonempty independent geometry references required")
        for ref in refs:
            if set(ref) != {"selector", "vertices", "faces", "tets"}:
                raise ValueError("explicit reference geometry and selector required")
            selector = ref["selector"]
            if (set(selector) != {"role", "index"} or selector["role"] not in check["subjects"] or
                    type(selector["index"]) is not int or selector["index"] < 0):
                raise ValueError("invalid reference selector")
            from ..asset_formats import inspect_mesh
            inspect_mesh(ref, "tet" if ref["tets"] else "shell")
    if "selection" in params and params["selection"] not in ("all", "none"):
        raise ValueError("component selection must be all or none")
    if "order" in params and (not isinstance(params["order"], list) or len(params["order"]) < 2):
        raise ValueError("explicit ordered list of at least two components required")
    if "pairs" in params and (not isinstance(params["pairs"], list) or not params["pairs"] or
                              any(not isinstance(pair, list) or len(pair) != 2 for pair in params["pairs"])):
        raise ValueError("explicit nonempty contact pairs required")
    selectors = params.get("order", []) + [s for pair in params.get("pairs", []) for s in pair]
    for selector in selectors:
        if (not isinstance(selector, dict) or set(selector) != {"role", "index"} or
                selector["role"] not in check["subjects"] or type(selector["index"]) is not int or selector["index"] < 0):
            raise ValueError("selectors must refer to declared check subjects and nonnegative indices")
    if check["predicate_id"] == "spatial.landmark_frame":
        if any(len(params[k]) != 2 for k in ("edges", "directions", "length_minima", "length_maxima")):
            raise ValueError("exactly two material edges, directions and length ranges required")
        if any(len(e) != 2 or e[0] == e[1] or any(type(v) is not int or v < 0 for v in e) for e in params["edges"]):
            raise ValueError("two distinct endpoints per landmark edge required")
        for direction in params["directions"]:
            if len(direction) != 3 or sum(number(v)**2 for v in direction) <= 0:
                raise ValueError("nonzero 3D reference direction required")
        if not 0 <= number(params["angle_tolerance_deg"]) <= 180:
            raise ValueError("angle tolerance outside [0,180]")
        if any(number(lo) <= 0 or number(hi) < lo for lo,hi in zip(params["length_minima"], params["length_maxima"])):
            raise ValueError("positive ordered length ranges required")
    if "axis" in params and params["axis"] not in ("x", "y", "z"):
        raise ValueError("axis must be explicit x/y/z")
    if "sign" in params and params["sign"] not in (-1, 1):
        raise ValueError("axis sign must be -1 or 1")
    for key in ("minimum", "maximum", "tolerance", "threshold", "minimum_fraction"):
        if key in params:
            number(params[key])
    if "minimum" in params and params["minimum"] > params["maximum"]:
        raise ValueError("inverted comparison range")
    if params.get("tolerance", 0) < 0:
        raise ValueError("negative tolerance")
    if "scope" in params and params["scope"] != "sampled":
        raise PredicateUnsupported("only explicitly sampled contact semantics are registered")
    if "minimum_fraction" in params and not 0 <= params["minimum_fraction"] <= 1:
        raise ValueError("fraction outside [0, 1]")
    if "reduction" in params and params["reduction"] not in ("net", "excursion"):
        raise PredicateUnsupported("unsupported displacement reduction")
    if "center_definition" in params and params["center_definition"] not in ("centroid", "bbox_center", "tracked_point", "center_of_mass"):
        raise PredicateUnsupported("unsupported center definition")


def _window_samples(observations, kind, subjects, phase, metric=None):
    matches = [o for o in observations if o["kind"] == kind and o["subjects"] == subjects
               and (metric is None or o.get("metric") == metric)]
    start, end, tolerance = phase["start"], phase["end"], phase["time_tolerance"]
    samples = sorted((o for o in matches if start - tolerance <= o["time"] <= end + tolerance), key=lambda o: o["time"])
    times = [o["time"] for o in samples]
    if len(times) != len(set(times)):
        raise ValueError("duplicate/ambiguous samples for same object/time")
    return samples


def _require_coverage(samples, phase):
    if not samples or samples[0]["time"] > phase["start"] + phase["time_tolerance"] or samples[-1]["time"] < phase["end"] - phase["time_tolerance"]:
        raise EvidenceUnavailable("required observation window not fully covered", "incomplete_window")
    if any(b["time"] - a["time"] > phase["max_sample_gap"] + phase["time_tolerance"] for a,b in zip(samples, samples[1:])):
        raise EvidenceUnavailable("sample gap exceeds frozen observation plan", "sample_gap")


def _samples(observations, kind, subjects, phase, metric=None):
    if not any(o["kind"] == kind and o["subjects"] == subjects and (metric is None or o.get("metric") == metric) for o in observations):
        raise EvidenceUnavailable("no {} observations for exact subjects {}".format(kind, subjects), "missing_observation")
    samples = _window_samples(observations, kind, subjects, phase, metric)
    _require_coverage(samples, phase)
    return samples


def _vector(row, unit, center=None):
    if center and row.get("center_definition") != center:
        raise EvidenceUnavailable("observed center definition does not match protocol")
    value = row["value"]
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("three-component world vector required")
    return [convert(number(v), row["unit"], unit) for v in value]


def _error(row, unit):
    error = row.get("error_bound", 0)
    if number(error) < 0:
        raise ValueError("negative uncertainty")
    if error and not row.get("error_source_ref"):
        raise EvidenceUnavailable("observation uncertainty lacks a source")
    return convert(error, row["unit"], unit)


def _range(value, lower, upper, uncertainty=0):
    if value - uncertainty >= lower and value + uncertainty <= upper:
        return "PASS"
    if value + uncertainty < lower or value - uncertainty > upper:
        return "FAIL"
    return "UNAVAILABLE"


def _distance_limit(value, upper, uncertainty):
    # Distances/drift cannot be negative: uncertainty around a measured zero
    # does not make an otherwise well-resolved upper-bound test undecidable.
    if value + uncertainty <= upper:
        return "PASS"
    if max(0, value - uncertainty) > upper:
        return "FAIL"
    return "UNAVAILABLE"


def evaluate_predicate(check, observations, bindings, roles, phase):
    validate_check(check)
    predicate, p = check["predicate_id"], check["parameters"]
    kind = PREDICATES[predicate]["kind"]
    groups = [bindings[role]["object_ids"] for role in check["subjects"]]
    used = []

    def samples(evidence_kind, ids, metric=None):
        result = _samples(observations, evidence_kind, ids, phase, metric)
        used.extend(result)
        return result

    if predicate in ('geometry.parametric_surface','boundary.surface_fixed'):
        from .parametric_surface import evaluate
        status,observed=evaluate(p,groups,bindings,samples,phase,predicate=='boundary.surface_fixed')
    elif predicate == 'boundary.rectangular_fixed':
        from .rectangular_fixed import evaluate
        status,observed=evaluate(p,groups,bindings,samples,phase)
    elif predicate == 'physics.mesh_mass':
        from .mesh_mass import evaluate
        status,observed=evaluate(p,groups,samples,phase)
    elif predicate == 'object.scene_inventory':
        observed=[]; statuses=[]
        expected=[oid for ids in groups for oid in ids]
        if len(set(expected))!=len(expected): raise ValueError('duplicate role ownership')
        for oid in expected:
            for row in samples('object_state',[oid]):
                inventory=row.get('scene_inventory')
                if not isinstance(inventory,dict) or inventory.get('complete') is not True:
                    raise EvidenceUnavailable('complete native scene inventory unavailable; role counts alone are insufficient')
                actual=inventory['object_ids']
                if not isinstance(actual,list) or len(set(actual))!=len(actual):
                    raise ValueError('malformed complete native inventory')
                statuses.append(len(actual)==p['count'] and set(actual)==set(expected))
                observed.append(dict(time=row['time'],object_ids=actual))
        status='PASS' if all(statuses) else 'FAIL'
    elif predicate == 'geometry.solid_sphere':
        from .solid_sphere import evaluate
        status,observed=evaluate(p,groups,samples,phase)
    elif predicate == 'execution.stage_policy':
        from .execution_state import evaluate
        return evaluate(check,groups,observations,phase)
    elif predicate == 'evidence.effective_quantities':
        from .effective_quantities import evaluate
        return evaluate(p,groups,observations,phase)
    elif predicate == 'physics.vector_parameter':
        from .vector_parameters import evaluate
        return evaluate(p,groups,observations,phase)
    elif predicate == 'physics.collision_policy':
        from .collision_policy import evaluate
        status, observed = evaluate(p, groups, samples)
    elif predicate == 'geometry.rectangular_grid':
        from .rectangular_grid import evaluate
        status, observed = evaluate(p, groups, bindings, samples, phase)
    elif predicate == 'geometry.analytic_surface':
        from .analytic_surface import evaluate
        status, observed = evaluate(p, groups, samples, phase)
    elif predicate == "geometry.reference_shape":
        from .geometry_checks import evaluate_reference_shape
        status, observed = evaluate_reference_shape(p, groups, bindings, samples, phase)
    elif predicate in ("spatial.ordered_stack", "spatial.landmark_frame", "boundary.component_selection", "boundary.component_stationary", "physics.parameter_range"):
        from .geometry_checks import evaluate_geometry
        status, observed = evaluate_geometry(predicate, p, groups, bindings, samples, phase)
    elif predicate in ("object.inventory", "motion.mode"):
        observed = []
        statuses = []
        for role_name, ids in zip(check["subjects"], groups):
            role = roles[role_name]
            statuses.append(len(set(ids)) == role["count"])
            for oid in ids:
                rows = samples("object_state", [oid])
                for row in rows:
                    state = row["value"]
                    observed.append({"object_id": oid, "state": state})
                    statuses.append(state.get("present") is True and state.get("mode") == role["mode"]
                                    and state.get("representation") in role["representations"])
        status = "PASS" if all(statuses) else "FAIL"
    elif predicate == "spatial.transverse_alignment":
        axis = "xyz".index(p["axis"])
        points = []
        errors = []
        for ids in groups:
            for oid in ids:
                row = samples(kind, [oid])[0]
                points.append(_vector(row, p["unit"], p["center_definition"]))
                errors.append(_error(row, p["unit"]))
        if len(points) < 2:
            raise ValueError("alignment needs at least two identified objects")
        distances = [math.sqrt(sum((a[k] - b[k]) ** 2 for k in range(3) if k != axis))
                     for i, a in enumerate(points) for b in points[i + 1:]]
        value = max(distances)
        status = _distance_limit(value, p["tolerance"], 2 * max(errors))
        observed = {"max_transverse_distance": value, "unit": p["unit"], "center_definition": p["center_definition"]}
    elif predicate == "spatial.order_gap":
        if len(groups) != 2 or any(len(g) != 1 for g in groups):
            raise PredicateUnsupported("order_gap requires one lower and one upper bound subject")
        axis = "xyz".index(p["axis"])
        lower, upper = [samples(kind, g)[0] for g in groups]
        lo, hi = lower["value"], upper["value"]
        if p["sign"] == 1:
            value = convert(hi["min"][axis], upper["unit"], p["unit"]) - convert(lo["max"][axis], lower["unit"], p["unit"])
        else:
            value = convert(lo["min"][axis], lower["unit"], p["unit"]) - convert(hi["max"][axis], upper["unit"], p["unit"])
        status = _range(value, p["minimum"], p["maximum"], _error(lower, p["unit"]) + _error(upper, p["unit"]))
        observed = {"signed_gap": value, "unit": p["unit"]}
    elif predicate == "boundary.selection":
        observed, statuses = [], []
        for ids in groups:
            for oid in ids:
                for row in samples(kind, [oid]):
                    value = row["value"]
                    observed.append(value)
                    statuses.append(set(value["vertex_ids"]) == set(p["vertex_ids"])
                                    and value["constraint_type"] == p["constraint_type"])
        status = "PASS" if all(statuses) else "FAIL"
    elif predicate == "boundary.stationary":
        values, uncertainty = [], 0
        for ids in groups:
            for oid in ids:
                rows = samples(kind, [oid])
                for vid in p["vertex_ids"]:
                    key = str(vid)
                    if any(key not in row["value"] for row in rows):
                        raise EvidenceUnavailable("tracked vertex identity missing")
                    first = [_vector(dict(row, value=row["value"][key]), p["unit"]) for row in rows]
                    values.extend(math.sqrt(sum((v[k] - first[0][k]) ** 2 for k in range(3))) for v in first)
                    uncertainty = max(uncertainty, 2 * max(_error(row, p["unit"]) for row in rows))
        value = max(values)
        status, observed = _distance_limit(value, p["tolerance"], uncertainty), {"maximum_vertex_drift": value, "unit": p["unit"]}
    elif predicate == "motion.displacement":
        axis = "xyz".index(p["axis"])
        values, statuses = [], []
        for ids in groups:
            for oid in ids:
                rows = samples(kind, [oid])
                positions = [_vector(row, p["unit"], p["center_definition"])[axis] for row in rows]
                displacements = [p["sign"] * (v - positions[0]) for v in positions]
                value = displacements[-1] if p["reduction"] == "net" else max(displacements)
                uncertainty = 2 * max(_error(row, p["unit"]) for row in rows)
                statuses.append(_range(value, p["minimum"], p["maximum"], uncertainty))
                values.append({"object_id": oid, "displacement": value})
        status = "FAIL" if "FAIL" in statuses else "UNAVAILABLE" if "UNAVAILABLE" in statuses else "PASS"
        observed = {"values": values, "axis": p["axis"], "sign": p["sign"], "unit": p["unit"]}
    elif predicate == "interaction.contact_occurrence" and check["predicate_version"] == "1.1":
        from .contact_checks import evaluate_occurrence
        status, observed, evidence = evaluate_occurrence(p, groups, bindings, observations, phase)
        used.extend(evidence)
    elif predicate == "geometry.mesh_validity":
        from .geometry_checks import evaluate_runtime_mesh
        status, observed = evaluate_runtime_mesh(p, groups, samples)
    elif predicate == "numerical.finite_state":
        from .temporal_checks import evaluate_finiteness
        status, observed, evidence = evaluate_finiteness(p, groups, observations, phase)
        used.extend(evidence)
    elif (predicate == "evidence.pair_coverage" or predicate == "boundary.effective_dofs" or
          predicate == "interaction.contact_fraction" and check["predicate_version"] == "1.1"):
        from .temporal_checks import evaluate_temporal
        status, observed, evidence = evaluate_temporal(predicate, p, groups, bindings, observations, phase)
        used.extend(evidence)
    elif predicate.startswith("interaction.contact_"):
        if "pairs" in p:
            from .geometry_checks import selector_ids
            pairs = [(selector_ids(pair[0], bindings)[0], selector_ids(pair[1], bindings)[0]) for pair in p["pairs"]]
            if any(a == b for a,b in pairs) or len({tuple(sorted(pair)) for pair in pairs}) != len(pairs):
                raise ValueError("distinct nonduplicate contact pairs required")
        elif len(groups) != 2:
            raise ValueError("contact needs two role groups")
        else:
            pairs = [(a,b) for a in groups[0] for b in groups[1]]
        results, statuses = [], []
        for a, b in pairs:
            rows = samples(kind, sorted([a, b]), p["metric"])
            if any(row["unit"] != "1" or row.get("basis") != "native_pair_metric" for row in rows):
                raise PredicateUnsupported("requires dimensionless native target-pair metric, not global/bbox proxy")
            positives = [number(row["value"]) > p["threshold"] for row in rows]
            fraction = sum(positives) / float(len(positives))
            satisfied = any(positives) if predicate.endswith("occurrence") else fraction >= p["minimum_fraction"]
            statuses.append(satisfied)
            results.append({"pair": [a, b], "sampled_positive_fraction": fraction,
                            "event_time": next((row["time"] for row, positive in zip(rows, positives) if positive), None)})
        status, observed = ("PASS" if all(statuses) else "FAIL"), results
    elif predicate == "evidence.coverage":
        for ids in groups:
            for oid in ids:
                samples(p["kind"], [oid])
        status, observed = "PASS", {"sample_count": len(used), "window": [phase["start"], phase["end"]]}
    elif predicate == "metric.range":
        values = [convert(number(row["value"]), row["unit"], p["unit"])
                  for ids in groups for oid in ids for row in samples(kind, [oid], p["metric"])]
        status = "PASS" if all(p["minimum"] <= v <= p["maximum"] for v in values) else "FAIL"
        observed = {"values": values, "unit": p["unit"], "failure_domain": "simulation_performance"}
    else:
        raise PredicateUnsupported(predicate)
    return status, observed, used
