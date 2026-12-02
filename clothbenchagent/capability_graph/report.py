from pathlib import Path

from .adapter_check import write_adapter_check
from .fields import VALIDATION_FINDING_FIELDS
from .render_graph import render_capability_graph
from .validate_graph import validate_capability_graph
from ..contracts import load_contract
from ..utils import ensure_dir, read_json, write_csv, write_json, write_text


def _contract_for_run(run_dir):
    path = Path(run_dir) / "contracts" / "task_contract.yaml"
    return load_contract(path) if path.exists() else {}


def _validation_markdown(report):
    lines = [
        "# Capability Graph Validation Report",
        "",
        "## Summary",
        "",
        "- Status: {}".format(report.get("status", "FAIL")),
        "- PASS: {}".format(report.get("counts", {}).get("PASS", 0)),
        "- WARN: {}".format(report.get("counts", {}).get("WARN", 0)),
        "- FAIL: {}".format(report.get("counts", {}).get("FAIL", 0)),
        "",
        "## Findings",
        "",
    ]
    for finding in report.get("findings", []):
        lines.extend(
            [
                "### {} [{}] {}".format(
                    finding.get("finding_id", "CAPGRAPH-000"),
                    finding.get("severity", "WARN"),
                    finding.get("category", "unknown"),
                ),
                "",
                "- Field: `{}`".format(finding.get("field", "unavailable")),
                "- Message: {}".format(finding.get("message", "")),
                "- Recommended action: {}".format(finding.get("recommended_action", "")),
                "",
            ]
        )
    lines.extend(
        [
            "## Boundary Note",
            "",
            "Capability graph validation checks source-support evidence, task-contract coverage, telemetry mappings, adapter-field support, and physical-modification boundaries. It does not validate physical correctness.",
            "",
        ]
    )
    return "\n".join(lines)


def write_validation_report(agent_dir, report):
    agent_dir = ensure_dir(Path(agent_dir))
    write_json(agent_dir / "capability_graph_validation_report.json", report)
    write_text(agent_dir / "capability_graph_validation_report.md", _validation_markdown(report))
    rows = []
    for finding in report.get("findings", []):
        rows.append({field: finding.get(field, "") for field in VALIDATION_FINDING_FIELDS})
    write_csv(agent_dir / "capability_graph_validation_findings.csv", VALIDATION_FINDING_FIELDS, rows)


def write_capability_graph_bundle(run_dir, graph, agent_dir):
    run_dir = Path(run_dir)
    agent_dir = ensure_dir(Path(agent_dir))
    contract = _contract_for_run(run_dir)
    adapter = agent_dir / "baseline_scene_adapter.json"
    report = validate_capability_graph(graph, task_contract=contract, scene_adapter=adapter if adapter.exists() else None)
    write_validation_report(agent_dir, report)
    render_capability_graph(graph, agent_dir, validation_report=report)
    write_adapter_check(graph, agent_dir)
    return report
