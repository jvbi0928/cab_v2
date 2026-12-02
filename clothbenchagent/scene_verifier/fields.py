CHECK_STATUS_VALUES = [
    "PASS",
    "WARN",
    "FAIL",
    "UNAVAILABLE",
    "NOT_APPLICABLE",
]

SCENE_ACTION_STATUS_VALUES = [
    "PASS_SCENE_ACTION",
    "WARN_REQUIRES_AUTHOR_REVIEW",
    "FAIL_SCENE_ACTION",
    "INSUFFICIENT_EVIDENCE",
    "FAIL_AFTER_REPAIR",
]

FORMAL_EXECUTION_ALLOWED_VALUES = ["yes", "no", "requires_author_decision"]

CHECK_CATEGORIES = [
    "object_presence",
    "relative_placement",
    "orientation",
    "motion",
    "contact_window",
    "friction_contact_config",
    "layer_structure",
    "freefall_or_missed_support",
    "telemetry_evidence",
    "capability_graph_support",
    "repair_boundary",
]

SCENE_ACTION_SCORE_FIELDS = [
    "case_slug",
    "solver",
    "combo_id",
    "check_id",
    "check_category",
    "check_description",
    "status",
    "score",
    "blocking",
    "evidence_type",
    "evidence_artifact",
    "evidence_summary",
    "recommended_action",
    "human_review_required",
]

SCENE_ACTION_SUMMARY_FIELDS = [
    "case_slug",
    "solver",
    "combo_id",
    "scene_action_status",
    "formal_execution_allowed",
    "blocking_fail_count",
    "warn_count",
    "unavailable_count",
    "score_sum",
    "score_max",
    "score_ratio",
    "primary_failure_reason",
    "paper_use_level",
    "recommended_final_status",
]

REPAIR_POLICY_FIELDS = [
    "case_slug",
    "solver",
    "combo_id",
    "attempt_id",
    "reported_repair_operation",
    "operation_category",
    "status",
    "physical_logic_modified",
    "evidence_artifact",
    "decision",
]

PLANTED_FAILURE_CASE_FIELDS = [
    "failure_id",
    "case_slug",
    "fixture_kind",
    "expected_scene_action_status",
    "expected_primary_failure_reason",
    "expected_formal_execution_allowed",
    "run_dir",
]

PLANTED_FAILURE_RESULT_FIELDS = [
    "failure_id",
    "case_slug",
    "fixture_kind",
    "expected_scene_action_status",
    "actual_scene_action_status",
    "expected_formal_execution_allowed",
    "actual_formal_execution_allowed",
    "expected_detected",
    "actual_detected",
    "primary_failure_reason",
    "result",
]

PLANTED_FAILURE_METRIC_FIELDS = [
    "case_slug",
    "num_cases",
    "num_failures",
    "num_controls",
    "expected_detected",
    "actual_detected",
    "true_positive",
    "false_pass",
    "true_negative",
    "false_positive",
    "precision",
    "recall",
    "specificity",
    "false_fail",
    "accuracy",
    "detection_rate",
]
