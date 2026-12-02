import json
import textwrap


FORBIDDEN_PHYSICAL_MODIFICATIONS = [
    "contact formulation",
    "friction law",
    "material model",
    "time integration scheme",
    "solver stopping criteria",
    "collision response logic",
]


DEFAULT_PROJECT = {
    "project_name": "Example ClothBenchAgent Workspace",
    "paper_title": "Human-in-the-Loop Agentic Benchmark Construction for Frictional Cloth Simulation",
    "workflow_name": "ClothBenchAgent",
    "chapter_map": {
        "chapter_3": "Agentic Framework",
        "chapter_4": "Cloth Simulation Cases",
        "chapter_5": "Workflow Evaluation",
        "chapter_6": "Discussion and Limitations",
    },
    "construction_mode_comparison": [
        {
            "construction_setting": "manual/no-agent construction",
            "repository_inspection": "no",
            "telemetry_instrumentation": "unavailable",
            "schema_enforcement": "no",
            "metric_safety_audit": "partial and author-dependent",
            "claim_boundary_audit": "manual and non-standardized",
            "traceable_artifact_store": "partial",
            "human_review_package": "not standardized",
            "main_limitation": "weak traceability and weak constraint over metric wording",
        },
        {
            "construction_setting": "script-only post-processing pipeline",
            "repository_inspection": "partial",
            "telemetry_instrumentation": "partial",
            "schema_enforcement": "partial",
            "metric_safety_audit": "limited to what scripts were predesigned to compute",
            "claim_boundary_audit": "limited or absent",
            "traceable_artifact_store": "partial",
            "human_review_package": "unavailable or not standardized",
            "main_limitation": "limited adaptability to heterogeneous solver outputs and evolving audit requirements",
        },
        {
            "construction_setting": "unconstrained chat-based assistance",
            "repository_inspection": "possible but unstructured",
            "telemetry_instrumentation": "not protocol-bound",
            "schema_enforcement": "no",
            "metric_safety_audit": "not guaranteed",
            "claim_boundary_audit": "not guaranteed",
            "traceable_artifact_store": "not guaranteed",
            "human_review_package": "not standardized",
            "main_limitation": "weak reproducibility and weak enforcement of forbidden physical modifications",
        },
        {
            "construction_setting": "ClothBenchAgent SAI-constrained workflow",
            "repository_inspection": "yes",
            "telemetry_instrumentation": "yes",
            "schema_enforcement": "yes",
            "metric_safety_audit": "yes",
            "claim_boundary_audit": "yes",
            "traceable_artifact_store": "yes",
            "human_review_package": "yes",
            "main_limitation": "still requires human confirmation for metric meaning and physical interpretation",
        },
    ],
    "global_limitations": [
        {
            "limitation": "Agent cannot validate physical correctness.",
            "affected_cases": "all",
            "risk": "Proxy values or completion flags may be misread as physical truth.",
            "mitigation": "Require human review for final metric definitions and interpretations.",
        },
        {
            "limitation": "Runtime measurements may not be hardware-independent.",
            "affected_cases": "all",
            "risk": "Readers may over-interpret implementation timing as absolute ranking.",
            "mitigation": "Use implementation-level timing language and note timing boundaries.",
        },
        {
            "limitation": "Some work logs may be reconstructed from artifacts rather than live action traces.",
            "affected_cases": "all",
            "risk": "Readers may assume fully native provenance capture.",
            "mitigation": "Disclose reconstructed-log boundary explicitly in limitations.",
        },
    ],
    "claim_to_evidence_mapping": [
        {
            "paper_claim": "The workflow supports telemetry-constrained non-physical instrumentation.",
            "supporting_artifacts": "table_instrumentation_patch_summary.csv; task_specs/*",
            "case_evidence": "fill case names",
            "evaluation_metric": "instrumentation patch coverage and generated output artifacts",
            "limitation": "does not imply physical-model modification or autonomous correctness validation",
            "human_review_required": "yes",
        },
        {
            "paper_claim": "The Simulation-Agent Interface constrains allowed and forbidden agent actions.",
            "supporting_artifacts": "framework_schema/task_spec_template.yaml; task_specs/*.yaml",
            "case_evidence": "all cases",
            "evaluation_metric": "presence of allowed_agent_actions and forbidden_physical_modifications",
            "limitation": "constraint compliance is documented through artifacts rather than formally verified runtime enforcement",
            "human_review_required": "yes",
        },
        {
            "paper_claim": "The workflow generates benchmark-level artifacts rather than agent-certified physical correctness.",
            "supporting_artifacts": "README.md; overall_agentic_workflow_audit.md; table_agent_limitations_paper_safe.csv",
            "case_evidence": "all cases",
            "evaluation_metric": "artifact chain completeness and human review checkpoints",
            "limitation": "final physical interpretation remains external to the agent",
            "human_review_required": "yes",
        },
        {
            "paper_claim": "The workflow improves metric audit and terminology safety.",
            "supporting_artifacts": "table_before_after_metric_audit.csv; table_error_discovery_paper_safe.csv",
            "case_evidence": "fill case names",
            "evaluation_metric": "number of corrected metric interpretations and wording-boundary fixes",
            "limitation": "corrections remain human-reviewed rather than automatically certified",
            "human_review_required": "yes",
        },
        {
            "paper_claim": "Human review remains necessary for physical interpretation.",
            "supporting_artifacts": "table_human_review_checkpoints.csv; table_human_review_outcomes_author_confirmed.csv",
            "case_evidence": "all cases",
            "evaluation_metric": "open review checkpoints and author-confirmation status",
            "limitation": "many items may remain requires final author confirmation",
            "human_review_required": "yes",
        },
    ],
    "failure_modes_and_mitigations": [
        {
            "failure_mode": "metric overclaiming",
            "example_case": "fill case name",
            "risk_to_benchmark": "agent output may be written as a stronger physical conclusion than supported",
            "mitigation": "bind claims to audit-reviewed benchmark artifacts and require human wording confirmation",
            "human_review_role": "confirm that final prose does not exceed artifact evidence",
        },
        {
            "failure_mode": "proxy misinterpretation",
            "example_case": "fill case name",
            "risk_to_benchmark": "external diagnostic proxies may be misread as strict contact guarantees",
            "mitigation": "enforce diagnostic-proxy naming and explicit limitations in audit reports",
            "human_review_role": "confirm proxy terminology in manuscript text and captions",
        },
        {
            "failure_mode": "missing telemetry",
            "example_case": "fill case name",
            "risk_to_benchmark": "cost trends or failure states may be underreported",
            "mitigation": "instrument non-physical telemetry exporters and mark unavailable fields explicitly",
            "human_review_role": "confirm whether unavailable fields block a paper claim",
        },
        {
            "failure_mode": "local path leakage",
            "example_case": "all",
            "risk_to_benchmark": "artifact package may disclose machine-specific provenance",
            "mitigation": "generate public-release and paper-safe tables with source labels and artifact labels only",
            "human_review_role": "verify no local paths remain in publication-facing materials",
        },
        {
            "failure_mode": "incomplete human review",
            "example_case": "all",
            "risk_to_benchmark": "agent recommendations may be mistaken for final scientific conclusions",
            "mitigation": "track requires-final-author-confirmation status explicitly",
            "human_review_role": "close open checkpoints before final submission",
        },
        {
            "failure_mode": "unverified physical-code modification",
            "example_case": "all",
            "risk_to_benchmark": "non-physical instrumentation could be misreported as solver-logic modification",
            "mitigation": "record physical_logic_modified as No or requires author verification only",
            "human_review_role": "verify borderline cases before publication",
        },
    ],
}


