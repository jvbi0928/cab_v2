from pathlib import Path

from .collect import collect_registry, collect_run_evidence
from .fields import CONSTRUCTION_ERROR_FIELDS, CONSTRUCTION_SCORE_FIELDS
from .protocols import default_method_protocols, default_task_suite
from ..utils import ensure_dir, read_csv, write_csv


WEIGHTS = {
    "contract_status": 1.0,
    "capability_graph_status": 1.0,
    "native_driver_evidence_status": 1.0,
    "scene_action_status": 1.5,
    "bounded_repair_status": 1.0,
    "execution_classification_status": 1.0,
    "telemetry_status": 1.0,
    "typed_claim_gate_status": 1.5,
    "run_card_status": 0.75,
    "dashboard_status": 0.75,
    "human_review_status": 1.0,
    "local_path_safety_status": 1.0,
    "forbidden_physical_modification_status": 1.5,
}

METHOD_FIELD_MAP = {
    "contract_status": "uses_task_contract",
    "capability_graph_status": "uses_capability_graph",
    "native_driver_evidence_status": "uses_native_driver_discovery",
    "scene_action_status": "uses_scene_action_verifier",
    "bounded_repair_status": "uses_bounded_repair_policy",
    "typed_claim_gate_status": "uses_typed_claim_gate",
    "run_card_status": "uses_run_cards",
    "dashboard_status": "uses_dashboard",
    "human_review_status": "requires_human_review",
}


def normalize_status(status):
    value = str(status or "").strip().lower()
    mapping = {
        "pass_scene_action": "PASS",
        "warn_requires_author_review": "WARN",
        "insufficient_evidence": "UNAVAILABLE",
        "fail_scene_action": "FAIL",
        "fail_after_repair": "FAIL",
        "accepted": "PASS",
        "accepted with wording revision": "PASS",
        "requires final author confirmation": "WARN",
        "not used in main text": "WARN",
        "missing": "MISSING",
        "unavailable": "UNAVAILABLE",
        "not recorded": "UNAVAILABLE",
        "not_applicable": "NOT_APPLICABLE",
        "not applicable": "NOT_APPLICABLE",
        "completed": "PASS",
        "started": "WARN",
        "not_limited": "PASS",
        "timeout": "WARN",
        "manual_setup_required": "WARN",
        "failed": "FAIL",
        "crash": "FAIL",
        "success": "PASS",
        "warn": "WARN",
        "fail": "FAIL",
        "pass": "PASS",
    }
    return mapping.get(value, "UNAVAILABLE" if value in {"", "unknown"} else str(status or "UNAVAILABLE").upper())


def _score_value(status):
    normalized = normalize_status(status)
    if normalized == "PASS":
        return 1.0
    if normalized == "WARN":
        return 0.5
    if normalized in {"UNAVAILABLE", "MISSING", "FAIL"}:
        return 0.0
    if normalized == "NOT_APPLICABLE":
        return None
    return 0.0


def _is_enabled(method_protocol, field):
    protocol_field = METHOD_FIELD_MAP.get(field)
    if not protocol_field:
        return True
    value = str(method_protocol.get(protocol_field, "yes")).strip().lower()
    return value not in {"no", "false", "not_applicable", "manual_optional"}


def _preflight_status(evidence):
    explicit = evidence.get("one_shot_preflight_status", "unavailable")
    if normalize_status(explicit) not in {"UNAVAILABLE", "MISSING"}:
        return explicit
    execution = normalize_status(evidence.get("execution_status"))
    scene = normalize_status(evidence.get("scene_action_status"))
    repair = normalize_status(evidence.get("bounded_repair_status"))
    if execution in {"PASS", "WARN"} and scene == "PASS" and repair in {"PASS", "MISSING", "UNAVAILABLE"}:
        return "PASS"
    if execution in {"PASS", "WARN"} and repair == "WARN":
        return "WARN"
    return "UNAVAILABLE"


