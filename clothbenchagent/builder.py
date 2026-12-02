from pathlib import Path
import json
import shutil
import textwrap

from .capability_graph.fields import (
    ADAPTER_CHECK_FIELDS,
    CAPABILITY_GRAPH_ARTIFACTS,
    GRAPH_SUMMARY_FIELDS,
    REQUIREMENT_COVERAGE_FIELDS,
    VALIDATION_FINDING_FIELDS,
)
from .review_status import AUTHOR_REVIEW_MATRIX_FIELDS, _review_matrix_rows
from .run_cards.fields import RUN_CARD_FIELDS, RUN_CARD_LINK_FIELDS
from .scene_verifier.fields import (
    REPAIR_POLICY_FIELDS,
    SCENE_ACTION_SCORE_FIELDS,
    SCENE_ACTION_SUMMARY_FIELDS,
)
from .typed_claim_gate.fields import (
    CLAIM_REWRITE_FIELDS,
    EVIDENCE_RULE_FIELDS,
    TYPED_CLAIM_REPORT_FIELDS,
)
from .templates import FORBIDDEN_PHYSICAL_MODIFICATIONS
from .utils import (
    LOCAL_PATH_TOKENS,
    completeness_score,
    copy_file,
    ensure_dir,
    is_unavailable,
    list_case_dirs,
    read_csv,
    read_json,
    read_text,
    safe_source_label,
    slugify,
    write_csv,
    write_text,
    write_yaml,
)


TELEMETRY_SAMPLE_COLUMNS = [
    "frame",
    "time",
    "step_time_ms",
    "status_flag",
    "success_flag",
    "nonlinear_iters",
    "linear_or_pcg_iters",
    "line_search_iters",
    "contact_proxy_count",
    "energy",
    "kinetic_energy",
    "geometry_proxy",
    "mesh_export_path",
    "notes",
]


def load_workspace(workspace: Path):
    project = read_json(workspace / "project.json")
    source_labels = read_csv(workspace / "source_labels.csv")
    raw_private = read_csv(workspace / "raw_data_inventory_private.csv")
    cases = []
    for case_dir in list_case_dirs(workspace):
        case_json = read_json(case_dir / "case.json")
        case = {
            "slug": case_dir.name,
            "dir": case_dir,
            "meta": case_json,
            "audit_report": read_text(case_dir / "audit_report.md", "# Audit Report\n\nunavailable\n"),
            "case_summary": read_text(case_dir / "case_summary.md", "# Case Summary\n\nunavailable\n"),
            "human_review": read_text(case_dir / "human_review.md", "# Human Review\n\nunavailable\n"),
            "work_log": read_json(case_dir / "work_log.json") if (case_dir / "work_log.json").exists() else {},
        }
        cases.append(case)
    return project, source_labels, raw_private, cases


def _sanitize_text(text):
    value = str(text or "")
    for token in LOCAL_PATH_TOKENS:
        value = value.replace(token, "private_source_label")
    return value


def _sanitize_row(row):
    safe = {}
    for key, value in row.items():
        if isinstance(value, str):
            safe[key] = _sanitize_text(value)
        else:
            safe[key] = value
    return safe


def _copy_text_sanitized(src: Path, dst: Path):
    write_text(dst, _sanitize_text(read_text(src, "")))


def _case_workspace(case):
    try:
        return case["dir"].parents[1]
    except Exception:
        return None


def _is_recorded(value):
    return not is_unavailable(value)


def _recorded_items(value):
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    return [str(item) for item in items if _is_recorded(item)]


def _merge_recorded_items(*values, limit=60):
    merged = []
    seen = set()
    for value in values:
        for item in _recorded_items(value):
            if item in seen:
                continue
            seen.add(item)
            merged.append(item)
            if len(merged) >= limit:
                return merged
    return merged


def _command_text(command):
    if isinstance(command, list):
        return " ".join(str(part) for part in command)
    return str(command or "")


def _csv_data_row_count(path: Path):
    if not path.exists():
        return "unavailable"
    with path.open("r", encoding="utf-8", errors="replace") as f:
        return max(sum(1 for _ in f) - 1, 0)


def _find_agent_run_manifest(case):
    workspace = _case_workspace(case)
    if workspace is None:
        return None, None
    root = workspace / "agent_runs"
    if not root.exists():
        return None, None

    slug = case["slug"]
    preferred = root / f"agent_{slug}" / "run_manifest.json"
    candidates = []
    if preferred.exists():
        candidates.append(preferred)
    candidates.extend(sorted(p for p in root.glob("*/run_manifest.json") if p != preferred))

    fallback = None
    for path in candidates:
        try:
            manifest = read_json(path)
        except Exception:
            continue
        if manifest.get("case_slug") == slug or path.parent.name in {slug, f"agent_{slug}"}:
            return path, manifest
        if fallback is None:
            fallback = (path, manifest)
    return fallback if fallback is not None else (None, None)


AGENT_UNDERSTANDING_ARTIFACTS = [
    "reference_driver_discovery_report.md",
    "reference_scene_candidates.csv",
    "selected_reference_driver.md",
    "solver_scene_capability_report.md",
    "solver_config_field_inventory.csv",
    "runner_parameter_inventory.csv",
    "scene_loader_capability_matrix.csv",
    "scene_adapter_design_rationale.md",
    "baseline_scene_adapter.json",
    "baseline_placement_report.csv",
    "position_relation_report.csv",
    "position_invariant_diff_report.csv",
    "controlled_parameter_diff_report.csv",
    "placement_repair_report.csv",
    "probe_execution_log_attempt_0.txt",
    "scene_integrity_attempt_0.csv",
    "scene_repair_summary.csv",
]


EXECUTION_LIMITED_ARTIFACTS = [
    "execution_limited_summary.csv",
]


def _agent_run_dir_for_case(case):
    manifest_path, _ = _find_agent_run_manifest(case)
    if manifest_path:
        return manifest_path.parent
    workspace = _case_workspace(case)
    if workspace is None:
        return None
    preferred = workspace / "agent_runs" / f"agent_{case['slug']}"
    if preferred.exists():
        return preferred
    root = workspace / "agent_runs"
    if not root.exists():
        return None
    candidates = sorted(path for path in root.iterdir() if path.is_dir())
    return candidates[0] if candidates else None


def _source_inspection_summary(run_dir: Path):
    path = run_dir / "source_inspection_log.md"
    if not path.exists():
        return []
    text = read_text(path, "")
    inspected = ["source_inspection_log.md"]
    for marker in [
        "README",
        "README.md",
        "INSTALL.md",
        "CMakeLists.txt",
        "apps/",
        "src/",
        "conf/",
        "meshes/",
        "materials/",
    ]:
        if marker in text:
            inspected.append(marker)
    return inspected


def _inventory_summary(run_dir: Path):
    rows = read_csv(run_dir / "generated_files_inventory.csv")
    if not rows:
        return [], []
    counts = {}
    important = []
    for row in rows:
        category = row.get("category", "unclassified") or "unclassified"
        counts[category] = counts.get(category, 0) + 1
        rel = row.get("relative_path", "")
        if rel and category != "solver_mesh_output" and len(important) < 40:
            important.append(rel)
    count_notes = [f"{key}: {counts[key]}" for key in sorted(counts)]
    return important, count_notes


def _enrich_work_log_from_agent_run(case, base_log):
    manifest_path, manifest = _find_agent_run_manifest(case)
    if not manifest:
        return base_log

    meta = case["meta"]
    slug = case["slug"]
    run_dir = manifest_path.parent
    build = manifest.get("build", {})
    runs = manifest.get("runs", [])
    finalizer = manifest.get("finalizer", {})
    environment = manifest.get("environment_summary", {})
    inventory_files, inventory_counts = _inventory_summary(run_dir)
    source_files = _source_inspection_summary(run_dir)

    commands = []
    if build.get("build_attempted"):
        build_status = build.get("build_status", "unavailable")
        executable = build.get("executable", "unavailable")
        commands.append(f"README-constrained build attempt: {build_status}; executable={executable}")
    for run in runs:
        command = _command_text(run.get("command"))
        if command:
            commands.append(command)
    if finalizer.get("command"):
        commands.append(str(finalizer.get("command")))

    completed_runs = [
        run for run in runs if str(run.get("returncode", "")).strip() == "0"
    ]
    issues = []
    if build and build.get("build_status") not in (None, "", "success"):
        issues.append(f"build_status={build.get('build_status')}")
    for run in runs:
        if str(run.get("returncode", "")).strip() != "0":
            issues.append(f"{run.get('run_id', 'run')} returncode={run.get('returncode', 'unavailable')}")
    if finalizer and finalizer.get("status") not in (None, "", "success"):
        issues.append(f"finalizer_status={finalizer.get('status')}")
    if not issues:
        issues.append("no blocking execution issues recorded in run_manifest.json")

    telemetry_path = run_dir / f"normalized_telemetry_{slug}.csv"
    if not telemetry_path.exists():
        telemetry_path = run_dir / "normalized_telemetry.csv"
    telemetry_rows = _csv_data_row_count(telemetry_path)

    physical_logic = manifest.get("physical_logic_modified", "unavailable")
    if is_unavailable(physical_logic):
        physical_logic = meta.get("execution_provenance", {}).get("physical_logic_modified", "unavailable")

    execution_summary = {
        "agent_run_manifest": str(manifest_path),
        "run_dir": str(run_dir),
        "mode": manifest.get("mode", meta.get("mode", "unavailable")),
        "solver": manifest.get("solver", meta.get("solver", "unavailable")),
        "agent_backend": manifest.get("agent_backend", "unavailable"),
        "build_attempted": build.get("build_attempted", "unavailable"),
        "build_status": build.get("build_status", "unavailable"),
        "executable": build.get("executable", "unavailable"),
        "run_count": len(runs),
        "completed_run_count": len(completed_runs),
        "telemetry_rows": telemetry_rows,
        "physical_logic_modified": physical_logic,
        "physical_correctness_validated": manifest.get("physical_correctness_validated", "no"),
        "finalizer_status": finalizer.get("status", "unavailable"),
        "artifact_pack_quality_fail": finalizer.get("artifact_pack_quality_fail", "unavailable"),
        "artifact_pack_quality_warn": finalizer.get("artifact_pack_quality_warn", "unavailable"),
    }

    if runs and len(completed_runs) == len(runs):
        final_status = "execution completed; requires final author confirmation"
    elif build.get("build_status") == "success":
        final_status = "partial execution recorded; requires author review"
    else:
        final_status = "manual setup or execution review required"

    default_actions = [
        "repository inspection",
        "README/build instruction parsing",
        "build artifact detection",
        "README-constrained build/configuration attempt",
        "solver-specific scene adapter generation",
        "preflight checking",
        "solver execution orchestration",
        "execution artifact collection",
        "telemetry normalization",
        "metric and claim audit",
        "benchmark-level artifact package generation",
        "human review checkpoint generation",
    ]
    warnings = [
        "Agent did not validate physical correctness autonomously.",
        "Agent did not modify physical solver logic in the benchmark-facing interpretation of this case.",
    ]
    if finalizer.get("remaining_warning"):
        warnings.append(str(finalizer.get("remaining_warning")))

    enriched = dict(base_log)
    enriched.update(
        {
            "task_id": base_log.get("task_id", meta.get("task_id", "case_" + slug)),
            "case_name": base_log.get("case_name", meta.get("case_name", slug)),
            "agent_actions": _merge_recorded_items(default_actions, base_log.get("agent_actions")),
            "files_inspected": _merge_recorded_items(source_files, base_log.get("files_inspected")),
            "files_created": _merge_recorded_items(inventory_files, base_log.get("files_created")),
            "scripts_generated": _merge_recorded_items(
                [p for p in inventory_files if p.endswith(".py") or p.endswith(".sh")],
                base_log.get("scripts_generated"),
            )
            or ["none recorded"],
            "commands_executed": _merge_recorded_items(commands, base_log.get("commands_executed")),
            "issues_detected": _merge_recorded_items(issues, base_log.get("issues_detected")),
            "warnings": _merge_recorded_items(warnings, base_log.get("warnings")),
            "human_review_items": _merge_recorded_items(
                base_log.get("human_review_items"),
                meta.get("human_review_checkpoints", []),
                [
                    "confirm scene mapping approximations",
                    "confirm final physical and metric interpretation",
                ],
            ),
            "final_status": final_status,
            "execution_summary": execution_summary,
            "generated_artifact_counts": inventory_counts,
            "notes": (
                "Merged from Agent run manifest and generated artifact inventory. "
                "This log is internal provenance and does not certify physical correctness."
            ),
        }
    )
    return enriched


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
    return coverage.get(aliases.get(field, field))


