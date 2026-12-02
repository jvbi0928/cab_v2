import json
from pathlib import Path

from .templates import FORBIDDEN_PHYSICAL_MODIFICATIONS
from .utils import (
    LOCAL_PATH_TOKENS,
    RISKY_OLD_DATA_PHRASES,
    ensure_dir,
    find_non_negated_hits,
    find_text_hits,
    is_unavailable,
    list_case_dirs,
    normalize_text_value,
    read_csv,
    read_json,
    read_text,
    write_csv,
    write_text,
)


AUDIT_FIELDS = [
    "finding_id",
    "severity",
    "location",
    "risk_type",
    "detected_text_or_condition",
    "recommended_action",
    "blocks_submission",
]

UNSAFE_PAPER_TERMS = [
    "strict penetration",
    "geometric validity",
    "production-scale",
    "physically correct",
    "autonomous validation",
    "old data",
    "reused data",
    "previous experiments",
]

METRIC_OVERCLAIM_PATTERNS = [
    "strict penetration",
    "strict continuous non-penetration",
    "exact coulomb threshold validation",
    "exact physical validation",
    "physically exact",
    "strict physical validity",
    "fully validated physical correctness",
]

PHYSICAL_MODIFICATION_RISK_PHRASES = [
    "modified physical solver logic",
    "modified physical logic",
    "changed contact model",
    "changed friction law",
    "changed material model",
    "changed time integration scheme",
]

AUTONOMY_OVERCLAIM_PATTERNS = [
    "agent autonomously validates physical correctness",
    "agent independently validates physical correctness",
    "agent automatically validates physical correctness",
    "autonomous physical validation by the agent",
]

