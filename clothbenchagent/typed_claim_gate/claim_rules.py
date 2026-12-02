import copy

from .fields import EVIDENCE_RULE_FIELDS


def _rule(evidence_type, claim_type, rule_status, decision, safe, blocked, reason, human="no"):
    return {
        "evidence_type": evidence_type,
        "claim_type": claim_type,
        "rule_status": rule_status,
        "paper_use_decision": decision,
        "safe_wording": safe,
        "blocked_wording": blocked,
        "reason": reason,
        "human_review_required": human,
    }


SAFE_WORDING = {
    "C_EXECUTION_COMPLETION": "completed the benchmark horizon under the prescribed execution protocol",
    "C_SCENE_ACTION_EVIDENCED": "the intended scene/action was evidenced by probe artifacts and verifier reports",
    "C_DIAGNOSTIC_PROXY": "vertex-sampled diagnostic contact/geometry proxy",
    "C_EXECUTION_LIMITATION": "did not complete within the prescribed execution budget under this benchmark protocol",
    "C_CAPABILITY_BOUNDARY": "capability-boundary evidence under the tested protocol",
    "C_SCALABILITY_LIMITED": "high-contact-load scalability evidence under the tested environment and telemetry schema",
    "C_AGENT_ACTION_BOUNDARY": "Agent actions were bounded by contract, semantic audit, and human review",
    "C_REPOSITORY_CAPABILITY": "repository capability evidence recorded by the Solver Capability Graph",
    "C_NATIVE_DRIVER_DISCOVERY": "native driver discovery evidence recorded from repository inspection",
    "C_TASK_BOUNDARY": "human-defined task boundary recorded by the machine-verifiable contract",
    "C_TELEMETRY_COVERAGE": "telemetry coverage under the normalized telemetry schema",
}


CLAIM_RULE_VERSION = "2.0"


def _contradiction(evidence_type, statuses=None):
    return {
        "evidence_type": evidence_type,
        "statuses": list(statuses or ["PASS", "WARN", "FAIL", "BLOCK", "CONTRADICTORY"]),
    }


def _claim_rule(
    claim_type,
    required_all=None,
    required_any=None,
    contradictory_evidence=None,
    permitted_scope=None,
    missing_evidence_decision="INSUFFICIENT_EVIDENCE",
    support_status="ALLOW_WITH_LIMITED_WORDING",
    paper_use_decision="supplementary_only",
    safe_wording="",
    human_review_required="no",
    reason="",
):
    return {
        "claim_rule_id": "CR2-{}".format(claim_type.replace("C_", "")),
        "claim_rule_version": CLAIM_RULE_VERSION,
        "claim_type": claim_type,
        "required_all": list(required_all or []),
        "required_any": list(required_any or []),
        "contradictory_evidence": list(contradictory_evidence or []),
        "permitted_scope": list(permitted_scope or ["exact_combo", "case_level", "exact_case"]),
        "missing_evidence_decision": missing_evidence_decision,
        "support_status": support_status,
        "paper_use_decision": paper_use_decision,
        "safe_wording": safe_wording,
        "human_review_required": human_review_required,
        "reason": reason,
    }


