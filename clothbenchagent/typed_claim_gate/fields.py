EVIDENCE_TYPES = [
    "E_CONTRACT",
    "E_CAPABILITY_GRAPH",
    "E_SCENE_ACTION",
    "E_REPAIR_BOUNDARY",
    "E_EXECUTION",
    "E_EXECUTION_LIMITED",
    "E_TELEMETRY",
    "E_PROXY",
    "E_VISUAL",
    "E_FAILURE",
    "E_HUMAN_REVIEW",
    "E_SEMANTIC_AUDIT",
    "E_PUBLIC_RELEASE",
    "E_UNAVAILABLE",
]

CLAIM_TYPES = [
    "C_TASK_BOUNDARY",
    "C_AGENT_ACTION_BOUNDARY",
    "C_REPOSITORY_CAPABILITY",
    "C_NATIVE_DRIVER_DISCOVERY",
    "C_SCENE_MAPPING",
    "C_SCENE_ACTION_EVIDENCED",
    "C_EXECUTION_COMPLETION",
    "C_EXECUTION_LIMITATION",
    "C_TELEMETRY_COVERAGE",
    "C_DIAGNOSTIC_PROXY",
    "C_VISUAL_QUALITATIVE",
    "C_SCALABILITY_LIMITED",
    "C_CAPABILITY_BOUNDARY",
    "C_PHYSICAL_CORRECTNESS",
    "C_STRICT_NONPENETRATION",
    "C_EXACT_FRICTION_VALIDATION",
    "C_GENERAL_SOLVER_RANKING",
    "C_AUTONOMOUS_VALIDATION",
    "C_THEORY_VALIDATION",
    "C_UNKNOWN",
]

RULE_STATUS_VALUES = [
    "ALLOW",
    "ALLOW_WITH_HUMAN_REVIEW",
    "ALLOW_WITH_LIMITED_WORDING",
    "BLOCK",
    "REVIEW",
    "REQUIRES_AUTHOR_DECISION",
    "INSUFFICIENT_EVIDENCE",
]

PAPER_USE_DECISION_VALUES = [
    "main_text_allowed",
    "main_text_allowed_with_revision",
    "supplementary_only",
    "limitation_or_capability_boundary",
    "execution_evidence_only",
    "not_used",
    "requires_author_decision",
    "blocked",
]

TYPED_EVIDENCE_FIELDS = [
    "evidence_id",
    "evidence_type",
    "source_artifact",
    "case_slug",
    "solver",
    "combo_id",
    "status",
    "scope",
    "supports",
    "limitations",
    "human_review_status",
    "notes",
]

TYPED_CLAIM_FIELDS = [
    "claim_id",
    "claim_text",
    "claim_type",
    "case_slug",
    "solver",
    "combo_id",
    "paper_use_level",
    "source",
    "human_review_required",
    "notes",
]

EVIDENCE_RULE_FIELDS = [
    "evidence_type",
    "claim_type",
    "rule_status",
    "paper_use_decision",
    "safe_wording",
    "blocked_wording",
    "reason",
    "human_review_required",
]

CLAIM_RULE_FIELDS = [
    "claim_rule_id",
    "claim_rule_version",
    "claim_type",
    "required_all",
    "required_any",
    "contradictory_evidence",
    "permitted_scope",
    "missing_evidence_decision",
    "support_status",
    "paper_use_decision",
    "safe_wording",
    "human_review_required",
    "reason",
]

TYPED_CLAIM_REPORT_FIELDS = [
    "claim_id",
    "claim_text",
    "claim_type",
    "evidence_ids",
    "evidence_types",
    "evidence_scope_match",
    "rule_status",
    "paper_use_decision",
    "safe_wording",
    "blocked_wording",
    "reason",
    "human_review_required",
    "human_review_status",
    "source_artifacts",
    "claim_rule_id",
    "claim_rule_version",
    "decision_trace",
]

TYPED_CLAIM_VALIDATION_FIELDS = [
    "finding_id",
    "severity",
    "claim_id",
    "claim_type",
    "rule_status",
    "paper_use_level",
    "evidence_scope_match",
    "reason",
    "recommended_action",
]

CLAIM_REWRITE_FIELDS = [
    "claim_id",
    "unsafe_or_original_wording",
    "risk_type",
    "recommended_safe_wording",
    "required_evidence_type",
    "available_evidence_type",
    "human_review_required",
]

BENCHMARK_CASE_FIELDS = [
    "claim_id",
    "claim_text",
    "expected_claim_type",
    "expected_rule_status",
    "expected_safe_wording_contains",
    "notes",
]

BENCHMARK_RESULT_FIELDS = [
    "claim_id",
    "claim_text",
    "expected_claim_type",
    "actual_claim_type",
    "expected_rule_status",
    "actual_rule_status",
    "expected_safe_wording_contains",
    "safe_wording",
    "claim_type_correct",
    "rule_status_correct",
    "blocked_overclaim_detected",
    "false_allow",
    "false_block",
]

BENCHMARK_METRIC_FIELDS = [
    "num_cases",
    "correct_claim_type",
    "correct_rule_status",
    "blocked_overclaim_detected",
    "false_allow",
    "false_block",
    "accuracy",
    "block_recall",
    "allow_precision",
]

CLAIM_CORPUS_FIELDS = [
    "claim_id",
    "source_type",
    "source_path",
    "source_anchor",
    "claim_text",
    "claim_type",
    "solver",
    "task_id",
    "run_uid",
    "evidence_ids",
    "evidence_state",
    "corpus_split",
    "counterfactual_claim",
    "notes",
]

CLAIM_GOLD_FIELDS = CLAIM_CORPUS_FIELDS + [
    "gold_decision",
    "gold_rationale_code",
    "annotator_a",
    "annotator_b",
    "adjudicated_decision",
    "label_status",
]

CLAIM_VARIANT_PREDICTION_FIELDS = [
    "claim_id",
    "claim_type",
    "variant",
    "gold_decision",
    "predicted_decision",
    "correct",
    "false_allow",
    "false_block",
    "source_path",
    "evidence_state",
]

CLAIM_VARIANT_METRIC_FIELDS = [
    "variant",
    "metric",
    "claim_type",
    "numerator",
    "denominator",
    "value",
    "notes",
]

CLAIM_CONFUSION_FIELDS = [
    "variant",
    "claim_type",
    "gold_decision",
    "predicted_decision",
    "count",
]

EVIDENCE_PERTURBATION_FIELDS = [
    "perturbation_id",
    "base_claim_id",
    "claim_type",
    "evidence_state",
    "predicted_decision",
    "complete_decision",
    "monotonic",
    "provenance_consistent",
    "unsafe_promotion",
    "notes",
]