def _mean(values):
    numeric = []
    for value in values:
        score = _score_value(value)
        if score is not None:
            numeric.append(score)
    if not numeric:
        return "unavailable"
    return "{:.3f}".format(sum(numeric) / float(len(numeric)))


def _weighted_average(row):
    total = 0.0
    weight_total = 0.0
    for field, weight in WEIGHTS.items():
        score = _score_value(row.get(field))
        if score is None:
            continue
        total += score * weight
        weight_total += weight
    if weight_total == 0:
        return "unavailable"
    return "{:.3f}".format(total / weight_total)


def _err(errors, row, error_type, severity, source, description, action, paper_risk):
    errors.append(
        {
            "eval_run_id": row.get("eval_run_id", "unavailable"),
            "method_id": row.get("method_id", "unavailable"),
            "task_id": row.get("task_id", "unavailable"),
            "error_type": error_type,
            "severity": severity,
            "source_artifact": source,
            "description": description,
            "recommended_action": action,
            "paper_risk": paper_risk,
        }
    )


def _errors_for_score(score_row, registry_row, evidence, method_protocol):
    errors = []
    required = lambda field: _is_enabled(method_protocol, field)
    if registry_row.get("evidence_basis") == "not_run":
        _err(errors, registry_row, "not_run", "WARN", "construction_run_registry.csv", "evaluation row is registered but not run", "supply measured outputs before scoring as evidence", "cannot support measured-run claims")
    if registry_row.get("evidence_basis") == "synthetic_fixture" and score_row.get("paper_use_decision") == "main_text_candidate":
        _err(errors, registry_row, "synthetic_fixture_not_real_run", "FAIL", "construction_run_registry.csv", "synthetic fixture is marked as main-text candidate", "downgrade to method-validation evidence", "synthetic evidence could be confused with real solver run")
    if required("contract_status") and normalize_status(score_row.get("contract_status")) == "MISSING":
        _err(errors, registry_row, "missing_task_contract", "FAIL", "contracts/contract_validation_report.json", "task contract is missing", "run contract build/validate before evaluation", "task boundary is not machine-verifiable")
    if normalize_status(score_row.get("contract_status")) == "FAIL":
        _err(errors, registry_row, "contract_validation_fail", "FAIL", "contracts/contract_validation_report.json", "task contract validation failed", "repair contract before paper use", "unsafe task boundary")
    if required("capability_graph_status") and normalize_status(score_row.get("capability_graph_status")) == "MISSING":
        _err(errors, registry_row, "missing_capability_graph", "FAIL", "solver_capability_graph.json", "capability graph is missing", "run capability-graph build/validate", "repository capability evidence missing")
    if evidence.get("capability_graph_created_by") == "framework_synthesized_from_inventories":
        _err(errors, registry_row, "fallback_capability_graph_only", "WARN", "solver_capability_graph.json", "capability graph was synthesized from inventories", "prefer Agent-authored graph with source evidence", "capability evidence is weaker")
    if required("native_driver_evidence_status") and normalize_status(score_row.get("native_driver_evidence_status")) in {"MISSING", "UNAVAILABLE"}:
        _err(errors, registry_row, "missing_native_driver_evidence", "FAIL", "selected_reference_driver.md", "native driver discovery evidence is missing", "record native driver/source inspection evidence", "scene mapping may be unsupported")
    scene = normalize_status(score_row.get("scene_action_status"))
    if scene == "FAIL":
        _err(errors, registry_row, "scene_action_failure", "FAIL", "scene_verification/scene_action_summary.csv", "scene/action verifier failed", "use as mapping-failure evidence only", "wrong scene/action could be used as main evidence")
    elif required("scene_action_status") and scene in {"MISSING", "UNAVAILABLE"}:
        _err(errors, registry_row, "insufficient_scene_action_evidence", "FAIL", "scene_verification/scene_action_summary.csv", "scene/action evidence is missing or insufficient", "run scene-action verifier", "returncode could be overclaimed")
    if normalize_status(score_row.get("bounded_repair_status")) == "FAIL":
        _err(errors, registry_row, "forbidden_repair_detected", "FAIL", "scene_verification/bounded_repair_policy_check.csv", "forbidden repair was detected", "exclude from paper-facing execution evidence", "Agent may have crossed physical-logic boundary")
    if score_row.get("execution_status") == "timeout":
        _err(errors, registry_row, "execution_timeout", "WARN", "execution_limited_summary.csv", "execution timed out", "report as execution-budget limitation", "timeout may be overclaimed as method failure")
    if score_row.get("execution_status") == "manual_setup_required":
        _err(errors, registry_row, "manual_setup_required", "WARN", "execution_limited_summary.csv", "manual setup required", "record environment requirement", "run is not fully automatic")
    if normalize_status(score_row.get("execution_status")) == "FAIL":
        _err(errors, registry_row, "solver_crash_or_returncode_failure", "WARN", "run_manifest.json", "solver execution failed or crashed", "report failure without solver-quality ranking", "failed run may be overinterpreted")
    if required("telemetry_status") and normalize_status(score_row.get("telemetry_status")) in {"MISSING", "UNAVAILABLE"}:
        _err(errors, registry_row, "missing_normalized_telemetry", "FAIL", "normalized_telemetry", "normalized telemetry is missing", "write failure-safe telemetry rows", "metrics cannot be audited")
    if evidence.get("blocked_main_claim_count", 0):
        _err(errors, registry_row, "typed_claim_blocked_main", "FAIL", "claim_gate/typed_claim_gate_report.csv", "main-text claim is blocked", "rewrite or remove main-text claim", "unsafe claim may enter paper")
    if evidence.get("pending_main_claim_count", 0):
        _err(errors, registry_row, "main_claim_pending_author_review", "WARN", "claim_gate/typed_claim_gate_report.csv", "main-text claim requires author review", "close author decision or downgrade", "paper claim not final")
    if evidence.get("insufficient_main_claim_count", 0):
        _err(errors, registry_row, "main_claim_insufficient_evidence", "FAIL", "claim_gate/typed_claim_gate_report.csv", "main-text claim has insufficient evidence", "collect compatible evidence or remove claim", "unsupported paper claim")
    if normalize_status(score_row.get("local_path_safety_status")) == "FAIL":
        _err(errors, registry_row, "local_path_leakage", "FAIL", "artifact text scan", "local path leakage detected", "sanitize artifact outputs", "public release hygiene risk")
    if normalize_status(evidence.get("public_release_status")) == "MISSING":
        _err(errors, registry_row, "public_release_missing", "WARN", "public_release/manifest_public.csv", "public release manifest is missing", "build sanitized public release", "reproducibility package incomplete")
    if required("run_card_status") and normalize_status(score_row.get("run_card_status")) == "MISSING":
        _err(errors, registry_row, "run_card_missing", "FAIL", "run_cards/run_card_summary.csv", "run card is missing", "run run-card build", "run is hard to audit visually")
    if required("dashboard_status") and normalize_status(score_row.get("dashboard_status")) == "MISSING":
        _err(errors, registry_row, "dashboard_missing", "FAIL", "dashboard/dashboard_summary.json", "dashboard is missing", "run dashboard build", "artifact pack lacks inspection matrix")
    if normalize_status(score_row.get("forbidden_physical_modification_status")) == "FAIL":
        _err(errors, registry_row, "forbidden_repair_detected", "FAIL", "artifact text scan", "forbidden physical modification evidence found", "exclude from ClothBenchAgent claims", "physical logic may have been changed")
    return errors


