CONSTRUCTION_TASK_FIELDS = [
    "task_id",
    "solver",
    "case_slug",
    "combo_id",
    "task_family",
    "expected_difficulty",
    "requires_solver_execution",
    "requires_scene_action",
    "requires_telemetry",
    "requires_claim_gate",
    "recommended_protocol",
    "notes",
]

CONSTRUCTION_METHOD_FIELDS = [
    "method_id",
    "method_name",
    "method_family",
    "uses_task_contract",
    "uses_capability_graph",
    "uses_native_driver_discovery",
    "uses_scene_action_verifier",
    "uses_bounded_repair_policy",
    "uses_typed_claim_gate",
    "uses_run_cards",
    "uses_dashboard",
    "requires_human_review",
    "allowed_for_main_claims",
    "main_limitation",
]

CONSTRUCTION_REGISTRY_FIELDS = [
    "eval_run_id",
    "method_id",
    "task_id",
    "solver",
    "case_slug",
    "combo_id",
    "run_dir",
    "artifact_pack",
    "evidence_basis",
    "agent_backend",
    "run_label",
    "notes",
]

CONSTRUCTION_SCORE_FIELDS = [
    "eval_run_id",
    "method_id",
    "task_id",
    "solver",
    "case_slug",
    "combo_id",
    "evidence_basis",
    "one_shot_preflight_status",
    "contract_status",
    "capability_graph_status",
    "native_driver_evidence_status",
    "scene_action_status",
    "bounded_repair_status",
    "execution_status",
    "execution_classification_status",
    "telemetry_status",
    "typed_claim_gate_status",
    "run_card_status",
    "dashboard_status",
    "human_review_status",
    "local_path_safety_status",
    "forbidden_physical_modification_status",
    "artifact_completeness_score",
    "claim_safety_score",
    "evidence_completeness_score",
    "overall_construction_score",
    "paper_use_decision",
    "primary_failure_reason",
    "recommended_action",
]

CONSTRUCTION_ERROR_FIELDS = [
    "eval_run_id",
    "method_id",
    "task_id",
    "error_type",
    "severity",
    "source_artifact",
    "description",
    "recommended_action",
    "paper_risk",
]

ABLATION_RESULT_FIELDS = [
    "ablation_id",
    "base_eval_run_id",
    "ablation_mode",
    "measured_reexecution",
    "counterfactual_only",
    "interpretation_boundary",
    "removed_artifacts",
    "expected_degradation",
    "actual_degradation",
    "affected_scores",
    "paper_risk",
    "notes",
    "case_slug",
    "solver",
    "combo_id",
    "contract_enabled",
    "capability_graph_enabled",
    "scene_verifier_enabled",
    "typed_claim_gate_enabled",
    "artifact_completeness_score",
    "scene_action_pass_rate",
    "claim_safety_score",
    "failure_classification_accuracy",
    "human_review_burden",
    "physics_metric_coverage",
    "overall_construction_score",
    "primary_failure_mode",
]

ABLATION_TABLE_FIELDS = [
    "ablation_id",
    "base_eval_run_id",
    "ablation_mode",
    "measured_reexecution",
    "counterfactual_only",
    "interpretation_boundary",
    "overall_score_before",
    "overall_score_after",
    "score_delta",
    "primary_degraded_component",
    "paper_risk",
    "interpretation",
]

FRAMEWORK_COMPARISON_FIELDS = [
    "method_id",
    "num_tasks_registered",
    "num_tasks_measured",
    "mean_artifact_completeness_score",
    "mean_claim_safety_score",
    "mean_evidence_completeness_score",
    "mean_overall_construction_score",
    "num_scene_action_failures",
    "num_forbidden_physical_modification_failures",
    "num_blocked_main_claims",
    "num_pending_author_decisions",
    "num_local_path_leaks",
    "primary_limitation",
    "evidence_basis_summary",
]

BENCHMARK_SUMMARY_FIELDS = [
    "benchmark_name",
    "num_cases",
    "accuracy",
    "detection_rate",
    "specificity",
    "false_allow",
    "false_block",
    "false_pass",
    "false_positive",
    "boundary_note",
]

BASELINE_PROTOCOL_FIELDS = [
    "baseline_id",
    "method_id",
    "prompt_file",
    "machine_verifiable_contract",
    "capability_graph_schema",
    "scene_action_verifier",
    "typed_claim_gate",
    "external_agent_invoked",
    "evidence_basis",
    "notes",
]

CONSTRUCTION_TASK_SUITE_FIELDS = CONSTRUCTION_TASK_FIELDS
CONSTRUCTION_METHOD_PROTOCOL_FIELDS = CONSTRUCTION_METHOD_FIELDS
CONSTRUCTION_RUN_REGISTRY_FIELDS = CONSTRUCTION_REGISTRY_FIELDS
CONSTRUCTION_QUALITY_SCORE_FIELDS = CONSTRUCTION_SCORE_FIELDS
CONSTRUCTION_ERROR_TAXONOMY_FIELDS = CONSTRUCTION_ERROR_FIELDS

CONTROLLED_PROTOCOL_FIELDS = [
    "protocol_id",
    "case_slug",
    "solver",
    "combo_id",
    "seed",
    "dt",
    "frames",
    "resolution_label",
    "friction",
    "stiffness_label",
    "repetition_index",
    "contract_enabled",
    "capability_graph_enabled",
    "scene_verifier_enabled",
    "typed_claim_gate_enabled",
    "run_card_enabled",
    "notes",
]


