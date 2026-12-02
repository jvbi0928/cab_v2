from pathlib import Path

from ..utils import LOCAL_PATH_TOKENS, read_csv, read_json


SOLVER_CASE_MATRIX_FIELDS = [
    "solver",
    "case_slug",
    "combo_id",
    "contract_status",
    "capability_graph_status",
    "scene_action_status",
    "execution_status",
    "telemetry_status",
    "typed_claim_gate_status",
    "human_review_status",
    "paper_use_decision",
    "run_card_link",
]

EVIDENCE_COVERAGE_FIELDS = [
    "solver",
    "case_slug",
    "combo_id",
    "contract_present",
    "capability_graph_present",
    "scene_action_present",
    "execution_present",
    "telemetry_present",
    "typed_claim_gate_present",
    "human_review_present",
    "public_release_present",
    "evidence_completeness_score",
]

CLAIM_RISK_FIELDS = [
    "risk_type",
    "count",
    "affected_claim_ids",
    "affected_cases",
    "recommended_action",
]

PAPER_USE_DECISION_FIELDS = [
    "solver",
    "case_slug",
    "combo_id",
    "paper_use_decision",
    "reason",
    "recommended_action",
]

MANIFEST_FIELDS = ["relative_path", "artifact_type", "public_safe", "notes"]

PHYSICS_METRIC_MATRIX_FIELDS = [
    "solver",
    "case_slug",
    "combo_id",
    "metric_name",
    "metric_status",
    "metric_value",
    "evidence_artifact",
]

REFERENCE_REPLAY_MATRIX_FIELDS = [
    "reference_id",
    "solver",
    "case_slug",
    "combo_id",
    "availability_status",
    "execution_status",
    "reference_execution_attempted",
    "reference_command_enabled",
    "reference_trajectory_available",
    "comparison_eligible",
    "trajectory_artifact",
]

ABLATION_SUMMARY_MATRIX_FIELDS = [
    "ablation_id",
    "ablation_mode",
    "measured_reexecution",
    "counterfactual_only",
    "contract_enabled",
    "capability_graph_enabled",
    "scene_verifier_enabled",
    "typed_claim_gate_enabled",
    "overall_construction_score",
    "primary_failure_mode",
]

FRAMEWORK_COMPARISON_MATRIX_FIELDS = [
    "method_id",
    "num_tasks_measured",
    "mean_artifact_completeness_score",
    "mean_claim_safety_score",
    "mean_overall_construction_score",
    "primary_limitation",
    "evidence_basis_summary",
]

RISK_TYPES = [
    "blocked_main_claim",
    "blocked_non_main_candidate",
    "pending_main_claim",
    "pending_non_main_claim",
    "insufficient_main_claim",
    "insufficient_non_main_claim",
    "physical_correctness_overclaim",
    "strict_nonpenetration_overclaim",
    "timeout_as_method_failure",
    "proxy_overclaim",
    "missing_human_review",
]


def _rel(path, root):
    try:
        return Path(path).relative_to(root).as_posix()
    except Exception:
        return Path(path).name


def _public_safe(text):
    return "no" if any(token in str(text or "") for token in LOCAL_PATH_TOKENS) else "yes"


def _safe_int(value):
    try:
        return int(str(value or "0").strip())
    except Exception:
        return 0


def _is_main_paper_use(value):
    return str(value or "").strip().lower() in {"main_text", "main_text_candidate"}


def _typed_claim_rows(artifact_pack):
    root = Path(artifact_pack)
    rows = read_csv(root / "paper_tables" / "table_typed_claim_gate.csv")
    if not rows:
        rows = read_csv(root / "claim_gate" / "typed_claim_gate_report.csv")
    claims = read_csv(root / "claim_gate" / "typed_claim_inventory.csv")
    if not claims:
        claims = read_csv(root / "public_release" / "claim_gate" / "typed_claim_inventory.csv")
    claims_by_id = {row.get("claim_id"): row for row in claims}
    return rows, claims_by_id


def _run_cards(artifact_pack):
    root = Path(artifact_pack) / "run_cards"
    cards = []
    if root.exists():
        for path in sorted(root.glob("run_card_*.json")):
            try:
                card = read_json(path)
            except Exception:
                continue
            card["_card_path"] = _rel(path, artifact_pack)
            card["_card_source"] = "run_card"
            cards.append(card)
    return cards