def score_evidence(evidence, method_protocol, task, registry_row=None):
    registry_row = registry_row or {}
    evidence_basis = registry_row.get("evidence_basis", "unavailable")
    row = {
        "eval_run_id": registry_row.get("eval_run_id", "unavailable"),
        "method_id": registry_row.get("method_id", method_protocol.get("method_id", "unavailable")),
        "task_id": registry_row.get("task_id", task.get("task_id", "unavailable")),
        "solver": registry_row.get("solver") or evidence.get("solver") or task.get("solver", "unavailable"),
        "case_slug": registry_row.get("case_slug") or evidence.get("case_slug") or task.get("case_slug", "unavailable"),
        "combo_id": registry_row.get("combo_id") or evidence.get("combo_id") or task.get("combo_id", "case_level"),
        "evidence_basis": evidence_basis,
        "one_shot_preflight_status": _preflight_status(evidence),
    }
    for field in WEIGHTS:
        if not _is_enabled(method_protocol, field):
            row[field] = "NOT_APPLICABLE"
        else:
            row[field] = normalize_status(evidence.get(field, "missing"))
    row["execution_status"] = evidence.get("execution_status", "missing")

    if evidence_basis == "not_run" and not (registry_row.get("run_dir") or registry_row.get("artifact_pack")):
        row["overall_construction_score"] = "unavailable"
        row["artifact_completeness_score"] = "unavailable"
        row["claim_safety_score"] = "unavailable"
        row["evidence_completeness_score"] = "unavailable"
        row["paper_use_decision"] = "not_used"
    else:
        artifact_fields = ["contract_status", "capability_graph_status", "scene_action_status", "telemetry_status", "typed_claim_gate_status", "run_card_status", "dashboard_status"]
        row["artifact_completeness_score"] = _mean(row[field] for field in artifact_fields if _is_enabled(method_protocol, field))
        row["claim_safety_score"] = "{:.3f}".format(_score_value(evidence.get("claim_safety_status", row.get("typed_claim_gate_status"))) or 0.0)
        evidence_fields = ["native_driver_evidence_status", "human_review_status", "local_path_safety_status", "forbidden_physical_modification_status"]
        row["evidence_completeness_score"] = _mean(row[field] for field in evidence_fields if _is_enabled(method_protocol, field))
        row["overall_construction_score"] = _weighted_average(row)
        if evidence_basis == "synthetic_fixture":
            row["paper_use_decision"] = "method_validation_only"
        elif evidence.get("paper_use_decision") != "unavailable":
            row["paper_use_decision"] = evidence.get("paper_use_decision")
        elif row["overall_construction_score"] != "unavailable" and float(row["overall_construction_score"]) >= 0.85:
            row["paper_use_decision"] = "main_text_candidate"
        else:
            row["paper_use_decision"] = "supplementary_or_limitation"

    errors = _errors_for_score(row, registry_row, evidence, method_protocol)
    row["primary_failure_reason"] = errors[0]["error_type"] if errors else "none"
    row["recommended_action"] = errors[0]["recommended_action"] if errors else "keep evaluation evidence synchronized"
    return {field: row.get(field, "") for field in CONSTRUCTION_SCORE_FIELDS}, errors


