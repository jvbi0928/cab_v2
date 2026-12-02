from pathlib import Path
import shutil

from .validate_contract import validate_contract
from ..utils import ensure_dir, write_json, write_text, write_yaml


def write_contract_reports(contract, output_dir):
    output_dir = ensure_dir(Path(output_dir))
    report = validate_contract(contract)
    if isinstance(contract, dict):
        contract.setdefault("contract_validation", {})
        contract["contract_validation"].update(
            {
                "status": report["status"],
                "report": "contracts/contract_validation_report.json",
                "fail_count": report["counts"].get("FAIL", 0),
                "warn_count": report["counts"].get("WARN", 0),
            }
        )
        write_yaml(output_dir / "task_contract.yaml", contract)
    write_json(output_dir / "contract_validation_report.json", report)
    write_text(output_dir / "contract_validation_report.md", _report_markdown(report))
    return report


def write_contract_bundle(run_dir, contract):
    run_dir = Path(run_dir)
    contracts_dir = ensure_dir(run_dir / "contracts")
    schema_root = Path(__file__).resolve().parents[1] / "schemas"
    if schema_root.exists():
        for schema_src in schema_root.glob("*.schema.json"):
            shutil.copy2(str(schema_src), str(contracts_dir / schema_src.name))
    report = write_contract_reports(contract, contracts_dir)
    return {
        "contracts_dir": contracts_dir,
        "task_contract": contracts_dir / "task_contract.yaml",
        "task_contract_schema": contracts_dir / "task_contract.schema.json",
        "contract_validation_report": contracts_dir / "contract_validation_report.json",
        "contract_validation_report_md": contracts_dir / "contract_validation_report.md",
        "status": report["status"],
        "report": report,
    }


def _report_markdown(report):
    lines = [
        "# Task Contract Validation Report",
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
                "### {finding_id} [{severity}] {category}".format(**finding),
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
            "Contract validation checks task completeness, allowed/forbidden Agent actions, telemetry requirements, claim boundaries, and human-review boundaries. It does not validate physical correctness.",
            "",
        ]
    )
    return "\n".join(lines)
