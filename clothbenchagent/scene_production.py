"""Requirements -> registered recipe -> real files -> independent intent audit.

This is the upstream production owner, separate from downstream repair budgets.
The proposal never chooses executable code, trusted roots, budgets or approval.
An owner-supplied independent interpretation is mandatory for publication.
"""
import copy
import json
import os
from pathlib import Path
import re
import resource
import signal
import stat
import subprocess
import time

from .asset_formats import read_mesh, inspect_mesh, read_motion
from .contracts.scene_package import digest, file_digest, immutable_json, number, topological_order, validate_scene_package
from .contracts.strict_io import confined, exact_fields, validate_data


TOOLS = {name: "1.0" for name in ("create_cloth_patch", "create_contact_body", "instantiate_garment", "compose_scene", "create_prescribed_motion", "validate_and_export")}
TOOLS['create_deforming_motion']='1.0'
TOOLS['create_garment']='1.0'
TOOL_VERSIONS = {name: [version] for name, version in TOOLS.items()}
TOOL_VERSIONS["create_contact_body"].append("1.1")
TOOL_VERSIONS["create_contact_body"].append("1.2")
TOOL_VERSIONS["create_contact_body"].append("1.3")
TOOL_VERSIONS["instantiate_garment"].append("1.1")
TOOL_VERSIONS['create_cloth_patch'].append('1.1')
TOOL_VERSIONS['create_contact_body'].extend(['1.4','1.5'])
# Geometric representation is narrower than the task's mechanical category.
# This mapping does not permit rigid surfaces to stand in for elastic volumes.
TASK_REPRESENTATIONS = {"shell": {"shell", "cloth"}, "tet": {"tet", "deformable"},
                        "rigid_surface": {"rigid_surface"},"kinematic_surface":{"kinematic_surface"}}
SEMANTIC_FIELDS = {"requirement_id", "source_span", "kind", "subjects", "value", "unit", "frame", "phase", "mandatory", "allowed_deviation", "override_allowed", "source_refs"}
BUDGETS = {"max_tool_calls", "max_wall_seconds", "max_memory_bytes", "max_disk_bytes", "max_outputs", "max_asset_repairs", "max_retries", "max_agent_calls", "max_agent_tokens"}


def production_code_digest():
    root = Path(__file__).parent
    return digest({name:file_digest(root/name) for name in ("scene_production.py", "production_blender.py", "garment_patterns.py", "tet_sphere.py", "rounded_box.py", "mesh_refinement.py", "implicit_surface.py", "articulated_arm.py", "asset_formats.py", "workflow_budget.py", "execution_budget.py", "resource_envelope.py", "contracts/strict_io.py", "contracts/scene_package.py")})


def _positive_integer(value):
    if type(value) is not int or value < 1 or value > 1000000:
        raise ValueError("bounded positive integer required")


def _vector(value, size=3):
    if not isinstance(value, list) or len(value) != size:
        raise ValueError("explicit vector shape required")
    for v in value:
        number(v)


def _matrix(value):
    import numpy as np
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError("4x4 transform required")
    for row in value:
        _vector(row, 4)
    matrix = np.array(value)
    if value[3] != [0, 0, 0, 1] or not np.allclose(matrix[:3,:3].T @ matrix[:3,:3], np.eye(3), atol=1e-10, rtol=0) or np.linalg.det(matrix[:3,:3]) < 0:
        raise ValueError("compose requires a right-handed rigid transform; physical scaling belongs to the rest asset")


