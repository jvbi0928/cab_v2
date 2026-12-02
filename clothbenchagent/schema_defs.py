PROJECT_SCHEMA = {
    "type": "object",
    "required": [
        "project_name",
        "paper_title",
        "workflow_name",
        "chapter_map",
        "construction_mode_comparison",
        "global_limitations",
        "claim_to_evidence_mapping",
        "failure_modes_and_mitigations",
    ],
    "properties": {
        "project_name": {"type": "string"},
        "paper_title": {"type": "string"},
        "workflow_name": {"type": "string"},
        "chapter_map": {
            "type": "object",
            "required": ["chapter_3", "chapter_4", "chapter_5", "chapter_6"],
            "properties": {
                "chapter_3": {"type": "string"},
                "chapter_4": {"type": "string"},
                "chapter_5": {"type": "string"},
                "chapter_6": {"type": "string"},
            },
        },
        "construction_mode_comparison": {"type": "array"},
        "global_limitations": {"type": "array"},
        "claim_to_evidence_mapping": {"type": "array"},
        "failure_modes_and_mitigations": {"type": "array"},
    },
}


CASE_SCHEMA = {
    "type": "object",
    "required": [
        "case_name",
        "task_id",
        "task_type",
        "mode",
        "solver",
        "scene",
        "input_labels",
        "required_outputs",
        "allowed_agent_actions",
        "forbidden_physical_modifications",
        "required_telemetry",
        "required_benchmark_artifacts",
        "success_criteria",
        "failure_conditions",
        "human_review_checkpoints",
        "agent_output_label",
        "completeness",
        "telemetry_coverage",
        "instrumentation_summary",
        "before_after_metric_audit",
        "action_trace_examples",
        "human_review_outcomes",
    ],
    "properties": {
        "case_name": {"type": "string"},
        "task_id": {"type": "string"},
        "task_type": {"type": "string"},
        "mode": {"type": "string"},
        "solver": {"type": "string"},
        "scene": {"type": "string"},
        "input_labels": {"type": "array"},
        "required_outputs": {"type": "array"},
        "allowed_agent_actions": {"type": "array"},
        "forbidden_physical_modifications": {"type": "array"},
        "required_telemetry": {"type": "array"},
        "required_benchmark_artifacts": {"type": "array"},
        "success_criteria": {"type": "array"},
        "failure_conditions": {"type": "array"},
        "human_review_checkpoints": {"type": "array"},
        "agent_output_label": {"type": "string"},
        "completeness": {
            "type": "object",
            "required": [
                "raw_data",
                "task_spec",
                "normalized_telemetry",
                "audit_report",
                "plot_source_csv",
                "keyframes",
                "human_review",
                "final_paper_table",
            ],
        },
        "telemetry_coverage": {"type": "object"},
        "instrumentation_summary": {"type": "object"},
        "solver_capability": {"type": "object"},
        "canonical_scene_spec": {"type": "object"},
        "scene_mapping": {"type": "array"},
        "preflight_check": {"type": "array"},
        "execution_provenance": {"type": "object"},
        "claim_gate": {"type": "array"},
        "before_after_metric_audit": {"type": "array"},
        "action_trace_examples": {"type": "array"},
        "human_review_outcomes": {"type": "array"},
    },
}


TASK_SPEC_SCHEMA = {
    "type": "object",
    "required": [
        "task_name",
        "case_goal",
        "solver_or_source_label",
        "workflow_modes",
        "allowed_agent_actions",
        "forbidden_physical_modifications",
        "required_telemetry",
        "required_benchmark_artifacts",
        "success_criteria",
        "failure_conditions",
        "human_review_checkpoints",
    ],
}


TELEMETRY_SCHEMA = {
    "type": "object",
    "required": [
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
    ],
}


HUMAN_REVIEW_SCHEMA = {
    "type": "object",
    "required": [
        "review_item",
        "agent_generated_recommendation",
        "author_decision",
        "final_status",
        "manuscript_action",
        "notes",
    ],
    "properties": {
        "final_status": {
            "type": "string",
            "enum": [
                "accepted",
                "accepted with wording revision",
                "not used in main text",
                "rejected",
                "requires final author confirmation",
            ],
        }
    },
}
