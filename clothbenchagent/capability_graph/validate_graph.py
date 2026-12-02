from pathlib import Path

try:
    import jsonschema
except Exception:  # pragma: no cover
    jsonschema = None

from .build_graph import load_capability_graph
from .fields import (
    EDGE_TYPES,
    EVIDENCE_TYPE_VALUES,
    FORBIDDEN_PHYSICAL_BOUNDARY_TERMS,
    GRAPH_STATUS_VALUES,
    NODE_STATUS_VALUES,
    NODE_TYPES,
    SOURCE_BASIS_VALUES,
)
from ..contracts import load_contract
from ..utils import read_json


def _load_graph(graph):
    if isinstance(graph, dict):
        return graph
    return load_capability_graph(graph)


def _load_contract(task_contract):
    if not task_contract:
        return {}
    if isinstance(task_contract, dict):
        return task_contract
    path = Path(task_contract)
    return load_contract(path) if path.exists() else {}


def _finding(findings, severity, category, field, message, action):
    findings.append(
        {
            "finding_id": "CAPGRAPH-{0:03d}".format(len(findings) + 1),
            "severity": severity,
            "category": category,
            "field": field,
            "message": message,
            "recommended_action": action,
        }
    )


def _status(findings):
    if any(row["severity"] == "FAIL" for row in findings):
        return "FAIL"
    if any(row["severity"] == "WARN" for row in findings):
        return "WARN"
    return "PASS"


def _mode(contract, graph):
    mode = contract.get("execution_policy", {}).get("mode")
    if mode:
        return mode
    return graph.get("execution_mode", "execute")


def _node_types(graph):
    return [node.get("node_type") for node in graph.get("nodes", [])]


def _node_text(node):
    return " ".join(str(node.get(key, "")) for key in ["node_id", "node_type", "label", "canonical_requirement", "satisfies_contract_field", "reason"]).lower()


def _has_node_for(graph, tokens, node_types=None, allow_unavailable=True):
    tokens = [str(token).lower() for token in tokens if token]
    for node in graph.get("nodes", []):
        if node_types and node.get("node_type") not in node_types:
            continue
        if not allow_unavailable and node.get("status") in ("unavailable", "requires_author_decision"):
            continue
        text = _node_text(node)
        if any(token in text for token in tokens):
            return node
    return None


def _evidence_or_metadata_mentions(item, token):
    needle = str(token or "").lower()
    if not needle:
        return False
    metadata = " ".join(str(value) for value in item.values() if not isinstance(value, (list, dict))).lower()
    if needle in metadata:
        return True
    for ev in item.get("evidence", []) or []:
        text = " ".join(str(value) for value in ev.values()).lower()
        if needle in text:
            return True
    return False


def _action_support_node(graph, action_id):
    allowed_types = ["MotionType", "TransformField", "SceneAdapterField", "AuthorDecisionField", "UnavailableField"]
    for node in graph.get("nodes", []):
        if node.get("node_type") not in allowed_types:
            continue
        if node.get("node_type") == "AuthorDecisionField" and node.get("status") != "requires_author_decision":
            continue
        if _evidence_or_metadata_mentions(node, action_id):
            return node
    allowed_edges = {
        "OBJECT_TYPE_SUPPORTS_MOTION_TYPE",
        "LOADING_BODY_SUPPORTS_MOTION",
        "CONFIG_FIELD_MAPS_TO_CANONICAL_REQUIREMENT",
        "SCENE_ADAPTER_FIELD_BINDS_CONFIG_FIELD",
    }
    for edge in graph.get("edges", []):
        if edge.get("edge_type") in allowed_edges and _evidence_or_metadata_mentions(edge, action_id):
            return edge
    return None


def _evidence_ok(item):
    evidence = item.get("evidence", [])
    if not evidence:
        return False
    for ev in evidence:
        if not ev.get("location_label"):
            return False
    return True


