from pathlib import Path
import os

from .capability_graph.validate_graph import validate_capability_graph
from .contracts import load_contract, validate_contract
from .contracts.fields import REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS
from .utils import (
    LOCAL_PATH_TOKENS,
    RISKY_OLD_DATA_PHRASES,
    ensure_dir,
    find_non_negated_hits,
    find_text_hits,
    normalize_text_value,
    read_csv,
    read_json,
    read_text,
    scan_tree_for_non_negated_phrases,
    scan_tree_for_phrases,
    write_csv,
    write_text,
)


QUALITY_FIELDS = ["status", "check", "location", "detail", "recommended_action"]

PHYSICAL_MODEL_OVERCLAIM_PHRASES = [
    "modified physical model",
    "modified solver physics",
    "changed contact model",
    "changed friction law",
    "changed material model",
    "changed time integration",
]

PHYSICAL_VALIDATION_OVERCLAIM_PATTERNS = [
    "physically correct",
    "physical validation",
    "validates physical correctness",
    "fully validated physical correctness",
]

AUTONOMY_OVERCLAIM_PATTERNS = [
    "agent autonomously validates physical correctness",
    "agent independently validates physical correctness",
    "agent automatically validates physical correctness",
    "autonomous physical validation by the agent",
]

DRAFT_WORDING_PHRASES = [
    "draft",
    " v4",
    "_v4",
    "-v4",
] + RISKY_OLD_DATA_PHRASES

CONSTRUCTION_OVERCLAIM_PHRASES = [
    "controlled user study",
    "outperforms",
    "speedup",
]


def _collect_csv_statuses(path: Path):
    statuses = []
    if not path.exists():
        return statuses
    for row in read_csv(path):
        if "final_status" in row:
            statuses.append((row.get("case_name") or row.get("review_item") or "unavailable", row.get("final_status", "").strip()))
    return statuses


def _existing_roots(root: Path):
    candidates = [
        root / "public_release",
        root / "paper_tables",
        root / "audit_reports",
        root / "figures_source",
        root / "human_review",
    ]
    return [path for path in candidates if path.exists()]


def _rel(path: Path, base: Path):
    try:
        return path.relative_to(base).as_posix()
    except Exception:
        return str(path)


def _scan_roots(root: Path, phrases, non_negated=False):
    excluded_names = {"QUALITY_CHECK_REPORT.md", "table_quality_check_findings.csv"}
    hits = []
    scanner = scan_tree_for_non_negated_phrases if non_negated else scan_tree_for_phrases
    finder = find_non_negated_hits if non_negated else find_text_hits
    for candidate in _existing_roots(root):
        hits.extend((path, phrase) for path, phrase in scanner(candidate, phrases) if path.name not in excluded_names)
    for readme in [root / "README.md", root / "README_paper_use.md"]:
        if readme.exists():
            for phrase in finder(read_text(readme, ""), phrases):
                if readme.name not in excluded_names:
                    hits.append((readme, phrase))
    return hits


def _format_hits(hits, root):
    return "; ".join("{} -> {}".format(_rel(path, root), phrase) for path, phrase in hits[:10])


def _scan_dirs_for_local_paths(root: Path, relatives):
    hits = []
    for relative in relatives:
        candidate = root / relative
        if candidate.exists():
            hits.extend(scan_tree_for_phrases(candidate, LOCAL_PATH_TOKENS, suffixes={".md", ".csv", ".yaml", ".json", ".mmd", ".txt", ".html"}))
    return hits


def _first_existing_csv(paths):
    first_path = paths[0]
    for path in paths:
        rows = read_csv(path)
        if rows:
            return path, rows
        if path.exists():
            first_path = path
    return first_path, []


def _has_any(paths):
    return any(path.exists() for path in paths)


def _public_or_root(root: Path, relative):
    return [root / "public_release" / relative, root / relative]


def _find_public_task_specs(root: Path):
    dirs = [root / "public_release" / "task_specs", root / "task_specs"]
    files = []
    for directory in dirs:
        if directory.exists():
            files.extend(list(directory.glob("*.yaml")))
    return files


def _find_sample_csvs(root: Path):
    dirs = [root / "public_release" / "normalized_telemetry", root / "normalized_telemetry"]
    files = []
    for directory in dirs:
        if directory.exists():
            files.extend(list(directory.glob("*_sample.csv")))
            files.extend(list(directory.glob("*_normalized_sample.csv")))
    return files


def _visual_evidence_rows(root: Path):
    candidates = [
        root / "paper_tables" / "table_visual_evidence_index.csv",
        root / "public_release" / "paper_tables" / "table_visual_evidence_index.csv",
    ]
    for path in candidates:
        if path.exists():
            return path, read_csv(path)
    return candidates[0], []


def _physical_logic_rows(root: Path):
    candidates = [
        root / "paper_tables" / "table_instrumentation_patch_summary.csv",
        root / "public_release" / "paper_tables" / "table_instrumentation_patch_summary.csv",
    ]
    rows = []
    for path in candidates:
        if path.exists():
            for row in read_csv(path):
                row["_source"] = _rel(path, root)
                rows.append(row)
    return rows


