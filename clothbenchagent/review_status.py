from pathlib import Path

from .utils import ensure_dir, list_case_dirs, read_csv, read_json, write_csv, write_text

ALLOWED_REVIEW_STATUSES = [
    "accepted",
    "accepted with wording revision",
    "not used in main text",
    "rejected",
    "requires final author confirmation",
]

AUTHOR_REVIEW_MATRIX_FIELDS = [
    "case_name",
    "solver",
    "combo_id",
    "review_scope",
    "native_driver_discovery_status",
    "source_code_understanding_status",
    "scene_mapping_status",
    "probe_scene_action_status",
    "scene_repair_status",
    "execution_limited_status",
    "execution_status",
    "telemetry_status",
    "metric_interpretation",
    "paper_use_level",
    "author_decision",
    "final_status",
    "required_wording_limit",
    "evidence_artifact",
    "notes",
]


AUTHOR_DECISION_INPUT = Path("human_review") / "agent_review_assist" / "author_decision_template.csv"


def _load_author_decisions(workspace: Path):
    path = workspace / AUTHOR_DECISION_INPUT
    rows = read_csv(path)
    if not rows:
        return [], {}
    by_key = {}
    for row in rows:
        key = (
            row.get("case_name", ""),
            row.get("solver", ""),
            row.get("combo_id", ""),
            row.get("review_item", ""),
        )
        by_key[key] = row
    return rows, by_key


def _decision_status(row):
    status = row.get("final_status") or row.get("author_decision") or "requires final author confirmation"
    if status not in ALLOWED_REVIEW_STATUSES:
        status = "requires final author confirmation"
    return status


def _decision_is_filled(row):
    decision = str(row.get("author_decision", "")).strip()
    status = str(row.get("final_status", "")).strip()
    notes = str(row.get("author_notes", "")).strip()
    return bool(notes) or decision in ALLOWED_REVIEW_STATUSES and decision != "requires final author confirmation" or status in ALLOWED_REVIEW_STATUSES and status != "requires final author confirmation"


def _rows_from_author_decisions(decision_rows):
    rows = []
    for row in decision_rows:
        status = _decision_status(row)
        rows.append(
            {
                "case_name": row.get("case_name", "unavailable"),
                "review_item": row.get("review_item", row.get("combo_id", "unavailable")),
                "agent_generated_recommendation": row.get("agent_recommendation", row.get("recommended_final_status", "unavailable")),
                "author_decision": row.get("author_decision", "requires final author confirmation"),
                "final_status": status,
                "manuscript_action": row.get(
                    "author_notes",
                    "use only according to author-confirmed wording boundary",
                )
                or "use only according to author-confirmed wording boundary",
                "notes": "combo_id={}; paper_use_level={}; initials={}; date={}".format(
                    row.get("combo_id", "case_level"),
                    row.get("paper_use_level", "unavailable"),
                    row.get("author_initials", "unavailable"),
                    row.get("date", "unavailable"),
                ),
            }
        )
    return rows


def _apply_author_decisions_to_matrix(matrix_rows, decision_rows):
    if not decision_rows:
        return matrix_rows
    case_level = {}
    by_combo = {}
    for row in decision_rows:
        if not _decision_is_filled(row):
            continue
        key = (row.get("case_name", ""), row.get("solver", ""), row.get("combo_id", ""))
        if row.get("combo_id") == "case_level":
            case_level[(row.get("case_name", ""), row.get("solver", ""), row.get("review_item", ""))] = row
        else:
            by_combo[key] = row

    updated = []
    for row in matrix_rows:
        key = (row.get("case_name", ""), row.get("solver", ""), row.get("combo_id", ""))
        decision = by_combo.get(key)
        if decision is None:
            prefix_matches = [
                item
                for combo_key, item in by_combo.items()
                if combo_key[0] == key[0] and combo_key[1] == key[1] and str(combo_key[2]).startswith(str(key[2]))
            ]
            if prefix_matches:
                statuses = {_decision_status(item) for item in prefix_matches}
                if len(statuses) == 1:
                    decision = prefix_matches[0]
        if decision is None:
            matching_case_level = [
                item
                for case_key, item in case_level.items()
                if case_key[0] == key[0] and case_key[1] == key[1]
            ]
            if matching_case_level:
                decision = matching_case_level[0]
        if decision is not None:
            row = dict(row)
            row["author_decision"] = decision.get("author_decision", row.get("author_decision"))
            row["final_status"] = _decision_status(decision)
            row["paper_use_level"] = decision.get("paper_use_level", row.get("paper_use_level"))
            row["notes"] = decision.get("author_notes", row.get("notes")) or row.get("notes")
        updated.append(row)
    return updated