CONSTRUCTION_OVERCLAIM_PATTERNS = [
    "controlled user study",
    "outperforms",
    "speedup",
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
    key = aliases.get(field, field)
    return coverage.get(key)


def _case_text_bundle(case_dir: Path):
    parts = []
    for name in ["case.json", "audit_report.md", "case_summary.md", "human_review.md", "work_log.json"]:
        path = case_dir / name
        if not path.exists():
            continue
        if path.suffix == ".json":
            try:
                parts.append(json.dumps(read_json(path), ensure_ascii=False))
            except Exception:
                parts.append(read_text(path, ""))
        else:
            parts.append(read_text(path, ""))
    return "\n".join(parts)


def _paper_facing_files(workspace: Path):
    excluded_names = {
        "table_semantic_audit_findings.csv",
        "semantic_audit_report.md",
        "QUALITY_CHECK_REPORT.md",
    }
    candidates = [
        workspace / "README.md",
        workspace / "project.json",
        workspace / "paper_tables",
        workspace / "figures_source",
        workspace / "human_review",
        workspace / "audit_reports",
    ]
    for case_dir in list_case_dirs(workspace):
        for name in ["case.json", "audit_report.md", "case_summary.md", "human_review.md"]:
            candidates.append(case_dir / name)
    for item in candidates:
        if item.is_file():
            if item.name not in excluded_names:
                yield item
        elif item.is_dir():
            for path in item.rglob("*"):
                if path.name in excluded_names:
                    continue
                if path.is_file() and path.suffix.lower() in {".md", ".csv", ".json", ".yaml", ".mmd", ".txt"}:
                    yield path


def _rel(path: Path, base: Path):
    try:
        return path.relative_to(base).as_posix()
    except Exception:
        return str(path)


def _split_artifact_refs(text):
    refs = []
    for chunk in str(text or "").replace(",", ";").split(";"):
        item = chunk.strip()
        if item:
            refs.append(item)
    return refs


def _artifact_exists(workspace: Path, ref: str):
    ref = ref.strip()
    if not ref or "*" in ref:
        return True
    candidates = [
        workspace / ref,
        workspace / "paper_tables" / ref,
        workspace / "figures_source" / ref,
        workspace / "human_review" / ref,
    ]
    return any(path.exists() for path in candidates)


def _add(findings, severity, location, risk_type, condition, action, blocks_submission=None):
    if blocks_submission is None:
        blocks_submission = "yes" if severity == "FAIL" else "no"
    findings.append(
        {
            "finding_id": "SAI-AUDIT-{:03d}".format(len(findings) + 1),
            "severity": severity,
            "location": location,
            "risk_type": risk_type,
            "detected_text_or_condition": condition,
            "recommended_action": action,
            "blocks_submission": blocks_submission,
        }
    )


def _write_reports(workspace: Path, findings):
    ensure_dir(workspace / "paper_tables")
    ensure_dir(workspace / "audit_reports")
    write_csv(workspace / "paper_tables" / "table_semantic_audit_findings.csv", AUDIT_FIELDS, findings)

    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for row in findings:
        counts[row["severity"]] = counts.get(row["severity"], 0) + 1

    lines = [
        "# Semantic Audit Report",
        "",
        "## Scope",
        "This semantic audit checks paper-facing ClothBenchAgent artifacts for claim safety, path hygiene, human-review closure, physical-modification ambiguity, public-release readiness, and visual-evidence wording.",
        "",
        "## Summary",
        "- PASS: {}".format(counts.get("PASS", 0)),
        "- WARN: {}".format(counts.get("WARN", 0)),
        "- FAIL: {}".format(counts.get("FAIL", 0)),
        "",
        "## Findings",
    ]
    for row in findings:
        lines.extend(
            [
                "### {} [{}] {}".format(row["finding_id"], row["severity"], row["risk_type"]),
                "- Location: {}".format(row["location"]),
                "- Detected text or condition: {}".format(row["detected_text_or_condition"]),
                "- Recommended action: {}".format(row["recommended_action"]),
                "- Blocks submission: {}".format(row["blocks_submission"]),
                "",
            ]
        )
    lines.extend(
        [
            "## Boundary Note",
            "This report audits benchmark-artifact and manuscript-safety evidence. It does not certify physical correctness.",
        ]
    )
    report_text = "\n".join(lines).rstrip() + "\n"
    write_text(workspace / "audit_reports" / "semantic_audit_report.md", report_text)
    write_text(workspace / "QUALITY_CHECK_REPORT.md", report_text)


def run_semantic_audit(workspace: Path):
    findings = []
    cases = list_case_dirs(workspace)

    if not cases:
        _add(
            findings,
            "FAIL",
            "cases/",
            "missing case records",
            "no case directories found",
            "add at least one structured case before semantic audit",
        )

    for case_dir in cases:
        case = read_json(case_dir / "case.json")
        case_name = case.get("case_name", case_dir.name)
        location = "cases/{}/case.json".format(case_dir.name)
        text_blob = _case_text_bundle(case_dir)

        coverage = case.get("telemetry_coverage", {})
        missing_fields = []
        for field in case.get("required_telemetry", []):
            if is_unavailable(_coverage_value(coverage, field)):
                missing_fields.append(field)
        for item in [x.strip() for x in str(coverage.get("missing_fields", "")).split(";") if x.strip()]:
            if item not in missing_fields:
                missing_fields.append(item)
        if missing_fields:
            _add(
                findings,
                "WARN",
                location,
                "missing supporting telemetry",
                "{}: missing or weakly covered telemetry fields: {}".format(case_name, ", ".join(missing_fields)),
                "declare unavailable fields explicitly and add non-physical instrumentation, parser, or audit-package generation where permitted",
            )
        else:
            _add(
                findings,
                "PASS",
                location,
                "missing supporting telemetry",
                "{}: required telemetry is declared as covered or explicitly not required".format(case_name),
                "keep telemetry provenance linked to artifact labels",
            )

        outcomes = case.get("human_review_outcomes", [])
        if not outcomes or any(
            normalize_text_value(item.get("final_status")) == "requires final author confirmation"
            for item in outcomes
        ):
            _add(
                findings,
                "WARN",
                location,
                "unresolved human review",
                "{}: one or more human-review outcomes remain requires final author confirmation".format(case_name),
                "close author-review checkpoints before submission; treat this warning as blocking in final submission mode",
                "no",
            )
        else:
            _add(
                findings,
                "PASS",
                location,
                "unresolved human review",
                "{}: recorded human-review outcomes are closed".format(case_name),
                "preserve explicit author decision records",
            )

        forbidden = set(case.get("forbidden_physical_modifications", []))
        missing_forbidden = [item for item in FORBIDDEN_PHYSICAL_MODIFICATIONS if item not in forbidden]
        if missing_forbidden:
            _add(
                findings,
                "FAIL",
                location,
                "missing forbidden-action boundary",
                "{}: case metadata does not explicitly forbid {}".format(case_name, ", ".join(missing_forbidden)),
                "restore the full forbidden_physical_modifications list in case metadata and task specs",
            )

        phys_flag = normalize_text_value(case.get("instrumentation_summary", {}).get("physical_logic_modified", ""))
        if not phys_flag:
            _add(
                findings,
                "WARN",
                location,
                "physical logic modification ambiguity",
                "{}: physical_logic_modified is missing".format(case_name),
                "record physical_logic_modified as no or requires author verification",
            )
        elif phys_flag == "yes":
            _add(
                findings,
                "FAIL",
                location,
                "physical logic modification evidence",
                "{}: physical_logic_modified is yes".format(case_name),
                "remove physical-logic changes from ClothBenchAgent scope or exclude the case from non-physical framework claims",
            )
        elif phys_flag not in ("no", "requires author verification"):
            _add(
                findings,
                "WARN",
                location,
                "physical logic modification ambiguity",
                "{}: physical_logic_modified is '{}'".format(
                    case_name, case.get("instrumentation_summary", {}).get("physical_logic_modified")
                ),
                "use only no or requires author verification for this field",
            )

        for phrase in find_non_negated_hits(text_blob, METRIC_OVERCLAIM_PATTERNS + AUTONOMY_OVERCLAIM_PATTERNS):
            _add(
                findings,
                "FAIL",
                "cases/{}".format(case_dir.name),
                "unsafe paper-safety wording",
                "{}: non-negated phrase '{}'".format(case_name, phrase),
                "rewrite as benchmark-level artifact evidence with explicit human-review and limitation language",
            )

        for phrase in find_text_hits(text_blob, PHYSICAL_MODIFICATION_RISK_PHRASES):
            _add(
                findings,
                "FAIL",
                "cases/{}".format(case_dir.name),
                "physical solver modification wording",
                "{}: possible physical-model wording '{}'".format(case_name, phrase),
                "replace with non-physical instrumentation/export/parser wording unless author verification supports otherwise",
            )

    path_hits = []
    unsafe_hits = []
    old_data_hits = []
    for path in _paper_facing_files(workspace):
        text = read_text(path, "")
        for token in LOCAL_PATH_TOKENS:
            if token in text:
                path_hits.append((_rel(path, workspace), token))
        for phrase in find_non_negated_hits(text, UNSAFE_PAPER_TERMS):
            unsafe_hits.append((_rel(path, workspace), phrase))
        for phrase in find_text_hits(text, RISKY_OLD_DATA_PHRASES):
            old_data_hits.append((_rel(path, workspace), phrase))

    if path_hits:
        _add(
            findings,
            "FAIL",
            "paper-facing files",
            "local/private path leakage",
            "; ".join("{} -> {}".format(path, token) for path, token in path_hits[:10]),
            "replace local paths with source labels or artifact labels",
        )
    else:
        _add(
            findings,
            "PASS",
            "paper-facing files",
            "local/private path leakage",
            "no local/private path token detected in paper-facing files",
            "continue using source labels and artifact labels",
        )

    if unsafe_hits or old_data_hits:
        combined = unsafe_hits + old_data_hits
        _add(
            findings,
            "FAIL",
            "paper-facing files",
            "unsafe paper-facing terms",
            "; ".join("{} -> {}".format(path, phrase) for path, phrase in combined[:10]),
            "remove or explicitly qualify unsafe paper-facing wording before submission",
        )
    else:
        _add(
            findings,
            "PASS",
            "paper-facing files",
            "unsafe paper-facing terms",
            "no non-negated unsafe term detected in paper-facing files",
            "keep proxy and validation wording bounded",
        )

    project_path = workspace / "project.json"
    if project_path.exists():
        project = read_json(project_path)
        missing_claim_artifacts = []
        for idx, row in enumerate(project.get("claim_to_evidence_mapping", [])):
            missing_refs = [
                ref for ref in _split_artifact_refs(row.get("supporting_artifacts", "")) if not _artifact_exists(workspace, ref)
            ]
            if missing_refs:
                missing_claim_artifacts.append("claim {} missing {}".format(idx + 1, ", ".join(missing_refs)))
        if missing_claim_artifacts:
            _add(
                findings,
                "WARN",
                "project.json",
                "missing supporting artifact for paper claim",
                "; ".join(missing_claim_artifacts[:10]),
                "generate or relabel the supporting artifacts before freezing claim-to-evidence mapping",
            )

        comparison_text = json.dumps(project.get("construction_mode_comparison", []), ensure_ascii=False)
        overclaim_hits = find_text_hits(comparison_text, CONSTRUCTION_OVERCLAIM_PATTERNS)
        if overclaim_hits:
            _add(
                findings,
                "FAIL",
                "project.json:construction_mode_comparison",
                "construction comparison overclaim",
                "construction comparison uses {}".format(", ".join(overclaim_hits)),
                "describe this table as construction-capability comparison only; do not claim controlled user-study or speedup evidence",
            )
        else:
            _add(
                findings,
                "PASS",
                "project.json:construction_mode_comparison",
                "construction comparison overclaim",
                "no controlled-study, outperformance, or speedup wording detected",
                "keep the comparison framed as construction capability, not a controlled user study",
            )

    public = workspace / "public_release"
    expected_public = [
        public / "framework_schema" / "task_spec_template.yaml",
        public / "framework_schema" / "telemetry_schema.yaml",
        public / "framework_schema" / "human_review_checklist.md",
        public / "task_specs",
        public / "normalized_telemetry",
        public / "postprocess_scripts" / "README_postprocess_scripts.md",
        public / "README_reproducibility.md",
    ]
    if public.exists():
        missing_public = [_rel(path, workspace) for path in expected_public if not path.exists()]
        if missing_public:
            _add(
                findings,
                "FAIL",
                "public_release/",
                "public release completeness",
                "missing {}".format(", ".join(missing_public)),
                "build or repair the public release reproducibility package",
            )
        else:
            _add(
                findings,
                "PASS",
                "public_release/",
                "public release completeness",
                "required public-release entries are present",
                "verify the public manifest before distribution",
            )
    else:
        _add(
            findings,
            "WARN",
            "public_release/",
            "public release completeness",
            "public_release directory is not present in this workspace",
            "run the build command and quality-check the generated artifact package",
        )

    figure_table = workspace / "paper_tables" / "table_visual_evidence_index.csv"
    if figure_table.exists():
        unsafe_planned = []
        for row in read_csv(figure_table):
            status = normalize_text_value(row.get("current_status"))
            notes = normalize_text_value(row.get("notes"))
            if status == "planned" and not any(token in notes for token in ["planned", "not ready", "do not fabricate"]):
                unsafe_planned.append(row.get("figure_id", "unavailable"))
        if unsafe_planned:
            _add(
                findings,
                "WARN",
                _rel(figure_table, workspace),
                "planned visual evidence wording",
                "planned figure entries lack manuscript-safe wording: {}".format(", ".join(unsafe_planned)),
                "mark planned figures explicitly and avoid fabricated visual evidence",
            )
        else:
            _add(
                findings,
                "PASS",
                _rel(figure_table, workspace),
                "planned visual evidence wording",
                "planned figure entries are either absent or explicitly marked as planned/not ready",
                "keep planned visuals out of final claims until source evidence exists",
            )
    else:
        _add(
            findings,
            "WARN",
            "paper_tables/table_visual_evidence_index.csv",
            "planned visual evidence wording",
            "visual-evidence index has not been generated",
            "run clothbenchagent figure-index before final manuscript audit",
        )

    _write_reports(workspace, findings)
    return findings