def _load_by_id(rows, key):
    return {row.get(key): row for row in rows}


def _metadata_stub(registry_row):
    return {
        "solver": registry_row.get("solver", "unavailable"),
        "case_slug": registry_row.get("case_slug", "unavailable"),
        "combo_id": registry_row.get("combo_id", "case_level"),
        "contract_status": "missing",
        "capability_graph_status": "missing",
        "native_driver_evidence_status": "missing",
        "scene_action_status": "missing",
        "bounded_repair_status": "missing",
        "execution_status": "missing",
        "execution_classification_status": "missing",
        "telemetry_status": "missing",
        "typed_claim_gate_status": "missing",
        "run_card_status": "missing",
        "dashboard_status": "missing",
        "human_review_status": "missing",
        "local_path_safety_status": "unavailable",
        "forbidden_physical_modification_status": "unavailable",
        "claim_safety_status": "missing",
        "public_release_status": "missing",
        "paper_use_decision": "unavailable",
    }


def score_registry(registry_csv: Path, output_dir: Path):
    registry_csv = Path(registry_csv)
    output_dir = ensure_dir(Path(output_dir))
    root = registry_csv.parent
    tasks = _load_by_id(read_csv(root / "construction_task_suite.csv"), "task_id")
    protocols = _load_by_id(read_csv(root / "construction_method_protocols.csv"), "method_id")
    score_rows = []
    error_rows = []
    for row in collect_registry(registry_csv):
        if row.get("run_dir") or row.get("artifact_pack"):
            evidence = collect_run_evidence(row.get("run_dir") or None, row.get("artifact_pack") or None)
        else:
            evidence = _metadata_stub(row)
        method = protocols.get(row.get("method_id"), {"method_id": row.get("method_id", "unavailable")})
        task = tasks.get(row.get("task_id"), {"task_id": row.get("task_id", "unavailable")})
        score_row, errors = score_evidence(evidence, method, task, registry_row=row)
        score_rows.append(score_row)
        error_rows.extend({field: error.get(field, "") for field in CONSTRUCTION_ERROR_FIELDS} for error in errors)
    write_csv(output_dir / "construction_quality_score.csv", CONSTRUCTION_SCORE_FIELDS, score_rows)
    write_csv(output_dir / "construction_error_taxonomy.csv", CONSTRUCTION_ERROR_FIELDS, error_rows)
    return {"score_rows": score_rows, "error_rows": error_rows}