def build_framework_schema(out: Path):
    write_yaml(
        out / "framework_schema" / "task_spec_template.yaml",
        {
            "task_id": "",
            "case_name": "",
            "task_type": "",
            "mode": "instrumentation mode / execution mode / artifact-construction mode",
            "solver": "",
            "scene": "",
            "input_paths": [],
            "required_outputs": [],
            "allowed_actions": [],
            "forbidden_actions": [],
            "telemetry_requirements": [],
            "postprocess_requirements": [],
            "human_review_required": True,
            "success_criteria": [],
            "notes": "",
            "allowed_agent_actions": [],
            "forbidden_physical_modifications": FORBIDDEN_PHYSICAL_MODIFICATIONS,
            "required_telemetry": [],
            "required_benchmark_artifacts": [],
            "human_review_checkpoints": [],
        },
    )
    write_text(
        out / "framework_schema" / "telemetry_schema.yaml",
        textwrap.dedent(
            """
            frame: required_when_available
            time: required_when_available
            step_time_ms: required_when_available
            status_flag: required_when_available
            success_flag: case-level, optional at frame-level
            nonlinear_iters: optional, solver-specific
            linear_or_pcg_iters: optional, solver-specific
            line_search_iters: optional, solver-specific
            contact_proxy_count: optional, direct or offline-derived
            energy: optional
            kinetic_energy: preferred when available
            geometry_proxy: optional; must be marked diagnostic proxy when external
            mesh_export_path: optional
            notes: missing fields are permitted but must be declared in audit reports
            """
        ).strip()
        + "\n",
    )
    write_text(
        out / "framework_schema" / "human_review_checklist.md",
        textwrap.dedent(
            """
            # Human Review Checklist

            - Metric definition is physically meaningful.
            - Proxy quantities are not described as strict contact guarantees.
            - Runtime boundary is explicitly stated.
            - Solver comparison fairness is checked.
            - Success flag does not imply strict physical validity.
            - Figures and tables are traceable to source CSV or source data.
            - Agent-generated outputs are reviewed by a human researcher.
            - Physical conclusions are not made solely by the agent.
            """
        ).strip()
        + "\n",
    )
    write_text(
        out / "framework_schema" / "artifact_schema.md",
        textwrap.dedent(
            """
            # Artifact Schema

            ClothBenchAgent benchmark-level artifacts are organized into:

            - `framework_schema/`: workflow and telemetry templates
            - `task_specs/`: case-level task descriptions
            - `raw_data_index/`: source-label indexes and traceability records
            - `normalized_telemetry/`: normalized telemetry indexes or representative samples
            - `capability_discovery/`: solver capability matrix and supported-field records
            - `agent_understanding/`: native-driver discovery, source-code capability extraction, and bounded repair evidence
            - `execution_limited/`: timeout, failed-probe, manual-setup, and repair-failure status summaries
            - `scene_verification/`: probe-gated scene/action verification scores, summaries, and repair-boundary checks
            - `scene_mapping/`: canonical-to-solver scene mapping reports
            - `preflight/`: execution readiness checks before solver invocation
            - `execution_provenance/`: command, config, adapter, and output provenance records
            - `claim_gate/`: claim-to-evidence acceptance gates
            - `audit_reports/`: metric-safety and claim-boundary audit notes
            - `paper_tables/`: manuscript-facing summary tables
            - `figures_source/`: workflow diagrams and figure-source descriptors
            - `human_review/`: human verification records

            These are benchmark-level artifacts generated through the ClothBenchAgent workflow from solver repositories, agent-instrumented outputs, and case-study execution artifacts.
            """
        ).strip()
        + "\n",
    )
    write_text(
        out / "framework_schema" / "agent_work_log_schema.json",
        json.dumps(
            {
                "task_id": "",
                "case_name": "",
                "agent_actions": [],
                "files_inspected": [],
                "files_created": [],
                "scripts_generated": [],
                "commands_executed": [],
                "issues_detected": [],
                "warnings": [],
                "human_review_items": [],
                "final_status": "",
                "notes": "",
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
    )


def build_readmes(out: Path, project: dict):
    title = project.get("paper_title", "Human-in-the-Loop Agentic Benchmark Construction for Frictional Cloth Simulation")
    write_text(
        out / "README.md",
        textwrap.dedent(
            f"""
            # {out.name}

            This package records benchmark-level artifacts generated through the ClothBenchAgent workflow from solver repositories, agent-instrumented outputs, and case-study execution artifacts.

            It supports the paper:

            **{title}**

            This package does not claim that the agent independently validates physical correctness. The agent constructs, organizes, and audits benchmark artifacts under a human-specified protocol. Final metric definitions and physical interpretations remain under human review.

            The reported case-study tables should be interpreted as benchmark-level artifacts generated by the workflow, not as agent-certified physical correctness.
            """
        ).strip()
        + "\n",
    )
    claim_lines = []
    for row in project.get("claim_to_evidence_mapping", []):
        claim_lines.append(
            "- {}: {}".format(
                str(row.get("paper_claim", "unavailable")).rstrip("."),
                row.get("supporting_artifacts", "unavailable"),
            )
        )
    if not claim_lines:
        claim_lines.append("- unavailable: claim-to-evidence mapping not recorded")
    readme_paper_lines = [
        "# README_paper_use",
        "",
        "This package supports a manuscript about a Simulation-Agent Interface, not a fully autonomous simulator.",
        "",
        "The main contribution is an interface/protocol/artifact-audit framework for cloth benchmark construction.",
        "",
        "## Chapter 3 = Simulation-Agent Interface",
        "Use framework schemas, workflow diagrams, task specs, construction-mode comparison, and instrumentation summary tables.",
        "",
        "## Chapter 4 = Cloth Benchmark Case Suite",
        "Use case summaries, audit reports, action-trace examples, visual-evidence tables, and case-specific task specs.",
        "",
        "## Chapter 5 = Evaluation",
        "Use artifact-completeness, telemetry-coverage, semantic-audit, claim-to-evidence, instrumentation-patch, human-review status, and evaluation-harness tables.",
        "",
        "## Chapter 6 = Discussion and Limitations",
        "Use overall audit, failure-modes tables, author-confirmation tables, and limitation statements.",
        "",
        "## Claim support",
    ]
    readme_paper_lines.extend(claim_lines)
    readme_paper_lines.extend(
        [
            "",
            "## Public-release ready files",
            "- `public_release/framework_schema/`",
            "- `public_release/task_specs/`",
            "- `public_release/capability_discovery/`",
            "- `public_release/scene_mapping/`",
            "- `public_release/preflight/`",
            "- `public_release/claim_gate/`",
            "- `public_release/execution_limited/`",
            "- `public_release/normalized_telemetry/`",
            "- `public_release/postprocess_scripts/`",
            "- `public_release/paper_tables/`",
            "- `public_release/figures_source/`",
            "- `public_release/run_cards/`",
            "- `public_release/dashboard/`",
            "- `public_release/evaluation/`",
            "- `public_release/evaluation_truth/`",
            "- `public_release/manifest_public.csv`",
            "- `public_release/README_reproducibility.md`",
            "",
            "## Internal provenance only",
            "- `contracts/task_contract.yaml` when it contains private solver repository paths; use sanitized public copies for distribution.",
            "- `raw_data_index/raw_data_inventory.csv`",
            "- `agent_work_logs/`",
            "- `agent_understanding/` when it contains source-code paths or internal repository evidence",
            "- detailed solver logs for timeout or repair-failure rows",
            "- non-public audit notes that contain internal source labels",
            "",
            "## Items requiring author confirmation",
            "- Rows marked `requires final author confirmation` in human-review tables.",
            "- Any `physical_logic_modified` entry marked `requires author verification`.",
            "- Planned visual-evidence entries without final source artifacts.",
            "",
            "## Boundary",
            "The framework constructs benchmark-level artifacts; it does not autonomously validate physics.",
            "",
            "## Task Contract Boundary",
            "Every run-case can include `contracts/task_contract.yaml`, `contracts/contract_validation_report.json`, and `contracts/contract_validation_report.md`. The contract defines the benchmark task, allowed Agent actions, forbidden physical modifications, telemetry requirements, evidence artifacts, claim boundaries, and human-review policy. Contract validation checks task completeness and safety boundaries; it does not validate physical correctness.",
            "",
            "## Scene/Action Verification Boundary",
            "The scene/action verifier checks whether the intended benchmark scene and action are evidenced. It does not certify physical correctness, strict non-penetration, exact frictional validity, or solver validity.",
            "",
            "## Typed Claim Gate",
            "Typed claim gate maps evidence artifacts to allowed manuscript claims. It does not validate physical correctness; it prevents unsupported wording from entering paper-facing materials.",
            "",
            "## Run Cards And Dashboard",
            "Run cards summarize benchmark evidence for each solver/case/combo. The dashboard provides an offline review interface for artifact inspection. Neither certifies physical correctness.",
            "",
            "## Evaluation Harness",
            "Evaluation tables score benchmark-construction quality across measured runs, synthetic fixtures, ablations, and baseline protocols. They do not rank solvers by physical correctness.",
            "",
            "## Extended execution-mode chain",
            "Project intake -> README/build inspection -> native driver discovery -> source-code capability extraction -> human canonical scene spec ingestion -> mimic-and-transfer scene adapter generation -> static preflight -> short probe execution -> scene/action integrity gate -> bounded non-physical repair if needed -> formal execution orchestration -> execution provenance lock -> telemetry normalization -> metric/semantic/claim audit -> benchmark artifact package and human review.",
        ]
    )
    write_text(out / "README_paper_use.md", "\n".join(readme_paper_lines) + "\n")


def build_case_files(out: Path, cases):
    for case in cases:
        meta = case["meta"]
        slug = case["slug"]
        write_yaml(
            out / "task_specs" / f"{slug}_task_spec.yaml",
            {
                "task_id": meta.get("task_id", "unavailable"),
                "case_name": meta.get("case_name", "unavailable"),
                "task_type": meta.get("task_type", "unavailable"),
                "mode": meta.get("mode", "unavailable"),
                "solver": meta.get("solver", "unavailable"),
                "scene": meta.get("scene", "unavailable"),
                "input_paths": meta.get("input_labels", []),
                "required_outputs": meta.get("required_outputs", []),
                "allowed_actions": meta.get("allowed_agent_actions", []),
                "forbidden_actions": [
                    "do not claim agent-certified physical correctness",
                    "do not overclaim proxy quantities as strict contact guarantees",
                    "do not modify physical solver logic",
                ],
                "telemetry_requirements": meta.get("required_telemetry", []),
                "postprocess_requirements": [
                    "normalize benchmark-level artifacts",
                    "generate paper-safe tables",
                    "generate audit package",
                ],
                "human_review_required": True,
                "success_criteria": meta.get("success_criteria", []),
                "failure_conditions": meta.get("failure_conditions", []),
                "notes": meta.get(
                    "notes",
                    "benchmark-level artifacts generated through the ClothBenchAgent workflow from solver repositories, agent-instrumented outputs, and case-study execution artifacts.",
                ),
                "allowed_agent_actions": meta.get("allowed_agent_actions", []),
                "forbidden_physical_modifications": meta.get(
                    "forbidden_physical_modifications", FORBIDDEN_PHYSICAL_MODIFICATIONS
                ),
                "required_telemetry": meta.get("required_telemetry", []),
                "required_benchmark_artifacts": meta.get("required_benchmark_artifacts", []),
                "human_review_checkpoints": meta.get("human_review_checkpoints", []),
            },
        )
        write_text(out / "audit_reports" / f"{slug}_audit_report.md", case["audit_report"])
        write_text(out / "case_summaries" / f"{slug}_summary.md", case["case_summary"])
        write_text(out / "human_review" / f"{slug}_human_review.md", case["human_review"])
        log = case["work_log"] or {
            "task_id": meta.get("task_id", "unavailable"),
            "case_name": meta.get("case_name", "unavailable"),
            "agent_actions": ["not recorded"],
            "files_inspected": ["not recorded"],
            "files_created": ["not recorded"],
            "scripts_generated": ["not recorded"],
            "commands_executed": ["not recorded"],
            "issues_detected": ["not recorded"],
            "warnings": ["Agent did not modify physical solver logic."],
            "human_review_items": meta.get("human_review_checkpoints", []),
            "final_status": "requires final author confirmation",
            "notes": "not recorded",
        }
        log = _enrich_work_log_from_agent_run(case, log)
        write_text(
            out / "agent_work_logs" / f"{slug}_agent_work_log.json",
            json.dumps(log, indent=2, ensure_ascii=False) + "\n",
        )


def build_indexes(out: Path, source_labels, raw_private, cases):
    write_csv(
        out / "raw_data_index" / "source_label_inventory.csv",
        ["source_label", "artifact_label", "artifact_type", "purpose"],
        source_labels,
    )
    write_csv(
        out / "raw_data_index" / "raw_data_inventory.csv",
        ["case_name", "source_label", "path", "file_type", "role", "traceability_note"],
        raw_private,
    )

    telemetry_rows = []
    for case in cases:
        meta = case["meta"]
        cov = meta.get("telemetry_coverage", {})
        telemetry_rows.append(
            {
                "case_name": meta.get("case_name", "unavailable"),
                "representative_files": " | ".join(meta.get("input_labels", [])) or "unavailable",
                "frame": cov.get("frame", "unavailable"),
                "time": cov.get("time", "unavailable"),
                "step_time_ms": cov.get("step_time", cov.get("step_time_ms", "unavailable")),
                "iterations": cov.get("iterations", "unavailable"),
                "contact_proxy": cov.get("contact_proxy", "unavailable"),
                "energy_or_kinetic": cov.get("energy_or_kinetic", "unavailable"),
                "geometry_proxy": cov.get("geometry_proxy", "unavailable"),
                "status_or_failure_report": cov.get("status_or_failure_report", "unavailable"),
                "mesh_or_keyframe": cov.get("mesh_or_keyframe", "unavailable"),
                "missing_fields": cov.get("missing_fields", "unavailable"),
            }
        )
    write_csv(
        out / "normalized_telemetry" / "telemetry_index.csv",
        [
            "case_name",
            "representative_files",
            "frame",
            "time",
            "step_time_ms",
            "iterations",
            "contact_proxy",
            "energy_or_kinetic",
            "geometry_proxy",
            "status_or_failure_report",
            "mesh_or_keyframe",
            "missing_fields",
        ],
        telemetry_rows,
    )


def build_paper_tables(out: Path, project: dict, cases):
    task_rows = []
    comp_rows = []
    telemetry_rows = []
    instr_rows = []
    task_criteria_rows = []
    metric_audit_rows = []
    human_checkpoint_rows = []
    human_outcome_rows = []
    author_review_matrix_rows = []
    action_trace_rows = []

    for case in cases:
        meta = case["meta"]
        name = meta.get("case_name", "unavailable")
        author_review_matrix_rows.extend(_review_matrix_rows(meta, name))
        task_rows.append(
            {
                "case_name": name,
                "task_type": meta.get("task_type", "unavailable"),
                "mode": meta.get("mode", "unavailable"),
                "solver_or_scope": meta.get("solver", "unavailable"),
                "agent_input": "; ".join(meta.get("input_labels", [])) or "unavailable",
                "agent_output": meta.get("agent_output_label", "unavailable"),
                "human_review_required": "yes",
                "final_status": "requires final author confirmation",
            }
        )

        completeness = meta.get("completeness", {})
        comp_rows.append(
            {
                "case_name": name,
                "raw_data": completeness.get("raw_data", "unavailable"),
                "task_spec": completeness.get("task_spec", "unavailable"),
                "normalized_telemetry": completeness.get("normalized_telemetry", "unavailable"),
                "audit_report": completeness.get("audit_report", "unavailable"),
                "plot_source_csv": completeness.get("plot_source_csv", "unavailable"),
                "keyframes": completeness.get("keyframes", "unavailable"),
                "human_review": completeness.get("human_review", "unavailable"),
                "final_paper_table": completeness.get("final_paper_table", "unavailable"),
                "completeness_score": completeness_score(
                    {
                        "raw_data": completeness.get("raw_data", "no"),
                        "task_spec": completeness.get("task_spec", "no"),
                        "normalized_telemetry": completeness.get("normalized_telemetry", "no"),
                        "audit_report": completeness.get("audit_report", "no"),
                        "plot_source_csv": completeness.get("plot_source_csv", "no"),
                        "keyframes": completeness.get("keyframes", "no"),
                        "human_review": completeness.get("human_review", "no"),
                        "final_paper_table": completeness.get("final_paper_table", "no"),
                    }
                ),
            }
        )

        cov = meta.get("telemetry_coverage", {})
        telemetry_rows.append(
            {
                "case_name": name,
                "frame": cov.get("frame", "unavailable"),
                "time": cov.get("time", "unavailable"),
                "step_time": cov.get("step_time", "unavailable"),
                "iterations": cov.get("iterations", "unavailable"),
                "contact_proxy": cov.get("contact_proxy", "unavailable"),
                "energy_or_kinetic": cov.get("energy_or_kinetic", "unavailable"),
                "geometry_proxy": cov.get("geometry_proxy", "unavailable"),
                "status_or_failure_report": cov.get("status_or_failure_report", "unavailable"),
                "mesh_or_keyframe": cov.get("mesh_or_keyframe", "unavailable"),
                "missing_fields": cov.get("missing_fields", "unavailable"),
            }
        )

        instr = meta.get("instrumentation_summary", {})
        instr_rows.append(
            {
                "case_name": name,
                "solver_or_source_label": meta.get("solver", "unavailable"),
                "missing_required_telemetry": instr.get("missing_required_telemetry", "unavailable"),
                "modified_artifact_type": instr.get("modified_artifact_type", instr.get("modified_file_type", "unavailable")),
                "agent_instrumentation_or_parser_action": instr.get(
                    "agent_instrumentation_or_parser_action",
                    instr.get("agent_patch_description", "unavailable"),
                ),
                "solver_source_modified": instr.get("solver_source_modified", "not recorded"),
                "physical_logic_modified": instr.get("physical_logic_modified", "requires author verification"),
                "generated_output_artifact": instr.get("generated_output_artifact", "unavailable"),
                "evidence_location": instr.get("evidence_location", "unavailable"),
                "human_verification": instr.get("human_verification", "requires final author confirmation"),
            }
        )

        task_criteria_rows.append(
            {
                "task_name": name,
                "required_inputs": "; ".join(meta.get("input_labels", [])) or "unavailable",
                "required_agent_actions": "; ".join(meta.get("allowed_agent_actions", [])) or "unavailable",
                "required_outputs": "; ".join(meta.get("required_outputs", [])) or "unavailable",
                "completion_criteria": "; ".join(meta.get("success_criteria", [])) or "unavailable",
                "failure_conditions": "; ".join(meta.get("failure_conditions", []))
                or "required telemetry unavailable; required benchmark artifacts not generated; unsupported wording remains uncorrected; human review checkpoint not prepared",
                "human_review_required": "yes",
            }
        )

        for item in meta.get("before_after_metric_audit", []):
            metric_audit_rows.append(
                {
                    "case_name": name,
                    "initial_risk_or_unsafe_interpretation": item.get("initial_risk_or_unsafe_interpretation", "unavailable"),
                    "agent_assisted_audit_finding": item.get("agent_assisted_audit_finding", "unavailable"),
                    "revised_metric_or_wording": item.get("revised_metric_or_wording", "unavailable"),
                    "benchmark_artifact_updated": item.get("benchmark_artifact_updated", meta.get("agent_output_label", "unavailable")),
                    "human_decision": item.get("human_decision", "requires final author confirmation"),
                }
            )

        for review_item in meta.get("human_review_checkpoints", []):
            human_checkpoint_rows.append(
                {
                    "case_name": name,
                    "review_item": review_item,
                    "agent_output": meta.get("agent_output_label", "unavailable"),
                    "recommended_human_check": "confirm metric definition, fairness boundary, and manuscript wording",
                    "checkpoint_status": "requires final author confirmation",
                }
            )

        for outcome in meta.get("human_review_outcomes", []):
            human_outcome_rows.append(
                {
                    "review_item": outcome.get("review_item", "unavailable"),
                    "case_name": name,
                    "agent_generated_recommendation": outcome.get(
                        "agent_generated_recommendation", meta.get("agent_output_label", "unavailable")
                    ),
                    "author_decision": outcome.get("author_decision", "requires final author confirmation"),
                    "final_status": outcome.get("final_status", "requires final author confirmation"),
                    "manuscript_action": outcome.get("manuscript_action", "unavailable"),
                    "notes": outcome.get("notes", "unavailable"),
                }
            )

        for trace in meta.get("action_trace_examples", []):
            action_trace_rows.append(
                {
                    "case_name": name,
                    "step_index": trace.get("step_index", "unavailable"),
                    "agent_action": trace.get("agent_action", "unavailable"),
                    "input_artifact": trace.get("input_artifact", "unavailable"),
                    "output_artifact": trace.get("output_artifact", "unavailable"),
                    "human_check": trace.get("human_check", "requires final author confirmation"),
                }
            )

    write_csv(
        out / "paper_tables" / "table_agent_tasks_paper_safe.csv",
        ["case_name", "task_type", "mode", "solver_or_scope", "agent_input", "agent_output", "human_review_required", "final_status"],
        task_rows,
    )
    write_csv(
        out / "paper_tables" / "table_artifact_completeness_paper_safe.csv",
        ["case_name", "raw_data", "task_spec", "normalized_telemetry", "audit_report", "plot_source_csv", "keyframes", "human_review", "final_paper_table", "completeness_score"],
        comp_rows,
    )
    write_csv(
        out / "paper_tables" / "table_telemetry_coverage_paper_safe.csv",
        ["case_name", "frame", "time", "step_time", "iterations", "contact_proxy", "energy_or_kinetic", "geometry_proxy", "status_or_failure_report", "mesh_or_keyframe", "missing_fields"],
        telemetry_rows,
    )
    write_csv(
        out / "paper_tables" / "table_instrumentation_patch_summary.csv",
        [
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
        ],
        instr_rows,
    )
    write_csv(
        out / "paper_tables" / "table_task_completion_criteria.csv",
        ["task_name", "required_inputs", "required_agent_actions", "required_outputs", "completion_criteria", "failure_conditions", "human_review_required"],
        task_criteria_rows,
    )
    write_csv(
        out / "paper_tables" / "table_before_after_metric_audit.csv",
        ["case_name", "initial_risk_or_unsafe_interpretation", "agent_assisted_audit_finding", "revised_metric_or_wording", "benchmark_artifact_updated", "human_decision"],
        metric_audit_rows,
    )
    write_csv(
        out / "paper_tables" / "table_human_review_checkpoints.csv",
        ["case_name", "review_item", "agent_output", "recommended_human_check", "checkpoint_status"],
        human_checkpoint_rows,
    )
    write_csv(
        out / "paper_tables" / "table_human_review_outcomes_author_confirmed.csv",
        ["review_item", "case_name", "agent_generated_recommendation", "author_decision", "final_status", "manuscript_action", "notes"],
        human_outcome_rows,
    )
    write_csv(
        out / "paper_tables" / "table_author_review_matrix.csv",
        AUTHOR_REVIEW_MATRIX_FIELDS,
        author_review_matrix_rows,
    )
    write_csv(
        out / "paper_tables" / "table_agent_action_trace_examples.csv",
        ["case_name", "step_index", "agent_action", "input_artifact", "output_artifact", "human_check"],
        action_trace_rows,
    )
    construction_rows = []
    for row in project.get("construction_mode_comparison", []):
        construction_rows.append(
            {
                "construction_setting": row.get("construction_setting", "unavailable"),
                "repository_inspection": row.get("repository_inspection", "unavailable"),
                "telemetry_instrumentation": row.get("telemetry_instrumentation", "unavailable"),
                "schema_enforcement": row.get("schema_enforcement", "unavailable"),
                "metric_safety_audit": row.get("metric_safety_audit", row.get("metric_audit", "unavailable")),
                "claim_boundary_audit": row.get("claim_boundary_audit", "unavailable"),
                "traceable_artifact_store": row.get("traceable_artifact_store", "unavailable"),
                "human_review_package": row.get("human_review_package", "unavailable"),
                "main_limitation": row.get("main_limitation", "unavailable"),
            }
        )
    write_csv(
        out / "paper_tables" / "table_construction_mode_comparison.csv",
        [
            "construction_setting",
            "repository_inspection",
            "telemetry_instrumentation",
            "schema_enforcement",
            "metric_safety_audit",
            "claim_boundary_audit",
            "traceable_artifact_store",
            "human_review_package",
            "main_limitation",
        ],
        construction_rows,
    )
    write_csv(
        out / "paper_tables" / "table_failure_modes_and_mitigations.csv",
        ["failure_mode", "example_case", "risk_to_benchmark", "mitigation", "human_review_role"],
        project.get("failure_modes_and_mitigations", []),
    )
    write_csv(
        out / "paper_tables" / "table_claim_to_evidence_mapping.csv",
        ["paper_claim", "supporting_artifacts", "case_evidence", "evaluation_metric", "limitation", "human_review_required"],
        project.get("claim_to_evidence_mapping", []),
    )
    write_csv(
        out / "paper_tables" / "table_agent_limitations_paper_safe.csv",
        ["limitation", "affected_cases", "risk", "mitigation"],
        project.get("global_limitations", []),
    )


def build_overall_audit(out: Path, project: dict, cases):
    case_names = ", ".join(case["meta"].get("case_name", "unavailable") for case in cases) or "unavailable"
    write_text(
        out / "audit_reports" / "overall_agentic_workflow_audit.md",
        textwrap.dedent(
            f"""
            # Overall Agentic Workflow Audit

            ## Scope
            This audit evaluates benchmark-level artifacts generated through the ClothBenchAgent workflow from solver repositories, agent-instrumented outputs, and case-study execution artifacts. It does not claim that the agent independently validates physical correctness.

            ## Covered cases
            {case_names}

            ## Primary workflow evidence
            `task spec -> instrumentation / execution / artifact-construction -> normalized telemetry -> audit report -> paper table / figure source -> human review`

            ## Review boundary
            Final metric definitions, fairness boundaries, and physical interpretations remain under human review.

            ## Limitations
            - Human confirmation remains necessary for final claims.
            - Missing evidence must be described as unavailable, not recorded, or requires final author confirmation.
            - Runtime and proxy evidence should not be overclaimed beyond artifact support.
            """
        ).strip()
        + "\n",
    )


def _list_text(value, default="unavailable"):
    if isinstance(value, list):
        return "; ".join(str(item) for item in value) if value else default
    if isinstance(value, dict):
        return "; ".join("{}={}".format(key, value[key]) for key in sorted(value)) if value else default
    return str(value) if value not in (None, "") else default


def _case_capability(meta):
    capability = meta.get("solver_capability", {})
    instrumentation = meta.get("instrumentation_summary", {})
    telemetry = meta.get("telemetry_coverage", {})
    return {
        "case_name": meta.get("case_name", "unavailable"),
        "solver": meta.get("solver", "unavailable"),
        "repository_inspection": capability.get("repository_inspection", "yes" if meta.get("input_labels") else "unavailable"),
        "runner_or_entrypoint": capability.get("runner_or_entrypoint", capability.get("entrypoint", "unavailable")),
        "build_status": capability.get("build_status", "unavailable"),
        "batch_or_headless_support": capability.get("batch_or_headless_support", capability.get("headless_or_batch", "unavailable")),
        "supported_scene_config": _list_text(capability.get("supported_scene_config", meta.get("scene", "unavailable"))),
        "supported_telemetry": _list_text(capability.get("supported_telemetry", telemetry)),
        "missing_capabilities": _list_text(capability.get("missing_capabilities", telemetry.get("missing_fields", "unavailable"))),
        "human_review_required": capability.get("human_review_required", "yes"),
        "notes": capability.get("notes", "capability record is derived from case metadata when native discovery rows are unavailable"),
    }


def _default_scene_mapping(meta):
    canonical = meta.get("canonical_scene_spec", {})
    scene_mapping = meta.get("scene_mapping", [])
    if scene_mapping:
        return scene_mapping
    return [
        {
            "canonical_field": "scene_id",
            "canonical_value": canonical.get("scene_id", meta.get("scene", "unavailable")),
            "solver_native_location": "native runner / scene config",
            "mapping_status": "requires author verification",
            "adapter_action": "locate, bind, and archive native scene configuration",
            "physical_parameter_changed": "no",
            "human_review_required": "yes",
            "notes": "fallback mapping generated from case metadata",
        },
        {
            "canonical_field": "telemetry_requirements",
            "canonical_value": _list_text(canonical.get("telemetry_requirements", meta.get("required_telemetry", []))),
            "solver_native_location": "logging/export/parser layer",
            "mapping_status": "mapped when telemetry coverage is yes; otherwise unavailable",
            "adapter_action": "normalize available telemetry and mark missing fields unavailable",
            "physical_parameter_changed": "no",
            "human_review_required": "yes",
            "notes": "telemetry mapping does not alter solver physics",
        },
    ]


def _default_preflight(meta):
    preflight = meta.get("preflight_check", [])
    if preflight:
        return preflight
    return [
        {
            "check_item": "README/build inspection",
            "status": "requires author verification",
            "evidence": "case input labels and work log",
            "blocking": "no",
            "notes": "verify README/build evidence before final execution claim",
        },
        {
            "check_item": "runner or entrypoint located",
            "status": "requires author verification",
            "evidence": "solver capability matrix",
            "blocking": "yes if unavailable",
            "notes": "do not guess solver invocation when entrypoint is absent",
        },
        {
            "check_item": "output directory and telemetry target defined",
            "status": "requires author verification",
            "evidence": "task spec and telemetry coverage table",
            "blocking": "yes if unavailable",
            "notes": "missing telemetry remains unavailable",
        },
    ]


def _default_claim_gate(meta):
    gates = meta.get("claim_gate", [])
    if gates:
        return gates
    return [
        {
            "paper_claim": "Agent can orchestrate solver execution and construct benchmark artifacts for this case.",
            "supporting_artifact": meta.get("agent_output_label", "unavailable"),
            "gate_status": "allowed with human-review wording",
            "allowed_wording": "execution orchestration and artifact construction",
            "blocked_wording": "agent-certified physical correctness",
            "human_review_required": "yes",
            "notes": "fallback claim gate generated from case metadata",
        },
        {
            "paper_claim": "Scene mapping preserves the human-authored canonical physical parameters.",
            "supporting_artifact": "scene_mapping/scene_mapping_confidence.csv",
            "gate_status": "requires final author confirmation",
            "allowed_wording": "mapping is recorded and auditable",
            "blocked_wording": "all solver scenes are physically identical without author review",
            "human_review_required": "yes",
            "notes": "any approximation or parameter change must be reviewed",
        },
    ]


def build_extended_process_artifacts(out: Path, project: dict, cases):
    ensure_dir(out / "capability_discovery")
    ensure_dir(out / "scene_mapping")
    ensure_dir(out / "preflight")
    ensure_dir(out / "execution_provenance")
    ensure_dir(out / "claim_gate")

    capability_rows = []
    scene_rows = []
    preflight_rows = []
    run_rows = []
    claim_rows = []
    provenance = {
        "workflow": project.get("workflow_name", "ClothBenchAgent"),
        "purpose": "execution provenance lock for benchmark artifact construction",
        "cases": [],
        "boundary": "records commands and artifacts; does not certify physical correctness",
    }

    for case in cases:
        meta = case["meta"]
        name = meta.get("case_name", "unavailable")
        slug = case["slug"]
        capability_rows.append(_case_capability(meta))

        mapping_rows = _default_scene_mapping(meta)
        mapped = 0
        total = 0
        for row in mapping_rows:
            total += 1
            status = str(row.get("mapping_status", "")).lower()
            if "mapped" in status or status in {"exact", "available"}:
                mapped += 1
            scene_rows.append(
                {
                    "case_name": name,
                    "solver": meta.get("solver", "unavailable"),
                    "canonical_field": row.get("canonical_field", "unavailable"),
                    "canonical_value": row.get("canonical_value", "unavailable"),
                    "solver_native_location": row.get("solver_native_location", "unavailable"),
                    "mapping_status": row.get("mapping_status", "requires author verification"),
                    "adapter_action": row.get("adapter_action", "unavailable"),
                    "physical_parameter_changed": row.get("physical_parameter_changed", "no"),
                    "human_review_required": row.get("human_review_required", "yes"),
                    "notes": row.get("notes", "unavailable"),
                }
            )

        confidence = "unavailable" if total == 0 else "{:.2f}".format(mapped / total)
        write_text(
            out / "scene_mapping" / f"{slug}_scene_mapping_report.md",
            textwrap.dedent(
                f"""
                # Scene Mapping Report: {name}

                ## Canonical scene source
                Human-authored canonical scene specification is represented by the case metadata and any external task spec referenced by source labels.

                ## Mapping confidence
                - mapped fields: {mapped}
                - total fields: {total}
                - confidence: {confidence}

                ## Boundary
                The agent may locate, bind, translate, and archive native scene configuration fields. The agent may not autonomously alter physical scene parameters. Any approximation or parameter change requires human review.
                """
            ).strip()
            + "\n",
        )

        for row in _default_preflight(meta):
            preflight_rows.append(
                {
                    "case_name": name,
                    "solver": meta.get("solver", "unavailable"),
                    "check_item": row.get("check_item", "unavailable"),
                    "status": row.get("status", "requires author verification"),
                    "evidence": row.get("evidence", "unavailable"),
                    "blocking": row.get("blocking", "requires author verification"),
                    "notes": row.get("notes", "unavailable"),
                }
            )

        exec_prov = meta.get("execution_provenance", {})
        run_rows.append(
            {
                "case_name": name,
                "solver": meta.get("solver", "unavailable"),
                "command": exec_prov.get("command", "unavailable"),
                "cwd": exec_prov.get("cwd", "unavailable"),
                "environment_summary": exec_prov.get("environment_summary", "unavailable"),
                "runner_or_adapter_hash": exec_prov.get("runner_or_adapter_hash", "unavailable"),
                "config_hash": exec_prov.get("config_hash", "unavailable"),
                "output_directory": exec_prov.get("output_directory", "unavailable"),
                "returncode": exec_prov.get("returncode", "unavailable"),
                "status": exec_prov.get("status", "unavailable"),
                "physical_logic_modified": exec_prov.get("physical_logic_modified", "no"),
                "notes": exec_prov.get("notes", "unavailable"),
            }
        )
        provenance["cases"].append(
            {
                "case_name": name,
                "solver": meta.get("solver", "unavailable"),
                "command": exec_prov.get("command", "unavailable"),
                "cwd": exec_prov.get("cwd", "unavailable"),
                "environment_summary": exec_prov.get("environment_summary", "unavailable"),
                "source_snapshot_hash": exec_prov.get("source_snapshot_hash", "unavailable"),
                "runner_or_adapter_hash": exec_prov.get("runner_or_adapter_hash", "unavailable"),
                "config_hash": exec_prov.get("config_hash", "unavailable"),
                "output_manifest": "execution_provenance/run_manifest.csv",
                "physical_logic_modified": exec_prov.get("physical_logic_modified", "no"),
                "human_review_required": "yes",
            }
        )

        for row in _default_claim_gate(meta):
            claim_rows.append(
                {
                    "case_name": name,
                    "paper_claim": row.get("paper_claim", "unavailable"),
                    "supporting_artifact": row.get("supporting_artifact", row.get("supporting_artifacts", "unavailable")),
                    "gate_status": row.get("gate_status", "requires final author confirmation"),
                    "allowed_wording": row.get("allowed_wording", "unavailable"),
                    "blocked_wording": row.get("blocked_wording", "unavailable"),
                    "human_review_required": row.get("human_review_required", "yes"),
                    "notes": row.get("notes", "unavailable"),
                }
            )

    write_csv(
        out / "capability_discovery" / "solver_capability_matrix.csv",
        [
            "case_name",
            "solver",
            "repository_inspection",
            "runner_or_entrypoint",
            "build_status",
            "batch_or_headless_support",
            "supported_scene_config",
            "supported_telemetry",
            "missing_capabilities",
            "human_review_required",
            "notes",
        ],
        capability_rows,
    )
    write_csv(
        out / "paper_tables" / "table_solver_capability_matrix.csv",
        [
            "case_name",
            "solver",
            "repository_inspection",
            "runner_or_entrypoint",
            "build_status",
            "batch_or_headless_support",
            "supported_scene_config",
            "supported_telemetry",
            "missing_capabilities",
            "human_review_required",
            "notes",
        ],
        capability_rows,
    )
    write_csv(
        out / "scene_mapping" / "scene_mapping_confidence.csv",
        [
            "case_name",
            "solver",
            "canonical_field",
            "canonical_value",
            "solver_native_location",
            "mapping_status",
            "adapter_action",
            "physical_parameter_changed",
            "human_review_required",
            "notes",
        ],
        scene_rows,
    )
    write_csv(out / "paper_tables" / "table_scene_mapping_confidence.csv", [
        "case_name",
        "solver",
        "canonical_field",
        "canonical_value",
        "solver_native_location",
        "mapping_status",
        "adapter_action",
        "physical_parameter_changed",
        "human_review_required",
        "notes",
    ], scene_rows)
    write_text(
        out / "preflight" / "preflight_check_report.md",
        "# Preflight Check Report\n\n"
        "This report records execution readiness checks before solver invocation. Blocking failures must be resolved manually or recorded as execution unavailable.\n",
    )
    write_csv(
        out / "preflight" / "preflight_check_report.csv",
        ["case_name", "solver", "check_item", "status", "evidence", "blocking", "notes"],
        preflight_rows,
    )
    write_csv(
        out / "paper_tables" / "table_preflight_check_summary.csv",
        ["case_name", "solver", "check_item", "status", "evidence", "blocking", "notes"],
        preflight_rows,
    )
    write_csv(
        out / "execution_provenance" / "run_manifest.csv",
        [
            "case_name",
            "solver",
            "command",
            "cwd",
            "environment_summary",
            "runner_or_adapter_hash",
            "config_hash",
            "output_directory",
            "returncode",
            "status",
            "physical_logic_modified",
            "notes",
        ],
        run_rows,
    )
    write_text(
        out / "execution_provenance" / "execution_provenance.json",
        json.dumps(provenance, indent=2, ensure_ascii=False) + "\n",
    )
    write_csv(
        out / "claim_gate" / "claim_gate_summary.csv",
        [
            "case_name",
            "paper_claim",
            "supporting_artifact",
            "gate_status",
            "allowed_wording",
            "blocked_wording",
            "human_review_required",
            "notes",
        ],
        claim_rows,
    )
    write_csv(
        out / "paper_tables" / "table_claim_gate_summary.csv",
        [
            "case_name",
            "paper_claim",
            "supporting_artifact",
            "gate_status",
            "allowed_wording",
            "blocked_wording",
            "human_review_required",
            "notes",
        ],
        claim_rows,
    )
    write_text(
        out / "claim_gate" / "claim_gate_report.md",
        "# Claim Gate Report\n\n"
        "A claim is manuscript-ready only when supporting artifacts are present, scene mapping is not overclaimed, human review status is closed or explicitly limited, and no physical-correctness judgment is attributed to the agent.\n",
    )


def _public_task_spec_rows(meta):
    return {
        "task_name": meta.get("case_name", "unavailable"),
        "case_goal": meta.get(
            "notes",
            "Construct benchmark-level artifacts through the ClothBenchAgent workflow.",
        ),
        "solver_or_source_label": "; ".join(safe_source_label(x) for x in meta.get("input_labels", []))
        or safe_source_label(meta.get("solver", "unavailable")),
        "workflow_modes": [meta.get("mode", "artifact-construction mode")],
        "allowed_agent_actions": meta.get("allowed_agent_actions", []),
        "forbidden_physical_modifications": meta.get(
            "forbidden_physical_modifications", FORBIDDEN_PHYSICAL_MODIFICATIONS
        ),
        "required_telemetry": meta.get("required_telemetry", []),
        "required_benchmark_artifacts": meta.get("required_benchmark_artifacts", []),
        "success_criteria": meta.get("success_criteria", []),
        "failure_conditions": meta.get(
            "failure_conditions",
            [
                "required telemetry unavailable",
                "required benchmark artifacts unavailable",
                "metric-safety or claim-boundary risk unresolved",
                "human review checkpoint not prepared",
            ],
        ),
        "human_review_checkpoints": meta.get("human_review_checkpoints", []),
    }


def _public_sample_rows(meta):
    coverage = meta.get("telemetry_coverage", {})
    rows = []
    for idx in range(5):
        row = {"frame": "sample_{}".format(idx)}
        for key in TELEMETRY_SAMPLE_COLUMNS[1:]:
            cov = _coverage_value(coverage, key)
            row[key] = "sample_value" if not is_unavailable(cov) else "unavailable"
        row["notes"] = "representative schema sample only"
        rows.append(row)
    return rows


def _build_public_postprocess_readme(cases):
    lines = [
        "# README_postprocess_scripts",
        "",
        "This directory documents benchmark-level post-processing requirements without claiming unavailable public scripts.",
        "",
    ]
    for case in cases:
        meta = case["meta"]
        lines.append("## {}".format(meta.get("case_name", case["slug"])))
        lines.append("Inputs:")
        req = meta.get("required_telemetry", [])
        if req:
            for item in req:
                lines.append("- {}".format(item))
        else:
            lines.append("- unavailable")
        lines.append("Outputs:")
        outputs = meta.get("required_outputs", [])
        if outputs:
            for item in outputs:
                lines.append("- {}".format(item))
        else:
            lines.append("- unavailable")
        lines.append("")
    lines.extend(
        [
            "No agent-side physical correctness certification is performed.",
            "These are instrumentation, parsing, post-processing, and audit steps only.",
        ]
    )
    return "\n".join(lines) + "\n"


def _copy_public_tables(out: Path, public: Path):
    for src in sorted((out / "paper_tables").glob("*.csv")):
        rows = read_csv(src)
        if rows:
            sanitized = [_sanitize_row(row) for row in rows]
            write_csv(public / "paper_tables" / src.name, list(rows[0].keys()), sanitized)
        else:
            write_text(public / "paper_tables" / src.name, read_text(src, ""))


def build_public_release(out: Path, project: dict, cases):
    public = out / "public_release"
    ensure_dir(public / "framework_schema")
    ensure_dir(public / "task_specs")
    ensure_dir(public / "capability_discovery")
    ensure_dir(public / "capability_graph")
    ensure_dir(public / "scene_mapping")
    ensure_dir(public / "preflight")
    ensure_dir(public / "claim_gate")
    ensure_dir(public / "execution_limited")
    ensure_dir(public / "scene_verification")
    ensure_dir(public / "normalized_telemetry")
    ensure_dir(public / "postprocess_scripts")
    ensure_dir(public / "paper_tables")
    ensure_dir(public / "figures_source")
    ensure_dir(public / "run_cards")
    ensure_dir(public / "dashboard")
    ensure_dir(public / "evaluation")
    ensure_dir(public / "evaluation" / "paper_tables")
    ensure_dir(public / "evaluation_truth")
    ensure_dir(public / "raw_data_index")

    for name in ["task_spec_template.yaml", "telemetry_schema.yaml", "human_review_checklist.md", "artifact_schema.md"]:
        src = out / "framework_schema" / name
        if src.exists():
            _copy_text_sanitized(src, public / "framework_schema" / name)

    for rel in [
        "capability_discovery/solver_capability_matrix.csv",
        "capability_graph/table_solver_capability_graph_summary.csv",
        "scene_mapping/scene_mapping_confidence.csv",
        "preflight/preflight_check_report.md",
        "preflight/preflight_check_report.csv",
        "claim_gate/claim_gate_report.md",
        "claim_gate/claim_gate_summary.csv",
        "claim_gate/typed_evidence_inventory.csv",
        "claim_gate/typed_claim_inventory.csv",
        "claim_gate/evidence_to_claim_rules.csv",
        "claim_gate/typed_claim_gate_report.csv",
        "claim_gate/typed_claim_gate_report.md",
        "claim_gate/typed_claim_gate_validation_report.json",
        "claim_gate/typed_claim_gate_validation_report.md",
        "claim_gate/typed_claim_gate_validation_findings.csv",
        "claim_gate/claim_rewrite_suggestions.csv",
        "execution_limited/execution_limited_manifest.csv",
        "execution_limited/execution_limited_summary.csv",
        "scene_verification/scene_action_score.csv",
        "scene_verification/scene_action_summary.csv",
        "scene_verification/scene_action_verification_report.md",
        "scene_verification/bounded_repair_policy_check.csv",
    ]:
        src = out / rel
        if src.exists():
            _copy_text_sanitized(src, public / rel)

    cap_root = out / "capability_graph"
    if cap_root.exists():
        for src in sorted(cap_root.rglob("*")):
            if src.is_file():
                _copy_text_sanitized(src, public / "capability_graph" / src.relative_to(cap_root))

    for case in cases:
        meta = case["meta"]
        slug = slugify(case["slug"])
        write_yaml(public / "task_specs" / f"{slug}_task_spec.yaml", _public_task_spec_rows(meta))
        write_csv(
            public / "normalized_telemetry" / f"{slug}_normalized_sample.csv",
            TELEMETRY_SAMPLE_COLUMNS,
            _public_sample_rows(meta),
        )

    write_text(
        public / "postprocess_scripts" / "README_postprocess_scripts.md",
        _sanitize_text(_build_public_postprocess_readme(cases)),
    )

    write_text(
        public / "README_reproducibility.md",
        textwrap.dedent(
            """
            # README_reproducibility

            This public-release package provides benchmark-level artifacts generated through the ClothBenchAgent workflow from solver repositories, agent-instrumented outputs, and case-study execution artifacts.

            ## Purpose
            This package supports reproducible reading of the Simulation-Agent Interface, its telemetry schema, its metric-safety audit outputs, and its paper-safe benchmark tables.

            ## Directory structure
            - `framework_schema/`: workflow and telemetry templates
            - `task_specs/`: paper-safe case-level task descriptions
            - `capability_discovery/`: solver capability records
            - `capability_graph/`: Solver Capability Graph JSON/rendered summaries and validation reports
            - `scene_mapping/`: canonical-to-native scene mapping records
            - `preflight/`: execution-readiness checks
            - `claim_gate/`: conservative claim acceptance records
            - `scene_verification/`: scene/action gate summaries and repair-boundary checks
            - `normalized_telemetry/`: representative telemetry schema samples
            - `postprocess_scripts/`: public notes on benchmark-level post-processing steps
            - `paper_tables/`: paper-safe evidence tables
            - `figures_source/`: workflow diagrams and figure-source descriptors
            - `run_cards/`: compact per-run evidence cards
            - `dashboard/`: offline Artifact Explorer dashboard
            - `evaluation/`: framework-level construction evaluation tables
            - `evaluation_truth/`: diagnostic metric, reference replay, and trajectory-comparison availability records
            - `raw_data_index/`: source labels and artifact labels without local paths

            ## How to read task specs
            Each task spec defines:
            - the case goal,
            - the workflow modes used,
            - the allowed agent actions,
            - forbidden physical modifications,
            - required telemetry,
            - required benchmark artifacts,
            - success criteria,
            - failure conditions,
            - and human review checkpoints.

            ## How to read telemetry schema
            The telemetry schema defines benchmark-facing fields that may be directly exported, derived from non-physical instrumentation, or unavailable. Missing fields remain marked as unavailable rather than inferred.

            ## How paper tables are generated
            Paper tables are generated from task specs, telemetry indexes, metric-safety audit summaries, claim-boundary audit summaries, and human-verification records.

            ## What is included
            - paper-safe task specs
            - paper-safe tables
            - representative telemetry schema samples
            - workflow diagrams
            - source-label indexes

            ## What is not included
            - local absolute paths
            - private manuscript filenames
            - unrestricted raw execution bundles
            - agent-certified physical correctness

            ## Representative sample note
            These files are representative schema samples when full telemetry cannot be redistributed in the artifact package.

            ## Limitations
            - some telemetry remains unavailable or not recorded
            - some patch-level provenance still requires author verification
            - some visual evidence remains planned rather than bundled here
            - no agent-side physical correctness certification is performed

            Physical interpretation requires human review.
            """
        ).strip()
        + "\n",
    )

    _copy_public_tables(out, public)

    raw_private = read_csv(out / "raw_data_index" / "raw_data_inventory.csv")
    source_inventory = read_csv(out / "raw_data_index" / "source_label_inventory.csv")

    safe_raw = []
    for row in raw_private:
        safe_raw.append(
            {
                "case_name": row.get("case_name", "unavailable"),
                "source_label": safe_source_label(row.get("source_label", "unavailable")),
                "artifact_label": safe_source_label(row.get("source_label", "unavailable")).lower().replace(" ", "_"),
                "file_type": row.get("file_type", "unavailable"),
                "role": row.get("role", "unavailable"),
                "traceability_note": _sanitize_text(row.get("traceability_note", "unavailable")),
            }
        )
    write_csv(
        public / "raw_data_index" / "raw_data_inventory_public_safe.csv",
        ["case_name", "source_label", "artifact_label", "file_type", "role", "traceability_note"],
        safe_raw,
    )

    safe_source = []
    for row in source_inventory:
        safe_source.append(
            {
                "source_label": safe_source_label(row.get("source_label", "unavailable")),
                "artifact_label": safe_source_label(row.get("artifact_label", "unavailable")),
                "artifact_type": row.get("artifact_type", "unavailable"),
                "purpose": _sanitize_text(row.get("purpose", "unavailable")),
            }
        )
    write_csv(
        public / "raw_data_index" / "source_label_inventory_public_safe.csv",
        ["source_label", "artifact_label", "artifact_type", "purpose"],
        safe_source,
    )

    for src in sorted((out / "figures_source").glob("*")):
        if not src.is_file():
            continue
        _copy_text_sanitized(src, public / "figures_source" / src.name)

    for root_name in ["run_cards", "dashboard"]:
        root = out / root_name
        if root.exists():
            for src in sorted(root.rglob("*")):
                if src.is_file():
                    _copy_text_sanitized(src, public / root_name / src.relative_to(root))

    eval_root = out / "evaluation"
    if eval_root.exists():
        for src in sorted(eval_root.rglob("*")):
            if src.is_file():
                if src.name == "construction_run_registry.csv":
                    continue
                _copy_text_sanitized(src, public / "evaluation" / src.relative_to(eval_root))

    truth_root = out / "evaluation_truth"
    if truth_root.exists():
        for src in sorted(truth_root.rglob("*")):
            if src.is_file():
                _copy_text_sanitized(src, public / "evaluation_truth" / src.relative_to(truth_root))

    write_text(
        public / "README.md",
        "# public_release\n\nPublic-facing ClothBenchAgent materials with local paths removed. Only source labels and artifact labels are retained here.\n",
    )
    build_public_manifest(public)


def build_public_manifest(public: Path):
    rows = []
    for path in sorted(public.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(public).as_posix()
        rows.append(
            {
                "relative_path": rel,
                "artifact_group": rel.split("/")[0] if "/" in rel else "root",
                "public_safe": "yes",
                "notes": "public-facing ClothBenchAgent reproducibility artifact",
            }
        )
    write_csv(
        public / "manifest_public.csv",
        ["relative_path", "artifact_group", "public_safe", "notes"],
        rows,
    )


def _case_for_keywords(cases, keywords):
    for case in cases:
        haystack = "{} {}".format(case["slug"], case["meta"].get("case_name", "")).lower()
        if any(keyword in haystack for keyword in keywords):
            return case
    return None


def _planned_figure_row(figure_id, title, case_name, evidence_type, source_label, section):
    return {
        "figure_id": figure_id,
        "figure_title": title,
        "case_name": case_name,
        "visual_evidence_type": evidence_type,
        "source_artifact_label": source_label,
        "supports_paper_section": section,
        "current_status": "planned",
        "notes": "planned; source artifact not ready; do not fabricate visual evidence",
    }


def _canonical_visual_rows(cases):
    rows = [
        {
            "figure_id": "Fig. 1",
            "figure_title": "Simulation-Agent Interface overview",
            "case_name": "cross-case",
            "visual_evidence_type": "workflow diagram",
            "source_artifact_label": "fig_simulation_agent_interface.mmd",
            "supports_paper_section": "Chapter 3",
            "current_status": "available",
            "notes": "Mermaid workflow source generated by ClothBenchAgent",
        },
        {
            "figure_id": "Fig. 2",
            "figure_title": "Artifact construction and audit pipeline",
            "case_name": "cross-case",
            "visual_evidence_type": "workflow diagram",
            "source_artifact_label": "fig_artifact_construction_pipeline.mmd",
            "supports_paper_section": "Chapter 3 / Chapter 5",
            "current_status": "available",
            "notes": "Mermaid workflow source generated by ClothBenchAgent",
        },
        {
            "figure_id": "Fig. 3",
            "figure_title": "Cloth benchmark case suite overview",
            "case_name": "cross-case",
            "visual_evidence_type": "case-suite overview",
            "source_artifact_label": "table_agent_tasks_paper_safe.csv",
            "supports_paper_section": "Chapter 4",
            "current_status": "available" if cases else "planned",
            "notes": "available from case/task tables" if cases else "planned; source artifact not ready; do not fabricate visual evidence",
        },
    ]
    canonical_specs = [
        ("Fig. 4", "Sharp-edge drag diagnostic proxy example", ["sharp", "drag"], "diagnostic proxy example", "Chapter 4 / Chapter 5"),
        ("Fig. 5", "Multilayer compression metric correction", ["multilayer", "compression"], "metric-correction composite", "Chapter 5"),
        ("Fig. 6", "stiffGIPC high-contact-load scalability summary", ["stiffgipc", "scalability", "high-contact"], "scalability summary", "Chapter 5"),
    ]
    for figure_id, title, keywords, evidence_type, section in canonical_specs:
        case = _case_for_keywords(cases, keywords)
        if not case:
            rows.append(_planned_figure_row(figure_id, title, "planned case", evidence_type, "planned source artifact", section))
            continue
        meta = case["meta"]
        completeness = meta.get("completeness", {})
        available = completeness.get("plot_source_csv") == "yes" or completeness.get("keyframes") == "yes"
        rows.append(
            {
                "figure_id": figure_id,
                "figure_title": title,
                "case_name": meta.get("case_name", case["slug"]),
                "visual_evidence_type": evidence_type,
                "source_artifact_label": meta.get("agent_output_label", "unavailable"),
                "supports_paper_section": section,
                "current_status": "available" if available else "planned",
                "notes": "source plot/keyframe artifact available"
                if available
                else "planned; source artifact not ready; do not fabricate visual evidence",
            }
        )
    return rows


def build_figures(out: Path, cases=None):
    cases = cases or []
    write_text(
        out / "figures_source" / "fig_simulation_agent_interface.mmd",
        textwrap.dedent(
            """
            flowchart LR
                P[Project intake]
                R[README and build inspection]
                C[Solver capability discovery]
                H[Human canonical scene spec]
                M[Scene mapping and adapter]
                Q[Scene equivalence audit]
                F[Preflight check]
                E[Execution orchestration]
                L[Execution provenance lock]
                N[Telemetry normalization]
                A[Metric semantic claim audit]
                B[Benchmark artifacts and human review]

                P --> R
                R --> C
                C --> H
                H --> M
                M --> Q
                Q --> F
                F --> E
                E --> L
                L --> N
                N --> A
                A --> B
            """
        ).strip()
        + "\n",
    )
    write_text(
        out / "figures_source" / "fig_artifact_construction_pipeline.mmd",
        textwrap.dedent(
            """
            flowchart LR
                S[Solver repository]
                K[Canonical scene spec]
                D[Solver-specific adapter]
                M[Scene mapping report]
                X[Run manifest]
                O[Raw outputs]
                T[Normalized telemetry]
                G[Claim gate]
                P[Paper-safe tables and figure sources]
                H[Human-reviewed claims]

                S --> D
                K --> D
                D --> M
                M --> X
                X --> O
                O --> T
                T --> G
                G --> P
                P --> H
            """
        ).strip()
        + "\n",
    )
    write_text(
        out / "figures_source" / "agentic_workflow_figure_script.md",
        "# Agentic Workflow Figure Script\n\nUse the Mermaid workflow and the chapter tables to build a publication-facing ClothBenchAgent workflow figure.\n",
    )
    visual_rows = _canonical_visual_rows(cases)
    write_csv(
        out / "paper_tables" / "table_visual_evidence_index.csv",
        [
            "figure_id",
            "figure_title",
            "case_name",
            "visual_evidence_type",
            "source_artifact_label",
            "supports_paper_section",
            "current_status",
            "notes",
        ],
        visual_rows,
    )
    write_csv(
        out / "figures_source" / "figure_manifest.csv",
        ["figure_id", "source_artifact_label", "case_name", "generator", "status", "notes"],
        [
            {
                "figure_id": row["figure_id"],
                "source_artifact_label": row["source_artifact_label"],
                "case_name": row["case_name"],
                "generator": "clothbenchagent build",
                "status": row["current_status"],
                "notes": row["notes"],
            }
            for row in visual_rows
        ],
    )


def build_manifest(out: Path):
    rows = []
    for path in sorted(out.rglob("*")):
        if path.is_file():
            rel = path.relative_to(out).as_posix()
            rows.append(
                {
                    "relative_path": rel,
                    "artifact_group": rel.split("/")[0] if "/" in rel else "root",
                    "paper_safe": "yes" if rel.startswith("public_release/") or "_paper_safe.csv" in rel or "author_confirmed" in rel else "no",
                    "notes": "benchmark-level artifacts generated through the ClothBenchAgent workflow",
                }
            )
    write_csv(
        out / "artifact_manifest.csv",
        ["relative_path", "artifact_group", "paper_safe", "notes"],
        rows,
    )
    write_csv(
        out / "artifact_manifest_v6.csv",
        ["relative_path", "artifact_group", "paper_safe", "notes"],
        rows,
    )


def build_workspace_human_review_files(workspace: Path, out: Path):
    source = workspace / "human_review"
    if not source.exists():
        return
    target = ensure_dir(out / "human_review")
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(source)
        copy_file(path, target / rel)


def build_workspace_review_tables(workspace: Path, out: Path):
    source = workspace / "paper_tables"
    if not source.exists():
        return
    for name in [
        "table_human_review_final_status.csv",
        "table_author_review_matrix.csv",
        "table_scene_integrity_check.csv",
        "table_execution_supervisor_summary.csv",
    ]:
        src = source / name
        if src.exists():
            copy_file(src, out / "paper_tables" / name)


def build_workspace_scene_integrity_files(workspace: Path, out: Path):
    source = workspace / "scene_integrity"
    if not source.exists():
        return
    target = ensure_dir(out / "scene_integrity")
    for path in sorted(source.rglob("*")):
        if path.is_file():
            copy_file(path, target / path.relative_to(source))


def build_workspace_execution_supervision_files(workspace: Path, out: Path):
    source = workspace / "execution_supervision"
    if not source.exists():
        return
    target = ensure_dir(out / "execution_supervision")
    for path in sorted(source.rglob("*")):
        if path.is_file():
            copy_file(path, target / path.relative_to(source))


def build_workspace_scene_verification_files(workspace: Path, out: Path):
    candidates = [
        workspace.parent / "scene_verification",
        workspace / "scene_verification",
    ]
    source = None
    for candidate in candidates:
        if candidate.exists():
            source = candidate
            break
    if source is None:
        write_csv(out / "paper_tables" / "table_scene_action_verification.csv", SCENE_ACTION_SUMMARY_FIELDS, [])
        write_csv(out / "paper_tables" / "table_bounded_repair_policy_check.csv", REPAIR_POLICY_FIELDS, [])
        return

    target = ensure_dir(out / "scene_verification")
    for path in sorted(source.rglob("*")):
        if path.is_file():
            copy_file(path, target / path.relative_to(source))

    score_rows = read_csv(source / "scene_action_score.csv")
    summary_rows = read_csv(source / "scene_action_summary.csv")
    repair_rows = read_csv(source / "bounded_repair_policy_check.csv")
    write_csv(out / "paper_tables" / "table_scene_action_verification.csv", SCENE_ACTION_SUMMARY_FIELDS, summary_rows)
    write_csv(out / "paper_tables" / "table_bounded_repair_policy_check.csv", REPAIR_POLICY_FIELDS, repair_rows)
    if score_rows:
        write_csv(out / "paper_tables" / "table_scene_action_score.csv", SCENE_ACTION_SCORE_FIELDS, score_rows)

    planted = source / "planted_failures" / "planted_failure_results.csv"
    if planted.exists():
        planted_rows = read_csv(planted)
        if planted_rows:
            write_csv(out / "paper_tables" / "table_planted_failure_benchmark.csv", list(planted_rows[0].keys()), planted_rows)
        else:
            write_text(out / "paper_tables" / "table_planted_failure_benchmark.csv", read_text(planted, ""))


def build_workspace_typed_claim_gate_files(workspace: Path, out: Path):
    candidates = [
        workspace.parent / "claim_gate",
        workspace / "claim_gate",
    ]
    source = None
    for candidate in candidates:
        if candidate.exists():
            source = candidate
            break
    if source is None:
        write_csv(out / "paper_tables" / "table_typed_claim_gate.csv", TYPED_CLAIM_REPORT_FIELDS, [])
        write_csv(out / "paper_tables" / "table_evidence_to_claim_mapping.csv", EVIDENCE_RULE_FIELDS, [])
        write_csv(out / "paper_tables" / "table_claim_rewrite_suggestions.csv", CLAIM_REWRITE_FIELDS, [])
        return

    target = ensure_dir(out / "claim_gate")
    for path in sorted(source.glob("typed_*")) + sorted(source.glob("evidence_to_claim_rules.csv")) + sorted(source.glob("claim_rewrite_suggestions.csv")):
        if path.is_file():
            copy_file(path, target / path.name)

    report_rows = read_csv(source / "typed_claim_gate_report.csv")
    rule_rows = read_csv(source / "evidence_to_claim_rules.csv")
    rewrite_rows = read_csv(source / "claim_rewrite_suggestions.csv")
    write_csv(out / "paper_tables" / "table_typed_claim_gate.csv", TYPED_CLAIM_REPORT_FIELDS, report_rows)
    write_csv(out / "paper_tables" / "table_evidence_to_claim_mapping.csv", EVIDENCE_RULE_FIELDS, rule_rows)
    write_csv(out / "paper_tables" / "table_claim_rewrite_suggestions.csv", CLAIM_REWRITE_FIELDS, rewrite_rows)


def build_workspace_run_card_files(workspace: Path, out: Path):
    candidates = [
        workspace.parent / "run_cards",
        workspace / "run_cards",
    ]
    source = None
    for candidate in candidates:
        if candidate.exists():
            source = candidate
            break
    if source is None:
        write_csv(out / "paper_tables" / "table_benchmark_run_cards.csv", RUN_CARD_FIELDS, [])
        write_csv(out / "paper_tables" / "table_run_card_artifact_links.csv", RUN_CARD_LINK_FIELDS, [])
        return
    target = ensure_dir(out / "run_cards")
    for path in sorted(source.rglob("*")):
        if path.is_file():
            copy_file(path, target / path.relative_to(source))
    summary_rows = read_csv(source / "run_card_summary.csv")
    link_rows = read_csv(source / "run_card_artifact_links.csv")
    write_csv(out / "paper_tables" / "table_benchmark_run_cards.csv", RUN_CARD_FIELDS, summary_rows)
    write_csv(out / "paper_tables" / "table_run_card_artifact_links.csv", RUN_CARD_LINK_FIELDS, link_rows)


def build_workspace_contract_files(workspace: Path, out: Path):
    candidates = [
        workspace.parent / "contracts",
        workspace / "contracts",
    ]
    for candidate in candidates:
        if not candidate.exists():
            continue
        target = ensure_dir(out / "contracts")
        for path in sorted(candidate.glob("*.schema.json")):
            copy_file(path, target / path.name)
        for name in ["task_contract.yaml", "contract_validation_report.json", "contract_validation_report.md"]:
            src = candidate / name
            if src.exists():
                copy_file(src, target / name)
        return


def build_workspace_evaluation_files(workspace: Path, out: Path):
    run_root = workspace.parent
    for root_name in ["evaluation_truth", "evaluation"]:
        source = run_root / root_name
        if not source.exists():
            continue
        target = ensure_dir(out / root_name)
        for path in sorted(source.rglob("*")):
            if path.is_file():
                copy_file(path, target / path.relative_to(source))
    source_paper = run_root / "paper_tables"
    if source_paper.exists():
        for path in sorted(source_paper.glob("table_*evaluation*.csv")) + sorted(source_paper.glob("table_*physics*.csv")) + sorted(source_paper.glob("table_*reference*.csv")) + sorted(source_paper.glob("table_*trajectory*.csv")) + sorted(source_paper.glob("table_truth*.csv")):
            if path.is_file():
                copy_file(path, out / "paper_tables" / path.name)


def build_agent_understanding_files(out: Path, cases):
    root = ensure_dir(out / "agent_understanding")
    rows = []
    for case in cases:
        slug = case["slug"]
        target = ensure_dir(root / slug)
        agent_dir = _agent_run_dir_for_case(case)
        workspace = _case_workspace(case)
        for name in AGENT_UNDERSTANDING_ARTIFACTS:
            row = {
                "case_slug": slug,
                "artifact": name,
                "artifact_package_path": f"agent_understanding/{slug}/{name}",
                "source_agent_path": "unavailable",
                "status": "missing",
                "notes": "required Agent source-understanding/probe artifact is missing",
            }
            if agent_dir is not None:
                source = agent_dir / name
                try:
                    row["source_agent_path"] = source.relative_to(workspace).as_posix() if workspace else source.name
                except Exception:
                    row["source_agent_path"] = source.name
                if source.exists():
                    copy_file(source, target / name)
                    row["status"] = "available"
                    row["notes"] = "copied from Agent run directory"
            else:
                row["notes"] = "agent run directory unavailable"
            rows.append(row)
    write_csv(
        root / "agent_understanding_manifest.csv",
        ["case_slug", "artifact", "artifact_package_path", "source_agent_path", "status", "notes"],
        rows,
    )
    write_csv(
        out / "paper_tables" / "table_agent_source_understanding_artifacts.csv",
        ["case_slug", "artifact", "artifact_package_path", "source_agent_path", "status", "notes"],
        rows,
    )


def build_execution_limited_files(out: Path, cases):
    root = ensure_dir(out / "execution_limited")
    manifest_rows = []
    combined_rows = []
    for case in cases:
        slug = case["slug"]
        agent_dir = _agent_run_dir_for_case(case)
        target = ensure_dir(root / slug)
        workspace = _case_workspace(case)
        for name in EXECUTION_LIMITED_ARTIFACTS:
            row = {
                "case_slug": slug,
                "artifact": name,
                "artifact_package_path": f"execution_limited/{slug}/{name}",
                "source_agent_path": "unavailable",
                "status": "missing",
                "notes": "required execution-limited status artifact is missing",
            }
            if agent_dir is not None:
                source = agent_dir / name
                try:
                    row["source_agent_path"] = source.relative_to(workspace).as_posix() if workspace else source.name
                except Exception:
                    row["source_agent_path"] = source.name
                if source.exists():
                    copy_file(source, target / name)
                    row["status"] = "available"
                    row["notes"] = "copied from Agent run directory"
                    for limited in read_csv(source):
                        combined = dict(limited)
                        combined.setdefault("case_slug", slug)
                        combined_rows.append(combined)
            else:
                row["notes"] = "agent run directory unavailable"
            manifest_rows.append(row)
    write_csv(
        root / "execution_limited_manifest.csv",
        ["case_slug", "artifact", "artifact_package_path", "source_agent_path", "status", "notes"],
        manifest_rows,
    )
    if combined_rows:
        fieldnames = []
        for row in combined_rows:
            for key in row.keys():
                if key not in fieldnames:
                    fieldnames.append(key)
        write_csv(root / "execution_limited_summary.csv", fieldnames, combined_rows)
        write_csv(out / "paper_tables" / "table_execution_limited_summary.csv", fieldnames, combined_rows)
    else:
        write_csv(
            root / "execution_limited_summary.csv",
            [
                "case_slug",
                "combo_id",
                "execution_limited_status",
                "reason",
                "formal_execution_allowed",
                "normalized_telemetry_row_written",
                "paper_use_level",
                "recommended_final_status",
                "notes",
            ],
            [],
        )
        write_csv(
            out / "paper_tables" / "table_execution_limited_summary.csv",
            [
                "case_slug",
                "combo_id",
                "execution_limited_status",
                "reason",
                "formal_execution_allowed",
                "normalized_telemetry_row_written",
                "paper_use_level",
                "recommended_final_status",
                "notes",
            ],
            [],
        )


def _graph_evidence_label(node):
    if not node:
        return "unavailable"
    evidence = node.get("evidence", []) or []
    if not evidence:
        return "unavailable"
    return "; ".join(str(ev.get("location_label", "unavailable")) for ev in evidence[:3])


def _find_graph_node_for_requirement(graph, requirement_id, node_types=None):
    tokens = [str(requirement_id or "").lower()]
    for node in graph.get("nodes", []):
        if node_types and node.get("node_type") not in node_types:
            continue
        text = " ".join(
            str(node.get(key, ""))
            for key in ["node_id", "node_type", "label", "canonical_requirement", "satisfies_contract_field"]
        ).lower()
        if any(token and token in text for token in tokens):
            return node
    return None


def build_workspace_capability_graph_files(workspace: Path, out: Path, cases):
    root = ensure_dir(out / "capability_graph")
    summary_rows = []
    coverage_rows = []
    adapter_rows = []
    validation_rows = []
    for case in cases:
        slug = case["slug"]
        agent_dir = _agent_run_dir_for_case(case)
        target = ensure_dir(root / slug)
        graph = {}
        validation = {}
        if agent_dir is not None:
            for name in CAPABILITY_GRAPH_ARTIFACTS + ["capability_graph_validation_findings.csv"]:
                src = agent_dir / name
                if src.exists():
                    copy_file(src, target / name)
            graph_path = agent_dir / "solver_capability_graph.json"
            if graph_path.exists():
                try:
                    graph = read_json(graph_path)
                except Exception:
                    graph = {}
            validation_path = agent_dir / "capability_graph_validation_report.json"
            if validation_path.exists():
                try:
                    validation = read_json(validation_path)
                except Exception:
                    validation = {}
            for row in read_csv(agent_dir / "capability_graph_guided_adapter_check.csv"):
                complete = {field: row.get(field, "") for field in ADAPTER_CHECK_FIELDS}
                adapter_rows.append(complete)
            for finding in (validation.get("findings", []) or []):
                validation_rows.append({field: finding.get(field, "") for field in VALIDATION_FINDING_FIELDS})

        nodes = graph.get("nodes", []) if graph else []
        summary = graph.get("graph_summary", {}) if graph else {}
        summary_rows.append(
            {
                "solver": graph.get("solver", {}).get("name", case["meta"].get("solver", "unavailable")) if graph else case["meta"].get("solver", "unavailable"),
                "case_slug": graph.get("case", {}).get("case_slug", slug) if graph else slug,
                "graph_status": graph.get("graph_status", "missing") if graph else "missing",
                "node_count": summary.get("node_count", len(nodes)),
                "edge_count": summary.get("edge_count", len(graph.get("edges", [])) if graph else 0),
                "native_driver_count": summary.get("native_driver_count", len([n for n in nodes if n.get("node_type") == "NativeDriver"])),
                "unsupported_count": summary.get("unsupported_count", len([n for n in nodes if n.get("status") == "unavailable"])),
                "author_decision_count": summary.get("author_decision_count", len([n for n in nodes if n.get("status") == "requires_author_decision"])),
                "validation_status": validation.get("status", "unavailable"),
                "report": "capability_graph/{}/capability_graph_report.md".format(slug),
            }
        )
        for req in graph.get("canonical_requirements", []) if graph else []:
            node = _find_graph_node_for_requirement(graph, req.get("requirement_id"))
            coverage_rows.append(
                {
                    "solver": graph.get("solver", {}).get("name", "unavailable"),
                    "case_slug": slug,
                    "requirement_type": req.get("requirement_type", "canonical"),
                    "requirement_id": req.get("requirement_id", "unavailable"),
                    "mapped_node": node.get("node_id", "unavailable") if node else "unavailable",
                    "status": node.get("status", "missing") if node else "missing",
                    "evidence": _graph_evidence_label(node),
                    "author_review_required": "yes" if node and node.get("status") == "requires_author_decision" else "no" if node else "yes",
                }
            )
        for req in graph.get("telemetry_requirements", []) if graph else []:
            field = req.get("required_field", "unavailable")
            node = _find_graph_node_for_requirement(graph, field)
            coverage_rows.append(
                {
                    "solver": graph.get("solver", {}).get("name", "unavailable"),
                    "case_slug": slug,
                    "requirement_type": "telemetry",
                    "requirement_id": field,
                    "mapped_node": node.get("node_id", "unavailable") if node else "unavailable",
                    "status": node.get("status", "missing") if node else "missing",
                    "evidence": _graph_evidence_label(node),
                    "author_review_required": "yes" if node and node.get("status") == "requires_author_decision" else "no" if node else "yes",
                }
            )
    write_csv(out / "paper_tables" / "table_solver_capability_graph_summary.csv", GRAPH_SUMMARY_FIELDS, summary_rows)
    write_csv(out / "paper_tables" / "table_capability_requirement_coverage.csv", REQUIREMENT_COVERAGE_FIELDS, coverage_rows)
    write_csv(out / "paper_tables" / "table_capability_graph_validation_findings.csv", VALIDATION_FINDING_FIELDS, validation_rows)
    write_csv(out / "paper_tables" / "table_adapter_field_support.csv", ADAPTER_CHECK_FIELDS, adapter_rows)


def build_workspace(workspace: Path, output: Path):
    if output.exists():
        shutil.rmtree(str(output))
    ensure_dir(output)
    project, source_labels, raw_private, cases = load_workspace(workspace)
    build_framework_schema(output)
    build_readmes(output, project)
    build_case_files(output, cases)
    build_indexes(output, source_labels, raw_private, cases)
    build_paper_tables(output, project, cases)
    build_workspace_review_tables(workspace, output)
    build_workspace_scene_integrity_files(workspace, output)
    build_workspace_execution_supervision_files(workspace, output)
    build_workspace_scene_verification_files(workspace, output)
    build_workspace_typed_claim_gate_files(workspace, output)
    build_workspace_run_card_files(workspace, output)
    build_workspace_contract_files(workspace, output)
    build_workspace_evaluation_files(workspace, output)
    build_agent_understanding_files(output, cases)
    build_execution_limited_files(output, cases)
    build_workspace_capability_graph_files(workspace, output, cases)
    build_overall_audit(output, project, cases)
    build_extended_process_artifacts(output, project, cases)
    build_figures(output, cases)
    build_workspace_human_review_files(workspace, output)
    build_public_release(output, project, cases)
    build_manifest(output)