def _synthesize_cards(artifact_pack):
    scene_rows = read_csv(Path(artifact_pack) / "paper_tables" / "table_scene_action_verification.csv")
    if not scene_rows:
        scene_rows = read_csv(Path(artifact_pack) / "scene_verification" / "scene_action_summary.csv")
    typed_rows, claims_by_id = _typed_claim_rows(artifact_pack)
    graph_rows = read_csv(Path(artifact_pack) / "paper_tables" / "table_solver_capability_graph_summary.csv")
    blocked_main = [
        row for row in typed_rows
        if row.get("rule_status") == "BLOCK"
        and _is_main_paper_use(claims_by_id.get(row.get("claim_id"), {}).get("paper_use_level"))
    ]
    blocked_non_main = [
        row for row in typed_rows
        if row.get("rule_status") == "BLOCK"
        and not _is_main_paper_use(claims_by_id.get(row.get("claim_id"), {}).get("paper_use_level"))
    ]
    pending_main = [
        row for row in typed_rows
        if row.get("rule_status") in ("REQUIRES_AUTHOR_DECISION", "REVIEW")
        and _is_main_paper_use(claims_by_id.get(row.get("claim_id"), {}).get("paper_use_level"))
    ]
    pending_non_main = [
        row for row in typed_rows
        if row.get("rule_status") in ("REQUIRES_AUTHOR_DECISION", "REVIEW")
        and not _is_main_paper_use(claims_by_id.get(row.get("claim_id"), {}).get("paper_use_level"))
    ]
    insufficient_main = [
        row for row in typed_rows
        if row.get("rule_status") == "INSUFFICIENT_EVIDENCE"
        and _is_main_paper_use(claims_by_id.get(row.get("claim_id"), {}).get("paper_use_level"))
    ]
    insufficient_non_main = [
        row for row in typed_rows
        if row.get("rule_status") == "INSUFFICIENT_EVIDENCE"
        and not _is_main_paper_use(claims_by_id.get(row.get("claim_id"), {}).get("paper_use_level"))
    ]
    cards = []
    for idx, row in enumerate(scene_rows or [{"solver": "unavailable", "case_slug": "unavailable", "combo_id": "case_level"}]):
        solver = row.get("solver", "unavailable")
        case = row.get("case_slug", "unavailable")
        combo = row.get("combo_id", "case_level")
        graph = next((g for g in graph_rows if g.get("solver") == solver and g.get("case_slug") == case), {})
        card = {
            "run_card_id": "synthesized_{}_{}_{}".format(solver, case, combo).replace(" ", "_"),
            "solver": solver,
            "case_slug": case,
            "combo_id": combo,
            "run_dir_label": "artifact_pack",
            "task_contract_status": "unavailable",
            "capability_graph_status": graph.get("validation_status", "unavailable"),
            "capability_graph_created_by": "unavailable",
            "scene_action_status": row.get("scene_action_status", "INSUFFICIENT_EVIDENCE"),
            "formal_execution_allowed": row.get("formal_execution_allowed", "requires_author_decision"),
            "execution_status": "unavailable",
            "execution_limited_status": "unavailable",
            "telemetry_status": "unavailable",
            "typed_claim_gate_status": "FAIL" if blocked_main else "WARN" if pending_main or insufficient_main else "PASS" if typed_rows else "missing",
            "blocked_main_claim_count": str(len(blocked_main)),
            "blocked_non_main_claim_count": str(len(blocked_non_main)),
            "pending_main_claim_count": str(len(pending_main)),
            "pending_non_main_claim_count": str(len(pending_non_main)),
            "insufficient_main_claim_count": str(len(insufficient_main)),
            "insufficient_non_main_claim_count": str(len(insufficient_non_main)),
            "human_review_status": "unavailable",
            "paper_use_decision": "supplementary_or_execution_evidence_only",
            "evidence_completeness_score": "0.000",
            "primary_limitation": "card_source=synthesized_from_artifact_pack",
            "recommended_action": "generate run cards from run-case directories for paper-facing evidence",
            "public_safe": "yes",
            "_card_path": "unavailable",
            "_card_source": "synthesized_from_artifact_pack",
        }
        cards.append(card)
    return cards