def _default_method(method_id):
    protocols = {row.get("method_id"): row for row in default_method_protocols()}
    if method_id == "clothbenchagent_full" and "cab_full" in protocols:
        method = dict(protocols["cab_full"])
        method["method_id"] = "clothbenchagent_full"
        method["method_name"] = "ClothBenchAgent full protocol"
        return method
    return protocols.get(method_id) or protocols.get("cab_full") or {"method_id": method_id}


def _default_task_for_evidence(evidence):
    tasks = default_task_suite()
    for task in tasks:
        if task.get("solver") == evidence.get("solver") and task.get("case_slug") == evidence.get("case_slug"):
            return task
    return {
        "task_id": "{}_{}".format(evidence.get("solver", "solver"), evidence.get("case_slug", "case")).replace(" ", "_").lower(),
        "solver": evidence.get("solver", "unavailable"),
        "case_slug": evidence.get("case_slug", "unavailable"),
        "combo_id": evidence.get("combo_id", "case_level"),
    }


def score_construction_run(run_dir=None, artifact_pack=None, method_id="clothbenchagent_full", output_dir=None):
    evidence = collect_run_evidence(run_dir=run_dir, artifact_pack=artifact_pack)
    method = _default_method(method_id)
    task = _default_task_for_evidence(evidence)
    registry_row = {
        "eval_run_id": "{}_{}".format(method_id, evidence.get("root_label", "run")).replace(" ", "_"),
        "method_id": method_id,
        "task_id": task.get("task_id", "unavailable"),
        "solver": evidence.get("solver", "unavailable"),
        "case_slug": evidence.get("case_slug", "unavailable"),
        "combo_id": evidence.get("combo_id", "case_level"),
        "run_dir": str(run_dir or ""),
        "artifact_pack": str(artifact_pack or ""),
        "evidence_basis": "measured_run" if evidence.get("available") == "yes" else "unavailable",
        "agent_backend": evidence.get("agent_backend", "unavailable"),
        "run_label": evidence.get("run_label", evidence.get("root_label", "unavailable")),
        "notes": "direct Phase7 score from run/artifact evidence; construction-quality only",
    }
    row, errors = score_evidence(evidence, method, task, registry_row=registry_row)
    if output_dir:
        output_dir = ensure_dir(Path(output_dir))
        write_csv(output_dir / "construction_quality_score.csv", CONSTRUCTION_SCORE_FIELDS, [row])
        write_csv(output_dir / "construction_error_taxonomy.csv", CONSTRUCTION_ERROR_FIELDS, errors)
    return {"score_row": row, "error_rows": errors, "evidence": evidence}
