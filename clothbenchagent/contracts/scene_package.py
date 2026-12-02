"""Versioned scene definitions, not solver-specific successful configurations.

Registration is an author/harness operation. No expressions or executable code
are accepted in a package. JSON is used for canonical digests (including YAML
inputs) and immutable on-disk records. Hashes establish identity, not OS trust.
"""
import copy
import hashlib
import json
import math
import re
from pathlib import Path

from . import strict_io


def load_contract(value):
    """Strict reader for scene-package protocols, not the legacy task reader."""
    if isinstance(value, dict):
        strict_io.validate_data(value)
        return value
    return strict_io.load(value)


SCHEMA_VERSION = "1.0"
SUPPORTED_SCHEMA_VERSIONS = ("1.0", "1.1")
STAGES = ("loaded", "probe", "formal")
MODES = ("static", "prescribed", "free_dynamics", "dynamic_constraint")
UNITS = {"1": ("dimensionless", 1.), "m": ("length", 1.), "cm": ("length", .01),
         "mm": ("length", .001), "s": ("time", 1.), "ms": ("time", .001),
         "rad": ("angle", 1.), "deg": ("angle", math.pi / 180.),
         "kg": ("mass", 1.), "Pa": ("pressure", 1.), "kg/m3": ("density", 1.),
         "m/s": ("velocity", 1.), "m/s2": ("acceleration", 1.), "N": ("force", 1.)}


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def immutable_json(path, value):
    path = Path(path)
    payload = canonical_bytes(value) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != payload:
            raise ValueError("immutable record already exists with different content: {}".format(path))
    return path


def inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def approved_file(root, relative, allowed_roots=None):
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("relative path without traversal required: {}".format(relative))
    path = strict_io.confined(root, str(relative), must_exist=True)
    roots = allowed_roots if allowed_roots is not None else [root]
    if not any(inside(path, base) for base in roots) or not path.is_file():
        raise ValueError("file missing or outside approved roots: {}".format(relative))
    return path


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("finite number required")
    return value


def convert(value, source, target):
    number(value)
    if source not in UNITS or target not in UNITS or UNITS[source][0] != UNITS[target][0]:
        raise ValueError("incompatible or unsupported units: {} -> {}".format(source, target))
    return value * UNITS[source][1] / UNITS[target][1]


def _parameter(value, definition):
    unit = definition["unit"]
    if isinstance(value, dict) and set(value) == {"value", "unit"}:
        value = convert(value["value"], value["unit"], unit)
        if definition["type"] == "integer" and float(value).is_integer():
            value = int(value)
    kind = definition["type"]
    good = {"integer": type(value) is int, "number": type(value) in (int, float),
            "string": isinstance(value, str), "boolean": type(value) is bool}
    if not good.get(kind, False):
        raise ValueError("parameter type mismatch: {}".format(kind))
    if kind in ("integer", "number"):
        number(value)
        if "minimum" in definition and value < definition["minimum"]:
            raise ValueError("below confirmed minimum")
        if "maximum" in definition and value > definition["maximum"]:
            raise ValueError("above confirmed maximum")
    if "enum" in definition and value not in definition["enum"]:
        raise ValueError("outside confirmed enum")
    return value


def resolve_parameters(value, parameters):
    if isinstance(value, dict):
        if "parameter_ref" in value:
            if set(value) != {"parameter_ref"} or value["parameter_ref"] not in parameters:
                raise ValueError("unresolved parameter reference: {}".format(value))
            return copy.deepcopy(parameters[value["parameter_ref"]])
        return {k: resolve_parameters(v, parameters) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_parameters(v, parameters) for v in value]
    return value


def topological_order(edges):
    ordered, visiting = [], set()

    def visit(key):
        if key in visiting:
            raise ValueError("cyclic dependency at {}".format(key))
        if key in ordered:
            return
        if key not in edges:
            raise ValueError("unknown dependency {}".format(key))
        visiting.add(key)
        for parent in edges[key]:
            visit(parent)
        visiting.remove(key)
        ordered.append(key)

    for key in edges:
        visit(key)
    return ordered


