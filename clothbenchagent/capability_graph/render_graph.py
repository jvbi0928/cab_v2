from pathlib import Path
from xml.sax.saxutils import escape

from .fields import NODE_TYPES
from ..utils import ensure_dir, write_text


CLUSTERS = [
    (
        "Repository & Execution",
        {
            "SolverRepository",
            "BuildSystem",
            "BuildArtifact",
            "EnvironmentRequirement",
            "Runner",
            "NativeDriver",
            "ExampleScene",
            "CommandLineArgument",
            "EnvironmentVariable",
        },
    ),
    (
        "Scene Loading & Configuration",
        {
            "SceneLoader",
            "ConfigParser",
            "ConfigFile",
            "ConfigField",
            "SceneAdapterField",
            "CanonicalRequirement",
            "AuthorDecisionField",
            "UnavailableField",
        },
    ),
    (
        "Assets & Geometry",
        {
            "AssetFormat",
            "MeshLoader",
            "ObjectType",
            "PrimitiveType",
            "ObstacleType",
            "ClothObject",
            "SupportObject",
            "LoadingBody",
            "MotionType",
            "TransformField",
            "CoordinateSystem",
            "OrientationConvention",
        },
    ),
    (
        "Contact & Physics Fields",
        {
            "ContactField",
            "FrictionField",
            "CollisionField",
            "ThicknessField",
            "BoundaryConditionField",
            "DBCField",
            "MaterialParameterField",
            "TimeStepField",
            "FrameCountField",
            "SolverToleranceField",
        },
    ),
    (
        "Outputs & Telemetry",
        {
            "Exporter",
            "OutputDirectory",
            "OutputArtifact",
            "MeshFrameOutput",
            "LogOutput",
            "CSVOutput",
            "TelemetryField",
            "StatusField",
            "FailureStatusField",
            "ContactProxyField",
            "GeometryProxyField",
            "TimingField",
            "IterationField",
        },
    ),
    (
        "Safety & Human Review",
        {
            "ForbiddenPhysicalModification",
            "AllowedNonPhysicalInstrumentation",
            "BoundedRepairOperation",
            "ClaimBoundary",
            "HumanReviewRequirement",
        },
    ),
]

STATUS_COLORS = {
    "supported": "#cfead6",
    "partially_supported": "#fff1b8",
    "unavailable": "#e5e7eb",
    "requires_author_decision": "#ffd6a5",
    "not_applicable": "#f3f4f6",
    "forbidden": "#ffb4a8",
    "unknown": "#e5e7eb",
}


def _cluster_name(node_type):
    for name, types in CLUSTERS:
        if node_type in types:
            return name
    return "Other"


def _dot_id(value):
    return '"' + str(value).replace('"', '\\"') + '"'


def render_capability_graph(graph, agent_dir, validation_report=None):
    agent_dir = ensure_dir(Path(agent_dir))
    _write_graphml(graph, agent_dir / "solver_capability_graph.graphml")
    _write_dot(graph, agent_dir / "solver_capability_graph.dot")
    _write_svg(graph, agent_dir / "solver_capability_graph.svg", validation_report=validation_report)
    _write_markdown_report(graph, agent_dir / "capability_graph_report.md", validation_report=validation_report)
    return {
        "graphml": agent_dir / "solver_capability_graph.graphml",
        "dot": agent_dir / "solver_capability_graph.dot",
        "svg": agent_dir / "solver_capability_graph.svg",
        "report": agent_dir / "capability_graph_report.md",
    }


def _write_graphml(graph, path):
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="label" for="all" attr.name="label" attr.type="string"/>',
        '  <key id="type" for="all" attr.name="type" attr.type="string"/>',
        '  <key id="status" for="all" attr.name="status" attr.type="string"/>',
        '  <graph id="solver_capability_graph" edgedefault="directed">',
    ]
    for node in graph.get("nodes", []):
        node_id = escape(str(node.get("node_id", "")))
        lines.append('    <node id="{}">'.format(node_id))
        lines.append('      <data key="label">{}</data>'.format(escape(str(node.get("label", "")))))
        lines.append('      <data key="type">{}</data>'.format(escape(str(node.get("node_type", "")))))
        lines.append('      <data key="status">{}</data>'.format(escape(str(node.get("status", "")))))
        lines.append("    </node>")
    for edge in graph.get("edges", []):
        lines.append(
            '    <edge id="{}" source="{}" target="{}">'.format(
                escape(str(edge.get("edge_id", ""))),
                escape(str(edge.get("source", ""))),
                escape(str(edge.get("target", ""))),
            )
        )
        lines.append('      <data key="type">{}</data>'.format(escape(str(edge.get("edge_type", "")))))
        lines.append('      <data key="status">{}</data>'.format(escape(str(edge.get("status", "")))))
        lines.append("    </edge>")
    lines.extend(["  </graph>", "</graphml>", ""])
    write_text(path, "\n".join(lines))