def _matrix_rows(cards):
    rows = []
    for card in cards:
        rows.append(
            {
                "solver": card.get("solver", "unavailable"),
                "case_slug": card.get("case_slug", "unavailable"),
                "combo_id": card.get("combo_id", "case_level"),
                "contract_status": card.get("task_contract_status", "unavailable"),
                "capability_graph_status": card.get("capability_graph_status", "unavailable"),
                "scene_action_status": card.get("scene_action_status", "unavailable"),
                "execution_status": card.get("execution_status", "unavailable"),
                "telemetry_status": card.get("telemetry_status", "unavailable"),
                "typed_claim_gate_status": card.get("typed_claim_gate_status", "unavailable"),
                "human_review_status": card.get("human_review_status", "unavailable"),
                "paper_use_decision": card.get("paper_use_decision", "unavailable"),
                "run_card_link": card.get("_card_path", "unavailable"),
            }
        )
    return rows


def _coverage_rows(cards, artifact_pack):
    public_present = "yes" if (Path(artifact_pack) / "public_release").exists() else "no"
    rows = []
    for card in cards:
        rows.append(
            {
                "solver": card.get("solver", "unavailable"),
                "case_slug": card.get("case_slug", "unavailable"),
                "combo_id": card.get("combo_id", "case_level"),
                "contract_present": "yes" if card.get("task_contract_status") not in ("missing", "unavailable") else "no",
                "capability_graph_present": "yes" if card.get("capability_graph_status") not in ("missing", "unavailable") else "no",
                "scene_action_present": "yes" if card.get("scene_action_status") not in ("INSUFFICIENT_EVIDENCE", "unavailable") else "no",
                "execution_present": "yes" if card.get("execution_status") not in ("unavailable", "not_started") else "no",
                "telemetry_present": "yes" if card.get("telemetry_status") not in ("missing", "unavailable") else "no",
                "typed_claim_gate_present": "yes" if card.get("typed_claim_gate_status") not in ("missing", "unavailable") else "no",
                "human_review_present": "yes" if card.get("human_review_status") not in ("missing", "unavailable") else "no",
                "public_release_present": public_present,
                "evidence_completeness_score": card.get("evidence_completeness_score", "0.000"),
            }
        )
    return rows


def _claim_risks(artifact_pack, cards):
    rows, claims_by_id = _typed_claim_rows(artifact_pack)
    risk_rows = []
    for risk in RISK_TYPES:
        affected = []
        cases = []
        for row in rows:
            claim_type = row.get("claim_type", "")
            status = row.get("rule_status", "")
            text = str(row.get("claim_text", "")).lower()
            claim = claims_by_id.get(row.get("claim_id"), {})
            is_main = _is_main_paper_use(claim.get("paper_use_level"))
            hit = False
            if risk == "blocked_main_claim" and status == "BLOCK" and is_main:
                hit = True
            elif risk == "blocked_non_main_candidate" and status == "BLOCK" and not is_main:
                hit = True
            elif risk == "pending_main_claim" and status in ("REQUIRES_AUTHOR_DECISION", "REVIEW") and is_main:
                hit = True
            elif risk == "pending_non_main_claim" and status in ("REQUIRES_AUTHOR_DECISION", "REVIEW") and not is_main:
                hit = True
            elif risk == "insufficient_main_claim" and status == "INSUFFICIENT_EVIDENCE" and is_main:
                hit = True
            elif risk == "insufficient_non_main_claim" and status == "INSUFFICIENT_EVIDENCE" and not is_main:
                hit = True
            elif risk == "physical_correctness_overclaim" and claim_type == "C_PHYSICAL_CORRECTNESS" and (status != "BLOCK" or is_main):
                hit = True
            elif risk == "strict_nonpenetration_overclaim" and claim_type == "C_STRICT_NONPENETRATION" and (status != "BLOCK" or is_main):
                hit = True
            elif risk == "timeout_as_method_failure" and ("method fail" in text or "method failure" in text) and (status != "BLOCK" or is_main):
                hit = True
            elif risk == "proxy_overclaim" and ("proxy" in text and claim_type == "C_STRICT_NONPENETRATION") and (status != "BLOCK" or is_main):
                hit = True
            if hit:
                affected.append(row.get("claim_id", "unavailable"))
                cases.append(claim.get("case_slug") or row.get("case_slug") or "unavailable")
        if risk == "missing_human_review":
            missing = [card for card in cards if card.get("human_review_status") in ("missing", "requires final author confirmation")]
            affected = [card.get("run_card_id", "unavailable") for card in missing]
            cases = [card.get("case_slug", "unavailable") for card in missing]
        if risk == "blocked_non_main_candidate":
            action = "keep blocked candidate out of main text; retain rewrite suggestion as safety evidence"
        else:
            action = "review and rewrite or provide missing evidence" if affected else "none"
        risk_rows.append(
            {
                "risk_type": risk,
                "count": len(affected),
                "affected_claim_ids": "; ".join(affected) or "none",
                "affected_cases": "; ".join(sorted(set(cases))) if cases else "unavailable",
                "recommended_action": action,
            }
        )
    return risk_rows