def validate_proposal(request, proposal):
    validate_data(request)
    validate_data(proposal)
    exact_fields(request, {"schema_version", "request_id", "original_text", "units", "up_axis", "handedness", "source_refs"})
    if request["schema_version"] != "production-request-v1" or not request["original_text"] or request["units"] != "m-s-kg" or request["up_axis"] != "y" or request["handedness"] != "right" or not request["source_refs"]:
        raise ValueError("explicit sourced SI/right-handed/Y-up request profile required (other profiles not implemented)")
    exact_fields(proposal, {"schema_version", "request_digest", "requirements", "recipe", "scene_package"})
    if proposal["schema_version"] != "production-proposal-v1" or proposal["request_digest"] != digest(request):
        raise ValueError("proposal belongs to another original request")
    requirements = {}
    for req in proposal["requirements"]:
        exact_fields(req, SEMANTIC_FIELDS | {"implementation_refs", "verification_refs"})
        rid = req["requirement_id"]
        if not isinstance(rid, str) or not rid or rid in requirements:
            raise ValueError("unique nonempty atomic requirement IDs required")
        span = req["source_span"]
        if not isinstance(span, list) or len(span) != 2 or any(type(v) is not int for v in span) or not 0 <= span[0] < span[1] <= len(request["original_text"]):
            raise ValueError("requirement must anchor an actual nonempty original-text span")
        if any(type(req[k]) is not bool for k in ("mandatory", "override_allowed")) or not req["source_refs"] or not req["subjects"]:
            raise ValueError("typed requirement obligation/source/subjects required")
        if req["kind"] not in ("object", "spatial", "physics", "boundary", "motion", "interaction", "evidence"):
            raise ValueError("unknown atomic requirement kind")
        if req["mandatory"] and (req["value"] is None or req["allowed_deviation"] is None or not req["implementation_refs"] or not req["verification_refs"]):
            raise ValueError("mandatory requirement has unresolved value/domain or missing implementation/verification outlet")
        requirements[rid] = req
    if not requirements:
        raise ValueError("no extracted requirements")
    operations = {}
    for op in proposal["recipe"]:
        exact_fields(op, {"operation_id", "tool_id", "tool_version", "requirement_refs", "depends_on", "parameters"})
        if op["tool_id"] not in TOOLS or op["tool_version"] not in TOOL_VERSIONS[op["tool_id"]] or op["operation_id"] in operations or not re.match(r"^[a-zA-Z0-9_-]+$", op["operation_id"]):
            raise ValueError("unique operation ID and registered tool/version required")
        if not op["requirement_refs"] or not set(op["requirement_refs"]).issubset(requirements):
            raise ValueError("recipe requirement reference gap")
        operations[op["operation_id"]] = op
    order = topological_order({key: op["depends_on"] for key, op in operations.items()})
    producers, modes, representations, motion_owners = {}, {}, {}, set()
    for key in order:
        op = operations[key]
        tool, p = op["tool_id"], op["parameters"]
        ancestors = set(op["depends_on"])
        for parent in op["depends_on"]:
            ancestors.update(operations[parent].get("_ancestors", []))
        # Keep validation bookkeeping out of the proposal and its semantic hash.
        op = dict(op)
        op["_ancestors"] = list(ancestors)
        operations[key] = op
        if tool in ("create_cloth_patch", "create_contact_body", "instantiate_garment", "create_garment"):
            common = {"object_id", "task_role", "representation", "mechanical_role", "motion_mode", "regions"}
            shape = p.get("shape")
            extra = ({"shape", "segments", "size" if shape == "rectangle" else "radii"} if tool == "create_cloth_patch" else
                     {"asset_ref", "initialized"} if tool == "instantiate_garment" else
                     {"shape", "asset_ref"} if shape == "asset" else
                     {"shape", "radius", "segments", "rings"} if shape == "sphere" else
                     {"shape", "radius", "segments", "height"} if shape == "cylinder" else {"shape", "size"})
            if tool == 'create_garment':
                from .garment_patterns import PROFILE, validate_parameters
                extra = {'garment_type', 'dimensions', 'resolution', 'mesh_profile'}
                if p.get('mesh_profile') != PROFILE or p.get('representation') != 'shell':
                    raise ValueError('registered generated shell garment profile required')
                validate_parameters(p['garment_type'], p['dimensions'], p['resolution'])
            if tool == "create_contact_body" and op["tool_version"] == "1.1":
                if shape != "asset":
                    raise ValueError("contact-body v1.1 requires an asset and explicit rest scale")
                extra |= {"uniform_rest_scale"}
                if number(p["uniform_rest_scale"]) <= 0:
                    raise ValueError("positive uniform rest scale required")
            if tool == "create_contact_body" and op["tool_version"] == "1.2":
                from .tet_sphere import PROFILE, validate_parameters
                if shape != "sphere" or p.get("representation") != "tet" or p.get("mesh_profile") != PROFILE:
                    raise ValueError("contact-body v1.2 requires the registered generated tet sphere profile")
                extra = {"shape", "radius", "subdivisions", "mesh_profile"}
                validate_parameters(p["radius"], p["subdivisions"])
            if tool == "create_contact_body" and op["tool_version"] == "1.3":
                from .rounded_box import PROFILE, validate_parameters
                if shape != "rounded_box" or p.get("representation") != "rigid_surface" or p.get("mesh_profile") != PROFILE:
                    raise ValueError("contact-body v1.3 requires a rounded-box rigid surface")
                extra = {"shape", "size", "rounding_radius", "rounding_segments", "mesh_profile"}
                validate_parameters(p["size"], p["rounding_radius"], p["rounding_segments"])
            if tool == "instantiate_garment" and op["tool_version"] == "1.1":
                extra |= {"refinement_levels"}
                if type(p.get("refinement_levels")) is not int or not 0 <= p["refinement_levels"] <= 3:
                    raise ValueError("garment refinement requires explicit zero to three levels")
            tube_tool=(tool=='create_cloth_patch' and op['tool_version']=='1.1') or (tool=='create_contact_body' and op['tool_version']=='1.5')
            if tube_tool:
                if shape!=('open_tube' if tool=='create_cloth_patch' else 'closed_tube'):
                    raise ValueError('tube tool requires an explicit open-cloth or closed-contact shape')
                extra={'shape','length','radius','axial_segments','circumferential_segments','mesh_profile'}
                if p.get('mesh_profile')!='analytic-tube-surface-v1': raise ValueError('registered tube mesh profile required')
                from .articulated_arm import tube
                tube(p['length'],p['radius'],p['axial_segments'],p['circumferential_segments'],tool=='create_contact_body')
            if tool=='create_contact_body' and op['tool_version']=='1.4':
                if shape!='analytic_union' or p.get('representation')!='rigid_surface' or p.get('mesh_profile')!='analytic-union-tet-surface-v1':
                    raise ValueError('contact-body v1.4 requires a registered analytic closed rigid proxy')
                extra={'shape','primitives','grid_bounds','grid_spacing','mesh_profile'}
                from .implicit_surface import validate_parameters
                validate_parameters(p['primitives'],p['grid_bounds'],p['grid_spacing'])
            exact_fields(p, common | extra)
            oid = p["object_id"]
            if not isinstance(oid, str) or not re.match(r"^[a-zA-Z0-9_-]+$", oid) or oid in producers:
                raise ValueError("unique safe mechanical object ID required")
            if p["motion_mode"] not in ("static", "prescribed", "free_dynamics", "dynamic_constraint") or not p["mechanical_role"]:
                raise ValueError("explicit mechanical role and dynamics mode required")
            if tool == "create_cloth_patch":
                if shape not in ("rectangle", "disk", "annulus","open_tube") or p["representation"] != "shell":
                    raise ValueError("supported shell outline required")
                if shape=='open_tube' and not tube_tool: raise ValueError('open tube requires registered v1.1')
                if not tube_tool and len(p["segments"]) != 2:
                    raise ValueError("two discretization counts required")
                for count in ([] if tube_tool else p["segments"]):
                    _positive_integer(count)
                values = p["size"] if shape == "rectangle" else [0,p['radius']] if tube_tool else p["radii"]
                _vector(values, 2)
                if shape == "rectangle" and min(values) <= 0 or shape != "rectangle" and not tube_tool and (not 0 <= values[0] < values[1] or p["segments"][0] < 3):
                    raise ValueError("invalid outline dimensions")
                if shape == "disk" and values[0] != 0 or shape == "annulus" and values[0] <= 0:
                    raise ValueError("disk/annulus topology disagrees with inner radius")
            elif tool == 'create_garment':
                pass  # fully validated typed dimensions/profile above
            elif tool == "instantiate_garment":
                if p["initialized"] is not True or p["representation"] != "shell":
                    raise ValueError("only preinitialized licensed shell garments supported")
            else:
                if shape not in ("sphere", "cylinder", "plate", "wedge", "asset", "rounded_box","analytic_union","closed_tube") or p["representation"] not in ("rigid_surface", "kinematic_surface", "tet"):
                    raise ValueError("unsupported contact geometry/representation")
                if shape=='analytic_union' and op['tool_version']!='1.4' or shape=='closed_tube' and op['tool_version']!='1.5':
                    raise ValueError('analytic/tube geometry requires its explicitly registered version')
                if p['representation']=='kinematic_surface' and (shape!='closed_tube' or p['motion_mode']!='prescribed'):
                    raise ValueError('v1.5 deforming surface requires a prescribed closed tube')
                if shape == "rounded_box" and op["tool_version"] != "1.3":
                    raise ValueError("rounded-box geometry requires explicit v1.3")
                if p["representation"] == "tet" and shape != "asset" and op["tool_version"] != "1.2":
                    raise ValueError("tet body requires an actual approved volume asset; surface primitive is insufficient")
                for field in ("radius", "height"):
                    if field in p and number(p[field]) <= 0:
                        raise ValueError("positive body dimensions required")
                for field in ("segments", "rings"):
                    if field in p:
                        _positive_integer(p[field])
                        if p[field] < 3:
                            raise ValueError("insufficient body resolution")
                if "size" in p:
                    _vector(p["size"])
                    if min(p["size"]) <= 0:
                        raise ValueError("positive body size required")
            for region_id, selector in p["regions"].items():
                if not re.match(r"^[a-zA-Z0-9_-]+$", region_id):
                    raise ValueError("safe region ID required")
                if selector == {"kind": "all"}:
                    continue
                exact_fields(selector, {"kind", "indices"})
                if selector["kind"] != "vertex_ids" or not isinstance(selector["indices"], list):
                    raise ValueError("unregistered region selector")
            producers[oid], modes[oid], representations[oid] = key, p["motion_mode"], p['representation']
        elif tool == "compose_scene":
            exact_fields(p, {"objects"})
            ids = []
            for item in p["objects"]:
                exact_fields(item, {"object_id", "matrix"})
                if item["object_id"] not in producers or producers[item["object_id"]] not in ancestors:
                    raise ValueError("composition lacks explicit producer dependency")
                _matrix(item["matrix"])
                ids.append(item["object_id"])
            if len(set(ids)) != len(ids):
                raise ValueError("object composed more than once in one operation")
        elif tool == "create_prescribed_motion":
            exact_fields(p, {"object_id", "time", "translation", "rotation_axis", "angle", "interpolation", "frame", "pivot"})
            oid = p["object_id"]
            if modes.get(oid) != "prescribed" or producers[oid] not in ancestors:
                raise ValueError("prescribed motion cannot substitute free dynamics")
            if oid in motion_owners or representations[oid]=='kinematic_surface':
                raise ValueError('one motion owner; deforming surface cannot be replaced with a rigid pose')
            motion_owners.add(oid)
            if p["interpolation"] != "linear_unwrapped_axis_angle" or p["frame"] != "world" or p["pivot"] != [0, 0, 0]:
                raise ValueError("explicit registered motion interpolation/frame/pivot required")
            times = p["time"]
            if len(times) < 2 or times[0] != 0 or any(number(b) <= number(a) for a,b in zip(times,times[1:])) or len(p["translation"]) != len(times) or len(p["angle"]) != len(times):
                raise ValueError("increasing sampled motion beginning at time zero required")
            for value in p["translation"]:
                _vector(value)
            _vector(p["rotation_axis"])
            if abs(sum(v*v for v in p["rotation_axis"])-1) > 1e-10:
                raise ValueError("unit rotation axis required")
            for angle in p["angle"]:
                number(angle)
        elif tool=='create_deforming_motion':
            exact_fields(p,{'object_id','time','angle','joint_x','blend_width','interpolation','frame'})
            oid=p['object_id']
            if (modes.get(oid)!='prescribed' or representations.get(oid)!='kinematic_surface' or
                    producers[oid] not in ancestors or oid in motion_owners or
                    p['interpolation']!='linear_time_angle' or p['frame']!='local_rest_to_world'):
                raise ValueError('one explicit deforming motion owner on a prescribed kinematic surface required')
            times=p['time']
            if len(times)<2 or len(times)>401 or times[0]!=0 or len(p['angle'])!=len(times) or p['angle'][0]!=0 or any(number(b)<=number(a) for a,b in zip(times,times[1:])):
                raise ValueError('bounded complete physical time/angle grid beginning at the rest pose required')
            from .articulated_arm import bend
            for angle in p['angle']: bend([[0,0,0]],p['joint_x'],p['blend_width'],number(angle))
            motion_owners.add(oid)
        else:
            exact_fields(p, {"object_ids", "profile"})
            if p["profile"] != "canonical-mesh-v1" or set(p["object_ids"]) != set(producers) or len(p["object_ids"]) != len(producers) or set(operations)-{key} != ancestors:
                raise ValueError("final export must depend on every operation and include every object")
    if not order or operations[order[-1]]["tool_id"] != "validate_and_export" or sum(op["tool_id"] == "validate_and_export" for op in operations.values()) != 1:
        raise ValueError("exactly one terminal file export required")
    roles = proposal["scene_package"]["roles"]
    counts = {key:0 for key in roles}
    for producer in producers.values():
        p = operations[producer]["parameters"]
        role = roles.get(p["task_role"])
        if not role or role["mode"] != p["motion_mode"] or not TASK_REPRESENTATIONS[p["representation"]].intersection(role["representations"]):
            raise ValueError("produced object role/representation/mode differs from actual task checks")
        counts[p["task_role"]] += 1
    if any(type(roles[k]["count"]) is not int or counts[k] != roles[k]["count"] for k in roles):
        raise ValueError("concrete produced role counts must match the materialized task")
    checks = {c["check_id"]: c for c in proposal["scene_package"]["checks"]}
    for rid, req in requirements.items():
        if not set(req["implementation_refs"]).issubset(operations) or not set(req["verification_refs"]).issubset(checks):
            raise ValueError("unresolved dual-outlet reference")
        if any(rid not in operations[key]["requirement_refs"] for key in req["implementation_refs"]) or any(rid not in checks[key]["requirement_refs"] for key in req["verification_refs"]):
            raise ValueError("dual outlets do not actually consume the requirement")
    package_review = validate_scene_package(proposal["scene_package"])
    if not package_review["definition_valid"]:
        raise ValueError("generated scene package definition invalid: " + str(package_review["issues"]))
    return {"operation_order": order, "objects": producers, "definition_review": package_review,
            "registered_requirement_coverage": 1., "original_intent_coverage": "requires_independent_audit"}