def _schema_validate(graph, findings):
    if jsonschema is None:
        _finding(findings, "WARN", "schema_validation", "solver_capability_graph.schema.json", "jsonschema unavailable; fallback validation used.", "Install jsonschema for formal schema validation if needed.")
        return
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "solver_capability_graph.schema.json"
    if not schema_path.exists():
        _finding(findings, "WARN", "schema_validation", "solver_capability_graph.schema.json", "Capability graph schema file missing.", "Include solver_capability_graph.schema.json.")
        return
    try:
        jsonschema.validate(graph, read_json(schema_path))
    except Exception as exc:
        _finding(findings, "FAIL", "schema_validation", "solver_capability_graph.json", "JSON Schema validation failed: {}".format(exc), "Repair graph structure.")


def validate_capability_graph(graph, task_contract=None, scene_adapter=None):
    graph = _load_graph(graph)
    contract = _load_contract(task_contract)
    findings = []
    _schema_validate(graph, findings)

    graph_status = graph.get("graph_status")
    mode = _mode(contract, graph)
    if graph_status not in GRAPH_STATUS_VALUES:
        _finding(findings, "FAIL", "graph_status", "graph_status", "Invalid graph_status '{}'.".format(graph_status), "Use a documented graph_status value.")
    if graph_status == "unavailable":
        _finding(
            findings,
            "FAIL" if mode == "execute" else "WARN",
            "graph_unavailable",
            "graph_status",
            "Capability graph is unavailable: {}".format(graph.get("reason", "unavailable")),
            "Write an Agent-authored graph or inventory-based partial graph.",
        )
    if graph.get("created_by") == "framework_synthesized_from_inventories":
        _finding(
            findings,
            "WARN",
            "fallback_synthesized_graph",
            "created_by",
            "Agent-authored capability graph missing; framework synthesized a partial graph from inventory artifacts.",
            "Prefer Agent-authored solver_capability_graph.json for Framework evidence.",
        )

    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    node_types = _node_types(graph)
    if "SolverRepository" not in node_types:
        _finding(findings, "FAIL", "missing_required_node", "SolverRepository", "No SolverRepository node is present.", "Inspect solver repository or record unavailable.")
    if mode == "execute" and "Runner" not in node_types and "NativeDriver" not in node_types:
        _finding(findings, "FAIL", "missing_required_node", "Runner", "No Runner or NativeDriver node is present for execute mode.", "Inspect solver native runner or record unavailable.")
    if mode == "execute" and "SceneLoader" not in node_types and "ConfigParser" not in node_types:
        _finding(findings, "FAIL", "missing_required_node", "SceneLoader", "No SceneLoader or ConfigParser node is present for execute mode.", "Record scene loading/config parsing evidence or fixed-scene limitation.")
    if mode == "execute" and not any(t in node_types for t in ["Exporter", "OutputDirectory", "OutputArtifact", "MeshFrameOutput", "LogOutput", "CSVOutput"]):
        _finding(findings, "FAIL", "missing_required_node", "Exporter", "No output/export node is present for execute mode.", "Record solver output/export capability or unavailable status.")
    if graph_status == "complete" and not edges:
        _finding(findings, "FAIL", "missing_edges", "edges", "Complete graph has zero edges.", "Connect capabilities with evidence-bearing edges.")

    node_ids = set()
    for idx, node in enumerate(nodes):
        node_id = node.get("node_id")
        if not node_id:
            _finding(findings, "FAIL", "node_schema", "nodes[{}].node_id".format(idx), "Node is missing node_id.", "Add stable node_id.")
        if node_id in node_ids:
            _finding(findings, "FAIL", "node_schema", node_id, "Duplicate node_id.", "Make node_id values unique.")
        node_ids.add(node_id)
        if node.get("node_type") not in NODE_TYPES:
            _finding(findings, "FAIL", "node_schema", node_id or "nodes[{}]".format(idx), "Invalid node_type '{}'.".format(node.get("node_type")), "Use an allowed capability graph node type.")
        if node.get("status") not in NODE_STATUS_VALUES:
            _finding(findings, "FAIL", "node_schema", node_id or "nodes[{}]".format(idx), "Invalid node status '{}'.".format(node.get("status")), "Use an allowed node status.")
        if node.get("source_basis") not in SOURCE_BASIS_VALUES:
            _finding(findings, "FAIL", "node_schema", node_id or "nodes[{}]".format(idx), "Invalid source_basis '{}'.".format(node.get("source_basis")), "Use an allowed source_basis.")
        if node.get("status") == "supported" and not _evidence_ok(node):
            _finding(findings, "FAIL", "missing_evidence", node_id, "Supported node has no usable evidence.", "Attach source, README, native example, runner, config, or author evidence.")
        if node.get("status") == "supported" and node.get("source_basis") == "unavailable":
            _finding(findings, "FAIL", "status_basis_conflict", node_id, "supported node cannot use source_basis=unavailable.", "Use unavailable status or provide evidence.")
        if node.get("status") == "supported" and node.get("source_basis") == "agent_inferred":
            _finding(findings, "WARN", "agent_inferred_support", node_id, "Supported node relies only on agent_inferred source basis.", "Pair inference with source, README, native example, or command evidence.")
        for ev in node.get("evidence", []) or []:
            if ev.get("evidence_type") not in EVIDENCE_TYPE_VALUES:
                _finding(findings, "WARN", "evidence_schema", node_id, "Unknown evidence_type '{}'.".format(ev.get("evidence_type")), "Use a documented evidence_type.")
            if ev.get("confidence") == "low":
                _finding(findings, "WARN", "low_confidence_evidence", node_id, "Evidence confidence is low.", "Add stronger source evidence if possible.")

    for idx, edge in enumerate(edges):
        edge_id = edge.get("edge_id") or "edges[{}]".format(idx)
        if edge.get("edge_type") not in EDGE_TYPES:
            _finding(findings, "FAIL", "edge_schema", edge_id, "Invalid edge_type '{}'.".format(edge.get("edge_type")), "Use an allowed capability graph edge type.")
        if edge.get("source") not in node_ids or edge.get("target") not in node_ids:
            _finding(findings, "FAIL", "edge_schema", edge_id, "Edge references missing source or target node.", "Ensure edge source/target node IDs exist.")
        if edge.get("status") == "supported" and not _evidence_ok(edge):
            _finding(findings, "FAIL", "missing_evidence", edge_id, "Supported edge has no usable evidence.", "Attach evidence to supported edges.")

    _validate_contract_coverage(graph, contract, findings)
    _validate_physical_boundary(graph, findings)

    if scene_adapter:
        from .adapter_check import check_adapter_against_graph

        rows = check_adapter_against_graph(graph, scene_adapter)
        for row in rows:
            if row.get("status") == "FAIL":
                _finding(findings, "FAIL", "adapter_unsupported_field", row.get("adapter_field", "adapter"), row.get("decision", "unsupported adapter field"), "Bind adapter fields to graph-supported nodes or mark author decision.")
            elif row.get("status") == "WARN":
                _finding(findings, "WARN", "adapter_field_warning", row.get("adapter_field", "adapter"), row.get("decision", "adapter field warning"), "Review adapter-field support.")

    if not any(row["severity"] == "FAIL" for row in findings):
        _finding(findings, "PASS", "capability_graph", "solver_capability_graph.json", "Capability graph has no blocking validation findings.", "Keep graph synchronized with Agent source inspection and adapter fields.")

    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for row in findings:
        counts[row["severity"]] = counts.get(row["severity"], 0) + 1
    return {
        "status": _status(findings),
        "counts": counts,
        "findings": findings,
    }