DEFAULT_CASE = {
    "case_name": "Example Case",
    "task_id": "case01_example",
    "task_type": "artifact_construction",
    "mode": "artifact-construction mode",
    "solver": "ExampleSolver",
    "scene": "Example scene",
    "input_labels": [
        "example execution artifacts",
        "example instrumented outputs",
    ],
    "required_outputs": [
        "example benchmark-level summary",
        "example audit report",
    ],
    "allowed_agent_actions": [
        "repository inspection",
        "non-physical telemetry instrumentation",
        "export standardization",
        "parser generation",
        "summary construction",
        "audit-package generation",
    ],
    "forbidden_physical_modifications": FORBIDDEN_PHYSICAL_MODIFICATIONS,
    "required_telemetry": [
        "frame",
        "time",
        "step_time_ms",
        "status_flag",
    ],
    "required_benchmark_artifacts": [
        "task spec",
        "telemetry index row",
        "audit report",
        "paper-safe table row",
    ],
    "success_criteria": [
        "required telemetry is traceable",
        "required benchmark artifacts are generated",
        "human review checkpoints are prepared",
    ],
    "failure_conditions": [
        "required telemetry unavailable",
        "required benchmark artifacts unavailable",
        "metric-safety or claim-boundary risk unresolved",
        "human review checkpoint not prepared",
    ],
    "human_review_checkpoints": [
        "confirm metric wording",
        "confirm fairness boundary",
    ],
    "agent_output_label": "benchmark-level example artifact package",
    "notes": "benchmark-level artifacts generated through the ClothBenchAgent workflow from solver repositories, agent-instrumented outputs, and case-study execution artifacts.",
    "completeness": {
        "raw_data": "yes",
        "task_spec": "yes",
        "normalized_telemetry": "yes",
        "audit_report": "yes",
        "plot_source_csv": "no",
        "keyframes": "no",
        "human_review": "yes",
        "final_paper_table": "yes",
    },
    "telemetry_coverage": {
        "frame": "yes",
        "time": "yes",
        "step_time": "yes",
        "iterations": "unavailable",
        "contact_proxy": "unavailable",
        "energy_or_kinetic": "unavailable",
        "geometry_proxy": "unavailable",
        "status_or_failure_report": "yes",
        "mesh_or_keyframe": "unavailable",
        "missing_fields": "fill missing fields or write unavailable",
    },
    "instrumentation_summary": {
        "missing_required_telemetry": "fill missing telemetry",
        "modified_file_type": "logging routine / telemetry exporter / parser / audit script",
        "agent_patch_description": "describe telemetry parser generation, export standardization, summary construction, and audit-package generation",
        "physical_logic_modified": "requires author verification",
        "generated_output_artifact": "benchmark-level example artifact package",
        "human_verification": "requires final author confirmation",
        "evidence_location": "source label + case audit report",
    },
    "solver_capability": {
        "repository_inspection": "requires author verification",
        "runner_or_entrypoint": "unavailable",
        "build_status": "unavailable",
        "batch_or_headless_support": "unavailable",
        "supported_scene_config": ["native scene config or runner arguments"],
        "supported_telemetry": ["frame", "time", "status_flag"],
        "missing_capabilities": ["not recorded"],
        "human_review_required": "yes",
        "notes": "capability discovery is recorded before scene mapping",
    },
    "canonical_scene_spec": {
        "scene_id": "human_defined_example_scene",
        "scene_family": "example cloth/contact benchmark",
        "physical_parameters": {
            "friction": "requires author specification",
            "material": "requires author specification",
            "time_step": "requires author specification",
        },
        "geometry": "requires author specification",
        "boundary_conditions": "requires author specification",
        "motion_protocol": "requires author specification",
        "time_horizon": "requires author specification",
        "telemetry_requirements": ["frame", "time", "step_time_ms", "status_flag"],
        "human_defined": "yes",
        "notes": "agent may map this spec but may not autonomously change physical parameters",
    },
    "scene_mapping": [
        {
            "canonical_field": "scene_id",
            "canonical_value": "human_defined_example_scene",
            "solver_native_location": "native runner / scene config",
            "mapping_status": "requires author verification",
            "adapter_action": "locate, bind, and archive native scene configuration",
            "physical_parameter_changed": "no",
            "human_review_required": "yes",
            "notes": "all physical parameter changes require human review",
        }
    ],
    "preflight_check": [
        {
            "check_item": "runner or entrypoint located",
            "status": "requires author verification",
            "evidence": "source inspection log",
            "blocking": "yes if unavailable",
            "notes": "do not guess solver invocation when entrypoint is absent",
        }
    ],
    "execution_provenance": {
        "command": "unavailable",
        "cwd": "unavailable",
        "environment_summary": "unavailable",
        "source_snapshot_hash": "unavailable",
        "runner_or_adapter_hash": "unavailable",
        "config_hash": "unavailable",
        "output_directory": "unavailable",
        "returncode": "unavailable",
        "status": "unavailable",
        "physical_logic_modified": "no",
        "notes": "provenance lock is populated when execution mode is run",
    },
    "claim_gate": [
        {
            "paper_claim": "Agent can orchestrate solver execution and construct benchmark artifacts for this case.",
            "supporting_artifact": "task spec; run manifest; audit report",
            "gate_status": "allowed with human-review wording",
            "allowed_wording": "execution orchestration and artifact construction",
            "blocked_wording": "agent-certified physical correctness",
            "human_review_required": "yes",
            "notes": "claim gate prevents overclaiming execution status as physical correctness",
        }
    ],
    "before_after_metric_audit": [
        {
            "initial_risk_or_unsafe_interpretation": "fill initial risk",
            "agent_assisted_audit_finding": "fill finding",
            "revised_metric_or_wording": "fill revision",
            "benchmark_artifact_updated": "fill updated artifact",
            "human_decision": "requires final author confirmation",
        }
    ],
    "action_trace_examples": [
        {
            "step_index": 1,
            "agent_action": "inspect repository and execution artifacts",
            "input_artifact": "example execution artifacts",
            "output_artifact": "artifact inventory",
            "human_check": "required",
        },
        {
            "step_index": 2,
            "agent_action": "construct paper-safe summary artifacts",
            "input_artifact": "artifact inventory",
            "output_artifact": "benchmark-level example artifact package",
            "human_check": "required",
        },
    ],
    "human_review_outcomes": [
        {
            "review_item": "confirm metric wording",
            "agent_generated_recommendation": "benchmark-level example artifact package",
            "author_decision": "requires final author confirmation",
            "final_status": "requires final author confirmation",
            "manuscript_action": "confirm wording before submission",
            "notes": "unavailable",
        }
    ],
}