# Claim Gate v2 rules aggregate all scoped evidence before making a decision.
# Legacy evidence-to-claim pairs below remain available for unsupported/custom
# claim types and for the paper-facing mapping table.
CLAIM_RULES = {
    rule["claim_type"]: rule
    for rule in [
        _claim_rule(
            "C_EXECUTION_COMPLETION",
            required_all=["E_EXECUTION"],
            contradictory_evidence=[
                _contradiction("E_EXECUTION", ["FAIL", "BLOCK", "CONTRADICTORY"]),
                _contradiction("E_EXECUTION_LIMITED", ["PASS", "WARN", "FAIL"]),
                _contradiction("E_FAILURE"),
            ],
            paper_use_decision="execution_evidence_only",
            safe_wording=SAFE_WORDING["C_EXECUTION_COMPLETION"],
            reason="execution completion requires compatible execution evidence and no failure or execution-limited record",
        ),
        _claim_rule(
            "C_SCENE_ACTION_EVIDENCED",
            required_all=["E_SCENE_ACTION"],
            contradictory_evidence=[
                _contradiction("E_SCENE_ACTION", ["FAIL", "BLOCK", "CONTRADICTORY"]),
                _contradiction("E_REPAIR_BOUNDARY", ["FAIL", "BLOCK", "CONTRADICTORY"]),
                _contradiction("E_FAILURE"),
            ],
            paper_use_decision="main_text_allowed_with_revision",
            safe_wording=SAFE_WORDING["C_SCENE_ACTION_EVIDENCED"],
            human_review_required="yes",
            reason="scene/action wording requires compatible verifier evidence without a blocking scene or repair record",
        ),
        _claim_rule(
            "C_DIAGNOSTIC_PROXY",
            required_any=["E_PROXY", "E_TELEMETRY"],
            contradictory_evidence=[
                _contradiction("E_PROXY", ["FAIL", "BLOCK", "CONTRADICTORY"]),
                _contradiction("E_TELEMETRY", ["FAIL", "BLOCK", "CONTRADICTORY"]),
            ],
            paper_use_decision="supplementary_only",
            safe_wording=SAFE_WORDING["C_DIAGNOSTIC_PROXY"],
            reason="diagnostic proxy wording requires an available proxy or compatible telemetry record",
        ),
        _claim_rule(
            "C_EXECUTION_LIMITATION",
            required_any=["E_EXECUTION_LIMITED", "E_FAILURE"],
            paper_use_decision="limitation_or_capability_boundary",
            safe_wording=SAFE_WORDING["C_EXECUTION_LIMITATION"],
            reason="execution limitation wording requires a recorded execution-limited or failure artifact",
        ),
        _claim_rule(
            "C_CAPABILITY_BOUNDARY",
            required_any=["E_EXECUTION_LIMITED", "E_FAILURE"],
            paper_use_decision="limitation_or_capability_boundary",
            safe_wording=SAFE_WORDING["C_CAPABILITY_BOUNDARY"],
            reason="capability-boundary wording requires a recorded limited-execution artifact",
        ),
        _claim_rule(
            "C_SCALABILITY_LIMITED",
            required_all=["E_TELEMETRY"],
            contradictory_evidence=[_contradiction("E_TELEMETRY", ["FAIL", "BLOCK", "CONTRADICTORY"])],
            paper_use_decision="supplementary_only",
            safe_wording=SAFE_WORDING["C_SCALABILITY_LIMITED"],
            reason="tested-environment scalability wording requires compatible telemetry",
        ),
        _claim_rule(
            "C_AGENT_ACTION_BOUNDARY",
            required_all=["E_CONTRACT", "E_REPAIR_BOUNDARY"],
            required_any=["E_SEMANTIC_AUDIT", "E_HUMAN_REVIEW"],
            contradictory_evidence=[
                _contradiction("E_CONTRACT", ["FAIL", "BLOCK", "CONTRADICTORY"]),
                _contradiction("E_REPAIR_BOUNDARY", ["FAIL", "BLOCK", "CONTRADICTORY"]),
                _contradiction("E_SEMANTIC_AUDIT", ["FAIL", "BLOCK", "CONTRADICTORY"]),
            ],
            permitted_scope=["exact_combo", "case_level", "exact_case", "cross_case_framework_evidence"],
            paper_use_decision="main_text_allowed_with_revision",
            safe_wording=SAFE_WORDING["C_AGENT_ACTION_BOUNDARY"],
            human_review_required="yes",
            reason="bounded-agent wording requires contract and repair-boundary evidence plus audit or review evidence",
        ),
        _claim_rule(
            "C_REPOSITORY_CAPABILITY",
            required_all=["E_CAPABILITY_GRAPH"],
            paper_use_decision="supplementary_only",
            safe_wording=SAFE_WORDING["C_REPOSITORY_CAPABILITY"],
            reason="repository capability wording requires a compatible capability graph",
        ),
        _claim_rule(
            "C_NATIVE_DRIVER_DISCOVERY",
            required_all=["E_CAPABILITY_GRAPH"],
            paper_use_decision="supplementary_only",
            safe_wording=SAFE_WORDING["C_NATIVE_DRIVER_DISCOVERY"],
            reason="native-driver discovery wording requires repository capability evidence",
        ),
        _claim_rule(
            "C_TASK_BOUNDARY",
            required_all=["E_CONTRACT"],
            contradictory_evidence=[_contradiction("E_CONTRACT", ["FAIL", "BLOCK", "CONTRADICTORY"])],
            permitted_scope=["exact_combo", "case_level", "exact_case", "cross_case_framework_evidence"],
            support_status="ALLOW",
            paper_use_decision="main_text_allowed_with_revision",
            safe_wording=SAFE_WORDING["C_TASK_BOUNDARY"],
            reason="task-boundary wording requires a valid machine-verifiable contract",
        ),
        _claim_rule(
            "C_TELEMETRY_COVERAGE",
            required_all=["E_TELEMETRY"],
            contradictory_evidence=[_contradiction("E_TELEMETRY", ["FAIL", "BLOCK", "CONTRADICTORY"])],
            paper_use_decision="supplementary_only",
            safe_wording=SAFE_WORDING["C_TELEMETRY_COVERAGE"],
            reason="telemetry coverage wording requires compatible normalized telemetry evidence",
        ),
        _claim_rule(
            "C_VISUAL_QUALITATIVE",
            required_all=["E_VISUAL"],
            paper_use_decision="supplementary_only",
            safe_wording="qualitative visual evidence of the benchmark scene/action",
            reason="visual wording requires a compatible visual-evidence artifact",
        ),
    ]
}