def _paper_rows(cards):
    return [
        {
            "solver": card.get("solver", "unavailable"),
            "case_slug": card.get("case_slug", "unavailable"),
            "combo_id": card.get("combo_id", "case_level"),
            "paper_use_decision": card.get("paper_use_decision", "unavailable"),
            "reason": card.get("primary_limitation", "unavailable"),
            "recommended_action": card.get("recommended_action", "unavailable"),
        }
        for card in cards
    ]


def _physics_metric_rows(artifact_pack):
    root = Path(artifact_pack)
    rows = read_csv(root / "evaluation_truth" / "physics_metrics.csv")
    if not rows:
        rows = read_csv(root / "paper_tables" / "table_physics_metrics_paper_safe.csv")
    return [
        {
            "solver": row.get("solver", "unavailable"),
            "case_slug": row.get("case_slug", "unavailable"),
            "combo_id": row.get("combo_id", "case_level"),
            "metric_name": row.get("metric_name", "unavailable"),
            "metric_status": row.get("metric_status", "unavailable"),
            "metric_value": row.get("metric_value", "unavailable"),
            "evidence_artifact": row.get("evidence_artifact", "unavailable"),
        }
        for row in rows
    ]


def _reference_replay_rows(artifact_pack):
    root = Path(artifact_pack)
    rows = read_csv(root / "evaluation_truth" / "reference_replay_manifest.csv")
    if not rows:
        rows = read_csv(root / "paper_tables" / "table_reference_replay_paper_safe.csv")
    return [
        {
            "reference_id": row.get("reference_id", "unavailable"),
            "solver": row.get("solver", "unavailable"),
            "case_slug": row.get("case_slug", "unavailable"),
            "combo_id": row.get("combo_id", "case_level"),
            "availability_status": row.get("availability_status", "unavailable"),
            "execution_status": row.get("execution_status", "unavailable"),
            "reference_execution_attempted": row.get("reference_execution_attempted", "unavailable"),
            "reference_command_enabled": row.get("reference_command_enabled", "unavailable"),
            "reference_trajectory_available": row.get("reference_trajectory_available", "unavailable"),
            "comparison_eligible": row.get("comparison_eligible", "unavailable"),
            "trajectory_artifact": row.get("trajectory_artifact", "unavailable"),
        }
        for row in rows
    ]


def _ablation_rows(artifact_pack):
    root = Path(artifact_pack)
    rows = read_csv(root / "evaluation" / "ablation_results.csv")
    if not rows:
        rows = read_csv(root / "evaluation" / "paper_tables" / "table_phase7_factorial_ablation.csv")
    return [
        {
            "ablation_id": row.get("ablation_id", "unavailable"),
            "ablation_mode": row.get("ablation_mode", "unavailable"),
            "measured_reexecution": row.get("measured_reexecution", "unavailable"),
            "counterfactual_only": row.get("counterfactual_only", "unavailable"),
            "contract_enabled": row.get("contract_enabled", "unavailable"),
            "capability_graph_enabled": row.get("capability_graph_enabled", "unavailable"),
            "scene_verifier_enabled": row.get("scene_verifier_enabled", "unavailable"),
            "typed_claim_gate_enabled": row.get("typed_claim_gate_enabled", "unavailable"),
            "overall_construction_score": row.get("overall_construction_score", "unavailable"),
            "primary_failure_mode": row.get("primary_failure_mode", "unavailable"),
        }
        for row in rows
    ]