def json_text(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def audit_report_template(case_name):
    return textwrap.dedent(
        f"""
        # {case_name} Audit Report

        ## Scope
        Describe what was audited and what the benchmark-level artifact package contains.

        ## Available telemetry
        - fill telemetry availability

        ## Metric and proxy boundary
        - describe whether quantities are direct solver exports, external diagnostic proxies, or unavailable

        ## Human review boundary
        - final physical interpretation remains under human review

        ## Notes
        - unavailable or not recorded should be used when evidence is missing
        """
    ).strip() + "\n"


def case_summary_template(case_name):
    return textwrap.dedent(
        f"""
        # {case_name} Summary

        ## What the agent did
        - fill summary of artifact-construction actions

        ## Solver-logic boundary
        - Agent did not modify physical solver logic.
        - Agent only modified or organized instrumentation, export, parsing, post-processing, and audit artifacts.

        ## Human review
        - fill required human review items
        """
    ).strip() + "\n"


def human_review_template(case_name):
    return textwrap.dedent(
        f"""
        # Human Review: {case_name}

        ## Review items
        - [ ] fill review item

        ## Provisional status
        - requires final author confirmation
        """
    ).strip() + "\n"


DEFAULT_WORK_LOG = {
    "task_id": "case01_example",
    "case_name": "Example Case",
    "agent_actions": [
        "repository inspection",
        "telemetry instrumentation planning",
        "parser generation",
        "artifact construction",
    ],
    "files_inspected": ["unavailable"],
    "files_created": ["unavailable"],
    "scripts_generated": ["unavailable"],
    "commands_executed": ["not recorded"],
    "issues_detected": ["unavailable"],
    "warnings": [
        "Agent did not validate physical correctness autonomously.",
        "Agent did not modify physical solver logic in the benchmark-facing interpretation of this case.",
    ],
    "human_review_items": ["confirm metric wording"],
    "final_status": "requires final author confirmation",
    "notes": "This work log may be native, reconstructed, or partially recorded; if unclear, state not recorded or requires author verification.",
}
