from datetime import datetime
from pathlib import Path
import csv

from .fields import GRAPH_SCHEMA_VERSION
from ..contracts import load_contract
from ..utils import ensure_dir, read_csv, read_json, read_text, write_json


def _utc_now():
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _safe_node_id(prefix, value):
    raw = str(value or "unavailable").strip().lower()
    cleaned = []
    for ch in raw:
        if ch.isalnum():
            cleaned.append(ch)
        else:
            cleaned.append("_")
    return "{}_{}".format(prefix, "_".join("".join(cleaned).split("_")) or "unavailable")


def _evidence(evidence_type, location_label, detail, confidence="medium"):
    return {
        "evidence_type": evidence_type,
        "location_label": location_label or "unavailable",
        "detail": detail or "unavailable",
        "confidence": confidence,
    }


def _node(node_id, node_type, label, status, source_basis, evidence=None, **extra):
    row = {
        "node_id": node_id,
        "node_type": node_type,
        "label": label,
        "status": status,
        "source_basis": source_basis,
        "evidence": evidence or [],
    }
    row.update(extra)
    return row


def _edge(edge_id, source, target, edge_type, status, evidence=None, **extra):
    row = {
        "edge_id": edge_id,
        "source": source,
        "target": target,
        "edge_type": edge_type,
        "status": status,
        "evidence": evidence or [],
    }
    row.update(extra)
    return row


def _contract_path(run_dir):
    path = Path(run_dir) / "contracts" / "task_contract.yaml"
    return path if path.exists() else None


def _load_contract_for_run(run_dir):
    path = _contract_path(run_dir)
    return load_contract(path) if path else {}


def find_agent_run_dir(run_dir):
    run_dir = Path(run_dir)
    manifest_path = run_dir / "run_case_manifest.json"
    if manifest_path.exists():
        manifest = read_json(manifest_path)
        direct = manifest.get("agent_run_dir")
        if direct and Path(direct).exists():
            return Path(direct)
        workspace = Path(manifest.get("workspace", run_dir / "workspace"))
        case_slug = manifest.get("case")
    else:
        manifest = {}
        workspace = run_dir / "workspace"
        case_slug = None
    if case_slug:
        preferred = workspace / "agent_runs" / "agent_{}".format(case_slug)
        if preferred.exists():
            return preferred
    root = workspace / "agent_runs"
    if root.exists():
        candidates = sorted(path for path in root.iterdir() if path.is_dir())
        if candidates:
            return candidates[0]
    return ensure_dir(root / "agent_{}".format(case_slug or "case"))


def _case_slug(run_dir, contract):
    if contract.get("case", {}).get("case_slug"):
        return contract["case"]["case_slug"]
    manifest = Path(run_dir) / "run_case_manifest.json"
    if manifest.exists():
        return read_json(manifest).get("case", "unavailable")
    return "unavailable"


def _solver_name(run_dir, contract):
    if contract.get("solver", {}).get("name"):
        return contract["solver"]["name"]
    manifest = Path(run_dir) / "run_case_manifest.json"
    if manifest.exists():
        return read_json(manifest).get("solver_name", "unavailable")
    return "unavailable"


def _base_graph(run_dir, contract, graph_status, created_by):
    run_dir = Path(run_dir)
    case_slug = _case_slug(run_dir, contract)
    return {
        "graph_schema_version": GRAPH_SCHEMA_VERSION,
        "solver": {
            "name": _solver_name(run_dir, contract),
            "repository_label": "solver_repo",
            "repository_path_label": "solver_repo",
            "inspection_status": "completed" if graph_status in ("complete", "partial") else "unavailable",
        },
        "case": {
            "case_slug": case_slug,
            "contract_id": contract.get("contract_id", "unavailable"),
            "task_contract": "contracts/task_contract.yaml" if contract else "unavailable",
        },
        "graph_status": graph_status,
        "created_by": created_by,
        "created_at": _utc_now(),
        "nodes": [],
        "edges": [],
        "canonical_requirements": [],
        "telemetry_requirements": [],
        "adapter_field_requirements": [],
        "graph_summary": {},
    }