def _default_metric_interpretation(case_name):
    text = str(case_name or "").lower()
    if "creep" in text:
        return "creep displacement and sliding-trend diagnostic; not strict friction-threshold validation"
    if "sharp" in text or "drag" in text:
        return "drag, lift, contact, and geometry quantities are diagnostic proxies"
    if "multilayer" in text or "sphere" in text:
        return "sphere-centroid and stack-displacement quantities are gravity-load contact diagnostics"
    if "stiffgipc" in text or "scalability" in text:
        return "high-contact-load execution and runtime diagnostic; not production-scale proof"
    return "benchmark artifact interpretation requires author confirmation"


def _review_matrix_rows(case, case_name):
    rows = []
    matrix = case.get("human_review_matrix", [])
    if matrix:
        for item in matrix:
            row = {
                "case_name": case_name,
                "solver": item.get("solver", case.get("solver", "unavailable")),
                "combo_id": item.get("combo_id", item.get("review_item", "case_level")),
                "review_scope": item.get("review_scope", "case_or_combo"),
                "native_driver_discovery_status": item.get("native_driver_discovery_status", "requires final author confirmation"),
                "source_code_understanding_status": item.get("source_code_understanding_status", "requires final author confirmation"),
                "scene_mapping_status": item.get("scene_mapping_status", "requires final author confirmation"),
                "probe_scene_action_status": item.get("probe_scene_action_status", "requires final author confirmation"),
                "scene_repair_status": item.get("scene_repair_status", "requires final author confirmation"),
                "execution_limited_status": item.get("execution_limited_status", "requires final author confirmation"),
                "execution_status": item.get("execution_status", "requires final author confirmation"),
                "telemetry_status": item.get("telemetry_status", "requires final author confirmation"),
                "metric_interpretation": item.get("metric_interpretation", _default_metric_interpretation(case_name)),
                "paper_use_level": item.get("paper_use_level", "requires final author confirmation"),
                "author_decision": item.get("author_decision", "requires final author confirmation"),
                "final_status": item.get("final_status", "requires final author confirmation"),
                "required_wording_limit": item.get(
                    "required_wording_limit",
                    "do not treat execution status or proxy values as physical correctness",
                ),
                "evidence_artifact": item.get("evidence_artifact", case.get("agent_output_label", "unavailable")),
                "notes": item.get("notes", "author review required before manuscript use"),
            }
            if row["final_status"] not in ALLOWED_REVIEW_STATUSES:
                row["final_status"] = "requires final author confirmation"
            rows.append(row)
        return rows

    outcomes = case.get("human_review_outcomes", [])
    if outcomes:
        for item in outcomes:
            status = item.get("final_status", "requires final author confirmation")
            if status not in ALLOWED_REVIEW_STATUSES:
                status = "requires final author confirmation"
            rows.append(
                {
                    "case_name": case_name,
                    "solver": case.get("solver", "unavailable"),
                    "combo_id": item.get("review_item", "case_level"),
                    "review_scope": "case_level",
                    "native_driver_discovery_status": "requires final author confirmation",
                    "source_code_understanding_status": "requires final author confirmation",
                    "scene_mapping_status": "requires final author confirmation",
                    "probe_scene_action_status": "requires final author confirmation",
                    "scene_repair_status": "requires final author confirmation",
                    "execution_limited_status": "requires final author confirmation",
                    "execution_status": "requires final author confirmation",
                    "telemetry_status": "requires final author confirmation",
                    "metric_interpretation": _default_metric_interpretation(case_name),
                    "paper_use_level": "requires final author confirmation",
                    "author_decision": item.get("author_decision", "requires final author confirmation"),
                    "final_status": status,
                    "required_wording_limit": item.get(
                        "manuscript_action",
                        "do not treat execution status or proxy values as physical correctness",
                    ),
                    "evidence_artifact": item.get(
                        "agent_generated_recommendation",
                        case.get("agent_output_label", "unavailable"),
                    ),
                    "notes": item.get("notes", "author review required before manuscript use"),
                }
            )
        return rows

    return [
        {
            "case_name": case_name,
            "solver": case.get("solver", "unavailable"),
            "combo_id": "case_level",
            "review_scope": "case_level",
            "native_driver_discovery_status": "requires final author confirmation",
            "source_code_understanding_status": "requires final author confirmation",
            "scene_mapping_status": "requires final author confirmation",
            "probe_scene_action_status": "requires final author confirmation",
            "scene_repair_status": "requires final author confirmation",
            "execution_limited_status": "requires final author confirmation",
            "execution_status": "requires final author confirmation",
            "telemetry_status": "requires final author confirmation",
            "metric_interpretation": _default_metric_interpretation(case_name),
            "paper_use_level": "requires final author confirmation",
            "author_decision": "requires final author confirmation",
            "final_status": "requires final author confirmation",
            "required_wording_limit": "do not treat execution status or proxy values as physical correctness",
            "evidence_artifact": case.get("agent_output_label", "unavailable"),
            "notes": "no explicit human_review_matrix recorded in case.json",
        }
    ]