def validate_scene_package(package, predicate_versions=None):
    """Return all semantic gaps; definition approval and execution readiness differ."""
    package = load_contract(package)
    # Validate shape first so malformed lists/scalars become explicit findings,
    # not AttributeError/KeyError exits partway through a semantic audit.
    try:
        import jsonschema
        schema = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "scene_package.schema.json").read_text(encoding="utf-8"))
        shape_errors = list(jsonschema.Draft7Validator(schema).iter_errors(package)) if hasattr(jsonschema, "Draft7Validator") else list(jsonschema.Draft4Validator(schema).iter_errors(package))
    except ImportError:
        return {"definition_valid": False, "execution_ready": False, "definition_status": "unavailable",
                "issues": [{"field": "schema", "category": "definition", "reason": "jsonschema dependency unavailable"}]}
    if shape_errors:
        from .package_review import inspect_draft_fields
        return {"definition_valid": False, "execution_ready": False,
                "definition_status": package.get("definition_status", "draft") if isinstance(package, dict) else "invalid",
                "issues": [{"field": ".".join(str(p) for p in e.path), "category": "definition", "reason": e.message} for e in shape_errors],
                "semantic_audit_complete": False,
                "draft_findings": inspect_draft_fields(package)}
    if predicate_versions is None:
        from ..scene_verifier.predicates import predicate_versions as available_versions
        predicate_versions = available_versions()
    issues = []

    def issue(field, reason, category="definition"):
        issues.append({"field": field, "reason": reason, "category": category})

    def pending_confirmations(value, path="package"):
        if isinstance(value, dict):
            if value.get("confirmation_needed"):
                issue(path, "unresolved author confirmation: " + str(value["confirmation_needed"]), "author_confirmation")
            for key, item in value.items():
                pending_confirmations(item, path + "." + key)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                pending_confirmations(item, path + "." + str(index))
    pending_confirmations(package)

    try:
        from ..scene_verifier.quality_reports import validate_profiles
        validate_profiles(package)
    except (ValueError, TypeError, KeyError) as exc:
        issue("metrics", str(exc))

    for key in ("schema_version", "package_id", "package_version", "definition_status", "sources",
                "requirements", "parameters", "roles", "phases", "checks", "assets", "references",
                "access", "budgets", "metrics"):
        if key not in package:
            issue(key, "required field missing")
    if package.get("schema_version") not in SUPPORTED_SCHEMA_VERSIONS:
        issue("schema_version", "unsupported schema version")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", str(package.get("package_id", ""))):
        issue("package_id", "stable semantic identifier required")
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(package.get("package_version", ""))):
        issue("package_version", "explicit semantic version required")
    if package.get("definition_status") not in ("draft", "confirmed"):
        issue("definition_status", "draft or confirmed required")
    sources = package.get("sources", {})

    def sources_ok(refs, field):
        if not refs or any(ref not in sources for ref in refs):
            issue(field, "nonempty, resolvable source_refs required")

    params = package.get("parameters", {})
    for name, spec in params.items():
        for key in ("type", "unit", "required", "override_allowed", "source_refs"):
            if key not in spec:
                issue("parameters." + name, "missing " + key)
        sources_ok(spec.get("source_refs"), "parameters." + name)
        if spec.get("unit") not in UNITS:
            issue("parameters." + name, "unsupported unit")
        if spec.get("type") not in ("integer", "number", "string", "boolean"):
            issue("parameters." + name, "unsupported parameter type")
        if spec.get("override_allowed") and not ("enum" in spec or ("minimum" in spec and "maximum" in spec)):
            issue("parameters." + name, "overrides require a confirmed finite domain")
        if "default" in spec:
            try:
                _parameter(spec["default"], spec)
                sources_ok(spec.get("default_source_refs"), "parameters." + name + ".default")
            except (ValueError, KeyError) as exc:
                issue("parameters." + name, str(exc))
    roles = package.get("roles", {})
    for relation in package.get("parameter_constraints", []):
        if relation["left"] not in params or relation["right"] not in params:
            issue("parameter_constraints", "unresolved parameter in relation")
        sources_ok(relation["source_refs"], "parameter_constraints")
    for name, role in roles.items():
        sources_ok(role.get("source_refs"), "roles." + name)
        if role.get("mode") not in MODES or not role.get("representations") or "count" not in role:
            issue("roles." + name, "mode, allowed representations and count required")
    phases = package.get("phases", {})
    phase_edges = {}
    for name, phase in phases.items():
        sources_ok(phase.get("source_refs"), "phases." + name)
        if phase.get("stage") not in STAGES or phase.get("time_unit") != "s":
            issue("phases." + name, "stage and seconds time base required")
        phase_edges[name] = phase.get("dependencies", [])
        for key in ("start", "end", "max_sample_gap", "time_tolerance"):
            if key not in phase or phase[key] is None:
                issue("phases." + name, "unresolved " + key)
    checks = package.get("checks", [])
    ids = [check.get("check_id") for check in checks]
    if not checks or len(ids) != len(set(ids)) or None in ids:
        issue("checks", "nonempty unique check IDs required")
    requirements = {r.get("requirement_id"): r for r in package.get("requirements", [])}
    if len(requirements) != len(package.get("requirements", [])) or not requirements:
        issue("requirements", "nonempty unique requirements required")
    for key, req in requirements.items():
        sources_ok(req.get("source_refs"), "requirements." + str(key))
        covered = [c for c in checks if key in c.get("requirement_refs", [])]
        if req.get("gap"):
            # A broad requirement may have some checks without being fully
            # covered. Its explicitly recorded remaining gap must survive
            # validation, not just the tolerant author-review inventory.
            issue("requirements." + str(key), req["gap"], "predicate_gap")
        elif not covered:
            issue("requirements." + str(key), "no check covers this requirement")
        if req.get("mandatory") is True and covered and not any(c.get("mandatory") is True for c in covered):
            issue("requirements." + str(key), "mandatory requirement covered only by diagnostics")
    for check in checks:
        label = "checks." + str(check.get("check_id"))
        for key in ("requirement_refs", "predicate_id", "predicate_version", "subjects", "stage", "phase_ref",
                    "parameters", "evidence_requirements", "mandatory", "dependencies", "source_refs"):
            if key not in check:
                issue(label, "missing " + key)
        sources_ok(check.get("source_refs"), label)
        if not check.get("requirement_refs") or any(r not in requirements for r in check.get("requirement_refs", [])):
            issue(label, "unresolved requirement")
        if not check.get("subjects") or any(r not in roles for r in check.get("subjects", [])):
            issue(label, "unresolved role")
        phase = phases.get(check.get("phase_ref"), {})
        if not phase or check.get("stage") != phase.get("stage"):
            issue(label, "stage/phase mismatch")
        if type(check.get("mandatory")) is not bool or not check.get("evidence_requirements"):
            issue(label, "explicit mandatory and evidence requirements required")
        supported = predicate_versions.get(check.get("predicate_id"), [])
        if isinstance(supported, str):
            supported = [supported]
        if check.get("predicate_version") not in supported:
            issue(label, "predicate/version unsupported", "predicate_gap")
        for bound in ("start", "end"):
            anchor = phase.get(bound)
            if isinstance(anchor, dict) and "event_ref" in anchor:
                event = next((c for c in checks if c["check_id"] == anchor["event_ref"]), None)
                if (set(anchor) != {"event_ref", "offset"} or event is None or
                        event.get("predicate_id") != "interaction.contact_occurrence" or
                        event["check_id"] not in check.get("dependencies", []) or
                        event.get("phase_ref") == check.get("phase_ref")):
                    issue(label, "event anchor must refer to a distinct, declared contact-event dependency")
    try:
        from ..scene_verifier.applicability import validate_applicability
        validate_applicability(package)
    except (ValueError, KeyError, TypeError) as exc:
        issue('applicability', str(exc))
    try:
        topological_order(phase_edges)
        topological_order({c.get("check_id"): c.get("dependencies", []) for c in checks})
        for check in checks:
            for parent in check.get("dependencies", []):
                dependency = next(c for c in checks if c["check_id"] == parent)
                if STAGES.index(dependency["stage"]) > STAGES.index(check["stage"]):
                    issue(check["check_id"], "dependency occurs in a later stage")
    except (ValueError, KeyError, StopIteration) as exc:
        issue("dependencies", str(exc))
    # References are data only. Disallow arbitrary code and unresolved protocol expressions.
    def walk(value, path="package"):
        if isinstance(value, dict):
            if "parameter_ref" in value and (set(value) != {"parameter_ref"} or value["parameter_ref"] not in params):
                issue(path, "unresolved parameter reference")
            for k, v in value.items():
                if k in ("eval", "code", "command", "python", "shell", "expression"):
                    issue(path + "." + k, "executable expressions are forbidden")
                walk(v, path + "." + k)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, path + "." + str(i))
    walk(package)
    budgets = package.get("budgets", {})
    if budgets.get("max_repair_attempts") != 3:
        issue("budgets.max_repair_attempts", "new protocol fixes three attempts shared across stages")
    for key in ("max_solver_executions", "max_solver_seconds", "max_agent_calls", "max_agent_seconds"):
        try:
            if number(budgets[key]) <= 0:
                raise ValueError("positive finite budget required")
        except (ValueError, KeyError) as exc:
            issue("budgets." + key, str(exc))
    assets = package.get("assets", []) + package.get("references", [])
    asset_ids = [a.get("asset_id") for a in assets]
    if len(asset_ids) != len(set(asset_ids)):
        issue("assets", "duplicate asset ID")
    for item in assets:
        if not item.get("asset_id") or not item.get("path") or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))):
            issue("assets", "identity, relative path and hash required")
        if item.get("visibility") not in ("construction", "evaluation"):
            issue("assets", "explicit visibility required")
        if item.get("visibility") == "construction" and item.get("kind") in ("hidden_label", "target_driver"):
            issue("access", "private label/target driver cannot be a public task attachment")
    access = package.get("access", {})
    if access.get("cohort") not in ("masked", "exposed", "shared_task"):
        issue("access", "explicit access cohort required")
    for asset_id in access.get("construction_asset_ids", []):
        item = next((a for a in assets if a.get("asset_id") == asset_id), None)
        if not item or item.get("visibility") != "construction":
            issue("access", "unauthorized construction asset: {}".format(asset_id))
    try:
        digest(package)
    except (ValueError, TypeError) as exc:
        issue("package", "not canonical JSON data: " + str(exc))
    definition_valid = not any(i["category"] == "definition" for i in issues)
    return {"definition_valid": definition_valid,
            "execution_ready": definition_valid and not issues and package.get("definition_status") == "confirmed",
            "definition_status": package.get("definition_status", "draft"), "issues": issues}


