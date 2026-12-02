from pathlib import Path

from .fields import ADAPTER_CHECK_FIELDS
from ..utils import read_json, write_csv


PHYSICAL_FIELD_HINTS = [
    "contact",
    "friction",
    "material",
    "young",
    "density",
    "integrator",
    "integration",
    "time_step",
    "frame_time",
    "dt",
    "tolerance",
    "stopping",
    "collision",
]

NON_PHYSICAL_HINTS = [
    "output",
    "export",
    "log",
    "parser",
    "postprocess",
    "trace",
    "path",
    "file",
    "directory",
    "telemetry",
]


def mapping_contract_context():
    """Public authoring vocabulary, not a filled mapping or capability proof.

    Builders should not need to reverse-engineer our validator to discover its
    JSON layout. This contract is common to all repositories and Skill arms;
    validate_mapping_bindings remains the authority for actual source support.
    """
    return {
        'version': 'scene-mapping-authoring-v1',
        'mapping': {
            'instance_digest': 'Exact frozen instance digest.',
            'repository_version': 'Version identity of the investigated implementation; identical in capabilities.',
            'roles': 'Object keyed by every frozen role name, with a role_binding below.',
            'capability_contract_version': 'Use capability_contract.version when operations are required.',
            'combo_id': 'Optional nonempty string; omit to let the owner derive candidate identity.'},
        'role_binding': {
            'capability_id': 'ID of a source-supported capability node.',
            'object_ids': 'Nonempty unique runtime object IDs in frozen semantic order; disjoint across roles.',
            'field_path': 'Exact native/config consumer field, identical to the capability node.',
            'data_type': 'Nonempty field type, identical to the capability node.',
            'unit': 'Nonempty field unit (dimensionless if appropriate), identical to the node.',
            'entrypoint': 'Nonempty consuming entrypoint, identical to the node.',
            'mode': 'Exact frozen role mode, supported by the node.',
            'representation': 'One representation supported by both frozen role and node.',
            'verified_features': 'List of descriptions present in node.features; not operation evidence.',
            'verified_operations': 'Operation IDs required by capability_contract.required_by_role.'},
        'capabilities': {
            'repository_version': 'Same investigated version identity as mapping.',
            'capability_contract_version': 'Same operation contract version as mapping.',
            'capabilities': 'Array of capability_node objects with distinct capability_id values.'},
        'capability_node': {
            'capability_id': 'Unique investigator-chosen identifier, referenced by role bindings.',
            'status': 'supported only with source evidence; unknown/unsupported does not admit construction.',
            'field_path': 'Exact consumer field used in matching bindings.',
            'data_type': 'Field type used in matching bindings.',
            'unit': 'Field unit used in matching bindings.',
            'entrypoint': 'Consumer used in matching bindings.',
            'modes': 'List of mechanical modes actually supported by this field.',
            'representations': 'List of physical representations actually supported.',
            'features': 'List of descriptive feature names, not behavioral proof.',
            'source_refs': 'Nonempty array of source_ref below; read the actual consuming code.',
            'operations': 'Object keyed by operation ID; record layout is in capability_contract.registry.'},
        'source_ref': {'path': 'Real repository-relative path, not /inputs delivery alias.',
            'sha256': 'Exact original file SHA256 from the approved source catalog.',
            'symbol': 'Nonempty symbol literally present on the cited line.',
            'line': 'One-based integer source line containing that symbol.',
            'profile_source_id': 'Optional: exact source ID in the owner-registered native profile for an outside-repository '
                'anchor. Preserve its path/sha256/symbol/line exactly; no arbitrary root/path grant.'},
        'owner_fields': 'Do not invent candidate_digest or execution authority. The owner fingerprints '
            'the admitted candidate and verifies runtime evidence independently.',
        'native_binding': 'If native_binding_contract is present, also supply its task-level '
            'profile/effect/observation bindings; this vocabulary does not waive that contract.'}


def _flatten(value, prefix=""):
    rows = []
    if isinstance(value, dict):
        for key, item in value.items():
            path = "{}.{}".format(prefix, key) if prefix else str(key)
            rows.extend(_flatten(item, path))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            path = "{}[{}]".format(prefix, idx)
            rows.extend(_flatten(item, path))
    else:
        rows.append(prefix)
    return rows


def _field_category(field):
    text = str(field or "").lower()
    # Artifact fields can legitimately include physical nouns (for example,
    # ``contact_proxy_trace``).  Their trace/path/file semantics take
    # precedence because they describe evidence locations, not solver knobs.
    if any(token in text for token in NON_PHYSICAL_HINTS):
        return "logging_export_parser_postprocess"
    if any(token in text for token in PHYSICAL_FIELD_HINTS):
        return "physical_or_solver_field"
    return "scene_adapter_or_config_field"


def _node_match(field, graph):
    # A parent token is not support for an invented child field. Configuration
    # keys are case-sensitive; labels/descriptions are not binding evidence.
    matches = []
    for node in graph.get("nodes", []):
        fields = [node.get(key) for key in ("node_id", "field_path", "config_field", "adapter_field")]
        fields.extend(node.get("adapter_fields", []) or [])
        if field in fields:
            matches.append(node)
    return matches[0] if len(matches) == 1 else None


def _evidence_label(node):
    if not node:
        return "unavailable"
    evidence = node.get("evidence", []) or []
    if not evidence:
        return "unavailable"
    return "; ".join(str(ev.get("location_label", "unavailable")) for ev in evidence[:3])