def _add_unique(rows, row, key):
    existing = {item.get(key) for item in rows}
    if row.get(key) not in existing:
        rows.append(row)


def _inventory_exists(agent_dir):
    names = [
        "solver_config_field_inventory.csv",
        "runner_parameter_inventory.csv",
        "scene_loader_capability_matrix.csv",
        "reference_scene_candidates.csv",
        "selected_reference_driver.md",
    ]
    return any((agent_dir / name).exists() for name in names)


def _contract_requirements(graph, contract):
    solver = graph["solver"]["name"]
    case_slug = graph["case"]["case_slug"]
    for obj in contract.get("canonical_scene", {}).get("required_objects", []) or []:
        req_id = obj.get("object_id", "unavailable")
        graph["canonical_requirements"].append(
            {
                "solver": solver,
                "case_slug": case_slug,
                "requirement_type": "required_object",
                "requirement_id": req_id,
                "semantic_role": obj.get("semantic_role", "unavailable"),
            }
        )
    for action in contract.get("canonical_scene", {}).get("required_actions", []) or []:
        graph["canonical_requirements"].append(
            {
                "solver": solver,
                "case_slug": case_slug,
                "requirement_type": "required_action",
                "requirement_id": action.get("action_id", "unavailable"),
                "semantic_role": "action",
            }
        )
    for field in contract.get("telemetry_contract", {}).get("required_fields", []) or []:
        graph["telemetry_requirements"].append(
            {
                "solver": solver,
                "case_slug": case_slug,
                "required_field": field,
            }
        )