def _write_dot(graph, path):
    lines = ["digraph solver_capability_graph {", "  rankdir=LR;", "  node [shape=box, style=filled];"]
    grouped = {}
    for node in graph.get("nodes", []):
        grouped.setdefault(_cluster_name(node.get("node_type")), []).append(node)
    for idx, (cluster, _) in enumerate(CLUSTERS):
        nodes = grouped.get(cluster, [])
        if not nodes:
            continue
        lines.append("  subgraph cluster_{} {{".format(idx))
        lines.append('    label="{}";'.format(cluster))
        for node in nodes:
            color = STATUS_COLORS.get(node.get("status"), "#e5e7eb")
            label = "{}\\n{}\\n{}".format(node.get("label", ""), node.get("node_type", ""), node.get("status", ""))
            lines.append("    {} [label={}, fillcolor={}];".format(_dot_id(node.get("node_id")), _dot_id(label), _dot_id(color)))
        lines.append("  }")
    for edge in graph.get("edges", []):
        lines.append(
            "  {} -> {} [label={}];".format(
                _dot_id(edge.get("source")),
                _dot_id(edge.get("target")),
                _dot_id(edge.get("edge_type", "")),
            )
        )
    lines.append("}")
    write_text(path, "\n".join(lines) + "\n")


def _write_svg(graph, path, validation_report=None):
    nodes = graph.get("nodes", [])
    summary_only = len(nodes) > 80
    if summary_only:
        render_nodes = nodes[:40]
    else:
        render_nodes = nodes
    width = 1180
    row_h = 42
    header_h = 120
    height = header_h + max(1, len(render_nodes)) * row_h + 70
    validation_status = validation_report.get("status", "unavailable") if validation_report else "unavailable"
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="{}" height="{}" viewBox="0 0 {} {}">'.format(width, height, width, height),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="24" y="34" font-family="Arial" font-size="22" font-weight="700">Solver Capability Graph</text>',
        '<text x="24" y="62" font-family="Arial" font-size="14">solver={} case={} graph_status={} validation_status={}</text>'.format(
            escape(str(graph.get("solver", {}).get("name", "unavailable"))),
            escape(str(graph.get("case", {}).get("case_slug", "unavailable"))),
            escape(str(graph.get("graph_status", "unavailable"))),
            escape(str(validation_status)),
        ),
        '<text x="24" y="86" font-family="Arial" font-size="13">nodes={} edges={} created_by={}</text>'.format(
            len(graph.get("nodes", [])),
            len(graph.get("edges", [])),
            escape(str(graph.get("created_by", "unavailable"))),
        ),
    ]
    if summary_only:
        svg.append('<text x="24" y="108" font-family="Arial" font-size="13" fill="#9a3412">Summary view: first 40 nodes shown. Full graph is available as JSON, GraphML, and DOT.</text>')
    y = header_h
    for node in render_nodes:
        color = STATUS_COLORS.get(node.get("status"), "#e5e7eb")
        svg.append('<rect x="24" y="{}" width="1132" height="32" rx="4" fill="{}" stroke="#374151" stroke-width="0.6"/>'.format(y, color))
        svg.append('<text x="36" y="{}" font-family="Arial" font-size="12">{}</text>'.format(y + 20, escape("{} | {} | {} | {}".format(node.get("node_id", ""), node.get("node_type", ""), node.get("status", ""), node.get("label", ""))[:180])))
        y += row_h
    svg.append("</svg>")
    write_text(path, "\n".join(svg) + "\n")


def _write_markdown_report(graph, path, validation_report=None):
    status = validation_report.get("status", "unavailable") if validation_report else "unavailable"
    counts = validation_report.get("counts", {}) if validation_report else {}
    nodes = graph.get("nodes", [])
    author_nodes = [n for n in nodes if n.get("status") == "requires_author_decision"]
    unavailable_nodes = [n for n in nodes if n.get("status") == "unavailable"]
    native_nodes = [n for n in nodes if n.get("node_type") in ("NativeDriver", "Runner")]
    lines = [
        "# Solver Capability Graph Report",
        "",
        "## Scope",
        "",
        "- Solver: {}".format(graph.get("solver", {}).get("name", "unavailable")),
        "- Case: {}".format(graph.get("case", {}).get("case_slug", "unavailable")),
        "- Created by: {}".format(graph.get("created_by", "unavailable")),
        "",
        "## Graph Status",
        "",
        "- Graph status: {}".format(graph.get("graph_status", "unavailable")),
        "- Nodes: {}".format(len(graph.get("nodes", []))),
        "- Edges: {}".format(len(graph.get("edges", []))),
        "",
        "## Native Driver Evidence",
        "",
        "- Runner/native-driver nodes: {}".format(len(native_nodes)),
        "",
        "## Scene Loader/Config Support",
        "",
        "- Scene loader/config parser nodes: {}".format(len([n for n in nodes if n.get("node_type") in ("SceneLoader", "ConfigParser", "ConfigField")])),
        "",
        "## Canonical Requirement Coverage",
        "",
        "- Canonical requirement records: {}".format(len(graph.get("canonical_requirements", []))),
        "",
        "## Telemetry Coverage",
        "",
        "- Telemetry requirement records: {}".format(len(graph.get("telemetry_requirements", []))),
        "",
        "## Unsupported / Author-Decision Fields",
        "",
        "- Unavailable nodes: {}".format(len(unavailable_nodes)),
        "- Author-decision nodes: {}".format(len(author_nodes)),
        "",
        "## Adapter-Field Consistency",
        "",
        "See `capability_graph_guided_adapter_check.csv`.",
        "",
        "## Physical-Modification Boundary",
        "",
        "The graph records exposed fields and unsupported fields; it does not authorize contact formulation, friction law, material model, time integration, collision response, or solver stopping criteria changes.",
        "",
        "## Validation Summary",
        "",
        "- Status: {}".format(status),
        "- PASS: {}".format(counts.get("PASS", 0)),
        "- WARN: {}".format(counts.get("WARN", 0)),
        "- FAIL: {}".format(counts.get("FAIL", 0)),
        "",
    ]
    write_text(path, "\n".join(lines))