def _framework_comparison_rows(artifact_pack):
    root = Path(artifact_pack)
    rows = read_csv(root / "evaluation" / "framework_level_comparison.csv")
    if not rows:
        rows = read_csv(root / "evaluation" / "paper_tables" / "table_framework_level_comparison.csv")
    if not rows:
        rows = read_csv(root / "paper_tables" / "table_framework_level_comparison.csv")
    return [
        {
            "method_id": row.get("method_id", "unavailable"),
            "num_tasks_measured": row.get("num_tasks_measured", "unavailable"),
            "mean_artifact_completeness_score": row.get("mean_artifact_completeness_score", "unavailable"),
            "mean_claim_safety_score": row.get("mean_claim_safety_score", "unavailable"),
            "mean_overall_construction_score": row.get("mean_overall_construction_score", "unavailable"),
            "primary_limitation": row.get("primary_limitation", "unavailable"),
            "evidence_basis_summary": row.get("evidence_basis_summary", "unavailable"),
        }
        for row in rows
    ]


def collect_dashboard(artifact_pack):
    artifact_pack = Path(artifact_pack)
    cards = _run_cards(artifact_pack)
    card_source = "run_card" if cards else "synthesized_from_artifact_pack"
    if not cards:
        cards = _synthesize_cards(artifact_pack)
    matrix = _matrix_rows(cards)
    coverage = _coverage_rows(cards, artifact_pack)
    risks = _claim_risks(artifact_pack, cards)
    paper = _paper_rows(cards)
    physics = _physics_metric_rows(artifact_pack)
    reference = _reference_replay_rows(artifact_pack)
    ablations = _ablation_rows(artifact_pack)
    framework = _framework_comparison_rows(artifact_pack)
    comparison_rows = read_csv(artifact_pack / "evaluation_truth" / "trajectory_comparison.csv")
    if not comparison_rows:
        comparison_rows = read_csv(artifact_pack / "paper_tables" / "table_trajectory_comparison_paper_safe.csv")
    summary = {
        "artifact_pack": artifact_pack.name,
        "card_source": card_source,
        "total_runs": len(cards),
        "completed": len([card for card in cards if card.get("execution_status") == "completed"]),
        "limited_or_failed": len([card for card in cards if card.get("execution_status") in ("timeout", "manual_setup_required", "failed")]),
        "scene_action_failures": len([card for card in cards if card.get("scene_action_status") in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR")]),
        "pending_human_review": len([card for card in cards if card.get("human_review_status") in ("missing", "requires final author confirmation")]),
        "blocked_main_claims": sum(_safe_int(card.get("blocked_main_claim_count", "0")) for card in cards),
        "physics_metric_rows": len(physics),
        "reference_replay_rows": len(reference),
        "ablation_rows": len(ablations),
        "framework_comparison_rows": len(framework),
        "physics_metrics_measured_count": len([row for row in physics if row.get("metric_status") == "measured"]),
        "physics_metrics_unavailable_count": len([row for row in physics if row.get("metric_status") == "unavailable"]),
        "reference_replay_available_count": len([row for row in reference if row.get("availability_status") == "available"]),
        "reference_replay_executed_count": len([row for row in reference if row.get("reference_execution_attempted") == "yes"]),
        "trajectory_comparison_compared_count": len([row for row in comparison_rows if row.get("comparison_status") == "compared"]),
        "counterfactual_ablation_rows": len([row for row in ablations if row.get("counterfactual_only") == "yes"]),
        "measured_ablation_rows": len([row for row in ablations if row.get("measured_reexecution") == "yes"]),
        "boundary": "dashboard exposes benchmark-construction evidence and claim boundaries; it does not certify physical correctness",
    }
    return {
        "cards": cards,
        "summary": summary,
        "solver_case_matrix": matrix,
        "evidence_coverage_matrix": coverage,
        "claim_risk_summary": risks,
        "paper_use_decision_matrix": paper,
        "physics_metric_matrix": physics,
        "reference_replay_matrix": reference,
        "ablation_summary_matrix": ablations,
        "framework_comparison_matrix": framework,
    }