def run_quality_check(artifact_pack: Path):
    findings = []
    public_release = artifact_pack / "public_release"
    paper_tables = artifact_pack / "paper_tables"

    def add(status, check, location, detail, recommended_action):
        findings.append(
            {
                "status": status,
                "check": check,
                "location": location,
                "detail": detail,
                "recommended_action": recommended_action,
            }
        )

    if not public_release.exists():
        add("FAIL", "public_release presence", "public_release", "public_release directory is missing", "build the public-release reproducibility package")
    else:
        add("PASS", "public_release presence", "public_release", "public_release directory is present", "keep public materials path-sanitized")

    if not paper_tables.exists():
        add("FAIL", "paper_tables presence", "paper_tables", "paper_tables directory is missing", "generate paper-facing tables")
    else:
        add("PASS", "paper_tables presence", "paper_tables", "paper_tables directory is present", "keep tables synchronized with source artifacts")

    path_hits = _scan_roots(artifact_pack, LOCAL_PATH_TOKENS)
    if path_hits:
        add("FAIL", "local path leakage", "paper-facing files", _format_hits(path_hits, artifact_pack), "replace local paths with source labels or artifact labels")
    else:
        add("PASS", "local path leakage", "paper-facing files", "no local absolute path token detected", "continue using source labels and artifact labels")

    draft_hits = _scan_roots(artifact_pack, DRAFT_WORDING_PHRASES)
    if draft_hits:
        add("FAIL", "draft or old-data wording", "paper-facing files", _format_hits(draft_hits, artifact_pack), "remove draft/version/old-data wording from paper-facing artifacts")
    else:
        add("PASS", "draft or old-data wording", "paper-facing files", "no draft, v4, old-data, or reused-data wording detected", "keep public wording release-safe")

    autonomy_hits = _scan_roots(artifact_pack, AUTONOMY_OVERCLAIM_PATTERNS, non_negated=True)
    if autonomy_hits:
        add("FAIL", "agent autonomy overclaim", "paper-facing files", _format_hits(autonomy_hits, artifact_pack), "state that the agent constructs benchmark-level artifacts under human review")
    else:
        add("PASS", "agent autonomy overclaim", "paper-facing files", "no autonomous physical-validation overclaim detected", "keep autonomy claims bounded")

    validation_hits = _scan_roots(artifact_pack, PHYSICAL_VALIDATION_OVERCLAIM_PATTERNS, non_negated=True)
    if validation_hits:
        add("FAIL", "physical validation overclaim", "paper-facing files", _format_hits(validation_hits, artifact_pack), "replace physical-validation claims with benchmark-artifact and human-review wording")
    else:
        add("PASS", "physical validation overclaim", "paper-facing files", "no non-negated physical-validation overclaim detected", "keep physical interpretation under human review")

    physics_wording_hits = _scan_roots(artifact_pack, PHYSICAL_MODEL_OVERCLAIM_PHRASES, non_negated=True)
    if physics_wording_hits:
        add("FAIL", "physical-model modification wording", "paper-facing files", _format_hits(physics_wording_hits, artifact_pack), "remove claims that solver physics was modified")
    else:
        add("PASS", "physical-model modification wording", "paper-facing files", "no non-negated physical-model modification overclaim detected", "keep instrumentation described as non-physical")

    status_rows = []
    for candidate in [
        paper_tables / "table_human_review_final_status.csv",
        paper_tables / "table_human_review_outcomes_author_confirmed.csv",
        paper_tables / "table_human_review_outcomes_final_paper_safe.csv",
        public_release / "paper_tables" / "table_human_review_final_status.csv",
        public_release / "paper_tables" / "table_human_review_outcomes_author_confirmed.csv",
    ]:
        status_rows.extend(_collect_csv_statuses(candidate))
    if status_rows and all(status == "requires final author confirmation" for _, status in status_rows):
        add("WARN", "human review closure", "paper_tables", "all recorded human-review statuses remain requires final author confirmation", "close author confirmation before final submission")
    elif status_rows:
        add("PASS", "human review closure", "paper_tables", "at least one human-review item has moved beyond requires final author confirmation", "verify remaining open review items")
    else:
        add("WARN", "human review closure", "paper_tables", "human-review status rows are unavailable or not recorded", "run review-status or include author-confirmed review tables")

    schema_paths = [
        artifact_pack / "public_release" / "framework_schema" / "task_spec_template.yaml",
        artifact_pack / "public_release" / "framework_schema" / "telemetry_schema.yaml",
        artifact_pack / "public_release" / "framework_schema" / "human_review_checklist.md",
        artifact_pack / "public_release" / "framework_schema" / "artifact_schema.md",
    ]
    root_schema_paths = [
        artifact_pack / "framework_schema" / "task_spec_template.yaml",
        artifact_pack / "framework_schema" / "telemetry_schema.yaml",
        artifact_pack / "framework_schema" / "human_review_checklist.md",
        artifact_pack / "framework_schema" / "artifact_schema.md",
    ]
    repo_schema_paths = [
        artifact_pack / "schemas" / "project.schema.json",
        artifact_pack / "schemas" / "case.schema.json",
        artifact_pack / "schemas" / "task_spec.schema.json",
        artifact_pack / "schemas" / "telemetry.schema.json",
        artifact_pack / "schemas" / "human_review.schema.json",
    ]
    if all(path.exists() for path in schema_paths) or all(path.exists() for path in root_schema_paths) or all(path.exists() for path in repo_schema_paths):
        add("PASS", "schema files", "framework_schema", "required schema/checklist files are present", "keep schemas synchronized with validators")
    else:
        add("FAIL", "schema files", "framework_schema", "required schema/checklist files are missing", "include framework schema files or repository JSON schemas")

    contract_path = artifact_pack / "contracts" / "task_contract.yaml"
    contract_report_path = artifact_pack / "contracts" / "contract_validation_report.json"
    if not contract_path.exists():
        contract = {}
        add(
            "WARN",
            "CONTRACT_MISSING",
            "contracts/task_contract.yaml",
            "task contract is missing; this may be an older non-run-case artifact package",
            "generate artifact packs from run-case outputs so contracts are included",
        )
    elif not contract_report_path.exists():
        contract = load_contract(contract_path)
        add(
            "FAIL",
            "CONTRACT_MISSING",
            "contracts/contract_validation_report.json",
            "contract validation report is missing",
            "run `python -m clothbenchagent contract report --run-dir <run_dir>` and rebuild the artifact package",
        )
    else:
        contract = load_contract(contract_path)
        contract_report = validate_contract(contract)
        if contract_report.get("status") == "FAIL":
            fail_messages = [
                "{}: {}".format(row.get("field"), row.get("message"))
                for row in contract_report.get("findings", [])
                if row.get("severity") == "FAIL"
            ]
            add(
                "FAIL",
                "CONTRACT_VALIDATION_FAIL",
                "contracts/contract_validation_report.json",
                "; ".join(fail_messages[:10]) or "contract validation has FAIL findings",
                "repair unsafe or incomplete task-contract fields before publication use",
            )
        else:
            add(
                "PASS",
                "CONTRACT_VALIDATION_FAIL",
                "contracts/contract_validation_report.json",
                "contract validation has no FAIL findings",
                "keep contract reports synchronized with run artifacts",
            )
        forbidden = set(normalize_text_value(item).replace(" ", "_").replace("-", "_") for item in contract.get("forbidden_physical_modifications", []))
        missing_forbidden = [item for item in REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS if item not in forbidden]
        if missing_forbidden or contract.get("solver", {}).get("physical_logic_modified_allowed") is not False:
            add(
                "FAIL",
                "CONTRACT_UNSAFE_PHYSICAL_BOUNDARY",
                "contracts/task_contract.yaml",
                "unsafe physical boundary; missing forbidden fields: {}".format(", ".join(missing_forbidden) or "none"),
                "forbid contact formulation, friction law, material model, integration, collision response, and stopping criteria changes",
            )
        else:
            add(
                "PASS",
                "CONTRACT_UNSAFE_PHYSICAL_BOUNDARY",
                "contracts/task_contract.yaml",
                "forbidden physical modifications are present and physical logic modification is not allowed",
                "keep solver-physics boundary explicit",
            )
        execution_policy = contract.get("execution_policy", {})
        claim_policy = contract.get("claim_boundary_policy", {})
        telemetry_policy = contract.get("telemetry_contract", {})
        if (
            execution_policy.get("returncode_zero_means_physical_validity") is not False
            or claim_policy.get("agent_validates_physical_correctness") is not False
            or telemetry_policy.get("missing_field_policy") != "write_unavailable"
        ):
            add(
                "FAIL",
                "CONTRACT_UNSAFE_CLAIM_BOUNDARY",
                "contracts/task_contract.yaml",
                "contract has unsafe returncode, claim, or telemetry missing-field policy",
                "set returncode_zero_means_physical_validity=false, agent_validates_physical_correctness=false, and missing_field_policy=write_unavailable",
            )
        else:
            add(
                "PASS",
                "CONTRACT_UNSAFE_CLAIM_BOUNDARY",
                "contracts/task_contract.yaml",
                "return code, physical-validation claim, and missing-telemetry policies are bounded",
                "do not treat execution status as physical correctness",
            )
        human_policy = contract.get("human_review_policy", {})
        if human_policy.get("agent_final_decision_allowed") is not False or "requires final author confirmation" not in human_policy.get("final_status_values", []):
            add(
                "FAIL",
                "CONTRACT_HUMAN_REVIEW_BOUNDARY_MISSING",
                "contracts/task_contract.yaml",
                "human review boundary is missing or agent final decision is allowed",
                "set agent_final_decision_allowed=false and include requires final author confirmation",
            )
        else:
            add(
                "PASS",
                "CONTRACT_HUMAN_REVIEW_BOUNDARY_MISSING",
                "contracts/task_contract.yaml",
                "human-review boundary blocks Agent final scientific decisions",
                "keep author confirmation before final paper use",
            )
        paper_policy = contract.get("paper_use_policy", {})
        timeout_default = normalize_text_value((paper_policy.get("timeout") or {}).get("default")).replace(" ", "_")
        fail_default = normalize_text_value((paper_policy.get("fail_after_repair") or {}).get("default")).replace(" ", "_")
        integrity_default = normalize_text_value((paper_policy.get("scene_integrity_failure") or {}).get("default")).replace(" ", "_")
        if timeout_default in {"method_failure", "main_text_candidate"} or fail_default == "main_text_candidate" or integrity_default == "main_text_candidate":
            add(
                "FAIL",
                "CONTRACT_UNSAFE_CLAIM_BOUNDARY",
                "contracts/task_contract.yaml",
                "timeout, fail-after-repair, or scene-integrity failure maps to unsafe paper use",
                "map timeout to capability-boundary/limitation and failures to non-main-text evidence",
            )
        else:
            add(
                "PASS",
                "CONTRACT_UNSAFE_CLAIM_BOUNDARY",
                "contracts/task_contract.yaml",
                "timeout and scene-failure paper-use mappings are bounded",
                "keep execution-limited evidence separate from main physical-scene claims",
            )

    graph_root = artifact_pack / "capability_graph"
    graph_paths = []
    if graph_root.exists():
        graph_paths.extend(sorted(graph_root.glob("*/solver_capability_graph.json")))
        direct = graph_root / "solver_capability_graph.json"
        if direct.exists():
            graph_paths.append(direct)
    contract_mode = contract.get("execution_policy", {}).get("mode", "unknown") if isinstance(contract, dict) else "unknown"
    if not graph_paths:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "CAPABILITY_GRAPH_MISSING",
            "capability_graph/solver_capability_graph.json",
            "Solver Capability Graph is missing{}".format(" for execute-mode artifact pack" if contract_mode == "execute" else ""),
            "run capability-graph build during finalize and include graph artifacts in the package",
        )
    else:
        add(
            "PASS",
            "CAPABILITY_GRAPH_MISSING",
            "capability_graph",
            "{} Solver Capability Graph file(s) found".format(len(graph_paths)),
            "keep graph files synchronized with Agent source inspection",
        )
    for graph_path in graph_paths:
        try:
            graph = read_json(graph_path)
        except Exception as exc:
            add("FAIL", "CAPABILITY_GRAPH_VALIDATION_FAIL", _rel(graph_path, artifact_pack), "graph JSON could not be read: {}".format(exc), "repair solver_capability_graph.json")
            continue
        report = validate_capability_graph(graph, task_contract=contract)
        rel_graph = _rel(graph_path, artifact_pack)
        if report.get("status") == "FAIL":
            fail_categories = sorted({row.get("category", "unknown") for row in report.get("findings", []) if row.get("severity") == "FAIL"})
            add(
                "FAIL",
                "CAPABILITY_GRAPH_VALIDATION_FAIL",
                rel_graph,
                "capability graph validation FAIL: {}".format(", ".join(fail_categories) or "unknown"),
                "repair graph evidence, canonical coverage, telemetry mappings, and safety boundaries",
            )
        else:
            add(
                "PASS",
                "CAPABILITY_GRAPH_VALIDATION_FAIL",
                rel_graph,
                "capability graph validation has no FAIL findings",
                "keep validation report with the graph",
            )
        if graph.get("created_by") == "framework_synthesized_from_inventories":
            add(
                "WARN",
                "CAPABILITY_GRAPH_VALIDATION_FAIL",
                rel_graph,
                "graph is framework-synthesized fallback, not Agent-authored",
                "prefer Agent-authored graph for paper-facing capability evidence",
            )
        node_types = [node.get("node_type") for node in graph.get("nodes", [])]
        if "Runner" not in node_types and "NativeDriver" not in node_types:
            add(
                "FAIL" if contract_mode == "execute" else "WARN",
                "CAPABILITY_GRAPH_NO_NATIVE_DRIVER",
                rel_graph,
                "no Runner or NativeDriver node is present",
                "record native driver or runner evidence, or mark unavailable with execution boundary",
            )
        unsafe = [
            row for row in report.get("findings", [])
            if row.get("category") == "unsafe_physical_boundary" and row.get("severity") == "FAIL"
        ]
        if unsafe:
            add(
                "FAIL",
                "CAPABILITY_GRAPH_UNSAFE_PHYSICAL_BOUNDARY",
                rel_graph,
                "{} unsafe physical-boundary finding(s)".format(len(unsafe)),
                "represent forbidden changes only as forbidden nodes/edges",
            )
        missing_canonical = [
            row for row in report.get("findings", [])
            if row.get("category") == "missing_canonical_requirement" and row.get("severity") == "FAIL"
        ]
        if missing_canonical:
            add(
                "FAIL",
                "CAPABILITY_GRAPH_UNSUPPORTED_CANONICAL_REQUIREMENT",
                rel_graph,
                "{} canonical requirement(s) lack graph support/unavailable mapping".format(len(missing_canonical)),
                "map every canonical object/action to supported, unavailable, or author-decision graph nodes",
            )
        missing_telemetry = [
            row for row in report.get("findings", [])
            if row.get("category") == "missing_telemetry_mapping" and row.get("severity") == "FAIL"
        ]
        if missing_telemetry:
            add(
                "FAIL",
                "CAPABILITY_GRAPH_MISSING_TELEMETRY_MAPPING",
                rel_graph,
                "{} required telemetry field(s) lack graph mapping".format(len(missing_telemetry)),
                "map telemetry fields to exporter/parser outputs or unavailable nodes",
            )

    adapter_support_rows = read_csv(paper_tables / "table_adapter_field_support.csv")
    unsupported_adapter_rows = [row for row in adapter_support_rows if normalize_text_value(row.get("status")) == "fail"]
    if unsupported_adapter_rows:
        add(
            "FAIL",
            "CAPABILITY_GRAPH_ADAPTER_UNSUPPORTED_FIELD",
            "paper_tables/table_adapter_field_support.csv",
            "{} adapter field(s) are unsupported by capability graph".format(len(unsupported_adapter_rows)),
            "bind adapter fields to graph-supported nodes or mark author-decision boundary",
        )
    elif adapter_support_rows:
        add(
            "PASS",
            "CAPABILITY_GRAPH_ADAPTER_UNSUPPORTED_FIELD",
            "paper_tables/table_adapter_field_support.csv",
            "no adapter field support rows are marked FAIL",
            "review WARN rows before paper use",
        )

    scene_summary_paths = [
        artifact_pack / "scene_verification" / "scene_action_summary.csv",
        paper_tables / "table_scene_action_verification.csv",
        public_release / "scene_verification" / "scene_action_summary.csv",
        public_release / "paper_tables" / "table_scene_action_verification.csv",
    ]
    scene_summary_path = scene_summary_paths[0]
    scene_summary_rows = []
    for candidate in scene_summary_paths:
        rows = read_csv(candidate)
        if rows:
            scene_summary_path = candidate
            scene_summary_rows = rows
            break
        if candidate.exists():
            scene_summary_path = candidate
    if not scene_summary_rows:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "SCENE_ACTION_VERIFICATION_MISSING",
            _rel(scene_summary_path, artifact_pack),
            "scene-action verification summary is missing{}".format(" for execute-mode artifact pack" if contract_mode == "execute" else ""),
            "run `python -m clothbenchagent scene-action-verify --run-dir <run_dir>` during finalize and rebuild the package",
        )
    else:
        fail_main = [
            row for row in scene_summary_rows
            if normalize_text_value(row.get("scene_action_status")) in {"fail_scene_action", "fail_after_repair"}
            and normalize_text_value(row.get("paper_use_level")) == "main_text_candidate"
        ]
        fail_non_main = [
            row for row in scene_summary_rows
            if normalize_text_value(row.get("scene_action_status")) in {"fail_scene_action", "fail_after_repair"}
            and normalize_text_value(row.get("paper_use_level")) != "main_text_candidate"
        ]
        insufficient_main = [
            row for row in scene_summary_rows
            if normalize_text_value(row.get("scene_action_status")) == "insufficient_evidence"
            and normalize_text_value(row.get("paper_use_level")) == "main_text_candidate"
        ]
        insufficient = [
            row for row in scene_summary_rows
            if normalize_text_value(row.get("scene_action_status")) == "insufficient_evidence"
        ]
        if fail_main:
            add(
                "FAIL",
                "SCENE_ACTION_VERIFICATION_FAIL",
                _rel(scene_summary_path, artifact_pack),
                "{} scene/action failure row(s) are marked main_text_candidate".format(len(fail_main)),
                "downgrade failed scene/action rows to mapping_failure_evidence_only or repair the scene adapter and rerun",
            )
        elif fail_non_main:
            add(
                "WARN",
                "SCENE_ACTION_VERIFICATION_FAIL",
                _rel(scene_summary_path, artifact_pack),
                "{} scene/action failure row(s) are recorded as non-main evidence".format(len(fail_non_main)),
                "use these rows as mapping/capability-boundary evidence, not as physical result evidence",
            )
        else:
            add(
                "PASS",
                "SCENE_ACTION_VERIFICATION_FAIL",
                _rel(scene_summary_path, artifact_pack),
                "no scene/action failure row is marked for main-text use",
                "keep scene/action status separate from physical correctness",
            )
        if insufficient_main:
            add(
                "FAIL",
                "SCENE_ACTION_VERIFICATION_INSUFFICIENT_EVIDENCE",
                _rel(scene_summary_path, artifact_pack),
                "{} insufficient-evidence row(s) are marked main_text_candidate".format(len(insufficient_main)),
                "collect scene/action evidence or mark the row not used in main text",
            )
        elif insufficient:
            add(
                "WARN",
                "SCENE_ACTION_VERIFICATION_INSUFFICIENT_EVIDENCE",
                _rel(scene_summary_path, artifact_pack),
                "{} insufficient-evidence row(s) require author review".format(len(insufficient)),
                "do not promote insufficient-evidence rows to main physical-scene claims",
            )
        else:
            add(
                "PASS",
                "SCENE_ACTION_VERIFICATION_INSUFFICIENT_EVIDENCE",
                _rel(scene_summary_path, artifact_pack),
                "scene/action verification has no insufficient-evidence rows",
                "keep verifier reports with run artifacts",
            )

    repair_paths = [
        artifact_pack / "scene_verification" / "bounded_repair_policy_check.csv",
        paper_tables / "table_bounded_repair_policy_check.csv",
        public_release / "scene_verification" / "bounded_repair_policy_check.csv",
        public_release / "paper_tables" / "table_bounded_repair_policy_check.csv",
    ]
    repair_path = repair_paths[0]
    repair_rows = []
    for candidate in repair_paths:
        rows = read_csv(candidate)
        if rows:
            repair_path = candidate
            repair_rows = rows
            break
        if candidate.exists():
            repair_path = candidate
    repair_fail = [row for row in repair_rows if normalize_text_value(row.get("status")) == "fail"]
    if repair_fail:
        add(
            "FAIL",
            "BOUNDED_REPAIR_POLICY_FAIL",
            _rel(repair_path, artifact_pack),
            "{} repair-boundary row(s) report FAIL".format(len(repair_fail)),
            "exclude or repair cases where Agent changes physical solver logic or forbidden operation categories",
        )
    elif repair_rows:
        add(
            "PASS",
            "BOUNDED_REPAIR_POLICY_FAIL",
            _rel(repair_path, artifact_pack),
            "no bounded-repair row reports FAIL",
            "keep repair operations non-physical and auditable",
        )
    else:
        add(
            "WARN",
            "BOUNDED_REPAIR_POLICY_FAIL",
            _rel(repair_path, artifact_pack),
            "bounded repair policy check rows are missing or empty",
            "run scene-action verifier and include bounded_repair_policy_check.csv",
        )

    planted_paths = [
        artifact_pack / "scene_verification" / "planted_failures" / "planted_failure_metrics.csv",
        paper_tables / "table_planted_failure_benchmark.csv",
        public_release / "scene_verification" / "planted_failures" / "planted_failure_metrics.csv",
        public_release / "paper_tables" / "table_planted_failure_benchmark.csv",
    ]
    planted_present = any(path.exists() for path in planted_paths)
    if planted_present:
        add(
            "PASS",
            "PLANTED_FAILURE_BENCHMARK_MISSING",
            "scene_verification/planted_failures",
            "planted failure benchmark artifacts are present",
            "use planted failures to evaluate scene/action detection, not physical correctness",
        )
    else:
        add(
            "FAIL" if os.environ.get("CAB_FRAMEWORK_STRICT") == "1" else "WARN",
            "PLANTED_FAILURE_BENCHMARK_MISSING",
            "scene_verification/planted_failures",
            "planted failure benchmark artifacts are missing",
            "run `python -m clothbenchagent planted-failure-benchmark --output <dir>` before final framework package",
        )

    typed_report_paths = [
        artifact_pack / "claim_gate" / "typed_claim_gate_report.csv",
        paper_tables / "table_typed_claim_gate.csv",
        public_release / "claim_gate" / "typed_claim_gate_report.csv",
        public_release / "paper_tables" / "table_typed_claim_gate.csv",
    ]
    typed_claim_paths = [
        artifact_pack / "claim_gate" / "typed_claim_inventory.csv",
        public_release / "claim_gate" / "typed_claim_inventory.csv",
    ]
    typed_path = typed_report_paths[0]
    typed_rows = []
    for candidate in typed_report_paths:
        rows = read_csv(candidate)
        if rows:
            typed_path = candidate
            typed_rows = rows
            break
        if candidate.exists():
            typed_path = candidate
    claim_inventory = []
    for candidate in typed_claim_paths:
        rows = read_csv(candidate)
        if rows:
            claim_inventory = rows
            break
    claims_by_id = {row.get("claim_id"): row for row in claim_inventory}
    if not typed_rows:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "TYPED_CLAIM_GATE_MISSING",
            _rel(typed_path, artifact_pack),
            "typed claim gate report is missing{}".format(" for execute-mode artifact pack" if contract_mode == "execute" else ""),
            "run typed-claim-gate build/validate/report during finalize and rebuild the artifact package",
        )
    else:
        add(
            "PASS",
            "TYPED_CLAIM_GATE_MISSING",
            _rel(typed_path, artifact_pack),
            "{} typed claim gate row(s) found".format(len(typed_rows)),
            "keep typed claim gate synchronized with claim-gate and human-review artifacts",
        )
        blocked_main = []
        pending_main = []
        insufficient_main = []
        physical_overclaim = []
        proxy_overclaim = []
        timeout_overclaim = []
        for row in typed_rows:
            claim = claims_by_id.get(row.get("claim_id"), {})
            paper_use = normalize_text_value(claim.get("paper_use_level"))
            status = row.get("rule_status", "")
            claim_type = row.get("claim_type", "")
            text = normalize_text_value(row.get("claim_text"))
            if status == "BLOCK" and paper_use in {"main_text", "main_text_candidate"}:
                blocked_main.append(row)
            if status in {"REQUIRES_AUTHOR_DECISION", "REVIEW"} and paper_use in {"main_text", "main_text_candidate"}:
                pending_main.append(row)
            if status == "INSUFFICIENT_EVIDENCE" and paper_use in {"main_text", "main_text_candidate"}:
                insufficient_main.append(row)
            if claim_type == "C_PHYSICAL_CORRECTNESS" and status != "BLOCK":
                physical_overclaim.append(row)
            if claim_type == "C_STRICT_NONPENETRATION" and status != "BLOCK":
                proxy_overclaim.append(row)
            if ("timeout" in text or "method fail" in text or "method failure" in text) and claim_type == "C_GENERAL_SOLVER_RANKING" and status != "BLOCK":
                timeout_overclaim.append(row)
        if blocked_main:
            add("FAIL", "TYPED_CLAIM_GATE_BLOCKED_MAIN_CLAIM", _rel(typed_path, artifact_pack), "{} blocked main-text claim(s)".format(len(blocked_main)), "replace blocked claims with typed safe wording before paper use")
        else:
            add("PASS", "TYPED_CLAIM_GATE_BLOCKED_MAIN_CLAIM", _rel(typed_path, artifact_pack), "no blocked claim is marked as main-text in typed inventory", "keep blocked claims out of main manuscript claims")
        if pending_main:
            add("FAIL" if os.environ.get("CAB_FRAMEWORK_STRICT") == "1" else "WARN", "TYPED_CLAIM_GATE_REQUIRES_AUTHOR_DECISION", _rel(typed_path, artifact_pack), "{} main-text claim(s) require author decision".format(len(pending_main)), "close author review or move claims out of main text")
        else:
            add("PASS", "TYPED_CLAIM_GATE_REQUIRES_AUTHOR_DECISION", _rel(typed_path, artifact_pack), "no main-text typed claim is pending author decision", "keep final main-text claims author-confirmed")
        if insufficient_main:
            add("FAIL", "TYPED_CLAIM_GATE_INSUFFICIENT_EVIDENCE", _rel(typed_path, artifact_pack), "{} main-text claim(s) have insufficient evidence".format(len(insufficient_main)), "collect compatible typed evidence or remove the claim from main text")
        else:
            add("PASS", "TYPED_CLAIM_GATE_INSUFFICIENT_EVIDENCE", _rel(typed_path, artifact_pack), "no main-text claim has insufficient typed evidence", "keep evidence-to-claim mapping explicit")
        if physical_overclaim:
            add("FAIL", "TYPED_CLAIM_GATE_PHYSICAL_OVERCLAIM", _rel(typed_path, artifact_pack), "{} physical-correctness overclaim(s) were not blocked".format(len(physical_overclaim)), "block physical correctness claims unless separate physical proof and human review exist")
        else:
            add("PASS", "TYPED_CLAIM_GATE_PHYSICAL_OVERCLAIM", _rel(typed_path, artifact_pack), "physical-correctness claims are blocked or absent", "do not let execution, scene-action, proxy, or telemetry evidence support physics certification")
        if proxy_overclaim:
            add("FAIL", "TYPED_CLAIM_GATE_PROXY_OVERCLAIM", _rel(typed_path, artifact_pack), "{} strict penetration/proxy overclaim(s) were not blocked".format(len(proxy_overclaim)), "rewrite proxy wording as diagnostic proxy only")
        else:
            add("PASS", "TYPED_CLAIM_GATE_PROXY_OVERCLAIM", _rel(typed_path, artifact_pack), "strict proxy/non-penetration overclaims are blocked or absent", "keep proxy claims diagnostic")
        if timeout_overclaim:
            add("FAIL", "TYPED_CLAIM_GATE_TIMEOUT_OVERCLAIM", _rel(typed_path, artifact_pack), "{} timeout-as-method-failure claim(s) were not blocked".format(len(timeout_overclaim)), "rewrite timeout rows as execution budget/capability-boundary evidence")
        else:
            add("PASS", "TYPED_CLAIM_GATE_TIMEOUT_OVERCLAIM", _rel(typed_path, artifact_pack), "timeout/method-failure overclaims are blocked or absent", "keep timeouts as capability-boundary evidence")

        scope_missing_column = "evidence_scope_match" not in typed_rows[0]
        allowed_no_scope = [
            row for row in typed_rows
            if str(row.get("rule_status", "")).startswith("ALLOW")
            and normalize_text_value(row.get("evidence_scope_match")) in {"", "no_match", "unavailable"}
        ]
        scoped_cross_case_specific = [
            row for row in typed_rows
            if str(row.get("rule_status", "")).startswith("ALLOW")
            and normalize_text_value(row.get("evidence_scope_match")) == "cross_case_framework_evidence"
            and row.get("claim_type") in {
                "C_EXECUTION_COMPLETION",
                "C_EXECUTION_LIMITATION",
                "C_SCENE_ACTION_EVIDENCED",
                "C_DIAGNOSTIC_PROXY",
                "C_SCALABILITY_LIMITED",
                "C_REPOSITORY_CAPABILITY",
                "C_NATIVE_DRIVER_DISCOVERY",
            }
        ]
        if scope_missing_column:
            add("FAIL", "TYPED_CLAIM_GATE_SCOPE_MISMATCH", _rel(typed_path, artifact_pack), "typed claim report lacks evidence_scope_match column", "rerun typed-claim-gate report with scoped evidence filtering")
        elif allowed_no_scope or scoped_cross_case_specific:
            add(
                "FAIL",
                "TYPED_CLAIM_GATE_SCOPE_MISMATCH",
                _rel(typed_path, artifact_pack),
                "{} allowed no-scope claim(s), {} solver/case claim(s) using cross-case framework evidence".format(len(allowed_no_scope), len(scoped_cross_case_specific)),
                "require exact combo, exact case, or case-level evidence for solver/case-specific claims",
            )
        else:
            add("PASS", "TYPED_CLAIM_GATE_SCOPE_MISMATCH", _rel(typed_path, artifact_pack), "typed claim rows include compatible evidence scope boundaries", "keep evidence filtering by solver, case, and combo")

    if not typed_rows:
        add(
            "WARN",
            "TYPED_CLAIM_GATE_SCOPE_MISMATCH",
            _rel(typed_path, artifact_pack),
            "typed claim scope cannot be checked because typed claim rows are missing",
            "generate scoped typed claim gate reports before paper use",
        )

    validation_candidates = [
        artifact_pack / "claim_gate" / "typed_claim_gate_validation_findings.csv",
        public_release / "claim_gate" / "typed_claim_gate_validation_findings.csv",
    ]
    validation_json_candidates = [
        artifact_pack / "claim_gate" / "typed_claim_gate_validation_report.json",
        public_release / "claim_gate" / "typed_claim_gate_validation_report.json",
    ]
    validation_path = next((path for path in validation_candidates if path.exists()), validation_candidates[0])
    validation_rows = read_csv(validation_path)
    validation_json_exists = _has_any(validation_json_candidates)
    if typed_rows and not validation_json_exists:
        add(
            "FAIL",
            "TYPED_CLAIM_GATE_VALIDATION_SEMANTICS",
            _rel(validation_path, artifact_pack),
            "typed claim validation report is missing",
            "run `typed-claim-gate validate` after build and before paper-facing package/dashboard generation",
        )
    elif typed_rows:
        findings_by_claim = {}
        for row in validation_rows:
            findings_by_claim.setdefault(row.get("claim_id", ""), []).append(row)
        semantic_errors = []
        strict = os.environ.get("CAB_FRAMEWORK_STRICT") == "1"
        for row in typed_rows:
            claim_id = row.get("claim_id", "")
            status = row.get("rule_status", "")
            claim_type = row.get("claim_type", "")
            paper_use = normalize_text_value(claims_by_id.get(claim_id, {}).get("paper_use_level") or row.get("paper_use_level"))
            is_main = paper_use in {"main_text", "main_text_candidate"}
            severities = {finding.get("severity") for finding in findings_by_claim.get(claim_id, [])}
            if status == "BLOCK" and is_main and "FAIL" not in severities:
                semantic_errors.append("{} blocked main-text claim lacks FAIL".format(claim_id))
            if status == "BLOCK" and not is_main and "FAIL" in severities:
                semantic_errors.append("{} blocked non-main claim is incorrectly FAIL".format(claim_id))
            if status in {"REQUIRES_AUTHOR_DECISION", "REVIEW"} and is_main:
                if strict and "FAIL" not in severities:
                    semantic_errors.append("{} pending strict main claim lacks FAIL".format(claim_id))
                if not strict and not ({"WARN", "FAIL"} & severities):
                    semantic_errors.append("{} pending main claim lacks WARN/FAIL".format(claim_id))
            if status == "INSUFFICIENT_EVIDENCE" and is_main and "FAIL" not in severities:
                semantic_errors.append("{} insufficient main claim lacks FAIL".format(claim_id))
            if claim_type in {"C_PHYSICAL_CORRECTNESS", "C_STRICT_NONPENETRATION", "C_EXACT_FRICTION_VALIDATION", "C_AUTONOMOUS_VALIDATION", "C_GENERAL_SOLVER_RANKING"} and status != "BLOCK" and "FAIL" not in severities:
                semantic_errors.append("{} unsafe claim type not blocked and not failed".format(claim_id))
        if semantic_errors:
            add(
                "FAIL",
                "TYPED_CLAIM_GATE_VALIDATION_SEMANTICS",
                _rel(validation_path, artifact_pack),
                "; ".join(semantic_errors[:10]),
                "use Phase5 validation semantics: blocked main-text fails; blocked not-used/supplementary claims are safe when rewritten",
            )
        else:
            add(
                "PASS",
                "TYPED_CLAIM_GATE_VALIDATION_SEMANTICS",
                _rel(validation_path, artifact_pack),
                "typed claim validation follows Phase5 paper-use semantics",
                "keep validation report synchronized with typed claim gate output",
            )
    else:
        add(
            "WARN",
            "TYPED_CLAIM_GATE_VALIDATION_SEMANTICS",
            _rel(validation_path, artifact_pack),
            "typed claim validation semantics cannot be checked because typed claim rows are missing",
            "generate typed claim gate validation before paper use",
        )

    run_card_paths = [
        artifact_pack / "run_cards" / "run_card_summary.csv",
        public_release / "run_cards" / "run_card_summary.csv",
    ]
    run_card_path, run_card_rows = _first_existing_csv(run_card_paths)
    if not run_card_rows:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "RUN_CARD_MISSING",
            _rel(run_card_path, artifact_pack),
            "run-card summary is missing{}".format(" for execute-mode artifact pack" if contract_mode == "execute" else ""),
            "run `python -m clothbenchagent run-card build --run-dir <run_dir>` before building the artifact package",
        )
    else:
        add("PASS", "RUN_CARD_MISSING", _rel(run_card_path, artifact_pack), "{} run-card row(s) found".format(len(run_card_rows)), "include run cards in artifact pack and public release")
        unsafe_rows = []
        for row in run_card_rows:
            decision = normalize_text_value(row.get("paper_use_decision"))
            if decision == "main_text_candidate":
                unsafe = (
                    normalize_text_value(row.get("scene_action_status")) not in {"pass_scene_action", "pass"}
                    or normalize_text_value(row.get("typed_claim_gate_status")) != "pass"
                    or normalize_text_value(row.get("human_review_status")) not in {"accepted", "accepted with wording revision"}
                    or normalize_text_value(row.get("public_safe")) == "no"
                )
                if unsafe:
                    unsafe_rows.append(row)
        if unsafe_rows:
            add(
                "FAIL",
                "RUN_CARD_UNSAFE_PAPER_USE",
                _rel(run_card_path, artifact_pack),
                "{} run-card row(s) mark main_text_candidate without safe supporting status".format(len(unsafe_rows)),
                "downgrade unsafe rows to supplementary, limitation, mapping-failure, or requires-author-decision evidence",
            )
        else:
            add("PASS", "RUN_CARD_UNSAFE_PAPER_USE", _rel(run_card_path, artifact_pack), "run-card paper-use decisions respect evidence status", "keep paper-use status conservative")
    run_card_hits = _scan_dirs_for_local_paths(artifact_pack, ["run_cards", "public_release/run_cards"])
    if run_card_hits:
        add("FAIL", "RUN_CARD_LOCAL_PATH_LEAKAGE", "run_cards", _format_hits(run_card_hits, artifact_pack), "sanitize run-card JSON/Markdown/HTML/CSV before public release")
    else:
        add("PASS", "RUN_CARD_LOCAL_PATH_LEAKAGE", "run_cards", "no local path tokens detected in run-card outputs", "keep run cards relative-path only")

    dashboard_required = [
        artifact_pack / "dashboard" / "index.html",
        artifact_pack / "dashboard" / "dashboard_summary.json",
        artifact_pack / "dashboard" / "solver_case_matrix.csv",
        artifact_pack / "dashboard" / "evidence_coverage_matrix.csv",
        artifact_pack / "dashboard" / "claim_risk_summary.csv",
        artifact_pack / "dashboard" / "paper_use_decision_matrix.csv",
        artifact_pack / "dashboard" / "physics_metric_matrix.csv",
        artifact_pack / "dashboard" / "reference_replay_matrix.csv",
        artifact_pack / "dashboard" / "ablation_summary_matrix.csv",
        artifact_pack / "dashboard" / "framework_comparison_matrix.csv",
        artifact_pack / "dashboard" / "dashboard_manifest.csv",
    ]
    missing_dashboard = [path for path in dashboard_required if not path.exists()]
    if missing_dashboard:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "DASHBOARD_MISSING",
            "dashboard",
            "missing: " + "; ".join(_rel(path, artifact_pack) for path in missing_dashboard[:10]),
            "run `python -m clothbenchagent dashboard build --artifact-pack <artifact_pack>` after artifact-pack build",
        )
    else:
        add("PASS", "DASHBOARD_MISSING", "dashboard", "dashboard index, summary, matrices, and manifest are present", "publish dashboard as offline artifact explorer")
    dashboard_hits = _scan_dirs_for_local_paths(artifact_pack, ["dashboard", "public_release/dashboard"])
    if dashboard_hits:
        add("FAIL", "DASHBOARD_LOCAL_PATH_LEAKAGE", "dashboard", _format_hits(dashboard_hits, artifact_pack), "sanitize dashboard HTML/CSV/JSON before public release")
    else:
        add("PASS", "DASHBOARD_LOCAL_PATH_LEAKAGE", "dashboard", "no local path tokens detected in dashboard outputs", "keep dashboard path-sanitized")
    matrix_paths = [
        artifact_pack / "dashboard" / "solver_case_matrix.csv",
        artifact_pack / "dashboard" / "evidence_coverage_matrix.csv",
        artifact_pack / "dashboard" / "claim_risk_summary.csv",
        artifact_pack / "dashboard" / "paper_use_decision_matrix.csv",
        artifact_pack / "dashboard" / "physics_metric_matrix.csv",
        artifact_pack / "dashboard" / "reference_replay_matrix.csv",
        artifact_pack / "dashboard" / "ablation_summary_matrix.csv",
        artifact_pack / "dashboard" / "framework_comparison_matrix.csv",
    ]
    missing_or_empty_matrices = [path for path in matrix_paths if not path.exists() or (path.name != "claim_risk_summary.csv" and not read_csv(path))]
    if missing_or_empty_matrices:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "DASHBOARD_MISSING_STATUS_MATRICES",
            "dashboard",
            "missing or empty: " + "; ".join(_rel(path, artifact_pack) for path in missing_or_empty_matrices),
            "rebuild dashboard with solver/case, evidence-coverage, claim-risk, and paper-use matrices",
        )
    else:
        add("PASS", "DASHBOARD_MISSING_STATUS_MATRICES", "dashboard", "dashboard status matrices are present", "keep matrices synchronized with run cards")

    strict_eval = os.environ.get("CAB_FRAMEWORK_STRICT") == "1"
    evaluation_roots = [artifact_pack / "evaluation", public_release / "evaluation"]
    evaluation_root = next((path for path in evaluation_roots if path.exists()), evaluation_roots[0])
    task_suite_path = evaluation_root / "construction_task_suite.csv"
    protocols_path = evaluation_root / "construction_method_protocols.csv"
    registry_path = evaluation_root / "construction_run_registry.csv"
    score_path = evaluation_root / "construction_quality_score.csv"
    taxonomy_path = evaluation_root / "construction_error_taxonomy.csv"
    framework_table = evaluation_root / "paper_tables" / "table_framework_level_comparison.csv"
    ablation_table = evaluation_root / "paper_tables" / "table_ablation_study.csv"
    taxonomy_table = evaluation_root / "paper_tables" / "table_construction_error_taxonomy.csv"
    if not task_suite_path.exists() or not protocols_path.exists():
        add(
            "FAIL" if strict_eval else "WARN",
            "EVALUATION_SUITE_MISSING",
            _rel(evaluation_root, artifact_pack),
            "evaluation task suite or method protocols are missing",
            "run `python -m clothbenchagent evaluation init-suite --output <evaluation_root>` before final paper evaluation",
        )
    else:
        add("PASS", "EVALUATION_SUITE_MISSING", _rel(evaluation_root, artifact_pack), "evaluation task suite and method protocols are present", "keep task/protocol rows separate from measured results")
    registry_rows = read_csv(registry_path)
    if registry_path.exists() and registry_rows:
        add("PASS", "EVALUATION_REGISTRY_EMPTY", _rel(registry_path, artifact_pack), "{} evaluation registry row(s) found".format(len(registry_rows)), "keep evidence_basis explicit for every row")
    else:
        add(
            "FAIL" if strict_eval and evaluation_root.exists() else "WARN",
            "EVALUATION_REGISTRY_EMPTY",
            _rel(registry_path, artifact_pack),
            "evaluation registry is missing or empty",
            "register measured, synthetic, manual, not-run, or unavailable evaluation rows explicitly",
        )
    if score_path.exists() and read_csv(score_path):
        add("PASS", "EVALUATION_SCORE_MISSING", _rel(score_path, artifact_pack), "construction quality score table is present", "use scores for construction quality only")
    else:
        add(
            "FAIL" if strict_eval and evaluation_root.exists() else "WARN",
            "EVALUATION_SCORE_MISSING",
            _rel(score_path, artifact_pack),
            "construction quality score table is missing or empty",
            "run `python -m clothbenchagent evaluation score --evaluation-root <evaluation_root>`",
        )
    eval_hits = []
    for path in [
        evaluation_root / "construction_quality_score.csv",
        evaluation_root / "construction_error_taxonomy.csv",
        evaluation_root / "evaluation_report.md",
    ]:
        if path.exists():
            for phrase in find_text_hits(read_text(path, ""), LOCAL_PATH_TOKENS):
                eval_hits.append((path, phrase))
    for relative in ["evaluation/paper_tables", "public_release/evaluation"]:
        candidate = artifact_pack / relative
        if candidate.exists():
            eval_hits.extend(scan_tree_for_phrases(candidate, LOCAL_PATH_TOKENS, suffixes={".md", ".csv", ".json", ".txt", ".html"}))
    if eval_hits:
        add("FAIL", "EVALUATION_SCORE_LOCAL_PATH_LEAKAGE", "evaluation", _format_hits(eval_hits, artifact_pack), "sanitize evaluation outputs before public release")
    else:
        add("PASS", "EVALUATION_SCORE_LOCAL_PATH_LEAKAGE", "evaluation", "no local path tokens detected in evaluation outputs", "keep evaluation outputs source-label based")

    truth_roots = [artifact_pack / "evaluation_truth", public_release / "evaluation_truth"]
    truth_root = next((path for path in truth_roots if path.exists()), truth_roots[0])
    if truth_root.exists():
        add("PASS", "EVALUATION_TRUTH_MISSING", _rel(truth_root, artifact_pack), "evaluation truth directory is present", "keep truth source inventory synchronized with telemetry")
    else:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "EVALUATION_TRUTH_MISSING",
            "evaluation_truth",
            "evaluation truth directory is missing",
            "run `python -m clothbenchagent evaluation-truth build --artifact-pack <artifact_pack>`",
        )
    physics_path = truth_root / "physics_metrics.csv"
    if not physics_path.exists():
        physics_path = artifact_pack / "paper_tables" / "table_physics_metrics_paper_safe.csv"
    physics_rows = read_csv(physics_path)
    if physics_rows:
        add("PASS", "PHYSICS_METRICS_MISSING", _rel(physics_path, artifact_pack), "{} physics metric row(s) found".format(len(physics_rows)), "interpret metrics as diagnostic, not physical correctness")
        measured = len([row for row in physics_rows if normalize_text_value(row.get("metric_status")) == "measured"])
        coverage = measured / float(len(physics_rows))
        if coverage < 0.25:
            add(
                "WARN",
                "PHYSICS_METRIC_COVERAGE_LOW",
                _rel(physics_path, artifact_pack),
                "measured physics metric coverage is {:.3f}".format(coverage),
                "report missing fields as unavailable and avoid metric overclaiming",
            )
        else:
            add("PASS", "PHYSICS_METRIC_COVERAGE_LOW", _rel(physics_path, artifact_pack), "measured physics metric coverage is {:.3f}".format(coverage), "keep evidence artifacts traceable")
    else:
        add(
            "FAIL" if contract_mode == "execute" else "WARN",
            "PHYSICS_METRICS_MISSING",
            _rel(physics_path, artifact_pack),
            "physics metrics table is missing or empty",
            "build evaluation truth so unavailable metric rows are explicit",
        )
    replay_path = truth_root / "reference_replay_manifest.csv"
    if not replay_path.exists():
        replay_path = artifact_pack / "paper_tables" / "table_reference_replay_paper_safe.csv"
    replay_rows = read_csv(replay_path)
    if replay_rows:
        executed_count = len([row for row in replay_rows if normalize_text_value(row.get("reference_execution_attempted")) == "yes"])
        eligible_count = len([row for row in replay_rows if normalize_text_value(row.get("comparison_eligible")) == "yes"])
        dry_available_count = len([
            row for row in replay_rows
            if normalize_text_value(row.get("availability_status")) == "available"
            and normalize_text_value(row.get("reference_execution_attempted")) != "yes"
        ])
        add(
            "PASS",
            "REFERENCE_REPLAY_STATUS_MISSING",
            _rel(replay_path, artifact_pack),
            "reference replay row(s) found; dry_available={}, executed={}, comparison_eligible={}".format(dry_available_count, executed_count, eligible_count),
            "keep dry-run availability, command execution, and comparison eligibility explicit",
        )
        unavailable = [
            row for row in replay_rows
            if normalize_text_value(row.get("availability_status")) in {"unavailable", "manual_setup_required"}
        ]
        if unavailable:
            add(
                "WARN",
                "REFERENCE_REPLAY_UNAVAILABLE",
                _rel(replay_path, artifact_pack),
                "{} reference replay row(s) are unavailable or require manual setup".format(len(unavailable)),
                "state that reference comparison is unavailable unless a registered reference trajectory exists",
            )
        else:
            add("PASS", "REFERENCE_REPLAY_UNAVAILABLE", _rel(replay_path, artifact_pack), "reference replay is available", "do not treat replay availability as physical correctness")
    else:
        add(
            "WARN",
            "REFERENCE_REPLAY_STATUS_MISSING",
            _rel(replay_path, artifact_pack),
            "reference replay status table is missing",
            "build evaluation truth and record unavailable reference rows explicitly",
        )
    comparison_path = truth_root / "trajectory_comparison.csv"
    if not comparison_path.exists():
        comparison_path = artifact_pack / "paper_tables" / "table_trajectory_comparison_paper_safe.csv"
    comparison_rows = read_csv(comparison_path)
    if comparison_rows:
        add("PASS", "TRAJECTORY_COMPARISON_MISSING", _rel(comparison_path, artifact_pack), "trajectory comparison rows are present", "treat missing reference comparison as unavailable, not failed physics")
    else:
        add(
            "WARN",
            "TRAJECTORY_COMPARISON_MISSING",
            _rel(comparison_path, artifact_pack),
            "trajectory comparison table is missing or empty",
            "build evaluation truth to record comparison availability",
        )
    eval_report_path = evaluation_root / "evaluation_report.md"
    if eval_report_path.exists():
        add("PASS", "EVALUATION_REPORT_MISSING", _rel(eval_report_path, artifact_pack), "evaluation report is present", "keep report wording bounded to construction quality")
    else:
        add(
            "WARN",
            "EVALUATION_REPORT_MISSING",
            _rel(eval_report_path, artifact_pack),
            "evaluation report is missing",
            "run `python -m clothbenchagent evaluation report --artifact-pack <artifact_pack>`",
        )
    framework_candidates = [
        evaluation_root / "framework_level_comparison.csv",
        evaluation_root / "paper_tables" / "table_framework_level_comparison.csv",
        artifact_pack / "paper_tables" / "table_framework_level_comparison.csv",
    ]
    framework_existing = next((path for path in framework_candidates if path.exists() and read_csv(path)), framework_candidates[0])
    if framework_existing.exists() and read_csv(framework_existing):
        add("PASS", "FRAMEWORK_COMPARISON_MISSING", _rel(framework_existing, artifact_pack), "framework comparison rows are present", "protocol-only baselines must remain marked as protocol-only")
    else:
        add(
            "WARN",
            "FRAMEWORK_COMPARISON_MISSING",
            _rel(framework_existing, artifact_pack),
            "framework comparison table is missing or empty",
            "write framework comparison rows without fabricating measured baseline data",
        )
    ablation_candidates = [
        evaluation_root / "ablation_results.csv",
        evaluation_root / "paper_tables" / "table_phase7_factorial_ablation.csv",
        evaluation_root / "paper_tables" / "table_ablation_study.csv",
    ]
    ablation_results = list(evaluation_root.rglob("ablation_results.csv")) if evaluation_root.exists() else []
    ablation_existing = next((path for path in ablation_candidates if path.exists() and read_csv(path)), ablation_candidates[0])
    if ablation_existing.exists() and read_csv(ablation_existing):
        add("PASS", "ABLATION_STUDY_MISSING", _rel(ablation_existing, artifact_pack), "ablation rows are present", "describe ablation as construction-quality evidence")
    else:
        add(
            "WARN",
            "ABLATION_STUDY_MISSING",
            _rel(ablation_existing, artifact_pack),
            "ablation rows are missing",
            "run Phase7 factorial ablation on the artifact pack",
        )
    ablation_rows = []
    for path in ablation_candidates + ablation_results:
        for row in read_csv(path):
            current = dict(row)
            current["_source"] = _rel(path, artifact_pack)
            ablation_rows.append(current)
    ablation_overclaims = []
    ablation_missing_boundary = []
    ablation_mode_conflicts = []
    for row in ablation_rows:
        text = " ".join(str(value) for key, value in row.items() if not key.startswith("_"))
        hits = find_non_negated_hits(
            text,
            ["outperforms", "speedup", "statistically significant", "solver ranking", "physical correctness", "controlled user study"],
        )
        for hit in hits:
            ablation_overclaims.append("{} -> {}".format(row.get("_source", "ablation"), hit))
        boundary = normalize_text_value(row.get("interpretation_boundary"))
        if boundary in {"", "unavailable", "missing", "not recorded"}:
            ablation_missing_boundary.append(row.get("ablation_id", "unavailable"))
        if normalize_text_value(row.get("ablation_mode")) == "counterfactual_scoring" and normalize_text_value(row.get("measured_reexecution")) == "yes":
            ablation_mode_conflicts.append(row.get("ablation_id", "unavailable"))
    if ablation_overclaims:
        add(
            "FAIL",
            "EVALUATION_ABLATION_BOUNDARY",
            "evaluation/ablation_results.csv",
            "overclaim wording: " + "; ".join(ablation_overclaims[:10]),
            "describe ablations as construction-quality counterfactuals unless measured reruns are explicitly registered",
        )
    elif ablation_mode_conflicts:
        add(
            "FAIL",
            "EVALUATION_ABLATION_BOUNDARY",
            "evaluation/ablation_results.csv",
            "counterfactual rows marked measured_reexecution=yes: " + "; ".join(ablation_mode_conflicts[:10]),
            "set measured_reexecution=no for counterfactual scoring rows",
        )
    elif ablation_missing_boundary:
        add(
            "FAIL" if strict_eval else "WARN",
            "EVALUATION_ABLATION_BOUNDARY",
            "evaluation/ablation_results.csv",
            "rows missing interpretation_boundary: " + "; ".join(ablation_missing_boundary[:10]),
            "add explicit interpretation boundaries for every ablation row",
        )
    elif ablation_rows:
        add(
            "PASS",
            "EVALUATION_ABLATION_BOUNDARY",
            "evaluation/ablation_results.csv",
            "ablation rows include boundary fields and no overclaim wording",
            "keep counterfactual rows separate from measured reruns",
        )
    else:
        add(
            "WARN",
            "EVALUATION_ABLATION_BOUNDARY",
            "evaluation/ablation_results.csv",
            "no ablation rows available for boundary check",
            "generate ablation rows before paper-facing evaluation",
        )
    evaluation_leaks = []
    for relative in ["evaluation", "evaluation_truth", "public_release/evaluation", "public_release/evaluation_truth"]:
        candidate = artifact_pack / relative
        if candidate.exists():
            evaluation_leaks.extend(scan_tree_for_phrases(candidate, LOCAL_PATH_TOKENS, suffixes={".md", ".csv", ".json", ".txt", ".html"}))
    if evaluation_leaks:
        add("FAIL", "EVALUATION_LOCAL_PATH_LEAKAGE", "evaluation/evaluation_truth", _format_hits(evaluation_leaks, artifact_pack), "sanitize evaluation truth and report outputs before public release")
    else:
        add("PASS", "EVALUATION_LOCAL_PATH_LEAKAGE", "evaluation/evaluation_truth", "no local path tokens detected in Phase7 evaluation outputs", "keep public copies sanitized")
    baseline_hits = []
    baseline_root = evaluation_root / "baselines"
    if baseline_root.exists():
        for path in sorted(baseline_root.rglob("*")):
            if path.is_file() and path.suffix.lower() in {".md", ".csv", ".txt"}:
                text = read_text(path, "")
                for phrase in find_non_negated_hits(text, ["speedup", "outperforms", "statistically significant", "proves physical correctness", "validates physical correctness"]):
                    baseline_hits.append((path, phrase))
    if baseline_hits:
        add("FAIL", "EVALUATION_BASELINE_OVERCLAIM", _rel(baseline_root, artifact_pack), _format_hits(baseline_hits, artifact_pack), "baseline protocol must not claim success, speedup, or physical correctness without measured evidence")
    else:
        add("PASS", "EVALUATION_BASELINE_OVERCLAIM", _rel(baseline_root, artifact_pack), "no baseline overclaim wording detected", "keep baselines as protocols unless measured outputs exist")
    if (ablation_table.exists() and read_csv(ablation_table)) or any(read_csv(path) for path in ablation_results):
        add("PASS", "EVALUATION_ABLATION_MISSING", _rel(ablation_table, artifact_pack), "ablation table or ablation results are present", "use ablations as construction-evidence sensitivity, not solver ranking")
    else:
        add(
            "FAIL" if strict_eval else "WARN",
            "EVALUATION_ABLATION_MISSING",
            _rel(ablation_table, artifact_pack),
            "ablation study table/results are missing",
            "run evaluation ablation and aggregate before final framework evaluation",
        )
    synthetic_misuse = []
    for path in [score_path, framework_table, evaluation_root / "paper_tables" / "table_evaluation_task_suite.csv"]:
        for row in read_csv(path):
            if normalize_text_value(row.get("evidence_basis")) == "synthetic_fixture" and normalize_text_value(row.get("paper_use_decision")) == "main_text_candidate":
                synthetic_misuse.append(_rel(path, artifact_pack))
    if synthetic_misuse:
        add("FAIL", "EVALUATION_SYNTHETIC_MISUSED_AS_REAL", "evaluation", "; ".join(sorted(set(synthetic_misuse))), "synthetic fixtures may support method validation only, not real solver main-text evidence")
    else:
        add("PASS", "EVALUATION_SYNTHETIC_MISUSED_AS_REAL", "evaluation", "no synthetic fixture row is marked as main-text real-run evidence", "keep synthetic fixtures separate from measured runs")
    missing_eval_tables = [
        path for path in [framework_table, ablation_table, taxonomy_table]
        if not path.exists()
    ]
    if missing_eval_tables:
        add(
            "FAIL" if strict_eval else "WARN",
            "EVALUATION_PAPER_TABLES_MISSING",
            "evaluation/paper_tables",
            "missing: " + "; ".join(_rel(path, artifact_pack) for path in missing_eval_tables),
            "run `python -m clothbenchagent evaluation aggregate --evaluation-root <evaluation_root>`",
        )
    else:
        add("PASS", "EVALUATION_PAPER_TABLES_MISSING", "evaluation/paper_tables", "framework comparison, ablation, and taxonomy paper tables are present", "keep evidence_basis explicit in paper-facing tables")

    task_specs = _find_public_task_specs(artifact_pack)
    if task_specs:
        add("PASS", "public task specs", "task_specs", "{} public task spec file(s) found".format(len(task_specs)), "keep task specs paper-safe")
    else:
        add("FAIL", "public task specs", "task_specs", "no public task spec YAML files found", "generate one paper-safe task spec per case")

    sample_csvs = _find_sample_csvs(artifact_pack)
    if sample_csvs:
        add("PASS", "representative telemetry samples", "normalized_telemetry", "{} representative sample CSV file(s) found".format(len(sample_csvs)), "mark samples clearly when full telemetry is not redistributed")
    else:
        add("FAIL", "representative telemetry samples", "normalized_telemetry", "no representative telemetry sample CSV file found", "generate *_sample.csv files for public release")

    postprocess_paths = _public_or_root(artifact_pack, Path("postprocess_scripts") / "README_postprocess_scripts.md")
    if _has_any(postprocess_paths):
        add("PASS", "post-processing recipe", "postprocess_scripts", "post-processing recipe is present", "keep recipe bounded to non-physical post-processing")
    else:
        add("FAIL", "post-processing recipe", "postprocess_scripts", "README_postprocess_scripts.md is missing", "include a post-processing recipe or placeholder README")

    public_manifest_paths = [
        artifact_pack / "public_release" / "manifest_public.csv",
        artifact_pack / "manifest_public.csv",
    ]
    if _has_any(public_manifest_paths):
        add("PASS", "public manifest", "public_release/manifest_public.csv", "public manifest is present", "verify manifest before distribution")
    else:
        add("FAIL", "public manifest", "public_release/manifest_public.csv", "public manifest is missing", "generate public_release/manifest_public.csv")

    extended_required = [
        artifact_pack / "capability_discovery" / "solver_capability_matrix.csv",
        artifact_pack / "scene_mapping" / "scene_mapping_confidence.csv",
        artifact_pack / "preflight" / "preflight_check_report.md",
        artifact_pack / "execution_provenance" / "run_manifest.csv",
        artifact_pack / "execution_provenance" / "execution_provenance.json",
        artifact_pack / "claim_gate" / "claim_gate_report.md",
        artifact_pack / "claim_gate" / "claim_gate_summary.csv",
        artifact_pack / "execution_limited" / "execution_limited_manifest.csv",
        artifact_pack / "execution_limited" / "execution_limited_summary.csv",
    ]
    missing_extended = [path for path in extended_required if not path.exists()]
    if missing_extended:
        add(
            "FAIL",
            "extended execution gates",
            "capability/scene/preflight/provenance/claim_gate/execution_limited",
            "missing: " + "; ".join(_rel(path, artifact_pack) for path in missing_extended),
            "generate the extended execution-mode audit artifacts",
        )
    else:
        add(
            "PASS",
            "extended execution gates",
            "capability/scene/preflight/provenance/claim_gate/execution_limited",
            "capability, scene mapping, preflight, provenance, claim-gate, and execution-limited artifacts are present",
            "keep these artifacts synchronized with execution logs",
        )

    understanding_manifest = artifact_pack / "agent_understanding" / "agent_understanding_manifest.csv"
    understanding_rows = read_csv(understanding_manifest)
    if not understanding_rows:
        add(
            "WARN",
            "agent source understanding artifacts",
            "agent_understanding/agent_understanding_manifest.csv",
            "agent source-understanding manifest is missing",
            "require native-driver discovery, source-code capability extraction, probe, and repair artifacts before final execution claims",
        )
    else:
        missing_understanding = [
            "{}:{}".format(row.get("case_slug", "case"), row.get("artifact", "artifact"))
            for row in understanding_rows
            if normalize_text_value(row.get("status")) != "available"
        ]
        if missing_understanding:
            add(
                "WARN",
                "agent source understanding artifacts",
                "agent_understanding/agent_understanding_manifest.csv",
                "missing or unavailable: " + "; ".join(missing_understanding[:20]),
                "complete native-driver discovery, source-code capability extraction, probe, and bounded repair artifacts",
            )
        else:
            add(
                "PASS",
                "agent source understanding artifacts",
                "agent_understanding/agent_understanding_manifest.csv",
                "native-driver discovery, source-code capability, probe, and repair artifacts are available",
                "keep code-understanding evidence aligned with scene adapter claims",
            )

    supervisor_summary = artifact_pack / "execution_supervision" / "execution_supervisor_summary.csv"
    supervisor_rows = read_csv(supervisor_summary)
    if not supervisor_rows:
        add(
            "WARN",
            "execution supervisor",
            "execution_supervision/execution_supervisor_summary.csv",
            "execution supervisor summary is missing",
            "run supervise-execution after scene-integrity and before review-assist for execution-mode cases",
        )
    else:
        limited_rows = [
            row
            for row in supervisor_rows
            if normalize_text_value(row.get("execution_limited_status")) not in {"not_limited", "completed", "success"}
        ]
        if limited_rows:
            add(
                "WARN",
                "execution supervisor",
                "execution_supervision/execution_supervisor_summary.csv",
                "{} execution-limited or failed row(s) are recorded".format(len(limited_rows)),
                "use limited rows as failure or timeout evidence, not as main physical-scene evidence",
            )
        else:
            add(
                "PASS",
                "execution supervisor",
                "execution_supervision/execution_supervisor_summary.csv",
                "execution supervisor summary is present and no limited row is recorded",
                "keep supervision aligned with scene-integrity and telemetry files",
            )

    visual_path, visual_rows = _visual_evidence_rows(artifact_pack)
    if not visual_rows:
        add("WARN", "visual evidence planned wording", _rel(visual_path, artifact_pack), "visual-evidence index is missing", "run figure-index or build a visual-evidence table before final submission")
    else:
        unsafe_planned = []
        for row in visual_rows:
            status = normalize_text_value(row.get("current_status") or row.get("status"))
            notes = normalize_text_value(row.get("notes"))
            if status == "planned" and not any(token in notes for token in ["planned", "not ready", "do not fabricate"]):
                unsafe_planned.append(row.get("figure_id", "unavailable"))
        if unsafe_planned:
            add("WARN", "visual evidence planned wording", _rel(visual_path, artifact_pack), "planned figures lack manuscript-safe wording: {}".format(", ".join(unsafe_planned)), "mark planned visuals explicitly and do not fabricate evidence")
        else:
            add("PASS", "visual evidence planned wording", _rel(visual_path, artifact_pack), "planned visual entries are manuscript-safe or no planned entries remain", "keep figures traceable to source artifacts")

    construction_paths = [
        paper_tables / "table_construction_mode_comparison.csv",
        public_release / "paper_tables" / "table_construction_mode_comparison.csv",
    ]
    construction_hits = []
    construction_columns_ok = False
    for path in construction_paths:
        if path.exists():
            rows = read_csv(path)
            if rows and "metric_safety_audit" in rows[0] and "claim_boundary_audit" in rows[0]:
                construction_columns_ok = True
            for phrase in find_text_hits(read_text(path, ""), CONSTRUCTION_OVERCLAIM_PHRASES):
                construction_hits.append((path, phrase))
    if construction_hits:
        add("FAIL", "construction comparison overclaim", "paper_tables/table_construction_mode_comparison.csv", _format_hits(construction_hits, artifact_pack), "frame comparison as construction capability only; do not claim user-study or speedup evidence")
    elif construction_columns_ok:
        add("PASS", "construction comparison overclaim", "paper_tables/table_construction_mode_comparison.csv", "construction comparison has v6 audit columns and no overclaim wording", "keep comparison non-competitive and non-speedup")
    else:
        add("WARN", "construction comparison overclaim", "paper_tables/table_construction_mode_comparison.csv", "construction comparison table is missing v6 audit columns", "include metric_safety_audit and claim_boundary_audit columns")

    physical_rows = _physical_logic_rows(artifact_pack)
    yes_rows = [row for row in physical_rows if normalize_text_value(row.get("physical_logic_modified")) == "yes"]
    ambiguous_rows = [
        row
        for row in physical_rows
        if normalize_text_value(row.get("physical_logic_modified")) in ("requires author verification", "unknown", "missing", "")
    ]
    if yes_rows:
        add("FAIL", "physical solver logic modified", "paper_tables/table_instrumentation_patch_summary.csv", "{} row(s) report physical_logic_modified=yes".format(len(yes_rows)), "exclude physical-logic modifications from ClothBenchAgent claims")
    elif ambiguous_rows:
        add("WARN", "physical solver logic modified", "paper_tables/table_instrumentation_patch_summary.csv", "{} row(s) still require author verification".format(len(ambiguous_rows)), "verify borderline instrumentation before submission")
    elif physical_rows:
        add("PASS", "physical solver logic modified", "paper_tables/table_instrumentation_patch_summary.csv", "no row reports physical solver logic modification", "preserve non-physical instrumentation evidence")
    else:
        add("WARN", "physical solver logic modified", "paper_tables/table_instrumentation_patch_summary.csv", "instrumentation patch summary is missing", "generate instrumentation patch summary")

    integrity_paths = [
        paper_tables / "table_scene_integrity_check.csv",
        public_release / "paper_tables" / "table_scene_integrity_check.csv",
    ]
    integrity_rows = []
    seen_integrity = set()
    for path in integrity_paths:
        if path.exists():
            for row in read_csv(path):
                key = (
                    row.get("case_slug"),
                    row.get("solver"),
                    row.get("combo_id"),
                    row.get("scene_integrity_status"),
                )
                if key in seen_integrity:
                    continue
                seen_integrity.add(key)
                integrity_rows.append(row)
    integrity_failures = [
        row for row in integrity_rows if normalize_text_value(row.get("scene_integrity_status")) == "fail_scene_integrity"
    ]
    if integrity_failures:
        add(
            "FAIL",
            "scene integrity gate",
            "paper_tables/table_scene_integrity_check.csv",
            "{} row(s) report FAIL_SCENE_INTEGRITY".format(len(integrity_failures)),
            "treat completed solver runs with failed scene integrity as not usable for main physical-scene claims",
        )
    elif integrity_rows:
        add(
            "PASS",
            "scene integrity gate",
            "paper_tables/table_scene_integrity_check.csv",
            "scene-integrity rows are present and no blocking failure is recorded",
            "keep author review for physical interpretation",
        )
    else:
        add(
            "WARN",
            "scene integrity gate",
            "paper_tables/table_scene_integrity_check.csv",
            "scene-integrity table is missing",
            "run scene-integrity before finalizing execution-mode results",
        )

    ensure_dir(paper_tables)
    write_csv(paper_tables / "table_quality_check_findings.csv", QUALITY_FIELDS, findings)

    failed = sum(1 for row in findings if row["status"] == "FAIL")
    warned = sum(1 for row in findings if row["status"] == "WARN")
    lines = [
        "# QUALITY_CHECK_REPORT",
        "",
        "## Summary",
        "- FAIL: {}".format(failed),
        "- WARN: {}".format(warned),
        "",
        "## Checks",
    ]
    for row in findings:
        lines.append("- [{}] {}: {} ({})".format(row["status"], row["check"], row["detail"], row["location"]))
    lines.extend(
        [
            "",
            "## Boundary note",
            "This report checks publication-facing artifact hygiene and claim safety. It does not certify physical correctness.",
        ]
    )
    write_text(artifact_pack / "QUALITY_CHECK_REPORT.md", "\n".join(lines) + "\n")
    return failed, warned, findings