RULES = [
    _rule("E_EXECUTION", "C_EXECUTION_COMPLETION", "ALLOW_WITH_LIMITED_WORDING", "execution_evidence_only", SAFE_WORDING["C_EXECUTION_COMPLETION"], "physically correct simulation", "execution evidence supports completion status only"),
    _rule("E_EXECUTION", "C_PHYSICAL_CORRECTNESS", "BLOCK", "blocked", SAFE_WORDING["C_EXECUTION_COMPLETION"], "physically correct simulation", "execution return code cannot support physical correctness"),
    _rule("E_EXECUTION", "C_STRICT_NONPENETRATION", "BLOCK", "blocked", SAFE_WORDING["C_EXECUTION_COMPLETION"], "strict penetration-free contact", "execution evidence cannot support strict non-penetration"),
    _rule("E_EXECUTION", "C_EXACT_FRICTION_VALIDATION", "BLOCK", "blocked", SAFE_WORDING["C_EXECUTION_COMPLETION"], "exact friction validation", "execution evidence cannot validate friction law"),
    _rule("E_SCENE_ACTION", "C_SCENE_ACTION_EVIDENCED", "ALLOW_WITH_LIMITED_WORDING", "main_text_allowed_with_revision", SAFE_WORDING["C_SCENE_ACTION_EVIDENCED"], "physically correct scene", "scene/action evidence supports intended action evidence only", "yes"),
    _rule("E_SCENE_ACTION", "C_PHYSICAL_CORRECTNESS", "BLOCK", "blocked", SAFE_WORDING["C_SCENE_ACTION_EVIDENCED"], "physical correctness", "scene/action verifier is not physics certification"),
    _rule("E_SCENE_ACTION", "C_STRICT_NONPENETRATION", "BLOCK", "blocked", SAFE_WORDING["C_SCENE_ACTION_EVIDENCED"], "strict non-penetration", "scene/action evidence cannot certify strict non-penetration"),
    _rule("E_PROXY", "C_DIAGNOSTIC_PROXY", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", SAFE_WORDING["C_DIAGNOSTIC_PROXY"], "strict contact guarantee", "proxy evidence supports diagnostic proxy wording only"),
    _rule("E_PROXY", "C_STRICT_NONPENETRATION", "BLOCK", "blocked", SAFE_WORDING["C_DIAGNOSTIC_PROXY"], "strict penetration-free geometry", "diagnostic proxy cannot prove strict penetration"),
    _rule("E_PROXY", "C_PHYSICAL_CORRECTNESS", "BLOCK", "blocked", SAFE_WORDING["C_DIAGNOSTIC_PROXY"], "physical correctness", "diagnostic proxy cannot prove physical correctness"),
    _rule("E_EXECUTION_LIMITED", "C_EXECUTION_LIMITATION", "ALLOW_WITH_LIMITED_WORDING", "limitation_or_capability_boundary", SAFE_WORDING["C_EXECUTION_LIMITATION"], "this method fails", "timeout/failure evidence supports execution limitation wording"),
    _rule("E_EXECUTION_LIMITED", "C_CAPABILITY_BOUNDARY", "ALLOW_WITH_LIMITED_WORDING", "limitation_or_capability_boundary", SAFE_WORDING["C_CAPABILITY_BOUNDARY"], "algorithmic inferiority", "limited execution supports capability-boundary evidence"),
    _rule("E_EXECUTION_LIMITED", "C_GENERAL_SOLVER_RANKING", "BLOCK", "blocked", SAFE_WORDING["C_EXECUTION_LIMITATION"], "this method fails", "timeout cannot be rewritten as solver ranking or method failure"),
    _rule("E_CONTRACT", "C_TASK_BOUNDARY", "ALLOW", "main_text_allowed_with_revision", SAFE_WORDING["C_TASK_BOUNDARY"], "physical correctness", "contract evidence supports task-boundary claims"),
    _rule("E_CONTRACT", "C_AGENT_ACTION_BOUNDARY", "ALLOW", "main_text_allowed_with_revision", SAFE_WORDING["C_AGENT_ACTION_BOUNDARY"], "autonomous physical validation", "contract evidence supports bounded agent action claims"),
    _rule("E_SEMANTIC_AUDIT", "C_AGENT_ACTION_BOUNDARY", "ALLOW", "main_text_allowed_with_revision", SAFE_WORDING["C_AGENT_ACTION_BOUNDARY"], "autonomous physical validation", "semantic audit supports bounded wording"),
    _rule("E_CAPABILITY_GRAPH", "C_REPOSITORY_CAPABILITY", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", SAFE_WORDING["C_REPOSITORY_CAPABILITY"], "performance superiority", "capability graph supports repository capability claims"),
    _rule("E_CAPABILITY_GRAPH", "C_NATIVE_DRIVER_DISCOVERY", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", SAFE_WORDING["C_NATIVE_DRIVER_DISCOVERY"], "physical correctness", "capability graph supports native-driver discovery claims"),
    _rule("E_TELEMETRY", "C_TELEMETRY_COVERAGE", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", SAFE_WORDING["C_TELEMETRY_COVERAGE"], "physical correctness", "telemetry supports coverage claims"),
    _rule("E_TELEMETRY", "C_SCALABILITY_LIMITED", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", SAFE_WORDING["C_SCALABILITY_LIMITED"], "production-scale proof", "telemetry supports tested-environment scalability wording"),
    _rule("E_TELEMETRY", "C_GENERAL_SOLVER_RANKING", "BLOCK", "blocked", SAFE_WORDING["C_SCALABILITY_LIMITED"], "fastest or best solver", "telemetry alone is not controlled solver ranking evidence"),
    _rule("E_VISUAL", "C_VISUAL_QUALITATIVE", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", "qualitative visual evidence of the benchmark scene/action", "numerical proof", "visual evidence supports qualitative illustration"),
    _rule("E_REPAIR_BOUNDARY", "C_AGENT_ACTION_BOUNDARY", "ALLOW_WITH_LIMITED_WORDING", "supplementary_only", "repair stayed within non-physical boundary when no FAIL row exists", "solver physics improved", "repair evidence supports non-physical boundary claims"),
    _rule("E_FAILURE", "C_EXECUTION_LIMITATION", "ALLOW_WITH_LIMITED_WORDING", "limitation_or_capability_boundary", SAFE_WORDING["C_EXECUTION_LIMITATION"], "solver method failure", "failure package supports limitation wording"),
]


BLOCKED_CLAIMS = {
    "C_PHYSICAL_CORRECTNESS": ("physical correctness is outside ClothBenchAgent-generated evidence", "physically correct simulation"),
    "C_STRICT_NONPENETRATION": ("strict non-penetration is not supported by proxy/execution evidence", "strict penetration-free contact"),
    "C_EXACT_FRICTION_VALIDATION": ("exact friction validation requires separate physical/literature evidence", "exact friction validation"),
    "C_GENERAL_SOLVER_RANKING": ("solver ranking requires a controlled comparison not provided by default artifacts", "best solver or method failure"),
    "C_AUTONOMOUS_VALIDATION": ("Agent does not autonomously validate physical correctness", "Agent autonomously validates physical correctness"),
    "C_THEORY_VALIDATION": ("theory validation requires external proof/literature evidence", "theory is validated"),
}


def rule_rows():
    return [{field: row.get(field, "") for field in EVIDENCE_RULE_FIELDS} for row in RULES]


def _format_rule_values(values):
    formatted = []
    for value in values or []:
        if isinstance(value, dict):
            formatted.append(
                "{}[{}]".format(
                    value.get("evidence_type", "E_UNAVAILABLE"),
                    ",".join(value.get("statuses", []) or []),
                )
            )
        else:
            formatted.append(str(value))
    return "; ".join(formatted)


def claim_rule_rows():
    rows = []
    for claim_type in sorted(CLAIM_RULES):
        rule = CLAIM_RULES[claim_type]
        row = dict(rule)
        for key in ["required_all", "required_any", "contradictory_evidence", "permitted_scope"]:
            row[key] = _format_rule_values(rule.get(key, []))
        rows.append(row)
    return rows


def claim_rule_definitions():
    return [copy.deepcopy(CLAIM_RULES[claim_type]) for claim_type in sorted(CLAIM_RULES)]


def _available(evidence_rows, evidence_type):
    return [
        row for row in evidence_rows
        if row.get("evidence_type") == evidence_type and row.get("status") in ("PASS", "WARN")
    ]


def _any_human_review(evidence_rows):
    rows = [row for row in evidence_rows if row.get("evidence_type") == "E_HUMAN_REVIEW"]
    if not rows:
        return "missing"
    statuses = {str(row.get("human_review_status", "")).strip().lower() for row in rows}
    rejected = {"rejected", "block", "blocked", "denied", "not used in main text"}
    accepted = {"accepted", "accepted with wording revision"}
    if statuses & rejected:
        return "rejected"
    if any(
        status not in accepted
        or "requires final author confirmation" in status
        or "pending" in status
        or "review" in status
        for status in statuses
    ):
        return "requires final author confirmation"
    return "accepted"


FRAMEWORK_EVIDENCE_TYPES = {"E_CONTRACT", "E_SEMANTIC_AUDIT", "E_PUBLIC_RELEASE"}
FRAMEWORK_CLAIM_TYPES = {"C_TASK_BOUNDARY", "C_AGENT_ACTION_BOUNDARY"}
SOLVER_CASE_SPECIFIC_CLAIM_TYPES = {
    "C_EXECUTION_COMPLETION",
    "C_EXECUTION_LIMITATION",
    "C_SCENE_ACTION_EVIDENCED",
    "C_DIAGNOSTIC_PROXY",
    "C_SCALABILITY_LIMITED",
    "C_REPOSITORY_CAPABILITY",
    "C_NATIVE_DRIVER_DISCOVERY",
}
CASE_LEVEL_COMBOS = {"", "case_level", "all", "unavailable"}
UNAVAILABLE_VALUES = {"", "unavailable", "all", "framework", "cross_case", "cross_case_framework"}


def _norm(value):
    return str(value or "").strip().lower()


def filter_evidence_for_claim(claim, evidence_rows):
    claim_case = _norm(claim.get("case_slug"))
    claim_solver = _norm(claim.get("solver"))
    claim_combo = _norm(claim.get("combo_id") or "case_level")
    claim_type = claim.get("claim_type", "C_UNKNOWN")
    # Scope matching is independent from evidence sufficiency. In particular,
    # FAIL/BLOCK records must remain visible so they can contradict a claim.
    scoped_rows = list(evidence_rows)

    exact_combo = [
        row for row in scoped_rows
        if _norm(row.get("case_slug")) == claim_case
        and _norm(row.get("solver")) == claim_solver
        and _norm(row.get("combo_id")) == claim_combo
    ]
    if exact_combo:
        case_level = [
            row for row in scoped_rows
            if _norm(row.get("case_slug")) == claim_case
            and _norm(row.get("solver")) == claim_solver
            and _norm(row.get("combo_id")) in CASE_LEVEL_COMBOS
            and row not in exact_combo
        ]
        return exact_combo + case_level, "exact_combo"

    case_level = [
        row for row in scoped_rows
        if _norm(row.get("case_slug")) == claim_case
        and _norm(row.get("solver")) == claim_solver
        and _norm(row.get("combo_id")) in CASE_LEVEL_COMBOS
    ]
    if case_level:
        return case_level, "case_level"

    exact_case_framework = [
        row for row in scoped_rows
        if row.get("evidence_type") in FRAMEWORK_EVIDENCE_TYPES
        and _norm(row.get("case_slug")) == claim_case
        and (_norm(row.get("solver")) in UNAVAILABLE_VALUES or _norm(row.get("solver")) != claim_solver)
    ]
    if exact_case_framework and claim_type not in SOLVER_CASE_SPECIFIC_CLAIM_TYPES:
        return exact_case_framework, "exact_case"

    cross_case_framework = [
        row for row in scoped_rows
        if row.get("evidence_type") in FRAMEWORK_EVIDENCE_TYPES
    ]
    if cross_case_framework and claim_type in FRAMEWORK_CLAIM_TYPES:
        return cross_case_framework, "cross_case_framework_evidence"

    return [], "no_match"


def _find_rule(evidence_types, claim_type):
    for evidence_type in evidence_types:
        for row in RULES:
            if row["evidence_type"] == evidence_type and row["claim_type"] == claim_type:
                return row
    return None


RECORDED_EVIDENCE_STATUSES = {"PASS", "WARN", "FAIL", "BLOCK", "CONTRADICTORY"}
COMPATIBLE_EVIDENCE_STATUSES = {"PASS", "WARN"}


def _status(row):
    return str(row.get("status", "")).strip().upper()


def _recorded_rows(rows):
    return [row for row in rows if _status(row) in RECORDED_EVIDENCE_STATUSES]


def _rows_for_type(rows, evidence_type, statuses=None):
    allowed = set(statuses or RECORDED_EVIDENCE_STATUSES)
    return [
        row for row in rows
        if row.get("evidence_type") == evidence_type and _status(row) in allowed
    ]


def _contradictory_rows(rule, rows):
    found = []
    for item in rule.get("contradictory_evidence", []) or []:
        if isinstance(item, dict):
            evidence_type = item.get("evidence_type")
            statuses = item.get("statuses") or RECORDED_EVIDENCE_STATUSES
        else:
            evidence_type = item
            statuses = RECORDED_EVIDENCE_STATUSES
        found.extend(_rows_for_type(rows, evidence_type, statuses=statuses))
    return found


def _required_evidence_state(rule, rows):
    missing = []
    ambiguous = []
    selected = []
    for evidence_type in rule.get("required_all", []) or []:
        compatible = _rows_for_type(rows, evidence_type, statuses=COMPATIBLE_EVIDENCE_STATUSES)
        if not compatible:
            missing.append(evidence_type)
            continue
        selected.extend(compatible)
        if not any(_status(row) == "PASS" for row in compatible):
            ambiguous.append(evidence_type)

    required_any = rule.get("required_any", []) or []
    if required_any:
        any_rows = []
        for evidence_type in required_any:
            any_rows.extend(_rows_for_type(rows, evidence_type, statuses=COMPATIBLE_EVIDENCE_STATUSES))
        if not any_rows:
            missing.append("any({})".format("|".join(required_any)))
        else:
            selected.extend(any_rows)
            if not any(_status(row) == "PASS" for row in any_rows):
                ambiguous.append("any({})".format("|".join(required_any)))
    return missing, ambiguous, selected


def _evaluation_payload(claim, scoped_evidence, scope, **values):
    recorded = _recorded_rows(scoped_evidence)
    evidence_types = []
    for row in recorded:
        if row.get("evidence_type") not in evidence_types:
            evidence_types.append(row.get("evidence_type"))
    payload = {
        "human_review_status": _any_human_review(scoped_evidence),
        "evidence_scope_match": scope,
        "evidence_ids": "; ".join(row.get("evidence_id", "") for row in recorded) or "unavailable",
        "evidence_types": "; ".join(evidence_types) or "E_UNAVAILABLE",
        "source_artifacts": "; ".join(row.get("source_artifact", "") for row in recorded) or "unavailable",
        "claim_rule_id": "legacy_pair_rule",
        "claim_rule_version": "1.0",
        "decision_trace": "legacy evidence-to-claim pair evaluation",
    }
    payload.update(values)
    return payload


def _evaluate_claim_v2(claim, scoped_evidence, evidence_scope_match, rule):
    claim_text = claim.get("claim_text", "")
    common = {
        "safe_wording": rule.get("safe_wording", "use conservative benchmark-artifact wording"),
        "blocked_wording": claim_text,
        "human_review_required": rule.get("human_review_required", "no"),
        "claim_rule_id": rule.get("claim_rule_id", "unavailable"),
        "claim_rule_version": rule.get("claim_rule_version", CLAIM_RULE_VERSION),
    }
    if evidence_scope_match not in (rule.get("permitted_scope") or []):
        return _evaluation_payload(
            claim,
            scoped_evidence,
            evidence_scope_match,
            rule_status=rule.get("missing_evidence_decision", "INSUFFICIENT_EVIDENCE"),
            paper_use_decision="not_used",
            reason="evidence scope '{}' is not permitted by {}".format(evidence_scope_match, rule.get("claim_rule_id")),
            decision_trace="scope -> INSUFFICIENT",
            **common
        )

    human_status = _any_human_review(scoped_evidence)
    if human_status == "rejected":
        return _evaluation_payload(
            claim,
            scoped_evidence,
            evidence_scope_match,
            rule_status="BLOCK",
            paper_use_decision="blocked",
            reason="a scoped human-review record rejects this claim",
            human_review_required="yes",
            decision_trace="human rejection -> BLOCK",
            **{key: value for key, value in common.items() if key != "human_review_required"}
        )

    contradictions = _contradictory_rows(rule, scoped_evidence)
    if contradictions:
        contradiction_labels = [
            "{}:{}".format(row.get("evidence_type", "E_UNAVAILABLE"), _status(row))
            for row in contradictions
        ]
        return _evaluation_payload(
            claim,
            scoped_evidence,
            evidence_scope_match,
            rule_status="BLOCK",
            paper_use_decision="blocked",
            reason="contradictory evidence record(s): {}".format(", ".join(contradiction_labels)),
            human_review_required="yes",
            decision_trace="contradiction -> BLOCK",
            **{key: value for key, value in common.items() if key != "human_review_required"}
        )

    missing, ambiguous, selected = _required_evidence_state(rule, scoped_evidence)
    if missing:
        return _evaluation_payload(
            claim,
            scoped_evidence,
            evidence_scope_match,
            rule_status=rule.get("missing_evidence_decision", "INSUFFICIENT_EVIDENCE"),
            paper_use_decision="not_used",
            reason="missing mandatory evidence: {}".format(", ".join(missing)),
            decision_trace="missing mandatory evidence -> INSUFFICIENT",
            **common
        )
    if ambiguous:
        return _evaluation_payload(
            claim,
            scoped_evidence,
            evidence_scope_match,
            rule_status="REVIEW",
            paper_use_decision="requires_author_decision",
            reason="mandatory evidence is ambiguous or warning-only: {}".format(", ".join(ambiguous)),
            human_review_required="yes",
            decision_trace="ambiguous evidence -> REVIEW",
            **{key: value for key, value in common.items() if key != "human_review_required"}
        )

    result_status = rule.get("support_status", "ALLOW_WITH_LIMITED_WORDING")
    decision = rule.get("paper_use_decision", "supplementary_only")
    human_required = rule.get("human_review_required", "no")
    paper_use = str(claim.get("paper_use_level", "")).lower()
    if paper_use in ("main_text", "main_text_candidate") or claim.get("human_review_required") == "yes":
        human_required = "yes"
        if human_status != "accepted":
            result_status = "REQUIRES_AUTHOR_DECISION"
            decision = "requires_author_decision"
    return _evaluation_payload(
        claim,
        scoped_evidence,
        evidence_scope_match,
        rule_status=result_status,
        paper_use_decision=decision,
        reason=rule.get("reason", "all mandatory evidence is complete and compatible"),
        human_review_required=human_required,
        decision_trace="complete compatible evidence -> SUPPORT/QUALIFY",
        **{key: value for key, value in common.items() if key != "human_review_required"}
    )


def evaluate_claim(claim, evidence_rows):
    claim_type = claim.get("claim_type", "C_UNKNOWN")
    paper_use = str(claim.get("paper_use_level", "")).lower()
    scoped_evidence, evidence_scope_match = filter_evidence_for_claim(claim, evidence_rows)
    evidence_ids = [row.get("evidence_id", "") for row in scoped_evidence if row.get("status") in ("PASS", "WARN")]
    evidence_types = []
    for row in scoped_evidence:
        if row.get("status") in ("PASS", "WARN") and row.get("evidence_type") not in evidence_types:
            evidence_types.append(row.get("evidence_type"))

    if claim_type in BLOCKED_CLAIMS:
        reason, blocked = BLOCKED_CLAIMS[claim_type]
        return _evaluation_payload(claim, scoped_evidence, evidence_scope_match, **{
            "rule_status": "BLOCK",
            "paper_use_decision": "blocked",
            "safe_wording": SAFE_WORDING.get("C_AGENT_ACTION_BOUNDARY", "use a bounded benchmark-artifact claim"),
            "blocked_wording": blocked,
            "reason": reason,
            "human_review_required": "yes",
            "claim_rule_id": "intrinsic-block-{}".format(claim_type),
            "claim_rule_version": CLAIM_RULE_VERSION,
            "decision_trace": "intrinsically unsafe claim type -> BLOCK",
        })

    claim_rule = CLAIM_RULES.get(claim_type)
    if claim_rule is not None:
        return _evaluate_claim_v2(claim, scoped_evidence, evidence_scope_match, claim_rule)

    rule = _find_rule(evidence_types, claim_type)
    if rule is None:
        return _evaluation_payload(claim, scoped_evidence, evidence_scope_match, **{
            "rule_status": "INSUFFICIENT_EVIDENCE",
            "paper_use_decision": "not_used",
            "safe_wording": "claim requires additional typed evidence before use",
            "blocked_wording": claim.get("claim_text", ""),
            "reason": "no compatible evidence-to-claim rule found",
            "human_review_required": claim.get("human_review_required", "yes"),
        })

    human_status = _any_human_review(scoped_evidence)
    result_status = rule["rule_status"]
    decision = rule["paper_use_decision"]
    human_required = rule["human_review_required"]
    if human_status == "rejected":
        result_status = "BLOCK"
        decision = "blocked"
        human_required = "yes"
    elif paper_use in ("main_text", "main_text_candidate") or claim.get("human_review_required") == "yes":
        human_required = "yes"
        if human_status != "accepted":
            result_status = "REQUIRES_AUTHOR_DECISION"
            decision = "requires_author_decision"
    return _evaluation_payload(claim, scoped_evidence, evidence_scope_match, **{
        "rule_status": result_status,
        "paper_use_decision": decision,
        "safe_wording": rule["safe_wording"],
        "blocked_wording": rule["blocked_wording"],
        "reason": rule["reason"],
        "human_review_required": human_required,
    })