def audit_intent(request, proposal, assets, audit):
    """Independent owner record is NOT generated from the candidate requirement list."""
    findings = []
    if not audit:
        return {"status": "UNRESOLVED", "findings": ["independent original-intent record missing"]}
    exact_fields(audit, {"request_digest", "reviewer", "requirements", "checks", "asset_assertions", "approval"})
    if audit["request_digest"] != digest(request) or not audit["reviewer"] or audit["approval"] != "confirmed":
        return {"status": "UNRESOLVED", "findings": ["independent interpretation not confirmed for this request"]}
    expected = {r["requirement_id"]: r for r in audit["requirements"]}
    actual = {r["requirement_id"]: {k:r[k] for k in SEMANTIC_FIELDS} for r in proposal["requirements"]}
    if len(expected) != len(audit["requirements"]) or expected != actual:
        findings.append("original requirements omitted, weakened, strengthened or reinterpreted")
    # Equality is intentional in v1: semantic equivalence needs a reviewed adapter,
    # not an agent declaration. Legal domains live in these frozen check values.
    checks = {r["check_id"]: r for r in proposal["scene_package"]["checks"]}
    if {r["check_id"]:r for r in audit["checks"]} != checks:
        findings.append("actual checking obligations differ from independently approved intent")
    for assertion in audit["asset_assertions"]:
        exact_fields(assertion, {"object_id", "field", "value", "tolerance"})
        asset = assets.get(assertion["object_id"])
        if not asset or assertion["field"] not in ("vertex_count", "tet_count", "components", "bounds", "representation", "motion_mode"):
            findings.append("missing asset or unsupported independent asset assertion")
            continue
        value = asset.get(assertion["field"], asset["geometry"].get(assertion["field"]))
        target, tol = assertion["value"], number(assertion["tolerance"])
        if tol < 0:
            raise ValueError("negative independent tolerance")
        def agrees(a, b):
            if type(a) in (int,float) and type(b) in (int,float):
                return abs(a-b) <= tol
            if isinstance(a, dict) and isinstance(b, dict):
                return set(a) == set(b) and all(agrees(a[k],b[k]) for k in a)
            if isinstance(a, list) and isinstance(b, list):
                return len(a) == len(b) and all(agrees(x,y) for x,y in zip(a,b))
            return a == b
        if not agrees(value, target):
            findings.append("actual exported asset violates independent assertion: " + assertion["object_id"]+"."+assertion["field"])
    return {"status": "FAIL" if findings else "PASS", "findings": findings, "audit_digest": digest(audit),
            "authority_scope": "caller-supplied independent owner record; hashes do not authenticate a human"}