def _validate_contract_coverage(graph, contract, findings):
    if not contract:
        _finding(findings, "WARN", "contract_coverage", "task_contract", "Task contract unavailable; coverage checks are limited.", "Provide contracts/task_contract.yaml.")
        return
    object_types = ["ObjectType", "ClothObject", "SupportObject", "LoadingBody", "UnavailableField", "AuthorDecisionField"]
    generic_action_runner_seen = any(
        node.get("node_type") in ("Runner", "NativeDriver") and node.get("status") in ("supported", "partially_supported")
        for node in graph.get("nodes", [])
    )
    for obj in contract.get("canonical_scene", {}).get("required_objects", []) or []:
        req_id = obj.get("object_id", "")
        semantic = obj.get("semantic_role", "")
        node = _has_node_for(graph, [req_id, semantic], object_types)
        if node is None:
            _finding(findings, "FAIL", "missing_canonical_requirement", req_id, "No graph node covers required object '{}'.".format(req_id), "Map required object to supported, unavailable, or author-decision node.")
        elif node.get("status") == "requires_author_decision":
            _finding(findings, "WARN", "canonical_requirement_author_decision", req_id, "Required object '{}' requires author decision.".format(req_id), "Create human-review evidence before paper use.")
    for action in contract.get("canonical_scene", {}).get("required_actions", []) or []:
        req_id = action.get("action_id", "")
        node = _action_support_node(graph, req_id)
        if node is None:
            _finding(findings, "FAIL", "missing_canonical_requirement", req_id, "No graph node covers required action '{}'.".format(req_id), "Map required action to MotionType, TransformField, SceneAdapterField, UnavailableField, AuthorDecisionField, or action-referenced edge evidence.")
            if generic_action_runner_seen:
                _finding(findings, "WARN", "generic_runner_not_action_evidence", req_id, "Generic Runner/NativeDriver evidence exists but does not explicitly map required action '{}'.".format(req_id), "Add MotionType, TransformField, SceneAdapterField, AuthorDecisionField, UnavailableField, or action-referenced edge evidence.")
        elif node.get("status") == "requires_author_decision":
            _finding(findings, "WARN", "canonical_requirement_author_decision", req_id, "Required action '{}' requires author decision.".format(req_id), "Create human-review evidence before paper use.")

    telemetry_policy = contract.get("telemetry_contract", {})
    missing_policy = telemetry_policy.get("missing_field_policy")
    telemetry_types = ["TelemetryField", "StatusField", "TimingField", "OutputArtifact", "UnavailableField", "FailureStatusField", "ContactProxyField", "GeometryProxyField", "IterationField"]
    for field in telemetry_policy.get("required_fields", []) or []:
        node = _has_node_for(graph, [field], telemetry_types)
        if node is None:
            _finding(findings, "FAIL", "missing_telemetry_mapping", field, "Required telemetry field '{}' has no graph mapping.".format(field), "Map required telemetry to exporter/parser output or unavailable node.")
        elif node.get("status") == "unavailable" and missing_policy == "write_unavailable":
            _finding(findings, "WARN", "telemetry_unavailable", field, "Required telemetry field '{}' is unavailable but contract permits write_unavailable.".format(field), "Write unavailable in normalized telemetry and keep claim boundary.")


