from pathlib import Path

from .adapters import get_adapter_for_case
from .utils import ensure_dir, is_unavailable, read_json, write_csv, write_text


INSTRUMENTATION_SUMMARY_FIELDS = [
    "case_name",
    "solver_or_source_label",
    "missing_required_telemetry",
    "modified_artifact_type",
    "agent_instrumentation_or_parser_action",
    "solver_source_modified",
    "physical_logic_modified",
    "generated_output_artifact",
    "evidence_location",
    "human_verification",
]


def _coverage_value(coverage, field):
    aliases = {
        "step_time_ms": "step_time",
        "linear_or_pcg_iters": "iterations",
        "contact_proxy_count": "contact_proxy",
        "mesh_export_path": "mesh_or_keyframe",
        "success_flag": "status_or_failure_report",
    }
    if field in coverage:
        return coverage.get(field)
    return coverage.get(aliases.get(field, field), "unavailable")


def _missing_required(case_meta):
    cov = case_meta.get("telemetry_coverage", {})
    required = case_meta.get("required_telemetry", [])
    missing = [field for field in required if is_unavailable(_coverage_value(cov, field))]
    for item in [x.strip() for x in str(cov.get("missing_fields", "")).split(";") if x.strip()]:
        if item not in missing:
            missing.append(item)
    return missing


def _patch_rows(case_meta, adapter, actions):
    rows = []
    case_name = case_meta.get("case_name", "unavailable")
    solver_label = case_meta.get("solver", "unavailable")
    evidence = case_meta.get("instrumentation_summary", {}).get("evidence_location", "instrumentation plan")
    if actions:
        for action in actions:
            solver_source_modified = action["solver_source_modified"]
            prefix = ""
            if solver_source_modified == "no":
                prefix = "No solver-source patch; parser/post-processing artifact generated. "
            rows.append(
                {
                    "case_name": case_name,
                    "solver_or_source_label": solver_label,
                    "missing_required_telemetry": action["telemetry_field"],
                    "modified_artifact_type": action["recommended_artifact_type"],
                    "agent_instrumentation_or_parser_action": prefix + action["recommended_action"],
                    "solver_source_modified": solver_source_modified,
                    "physical_logic_modified": action["physical_logic_modified"],
                    "generated_output_artifact": "instrumentation plan and telemetry gap report",
                    "evidence_location": evidence,
                    "human_verification": "requires final author confirmation",
                }
            )
        return rows

    rows.append(
        {
            "case_name": case_name,
            "solver_or_source_label": solver_label,
            "missing_required_telemetry": "none declared or no gap detected",
            "modified_artifact_type": "audit package generator",
            "agent_instrumentation_or_parser_action": "No solver-source patch; parser/post-processing artifact generated.",
            "solver_source_modified": "not recorded",
            "physical_logic_modified": "requires author verification",
            "generated_output_artifact": "instrumentation plan and telemetry gap report",
            "evidence_location": evidence,
            "human_verification": "requires final author confirmation",
        }
    )
    return rows


def build_instrumentation_plan(workspace: Path, case_slug: str):
    case_dir = workspace / "cases" / case_slug
    if not case_dir.exists():
        raise FileNotFoundError("case not found: {}".format(case_slug))

    case_meta = read_json(case_dir / "case.json")
    adapter = get_adapter_for_case(case_meta)
    cov = case_meta.get("telemetry_coverage", {})
    required = case_meta.get("required_telemetry", [])
    missing = _missing_required(case_meta)
    actions = adapter.recommended_actions_for_missing_fields(missing)
    plan_dir = ensure_dir(case_dir / "instrumentation")
    ensure_dir(workspace / "paper_tables")

    gap_rows = []
    for field in required:
        avail = _coverage_value(cov, field)
        gap_rows.append(
            {
                "telemetry_field": field,
                "required": "yes",
                "availability": avail,
                "gap": "yes" if is_unavailable(avail) else "no",
                "recommended_action": "non-physical instrumentation or parser support required" if is_unavailable(avail) else "already covered or declared",
                "notes": "benchmark-facing telemetry field",
            }
        )
    if not required:
        gap_rows.append(
            {
                "telemetry_field": "unavailable",
                "required": "unknown",
                "availability": "unavailable",
                "gap": "requires author verification",
                "recommended_action": "declare required telemetry before instrumentation planning",
                "notes": "case.json does not define required_telemetry",
            }
        )

    gap_fields = ["telemetry_field", "required", "availability", "gap", "recommended_action", "notes"]
    write_csv(plan_dir / "telemetry_gap_report.csv", gap_fields, gap_rows)
    write_csv(case_dir / "telemetry_gap_report.csv", gap_fields, gap_rows)

    patch_rows = _patch_rows(case_meta, adapter, actions)
    write_csv(plan_dir / "instrumentation_patch_summary.csv", INSTRUMENTATION_SUMMARY_FIELDS, patch_rows)
    write_csv(workspace / "paper_tables" / "table_instrumentation_patch_summary.csv", INSTRUMENTATION_SUMMARY_FIELDS, patch_rows)

    lines = [
        "# Instrumentation Plan",
        "",
        "Case: {}".format(case_meta.get("case_name", "unavailable")),
        "Solver: {}".format(case_meta.get("solver", "unavailable")),
        "Adapter: {}".format(adapter.describe()),
        "",
        "## Workflow boundary",
        "- Agent-side modifications must remain non-physical.",
        "- Allowed targets include logging routines, telemetry exporters, CSV writers, mesh-frame exporters, batch scripts, parsers, post-processing scripts, summary constructors, and audit package generators.",
        "- Forbidden physical modifications include contact formulation, friction law, material model, time integration scheme, solver stopping criteria, and collision response logic.",
        "",
        "## Missing or weakly covered telemetry",
    ]
    if missing:
        for item in missing:
            lines.append("- {}".format(item))
    else:
        lines.append("- no missing required telemetry detected from current case metadata")
    lines.extend(
        [
            "",
            "## Recommended artifact types",
        ]
    )
    for item in adapter.recommended_artifact_types():
        lines.append("- {}".format(item))
    lines.extend(
        [
            "",
            "## Recommended actions",
        ]
    )
    if patch_rows:
        for row in patch_rows:
            lines.append("- {}: {}".format(row["modified_artifact_type"], row["agent_instrumentation_or_parser_action"]))
    else:
        lines.append("- no additional action derived from current metadata; keep human verification active")
    lines.extend(
        [
            "",
            "## Verification note",
            "- This plan does not authorize any physical-logic modification.",
            "- If a proposed action is close to solver-source instrumentation, keep `physical_logic_modified = no` only when the change is clearly benchmark-facing and non-physical; otherwise use `requires author verification`.",
        ]
    )
    plan_text = "\n".join(lines) + "\n"
    write_text(plan_dir / "instrumentation_plan.md", plan_text)
    write_text(case_dir / "instrumentation_plan.md", plan_text)
    return plan_dir