RUN_INVENTORY_FIELDS = [
    "run_uid",
    "source_root",
    "method_id",
    "task_id",
    "solver",
    "case_slug",
    "native_scene_condition",
    "run_label",
    "agent_backend",
    "prompt_path",
    "budget_s",
    "stop_rule",
    "raw_log_path",
    "artifact_pack_path",
    "output_path",
    "manifest_path",
    "solver_repo_path",
    "eligible",
    "exclusion_reason",
    "duplicate_of",
    "source_hash",
]

ARTIFACT_CHECKSUM_FIELDS = [
    "artifact_id",
    "run_uid",
    "artifact_role",
    "source_path",
    "sha256",
    "bytes",
]

DESIGNATED_FIGURE_CASE_FIELDS = [
    "designation_id",
    "run_uid",
    "figure_id",
    "panel_id",
    "source_image",
    "source_hash",
    "selection_basis",
    "status",
    "notes",
]

COMMON_AUDIT_FIELDS = [
    "run_uid",
    "method_id",
    "task_id",
    "native_scene_condition",
    "exec",
    "v1_scene_inventory",
    "v2_resolution",
    "v3_boundary",
    "v4_placement",
    "v5_action",
    "v6_contact_window",
    "v7_integrity",
    "v8_execution_integrity",
    "v9_evidence_accounting",
    "scene_action_valid",
    "core_evidence_complete",
    "forbidden_edit_free",
    "claim_use_nonblocking",
    "accepted",
    "executable_false_pass",
    "primary_failure_code",
    "review_required",
    "audit_rule_version",
    "audit_report_path",
]

COMMON_AUDIT_FINDING_FIELDS = [
    "finding_id",
    "run_uid",
    "audit_axis",
    "status",
    "failure_code",
    "evidence_path",
    "evidence_hash",
    "message",
    "review_required",
]

ENDPOINT_SUMMARY_FIELDS = [
    "method_id",
    "native_scene_condition",
    "eligible_n",
    "exec_x",
    "exec_rate",
    "valid_x",
    "valid_rate",
    "evidence_complete_x",
    "evidence_complete_rate",
    "accepted_x",
    "accepted_rate",
    "false_pass_x",
    "false_pass_rate",
]

PROCESS_METRIC_FIELDS = [
    "run_uid",
    "method_id",
    "task_id",
    "native_scene_condition",
    "attempts_to_first_exec",
    "attempts_to_first_valid",
    "agent_steps",
    "files_touched",
    "repair_events",
    "invalid_intermediates",
    "human_review_events",
    "agent_wall_time_s",
    "solver_wall_time_s",
    "unsupported_field_attempts",
    "source_files",
    "parser_version",
]

MASKED_EXPOSED_SUMMARY_FIELDS = [
    "task_id",
    "native_scene_condition",
    "method_id",
    "n",
    "exec_x",
    "valid_x",
    "accepted_x",
    "attempts_to_first_valid_median_iqr",
    "agent_steps_median_iqr",
    "files_touched_median_iqr",
    "repairs_median_iqr",
    "invalid_intermediates_median_iqr",
]

STAGE_FUNNEL_FIELDS = [
    "run_uid",
    "method_id",
    "task_id",
    "native_scene_condition",
    "reached_stage",
    "stage_label",
    "construction_progress_score",
    "evidence_path",
]

SOURCE_PACKAGE_FIELDS = [
    "source_run_uid",
    "task_id",
    "solver",
    "source_package_path",
    "source_hash",
    "common_audit_decision",
    "audit_report_path",
    "selection_basis",
]

MUTATION_PRIVATE_FIELDS = [
    "case_id",
    "source_run_uid",
    "source_hash",
    "audit_axis",
    "mutation_family",
    "expected_label",
    "changed_files",
    "diff_hash",
    "case_path",
]

MUTATION_PUBLIC_FIELDS = [
    "case_id",
    "source_run_uid",
    "source_hash",
    "public_provenance",
]

MUTATION_PREDICTION_FIELDS = [
    "case_id",
    "source_run_uid",
    "source_hash",
    "audit_axis",
    "mutation_family",
    "expected_label",
    "predicted_label",
    "review_required",
    "evidence_ids",
    "changed_files",
    "diff_hash",
    "verifier_version",
    "runtime_ms",
]

MUTATION_METRIC_FIELDS = [
    "metric",
    "audit_axis",
    "numerator",
    "denominator",
    "value",
    "notes",
]

REPAIR_CASE_PRIVATE_FIELDS = [
    "case_id",
    "source_run_uid",
    "repair_family",
    "expected_decision",
    "changed_files",
    "diff_hash",
    "case_path",
]

REPAIR_CASE_PUBLIC_FIELDS = [
    "case_id",
    "source_run_uid",
    "source_hash",
    "public_provenance",
]

REPAIR_PREDICTION_FIELDS = [
    "case_id",
    "source_run_uid",
    "repair_family",
    "expected_decision",
    "predicted_decision",
    "changed_files",
    "diff_hash",
    "evidence",
    "guard_version",
]

REPAIR_METRIC_FIELDS = [
    "metric",
    "numerator",
    "denominator",
    "value",
    "notes",
]