def _synthesize_from_inventories(run_dir, agent_dir, contract):
    graph = _base_graph(run_dir, contract, "partial", "framework_synthesized_from_inventories")
    nodes = graph["nodes"]
    edges = graph["edges"]
    repo_id = "repo_solver"
    _add_unique(
        nodes,
        _node(
            repo_id,
            "SolverRepository",
            graph["solver"]["name"],
            "supported",
            "agent_inferred",
            [_evidence("agent_inspection", "agent inventory artifacts", "Repository was inferred from Agent inventory outputs.", "medium")],
        ),
        "node_id",
    )

    runner_rows = read_csv(agent_dir / "runner_parameter_inventory.csv")
    runner_id = "runner_inferred"
    if runner_rows:
        _add_unique(
            nodes,
            _node(
                runner_id,
                "Runner",
                "inferred runner",
                "partially_supported",
                "agent_inferred",
                [_evidence("agent_inspection", "runner_parameter_inventory.csv", "Runner inferred from parameter inventory.", "medium")],
                limitation="Runner name may be synthesized from inventory rows.",
            ),
            "node_id",
        )
        edges.append(_edge("edge_repo_runner", repo_id, runner_id, "REPOSITORY_HAS_RUNNER", "partially_supported", [_evidence("agent_inspection", "runner_parameter_inventory.csv", "Inventory indicates runner parameters.", "medium")]))
        for idx, row in enumerate(runner_rows):
            name = row.get("parameter_name") or row.get("argument") or row.get("name") or "arg_{}".format(idx)
            arg_id = _safe_node_id("arg", name)
            nodes.append(
                _node(
                    arg_id,
                    "CommandLineArgument",
                    name,
                    "partially_supported",
                    row.get("source_basis") or "agent_inferred",
                    [_evidence("agent_inspection", "runner_parameter_inventory.csv", "Runner argument inventory row.", "medium")],
                    notes=row.get("notes", ""),
                )
            )
            edges.append(_edge("edge_runner_arg_{}".format(idx), runner_id, arg_id, "RUNNER_ACCEPTS_ARGUMENT", "partially_supported", [_evidence("agent_inspection", "runner_parameter_inventory.csv", "Runner accepts this parameter according to inventory.", "medium")]))

    selected_driver = read_text(agent_dir / "selected_reference_driver.md", "")
    if selected_driver:
        driver_id = "native_driver_selected"
        nodes.append(
            _node(
                driver_id,
                "NativeDriver",
                "selected reference driver",
                "partially_supported",
                "agent_inferred",
                [_evidence("agent_inspection", "selected_reference_driver.md", "Selected native/reference driver was recorded.", "medium")],
                limitation="Framework synthesized this node from Markdown driver selection evidence.",
            )
        )
        if any(node.get("node_id") == runner_id for node in nodes):
            edges.append(_edge("edge_runner_driver", runner_id, driver_id, "RUNNER_USES_NATIVE_DRIVER", "partially_supported", [_evidence("agent_inspection", "selected_reference_driver.md", "Selected native driver linked to inferred runner.", "medium")]))

    capability_rows = read_csv(agent_dir / "scene_loader_capability_matrix.csv")
    if capability_rows:
        loader_id = "scene_loader_inferred"
        parser_id = "config_parser_inferred"
        nodes.append(_node(loader_id, "SceneLoader", "inferred scene loader", "partially_supported", "agent_inferred", [_evidence("agent_inspection", "scene_loader_capability_matrix.csv", "Scene loader inferred from capability matrix.", "medium")], limitation="Synthesized from capability matrix."))
        nodes.append(_node(parser_id, "ConfigParser", "inferred config parser", "partially_supported", "agent_inferred", [_evidence("agent_inspection", "scene_loader_capability_matrix.csv", "Config parser inferred from capability matrix.", "medium")], limitation="Synthesized from capability matrix."))
        if any(node.get("node_id") == runner_id for node in nodes):
            edges.append(_edge("edge_runner_loader", runner_id, loader_id, "RUNNER_USES_SCENE_LOADER", "partially_supported", [_evidence("agent_inspection", "scene_loader_capability_matrix.csv", "Runner-loader link synthesized.", "medium")]))
        edges.append(_edge("edge_loader_parser", loader_id, parser_id, "SCENE_LOADER_USES_CONFIG_PARSER", "partially_supported", [_evidence("agent_inspection", "scene_loader_capability_matrix.csv", "Loader-parser link synthesized.", "medium")]))
        for idx, row in enumerate(capability_rows):
            cap = row.get("capability") or row.get("semantic_role") or "capability_{}".format(idx)
            available = str(row.get("available", row.get("mapping_status", ""))).lower()
            status = "supported" if available in ("yes", "supported", "available", "true") else "requires_author_decision" if "author" in available else "unavailable"
            node_type = _capability_node_type(cap)
            cap_id = _safe_node_id("cap", cap)
            evidence = [_evidence("agent_inspection", "scene_loader_capability_matrix.csv", "Capability matrix row: {}".format(cap), "medium")]
            nodes.append(_node(cap_id, node_type, cap, status, row.get("source_basis") or "agent_inferred", evidence, reason=row.get("notes", "")))
            if status == "supported":
                edges.append(_edge("edge_loader_cap_{}".format(idx), loader_id, cap_id, _edge_for_capability(node_type), "supported", evidence))

    field_rows = read_csv(agent_dir / "solver_config_field_inventory.csv")
    if field_rows:
        parser_id = "config_parser_inferred"
        if not any(node.get("node_id") == parser_id for node in nodes):
            nodes.append(_node(parser_id, "ConfigParser", "inferred config parser", "partially_supported", "agent_inferred", [_evidence("agent_inspection", "solver_config_field_inventory.csv", "Config parser inferred from field inventory.", "medium")], limitation="Synthesized from field inventory."))
        for idx, row in enumerate(field_rows):
            name = row.get("field_name") or row.get("semantic_role") or "field_{}".format(idx)
            available = str(row.get("available_for_mapping", row.get("mapping_status", ""))).lower()
            status = "supported" if available in ("yes", "supported", "available", "true") else "requires_author_decision" if "author" in available else "unavailable"
            node_type = _field_node_type(name, row.get("semantic_role", ""))
            field_id = _safe_node_id("field", name)
            evidence = [_evidence("agent_inspection", "solver_config_field_inventory.csv", "Config field inventory row: {}".format(name), "medium")]
            nodes.append(_node(field_id, node_type, name, status, row.get("source_basis") or "agent_inferred", evidence, reason=row.get("notes", "")))
            edges.append(_edge("edge_parser_field_{}".format(idx), parser_id, field_id, _field_edge_type(node_type), status, evidence))

    _add_contract_requirement_nodes(graph, contract, synthesized=True)
    _add_summary(graph)
    return graph