def register_scene_package(package, registry, confirmation):
    package = copy.deepcopy(load_contract(package))
    report = validate_scene_package(package)
    if not report["definition_valid"] or package.get("definition_status") != "confirmed":
        raise ValueError("package definition not ready for registration: {}".format(report["issues"]))
    if (not confirmation.get("author") or not confirmation.get("confirmed_at") or
            confirmation.get("package_digest") != digest(package)):
        raise ValueError("author confirmation must bind exact package digest")
    record = {"package": package, "package_digest": digest(package), "confirmation": confirmation}
    path = Path(registry) / package["package_id"] / (package["package_version"] + ".json")
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing["package_digest"] == record["package_digest"] and digest(existing["package"]) == record["package_digest"]:
            return path  # no repeated confirmation or replacement of the original record
    return immutable_json(path, record)


def instantiate_task(record, overrides=None, asset_root=None, allowed_roots=None):
    record = load_contract(record)
    package = record["package"]
    if digest(package) != record["package_digest"] or record["confirmation"]["package_digest"] != record["package_digest"]:
        raise ValueError("registered package digest changed")
    report = validate_scene_package(package)
    if not report["execution_ready"]:
        raise ValueError("package not executable: {}".format(report["issues"]))
    overrides = overrides or {}
    unknown = set(overrides) - set(package["parameters"])
    if unknown:
        raise ValueError("undeclared overrides: {}".format(sorted(unknown)))
    values, provenance = {}, {}
    for name, definition in package["parameters"].items():
        if name in overrides:
            if not definition["override_allowed"]:
                raise ValueError("parameter is not overridable: " + name)
            raw, origin = overrides[name], "explicit_override"
        elif "default" in definition:
            raw, origin = definition["default"], "confirmed_default"
        elif definition["required"]:
            raise ValueError("missing required parameter: " + name)
        else:
            continue
        values[name] = _parameter(raw, definition)
        provenance[name] = {"origin": origin, "input": raw, "unit": definition["unit"],
                            "source_refs": definition.get("default_source_refs", definition["source_refs"])
                            if origin == "confirmed_default" else definition["source_refs"]}
    instance = resolve_parameters({key: package[key] for key in ("roles", "phases", "checks", "budgets", "access", "metrics", "assets", "references", "requirements", "sources")}, values)
    for relation in package.get("parameter_constraints", []):
        left, right = values[relation["left"]], values[relation["right"]]
        comparisons = {"le": left <= right, "lt": left < right, "eq": left == right}
        if relation.get("operator") not in comparisons or not comparisons[relation["operator"]]:
            raise ValueError("parameter combination violates confirmed relation: {}".format(relation))
    from ..scene_verifier.predicates import validate_check
    from ..scene_verifier.quality_reports import validate_profiles
    validate_profiles(instance)
    for check in instance["checks"]:
        validate_check(check)
    for name, role in instance["roles"].items():
        if type(role["count"]) is not int or role["count"] < 1:
            raise ValueError("positive resolved role count required: " + name)
    for name, phase in instance["phases"].items():
        for bound in ("start", "end"):
            value = phase[bound]
            if isinstance(value, dict) and "event_ref" in value:
                number(value["offset"])
            elif number(value) < 0:
                raise ValueError("negative phase time: " + name)
        if not isinstance(phase["start"], dict) and not isinstance(phase["end"], dict) and phase["end"] < phase["start"]:
            raise ValueError("invalid phase window: " + name)
        if number(phase["max_sample_gap"]) <= 0 or number(phase["time_tolerance"]) < 0:
            raise ValueError("invalid phase sampling/tolerance: " + name)
    if instance["assets"] or instance["references"]:
        if asset_root is None:
            raise ValueError("approved asset root required")
        for item in instance["assets"] + instance["references"]:
            path = approved_file(asset_root, item["path"], allowed_roots)
            if file_digest(path) != item["sha256"]:
                raise ValueError("asset digest mismatch: " + item["asset_id"])
    instance.update({"schema_version": package['schema_version'], "package_id": package["package_id"],
                     "package_version": package["package_version"], "package_digest": record["package_digest"],
                     "parameters": values, "parameter_provenance": provenance})
    instance["instance_digest"] = digest(instance)
    return instance


def validate_instance(instance):
    data = dict(instance)
    expected = data.pop("instance_digest", None)
    if not expected or digest(data) != expected:
        raise ValueError("frozen instance changed")
    from ..scene_verifier.applicability import validate_applicability
    validate_applicability(instance)
    return True