def _validate_physical_boundary(graph, findings):
    for node in graph.get("nodes", []):
        text = _node_text(node).replace("-", "_").replace(" ", "_")
        if any(term in text for term in FORBIDDEN_PHYSICAL_BOUNDARY_TERMS):
            if node.get("node_type") != "ForbiddenPhysicalModification" or node.get("status") != "forbidden":
                _finding(findings, "FAIL", "unsafe_physical_boundary", node.get("node_id", "node"), "Graph appears to authorize or expose forbidden physical modification '{}'. ".format(node.get("label", "")), "Represent forbidden physical changes only as ForbiddenPhysicalModification nodes with status=forbidden.")
    for edge in graph.get("edges", []):
        text = " ".join(str(edge.get(key, "")) for key in ["edge_id", "edge_type", "source", "target", "label"]).lower().replace("-", "_").replace(" ", "_")
        if any(term in text for term in FORBIDDEN_PHYSICAL_BOUNDARY_TERMS) and edge.get("edge_type") not in ("ACTION_FORBIDDEN_BY_CONTRACT", "REPAIR_FORBIDDEN_BY_CONTRACT"):
            _finding(findings, "FAIL", "unsafe_physical_boundary", edge.get("edge_id", "edge"), "Graph edge may allow forbidden physical modification.", "Use ACTION_FORBIDDEN_BY_CONTRACT or REPAIR_FORBIDDEN_BY_CONTRACT for forbidden operations.")