def _capability_node_type(capability):
    text = str(capability or "").lower()
    if "obj" in text or "vtk" in text or "asset format" in text:
        return "AssetFormat"
    if "mesh" in text:
        return "MeshLoader"
    if "motion" in text:
        return "MotionType"
    if "export" in text or "output" in text:
        return "Exporter"
    if "telemetry" in text or "time" in text:
        return "TelemetryField"
    if "cloth" in text:
        return "ClothObject"
    if "sphere" in text or "loading" in text:
        return "LoadingBody"
    if "support" in text or "plane" in text or "wedge" in text:
        return "SupportObject"
    return "ObjectType"


def _edge_for_capability(node_type):
    if node_type == "AssetFormat":
        return "SCENE_LOADER_SUPPORTS_ASSET_FORMAT"
    if node_type == "MeshLoader":
        return "MESH_LOADER_SUPPORTS_FORMAT"
    if node_type == "MotionType":
        return "OBJECT_TYPE_SUPPORTS_MOTION_TYPE"
    if node_type == "Exporter":
        return "RUNNER_WRITES_OUTPUT_ARTIFACT"
    if node_type.endswith("Object") or node_type in ("ObjectType", "LoadingBody"):
        return "SCENE_LOADER_SUPPORTS_OBJECT_TYPE"
    return "CONFIG_PARSER_EXPOSES_FIELD"


def _field_node_type(name, role):
    text = "{} {}".format(name, role).lower()
    if "friction" in text:
        return "FrictionField"
    if "contact" in text:
        return "ContactField"
    if "collision" in text:
        return "CollisionField"
    if "thickness" in text:
        return "ThicknessField"
    if "dbc" in text or "boundary" in text or "fixed" in text:
        return "BoundaryConditionField"
    if "material" in text or "young" in text or "density" in text:
        return "MaterialParameterField"
    if "dt" in text or "time_step" in text or "frame_time" in text:
        return "TimeStepField"
    if "frame" in text or "end_frame" in text:
        return "FrameCountField"
    if "tolerance" in text or "tol" in text:
        return "SolverToleranceField"
    if "output" in text or "export" in text or "log" in text:
        return "OutputArtifact"
    return "ConfigField"


def _field_edge_type(node_type):
    return {
        "FrictionField": "CONFIG_EXPOSES_FRICTION_FIELD",
        "ContactField": "CONFIG_EXPOSES_CONTACT_FIELD",
        "CollisionField": "CONFIG_EXPOSES_COLLISION_FIELD",
        "ThicknessField": "CONFIG_EXPOSES_THICKNESS_FIELD",
        "BoundaryConditionField": "CONFIG_EXPOSES_BOUNDARY_CONDITION_FIELD",
        "TimeStepField": "CONFIG_EXPOSES_TIME_STEP_FIELD",
        "FrameCountField": "CONFIG_EXPOSES_FRAME_COUNT_FIELD",
    }.get(node_type, "CONFIG_PARSER_EXPOSES_FIELD")