def scan_output_tree(root, max_files, max_bytes, live=False, deadline=None):
    """Sample a producer's tree without following links or re-statting names.

    During live sampling only ENOENT below the opened root is transient: a
    producer may rename/unlink a file between directory enumeration and lstat.
    Other errors fail closed. A stopped producer is always scanned strictly.
    This is polling, not a filesystem quota or an atomic filesystem snapshot.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    files, disappeared = {}, [0]
    byte_count = [0]

    def check_time():
        if deadline is not None and time.monotonic() > deadline:
            raise RuntimeError("production time/disk/output budget exceeded")

    def missing():
        if not live:
            raise
        disappeared[0] += 1

    def visit(fd, prefix):
        check_time()
        with os.scandir(fd) as entries:
            for entry in entries:
                check_time()
                name = prefix + entry.name
                try:
                    info = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    missing()
                    continue
                if stat.S_ISLNK(info.st_mode):
                    raise ValueError("redirected tool output")
                if stat.S_ISDIR(info.st_mode):
                    try:
                        child = os.open(entry.name, flags, dir_fd=fd)
                    except FileNotFoundError:
                        missing()
                        continue
                    try:
                        opened = os.fstat(child)
                        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                            raise ValueError("tool output directory changed during scan")
                        visit(child, name + "/")
                    finally:
                        os.close(child)
                elif stat.S_ISREG(info.st_mode):
                    files[name] = info.st_size
                    byte_count[0] += info.st_size
                    if len(files) > max_files or byte_count[0] > max_bytes:
                        raise RuntimeError("production time/disk/output budget exceeded")
                else:
                    raise ValueError("unsupported tool output file type")

    # A missing/redirected root is never a transient child-file race.
    root_fd = os.open(str(root), flags)
    try:
        visit(root_fd, "")
    finally:
        os.close(root_fd)
    return {"files": files, "bytes": byte_count[0], "transient_disappearances": disappeared[0]}


class SceneProduction:
    def __init__(self, root, request, policy, asset_registry=None, asset_root=None):
        exact_fields(policy, {"blender", "blender_version", "budgets", "allowed_asset_ids", "preview_fps"}, {'execution_budget', 'resource_envelope'})
        if 'execution_budget' in policy:
            from .execution_budget import validate_budget
            validate_budget(policy['execution_budget'])
        if 'resource_envelope' in policy:
            from .resource_envelope import validate_envelope
            validate_envelope(policy['resource_envelope'])
        exact_fields(policy["budgets"], BUDGETS)
        for key, value in policy["budgets"].items():
            if type(value) is not int or value < (0 if key in ("max_asset_repairs", "max_retries", "max_agent_calls", "max_agent_tokens") else 1):
                raise ValueError("finite explicit integer production budget required: " + key)
        _positive_integer(policy["preview_fps"])
        self.root = Path(root).absolute()
        if any(p.is_symlink() for p in (self.root,)+tuple(self.root.parents)):
            raise ValueError("redirected production root")
        self.root.mkdir(parents=True, exist_ok=False)
        self.request, self.policy = copy.deepcopy(request), copy.deepcopy(policy)
        self.assets, self.asset_root = asset_registry or {}, Path(asset_root or ".").resolve()
        immutable_json(self.root/"request.json", request)
        immutable_json(self.root/"owner_policy.json", policy)

    def run(self, proposal, audit=None):
        if self.policy.get('resource_envelope'):
            from .resource_envelope import require_envelope
            immutable_json(self.root/'resource_envelope.json', require_envelope(self.policy['resource_envelope']))
        if self.policy.get('execution_budget'):
            from .execution_budget import ExecutionBudget
            from .contracts.strict_io import load
            if load(self.root/'owner_policy.json') != self.policy or load(self.root/'request.json') != self.request:
                raise ValueError('production authority changed')
            validate_proposal(self.request, proposal)
            budget = ExecutionBudget(self.policy['execution_budget'])
            request = {'request': digest(self.request), 'proposal': digest(proposal), 'audit': digest(audit),
                       'policy': digest(self.policy), 'implementation': production_code_digest()}
            return budget.run('production', self.root, 'materialize', request, self.policy['budgets']['max_wall_seconds'],
                lambda a: self._run(proposal, audit, a['active_seconds']), tool_calls=len(proposal['recipe']),
                costs=lambda r: {'tool_calls': r['tool_calls']} if r else {})
        return self._run(proposal, audit)

    def _run(self, proposal, audit=None, seconds=None):
        from .contracts.strict_io import load
        if (self.root/"production_result.json").exists():
            old = load(self.root/"production_result.json")
            if old["proposal_digest"] != digest(proposal) or old["independent_audit_digest"] != digest(audit):
                raise ValueError("immutable production candidate cannot be overwritten")
            return old
        if (self.root/"invocation.json").exists():
            raise ValueError("interrupted production invocation needs explicit reconciliation; no free retry")
        started = time.monotonic()
        budgets = dict(self.policy["budgets"])
        if seconds is not None:
            budgets['max_wall_seconds'] = min(budgets['max_wall_seconds'], seconds)
        result = {"schema_version": "production-result-v1", "request_digest": digest(self.request), "proposal_digest": digest(proposal),
                  "status": "TOOL_ERROR", "tool_calls": 0, "asset_repairs": 0, "agent_calls": 0, "assets": {},
                  "downstream_repair_attempts": 0, "independent_audit_digest": digest(audit),
                  "production_code_digest": production_code_digest(),
                  "evidence_basis": "actual_export_reread_not_native_simulation"}
        phase = "admission"
        try:
            review = validate_proposal(self.request, proposal)
            immutable_json(self.root/"proposal.json", proposal)
            if audit:
                immutable_json(self.root/"independent_intent.json", audit)
            result["proposal_review"] = review
            if len(proposal["recipe"]) > budgets["max_tool_calls"]:
                raise ValueError("production tool-call budget exhausted before execution")
            executable = Path(self.policy["blender"]).resolve()
            version = subprocess.check_output([str(executable), "--version"], timeout=min(10, budgets["max_wall_seconds"])).decode("utf-8").splitlines()[0]
            if version != self.policy["blender_version"]:
                raise ValueError("Blender version differs from the frozen tool profile")
            operations = {op["operation_id"]:copy.deepcopy(op) for op in proposal["recipe"]}
            phase = "asset_resolution"
            for op in operations.values():
                p = op["parameters"]
                if "asset_ref" not in p:
                    continue
                asset_id = p["asset_ref"]
                if asset_id not in self.policy["allowed_asset_ids"] or asset_id not in self.assets:
                    raise ValueError("asset access not granted by owner")
                entry = self.assets[asset_id]
                exact_fields(entry, {"path", "sha256", "profile", "license", "initialized"})
                if not entry["license"].get("identifier") or entry["license"].get("use_permitted") is not True or not entry["license"].get("source"):
                    raise ValueError("external asset has no sourced usage permission")
                if op["tool_id"] == "instantiate_garment" and entry["initialized"] is not True:
                    raise ValueError("garment initialization provenance missing")
                path = confined(self.asset_root, entry["path"])
                if file_digest(path) != entry["sha256"]:
                    raise ValueError("source asset hash changed")
                mesh = read_mesh(path, entry["profile"], budgets["max_disk_bytes"])
                stats = inspect_mesh(mesh, p["representation"])
                op["resolved_mesh"] = dict(mesh, surface_faces=stats["surface_faces"])
                op["source_asset"] = entry
            output = self.root/"artifacts"
            output.mkdir()
            job = {"output_root": str(output), "preview_fps": self.policy["preview_fps"],
                   "operations": [operations[key] for key in review["operation_order"]]}
            immutable_json(self.root/"backend_job.json", job)
            script = Path(__file__).with_name("production_blender.py")
            phase = "tool_execution"
            argv = [str(executable), "--background", "--factory-startup", "--disable-autoexec", "--offline-mode", "--threads", "1", "--python-exit-code", "19", "--python", str(script), "--", str(self.root/"backend_job.json")]
            result.update(tool_calls=len(operations), backend_version=version, backend_script_sha256=file_digest(script), executable_sha256=file_digest(executable), argv=argv)
            # A prelaunch record is not a terminal TOOL_ERROR or PRODUCED result.
            invocation = {k:result[k] for k in ('request_digest','proposal_digest','independent_audit_digest',
                'production_code_digest','backend_version','backend_script_sha256','executable_sha256','argv')}
            invocation.update(schema_version='production-invocation-v1', status='STARTED',
                              terminal_result='production_result.json', planned_tool_calls=len(operations))
            immutable_json(self.root/"invocation.json", invocation)
            def limits():
                resource.setrlimit(resource.RLIMIT_AS, (budgets["max_memory_bytes"], budgets["max_memory_bytes"]))
                resource.setrlimit(resource.RLIMIT_FSIZE, (budgets["max_disk_bytes"], budgets["max_disk_bytes"]))
            with (self.root/"stdout.txt").open("wb") as stdout, (self.root/"stderr.txt").open("wb") as stderr:
                environment = {key:value for key,value in os.environ.items() if key not in ("PYTHONPATH", "PYTHONSTARTUP")}
                environment.update(BLENDER_USER_CONFIG=str(self.root/"blender_config"), BLENDER_USER_SCRIPTS=str(self.root/"blender_scripts"), PYTHONNOUSERSITE="1")
                process = subprocess.Popen(argv, cwd=str(self.root), env=environment,
                                           stdout=stdout, stderr=stderr, start_new_session=True, preexec_fn=limits)
                from .workflow_budget import process_identity
                result["output_monitor"] = {"version": "fd-sampled-output-v1", "samples": 0,
                    "transient_disappearances": 0, "scope": "live polling; strict final inventory, not a disk hard quota"}
                try:
                    immutable_json(self.root/"process.json", process_identity(process.pid) or {"exited_before_identity": True})
                    while process.poll() is None:
                        sample = scan_output_tree(self.root, budgets["max_outputs"], budgets["max_disk_bytes"],
                            live=True, deadline=started+budgets["max_wall_seconds"])
                        result["output_monitor"]["samples"] += 1
                        result["output_monitor"]["transient_disappearances"] += sample["transient_disappearances"]
                        time.sleep(.05)
                finally:
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGKILL)
                    result["returncode"] = process.wait()
            if result["returncode"] != 0:
                raise RuntimeError("Blender failed; inspect retained stdout/stderr and partial artifacts")
            scan_output_tree(self.root, budgets["max_outputs"], budgets["max_disk_bytes"],
                live=False, deadline=started+budgets["max_wall_seconds"])
            phase = "export_reread"
            # Tolerating live rename races does not make final deliverables
            # optional. The backend must finish the scene and object manifest.
            for required in ("scene.blend", "backend_manifest.json"):
                if confined(output, required).stat().st_size == 0:
                    raise ValueError("empty required production artifact: " + required)
            manifest = load(confined(output, "backend_manifest.json"))
            exact_fields(manifest, {"backend_version", "objects"})
            if (manifest["backend_version"] != version.split(" ", 1)[1] or
                    not isinstance(manifest["objects"], dict) or set(manifest["objects"]) != set(review["objects"])):
                raise ValueError("backend manifest disagrees with frozen tool/object inventory")
            for oid, producer in review["objects"].items():
                op = operations[producer]
                p = op["parameters"]
                profile = "vtk-legacy-ascii-tet4-v1" if p["representation"] == "tet" else "obj-tri-v1"
                extension = ".vtk" if p["representation"] == "tet" else ".obj"
                mesh = read_mesh(output/(oid+extension), profile, budgets["max_disk_bytes"])
                geometry = inspect_mesh(mesh, p["representation"])
                rest = read_mesh(output/(oid+".rest"+extension), profile, budgets["max_disk_bytes"])
                inspect_mesh(rest, p["representation"])
                generation_audit = None
                if op["tool_id"] == "create_contact_body" and op["tool_version"] == "1.2":
                    from .tet_sphere import audit_tet_sphere
                    generation_audit = audit_tet_sphere(rest, p["radius"], p["subdivisions"])
                    if rest["tets"] != mesh["tets"]:
                        raise ValueError("generated sphere topology changed between rest/world exports")
                if op["tool_id"] == "instantiate_garment":
                    source = op["resolved_mesh"]
                    if op["tool_version"] == "1.1":
                        from .mesh_refinement import refine_shell
                        source = refine_shell(source,p['refinement_levels'])
                    if (mesh["texcoords"] != source["texcoords"] or mesh["face_uv"] != source["face_uv"] or mesh["faces"] != source["faces"] or
                            rest["vertices"] != source["vertices"]):
                        raise ValueError("garment topology, sewing correspondence or material rest coordinates were lost")
                if op['tool_id'] == 'create_garment':
                    from .garment_patterns import audit_garment
                    pattern_path = confined(output, oid+'.pattern.json')
                    pattern = load(pattern_path)
                    if (pattern['garment_type'] != p['garment_type'] or pattern['dimensions_m'] != p['dimensions'] or
                            pattern['resolution_m'] != p['resolution']):
                        raise ValueError('garment paper pattern differs from the frozen generation request')
                    generation_audit = audit_garment(rest, pattern)
                    if mesh['faces'] != rest['faces'] or mesh['face_uv'] != rest['face_uv'] or mesh['texcoords'] != rest['texcoords']:
                        raise ValueError('assembled garment topology/material coordinates changed in world export')
                regions = {}
                for region_id, selector in p["regions"].items():
                    indices = list(range(len(mesh["vertices"]))) if selector["kind"] == "all" else selector["indices"]
                    if not indices or len(set(indices)) != len(indices) or any(type(i) is not int or not 0 <= i < len(mesh["vertices"]) for i in indices):
                        raise ValueError("exported region has invalid, duplicate or empty membership")
                    regions[region_id] = {"selector": selector, "entity_kind": "vertex", "indices": indices, "asset_sha256": mesh["sha256"], "selection_space": "rest"}
                geometry.pop("surface_faces")
                asset = {"path": "artifacts/"+oid+extension, "sha256": mesh["sha256"], "rest_sha256": rest["sha256"],
                         "format_profile": profile, "representation": p["representation"], "motion_mode": p["motion_mode"],
                         "mechanical_role": p["mechanical_role"], "task_role": p["task_role"], "units": "m", "geometry": geometry, "regions": regions,
                         "source": op.get("source_asset", {"kind": "generated_by_registered_tool", "script_sha256": result["backend_script_sha256"]})}
                if mesh["texcoords"]:
                    asset["material_coordinate_digest"] = digest({"texcoords": mesh["texcoords"], "face_uv": mesh["face_uv"]})
                if op['tool_id']=='instantiate_garment' and op['tool_version']=='1.1':
                    asset['refinement']={'profile':'uniform-shared-edge-split-v1','levels':p['refinement_levels'],
                        'source_vertex_count':len(op['resolved_mesh']['vertices']),
                        'source_triangle_count':len(op['resolved_mesh']['faces']),
                        'original_vertex_ids_preserved_as_prefix':True,
                        'separate_uv_seams_preserved':True,'coincident_vertices_welded':False,
                        'generator_sha256':file_digest(Path(__file__).with_name('mesh_refinement.py'))}
                if generation_audit is not None:
                    asset["generation_audit"] = generation_audit
                    asset["source"].update(mesh_profile=p["mesh_profile"],
                        generator_sha256=file_digest(Path(__file__).with_name('garment_patterns.py' if op['tool_id'] == 'create_garment' else 'tet_sphere.py')), mesh_inputs=[])
                    if op['tool_id'] == 'create_garment':
                        asset['pattern'] = {'path': 'artifacts/'+oid+'.pattern.json', 'sha256': file_digest(pattern_path),
                                            'schema_version': pattern['schema_version'], 'pattern_digest': digest(pattern)}
                motion = output/(oid+".motion.npz")
                if motion.exists():
                    asset["motion"] = read_motion(motion, "fixed-topology-npz-v1" if p['representation']=='kinematic_surface' else "rigid-pose-npz-v1", budgets["max_disk_bytes"])
                result["assets"][oid] = asset
            result["intent_audit"] = audit_intent(self.request, proposal, result["assets"], audit)
            phase = "package_binding"
            result["status"] = "PRODUCED" if result["intent_audit"]["status"] == "PASS" else "INTENT_UNRESOLVED" if result["intent_audit"]["status"] == "UNRESOLVED" else "INTENT_REJECTED"
            package = copy.deepcopy(proposal["scene_package"])
            if package["assets"]:
                raise ValueError("production v1 requires generated asset inventory, not predeclared result hashes")
            for oid, asset in result["assets"].items():
                package["assets"].append({"asset_id": oid, "path": asset["path"], "sha256": asset["sha256"], "visibility": "construction",
                                          "role": asset["task_role"], "format_profile": asset["format_profile"]})
            package["access"]["construction_asset_ids"] = list(result["assets"])
            # The old approval cannot cover newly produced bytes. Registration
            # needs a fresh owner confirmation of this exact materialized package.
            package["definition_status"] = "draft"
            package["production_binding"] = {"request_digest": result["request_digest"], "proposal_digest": result["proposal_digest"],
                                               "intent_audit_digest": result["independent_audit_digest"], "backend_script_sha256": result["backend_script_sha256"]}
            immutable_json(self.root/"scene_package.draft.json", package)
            result["produced_package_digest"] = digest(package)
            result["publication_ready"] = False
            result["publication_gap"] = "explicit owner confirmation of newly produced package bytes required"
            result["note"] = "No solver acceptance or package registration is inferred from production. Owner registration remains explicit."
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            result.update(status="TOOL_ERROR", failure_domain=phase, reason="{}: {}".format(type(exc).__name__, exc), publication_ready=False)
        result["wall_seconds"] = time.monotonic()-started
        result["artifacts"] = {p.relative_to(self.root).as_posix(): {"sha256": file_digest(p), "bytes": p.stat().st_size}
                               for p in sorted(self.root.rglob("*")) if p.is_file() and not p.is_symlink()}
        immutable_json(self.root/"production_result.json", result)
        return result


def register_production(root, registry, confirmation):
    """Owner-only explicit handoff into the existing registration/freeze path."""
    from .contracts.strict_io import load
    from .contracts.scene_package import register_scene_package
    from .contracts.records import RecordStore, seal, artifact_reference
    root = Path(root).absolute()
    result = load(confined(root, "production_result.json"))
    if result["status"] != "PRODUCED" or result["intent_audit"]["status"] != "PASS" or result["production_code_digest"] != production_code_digest():
        raise ValueError("current production and independent intent audit required before registration")
    for relative, entry in result["artifacts"].items():
        if file_digest(confined(root, relative)) != entry["sha256"]:
            raise ValueError("production evidence/asset changed before registration")
    package = load(root/"scene_package.draft.json")
    if digest(package) != result["produced_package_digest"]:
        raise ValueError("produced package identity changed")
    package["definition_status"] = "confirmed"
    # This confirmation must be supplied by the execution owner, not manufactured
    # by the proposal/model. Its authority still depends on deployment isolation.
    path = register_scene_package(package, registry, confirmation)
    store = RecordStore(root/"protocol_records")
    ref = store.put(seal("S", package["package_id"]+"@"+package["package_version"],
             {"package_ref": artifact_reference(digest(package), "application/cba-scene-package+canonical-json"),
              "production_ref": artifact_reference(file_digest(root/"production_result.json"), "application/cba-production-result+json"),
              "intent_audit_ref": artifact_reference(file_digest(root/"independent_intent.json"), "application/cba-independent-intent+json")},
             "package-owner", [confirmation["author"]]))
    immutable_json(root/"registration_receipt.json", {"registered_package": str(path), "package_digest": digest(package), "record_ref": ref})
    return path


def verified_production_binding(binding, instance):
    """Verify upstream identity before carrying it into downstream S/T/X.

    This establishes lineage, not reviewer independence or scientific truth.
    Old sessions with no production binding retain their explicit legacy gap.
    """
    from .contracts.strict_io import load
    exact_fields(binding, {"root", "result_sha256", "receipt_sha256"})
    root = Path(binding["root"])
    result_path = confined(root, "production_result.json")
    receipt_path = confined(root, "registration_receipt.json")
    if file_digest(result_path) != binding["result_sha256"] or file_digest(receipt_path) != binding["receipt_sha256"]:
        raise ValueError("upstream production/registration identity changed")
    result, receipt = load(result_path), load(receipt_path)
    if result["status"] != "PRODUCED" or result["intent_audit"]["status"] != "PASS":
        raise ValueError("unresolved/rejected production cannot authorize a scene session")
    for relative, entry in result["artifacts"].items():
        if file_digest(confined(root, relative)) != entry["sha256"]:
            raise ValueError("upstream production artifact changed: " + relative)
    package = load(confined(root, "scene_package.draft.json"))
    if digest(package) != result["produced_package_digest"]:
        raise ValueError("upstream generated package changed")
    package["definition_status"] = "confirmed"
    if (digest(package) != instance["package_digest"] or receipt["package_digest"] != instance["package_digest"] or
            package["assets"] != instance["assets"]):
        raise ValueError("upstream package/assets do not match this frozen instance")
    return {"production_sha256": file_digest(result_path), "intent_sha256": file_digest(root/"independent_intent.json"),
            "status": result["intent_audit"]["status"], "reviewer": load(root/"independent_intent.json")["reviewer"]}