def check_adapter_against_graph(graph, scene_adapter):
    if isinstance(scene_adapter, (str, Path)):
        path = Path(scene_adapter)
        if not path.exists():
            return []
        adapter = read_json(path)
    else:
        adapter = scene_adapter or {}
    solver = graph.get("solver", {}).get("name", "unavailable")
    case_slug = graph.get("case", {}).get("case_slug", "unavailable")
    rows = []
    for field in _flatten(adapter):
        category = _field_category(field)
        node = _node_match(field, graph)
        if node:
            status = "PASS" if node.get("status") == "supported" and node.get("evidence") else "WARN"
            decision = "field is represented in capability graph with status={}".format(node.get("status"))
            graph_node = node.get("node_id", "unavailable")
            evidence = _evidence_label(node)
        elif category == "logging_export_parser_postprocess":
            status = "WARN"
            decision = "non-physical output/logging/parser field lacks exact graph node; review but do not block physics boundary"
            graph_node = "unavailable"
            evidence = "unavailable"
        elif category == "physical_or_solver_field":
            status = "FAIL"
            decision = "physical or solver-control adapter field is unsupported by capability graph"
            graph_node = "unavailable"
            evidence = "unavailable"
        else:
            status = "WARN"
            decision = "scene adapter field has no exact graph support; requires author or Agent review"
            graph_node = "unavailable"
            evidence = "unavailable"
        rows.append(
            {
                "solver": solver,
                "case_slug": case_slug,
                "adapter_field": field,
                "field_category": category,
                "graph_node": graph_node,
                "status": status,
                "evidence": evidence,
                "decision": decision,
            }
        )
    return rows


def validate_mapping_bindings(instance, mapping, capabilities, repository_root, required_operations=None, native_context=None, source_roots=None):
    """Exact, version-bound capabilities. Source support != runtime success."""
    from ..contracts.scene_package import approved_file, file_digest
    issues = []
    from .operations import validate_operations, check_source_ref, profile_source_anchors
    registered_sources = profile_source_anchors(native_context, source_roots)
    try:
        validate_operations(instance, mapping, capabilities, repository_root, required_operations, registered_sources)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        issues.append({'status': 'UNAVAILABLE', 'reason': 'operation contract: '+str(exc)})
    if "combo_id" in mapping and (not isinstance(mapping["combo_id"], str) or not mapping["combo_id"].strip()):
        issues.append({"status": "ERROR", "reason": "supplied combo_id must be a nonempty string"})
    nodes = {n["capability_id"]: n for n in capabilities.get("capabilities", [])}
    if len(nodes) != len(capabilities.get("capabilities", [])):
        issues.append({"status": "ERROR", "reason": "duplicate capability IDs"})
    if mapping.get("repository_version") != capabilities.get("repository_version"):
        issues.append({"status": "UNAVAILABLE", "reason": "repository version mismatch"})
    if mapping.get("instance_digest") != instance["instance_digest"]:
        issues.append({"status": "UNAVAILABLE", "reason": "instance mismatch"})
    seen = set()
    for name, role in instance["roles"].items():
        binding = mapping.get("roles", {}).get(name, {})
        node = nodes.get(binding.get("capability_id"))
        row = {"role": name, "status": "PASS", "reason": "exact source-supported binding"}
        if not node:
            row.update(status="UNAVAILABLE", reason="capability not investigated or unregistered")
        elif node.get("status") != "supported":
            row.update(status="UNSUPPORTED" if node.get("status") == "unsupported" else "UNAVAILABLE",
                       reason=node.get("gap", "capability only partially investigated"))
        else:
            if not set(binding.get("verified_features", [])).issubset(set(node.get("features", []))):
                row.update(status="UNAVAILABLE", reason="claimed feature is not in verified capability")
            for key in ("field_path", "data_type", "unit", "entrypoint"):
                if not binding.get(key) or binding.get(key) != node.get(key):
                    row.update(status="UNAVAILABLE", reason="exact binding mismatch: " + key)
            if binding.get("mode") != role["mode"] or binding.get("mode") not in node.get("modes", []):
                row.update(status="FAIL", reason="physical/driver mode mismatch; animation is not free dynamics")
            if (binding.get("representation") not in role["representations"] or
                    binding.get("representation") not in node.get("representations", [])):
                row.update(status="UNSUPPORTED", reason="representation not supported by task and capability")
            refs = node.get("source_refs", [])
            if not refs:
                row.update(status="UNAVAILABLE", reason="capability lacks exact source anchors")
            for ref in refs:
                try:
                    check_source_ref(ref, repository_root, registered_sources)
                except (ValueError, KeyError, OSError) as exc:
                    row.update(status="UNAVAILABLE", reason=str(exc))
        ids = binding.get("object_ids", [])
        if not ids or len(ids) != len(set(ids)) or seen.intersection(ids):
            row.update(status="UNAVAILABLE", reason="missing, duplicate or ambiguous runtime IDs")
        seen.update(ids)
        if row["status"] != "PASS":
            issues.append(row)
    report = {"valid": not issues, "issues": issues,
              "validation_level": "source_binding_only; runtime objects still require observation"}
    if native_context is not None or 'native_binding' in mapping:
        from .native_binding import validate_native_task_binding
        context = native_context or {}
        readiness = validate_native_task_binding(instance, mapping, context.get('profile'), context.get('observer'), repository_root,
                                                registered_sources=registered_sources)
        report['native_readiness'] = readiness
        issues.extend(readiness['issues'])
        report['valid'] = not issues
    return report


def write_adapter_check(graph, agent_dir):
    agent_dir = Path(agent_dir)
    candidates = [
        agent_dir / "baseline_scene_adapter.json",
        agent_dir / "scene_adapter.json",
    ]
    rows = []
    for path in candidates:
        if path.exists():
            rows = check_adapter_against_graph(graph, path)
            break
    write_csv(agent_dir / "capability_graph_guided_adapter_check.csv", ADAPTER_CHECK_FIELDS, rows)
    return rows