def build_review_status(workspace: Path):
    rows = []
    matrix_rows = []
    counts = dict((k, 0) for k in ALLOWED_REVIEW_STATUSES)
    decision_rows, _ = _load_author_decisions(workspace)

    for case_dir in list_case_dirs(workspace):
        case = read_json(case_dir / "case.json")
        outcomes = case.get("human_review_outcomes", [])
        case_name = case.get("case_name", case_dir.name)
        matrix_rows.extend(_review_matrix_rows(case, case_name))
        if not outcomes:
            rows.append(
                {
                    "case_name": case_name,
                    "review_item": "unavailable",
                    "agent_generated_recommendation": case.get("agent_output_label", "unavailable"),
                    "author_decision": "requires final author confirmation",
                    "final_status": "requires final author confirmation",
                    "manuscript_action": "complete human review before publication",
                    "notes": "no explicit human_review_outcomes recorded in case.json",
                }
            )
            counts["requires final author confirmation"] += 1
            continue
        for outcome in outcomes:
            status = outcome.get("final_status", "requires final author confirmation")
            if status not in counts:
                status = "requires final author confirmation"
            counts[status] += 1
            rows.append(
                {
                    "case_name": case_name,
                    "review_item": outcome.get("review_item", "unavailable"),
                    "agent_generated_recommendation": outcome.get("agent_generated_recommendation", case.get("agent_output_label", "unavailable")),
                    "author_decision": outcome.get("author_decision", "requires final author confirmation"),
                    "final_status": status,
                    "manuscript_action": outcome.get("manuscript_action", "unavailable"),
                    "notes": outcome.get("notes", "unavailable"),
                }
            )

    matrix_rows = _apply_author_decisions_to_matrix(matrix_rows, decision_rows)
    if decision_rows:
        rows = _rows_from_author_decisions(decision_rows)

    ensure_dir(workspace / "paper_tables")
    ensure_dir(workspace / "human_review")
    write_csv(
        workspace / "paper_tables" / "table_human_review_final_status.csv",
        ["case_name", "review_item", "agent_generated_recommendation", "author_decision", "final_status", "manuscript_action", "notes"],
        rows,
    )
    write_csv(
        workspace / "paper_tables" / "table_author_review_matrix.csv",
        AUTHOR_REVIEW_MATRIX_FIELDS,
        matrix_rows,
    )
    write_csv(
        workspace / "human_review" / "author_review_matrix_template.csv",
        AUTHOR_REVIEW_MATRIX_FIELDS,
        matrix_rows,
    )
    count_source_rows = rows if decision_rows else matrix_rows
    counts = dict((k, 0) for k in ALLOWED_REVIEW_STATUSES)
    for row in count_source_rows:
        status = row.get("final_status", "requires final author confirmation")
        if status not in counts:
            status = "requires final author confirmation"
        counts[status] += 1

    lines = [
        "# HUMAN_REVIEW_SUMMARY",
        "",
        "## Status counts",
    ]
    for key in ALLOWED_REVIEW_STATUSES:
        lines.append("- {}: {}".format(key, counts[key]))
    lines.extend([
        "",
        "## Interpretation boundary",
        "- Accepted items may still require wording discipline in the manuscript.",
        "- Any item marked `requires final author confirmation` should not be treated as closed evidence.",
        "",
        "## Author Review Matrix",
        "- CSV: `author_review_matrix_template.csv`",
        "- Paper table: `paper_tables/table_author_review_matrix.csv`",
        "- Fill `author_decision`, `final_status`, and `paper_use_level` after checking scene mapping, execution status, telemetry availability, metric interpretation, and evidence artifacts.",
        "- If present, fill `human_review/agent_review_assist/author_decision_template.csv`; `review-status` reads it and updates final paper tables.",
        "",
        "## Paper Use Levels",
        "- `main text`: suitable for main tables or core claims after author confirmation.",
        "- `supplementary`: suitable for supplementary evidence or robustness checks.",
        "- `execution evidence only`: supports execution-orchestration evidence, not physical interpretation.",
        "- `not used`: do not use in manuscript claims.",
        "- `requires final author confirmation`: unresolved.",
    ])
    lines.extend(
        [
            "",
            "## Author Confirmation Template",
            "",
            "For each row in `author_review_matrix_template.csv`:",
            "",
            "Author decision:",
            "Reason:",
            "Paper use level:",
            "Required wording limit:",
            "Manuscript action:",
            "Date:",
            "Initials:",
        ]
    )
    write_text(workspace / "human_review" / "HUMAN_REVIEW_SUMMARY.md", "\n".join(lines))
    write_text(
        workspace / "human_review" / "author_confirmation_template.md",
        "\n".join(lines[lines.index("## Author Confirmation Template") :]) + "\n",
    )
    return counts