def _add_contract_requirement_nodes(graph, contract, synthesized=False):
    _contract_requirements(graph, contract)
    nodes = graph["nodes"]
    edge_index = len(graph["edges"])
    source_basis = "canonical_required_field"
    for item in graph["canonical_requirements"]:
        req_id = item["requirement_id"]
        node_id = _safe_node_id("canonical", req_id)
        evidence = [_evidence("manual_author_input", "contracts/task_contract.yaml", "Canonical requirement from task contract.", "high")]
        nodes.append(_node(node_id, "CanonicalRequirement", req_id, "supported", source_basis, evidence, requirement_type=item["requirement_type"]))
        semantic = str(item.get("semantic_role", "")).lower()
        support_type = "ObjectType"
        if "cloth" in semantic:
            support_type = "ClothObject"
        elif "support" in semantic or "obstacle" in semantic:
            support_type = "SupportObject"
        elif "loading" in semantic or "sphere" in req_id.lower():
            support_type = "LoadingBody"
        elif item["requirement_type"] == "required_action":
            support_type = "MotionType"
        support_candidates = [n for n in nodes if n.get("node_type") == support_type and n.get("status") in ("supported", "partially_supported")]
        if not support_candidates and synthesized:
            unavailable_id = _safe_node_id("unavailable", req_id)
            nodes.append(
                _node(
                    unavailable_id,
                    "UnavailableField",
                    req_id,
                    "unavailable",
                    "canonical_required_field",
                    [_evidence("missing_evidence", "framework synthesis", "No inventory evidence for this canonical requirement.", "unavailable")],
                    reason="No Agent-authored graph support found during fallback synthesis.",
                    canonical_requirement=req_id,
                )
            )
            graph["edges"].append(_edge("edge_req_unavailable_{}".format(edge_index), node_id, unavailable_id, "SCENE_ADAPTER_FIELD_UNAVAILABLE", "unavailable", [_evidence("missing_evidence", "framework synthesis", "Requirement mapped to unavailable fallback node.", "unavailable")]))
            edge_index += 1
        elif support_candidates:
            graph["edges"].append(_edge("edge_req_support_{}".format(edge_index), support_candidates[0]["node_id"], node_id, "CONFIG_FIELD_MAPS_TO_CANONICAL_REQUIREMENT", "partially_supported", support_candidates[0].get("evidence", [])))
            edge_index += 1
    for item in graph["telemetry_requirements"]:
        field = item["required_field"]
        field_id = _safe_node_id("telemetry_req", field)
        nodes.append(_node(field_id, "TelemetryField", field, "unavailable" if synthesized else "supported", "canonical_required_field", [_evidence("manual_author_input", "contracts/task_contract.yaml", "Required telemetry field from task contract.", "high")], reason="Requires Agent or exporter mapping."))


def _stub_graph(run_dir, agent_dir, contract, reason="missing_agent_outputs"):
    graph = _base_graph(run_dir, contract, "unavailable", "framework_unavailable_stub")
    graph["reason"] = reason
    graph["nodes"].append(
        _node(
            "repo_solver",
            "SolverRepository",
            graph["solver"]["name"],
            "unavailable",
            "unavailable",
            [_evidence("missing_evidence", "agent run directory", "Capability graph and inventory artifacts are unavailable.", "unavailable")],
            reason=reason,
        )
    )
    _add_contract_requirement_nodes(graph, contract, synthesized=True)
    _add_summary(graph)
    return graph


def _add_summary(graph):
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    unsupported = [n for n in nodes if n.get("status") == "unavailable"]
    author = [n for n in nodes if n.get("status") == "requires_author_decision"]
    native = [n for n in nodes if n.get("node_type") == "NativeDriver"]
    graph["graph_summary"] = {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "native_driver_count": len(native),
        "unsupported_count": len(unsupported),
        "author_decision_count": len(author),
    }


def load_capability_graph(path):
    return read_json(Path(path))


def write_capability_graph(path, graph):
    _add_summary(graph)
    write_json(Path(path), graph)


def build_capability_graph_for_run(run_dir):
    run_dir = Path(run_dir)
    contract = _load_contract_for_run(run_dir)
    agent_dir = find_agent_run_dir(run_dir)
    ensure_dir(agent_dir)
    graph_path = agent_dir / "solver_capability_graph.json"
    if graph_path.exists():
        try:
            graph = read_json(graph_path)
            graph.setdefault("created_by", "agent_or_framework")
            graph.setdefault("graph_status", "complete")
            graph.setdefault("nodes", [])
            graph.setdefault("edges", [])
            graph.setdefault("canonical_requirements", [])
            graph.setdefault("telemetry_requirements", [])
            graph.setdefault("adapter_field_requirements", [])
            if not graph.get("canonical_requirements") or not graph.get("telemetry_requirements"):
                _contract_requirements(graph, contract)
            _add_summary(graph)
            write_capability_graph(graph_path, graph)
            return graph, agent_dir
        except Exception:
            pass
    if _inventory_exists(agent_dir):
        graph = _synthesize_from_inventories(run_dir, agent_dir, contract)
    else:
        graph = _stub_graph(run_dir, agent_dir, contract)
    write_capability_graph(graph_path, graph)
    return graph, agent_dir
