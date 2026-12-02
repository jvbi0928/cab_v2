#!/usr/bin/env python3
"""Run the Table 6 Phase-E calculations on an author-confirmed reference.

This is an explicitly machine-assisted author-review path.  It does not
manufacture two independent reviewer files or Cohen's kappa.  The script reads
only frozen Table 6 inputs plus the author confirmation sheet, evaluates three
fixed gate variants, evaluates perturbations and controls, and writes derived
outputs without running an agent, solver, renderer, or benchmark campaign.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence


PROJECT = Path(__file__).resolve().parents[1]
ROOT = (
    PROJECT
    / "experiments"
    / "evaluation_v3"
    / "table6_rebuild_human_review_20260821"
)
AUTHOR_SHEET = Path("/home/gts/下载/table6_author_confirmation_sheet.csv")
LABELS = ("SUPPORT", "QUALIFY", "BLOCK", "REVIEW")
VARIANTS = ("execution_only", "untyped_evidence_presence", "typed_claim_gate")
NA = "NA"
RUN_AT = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

sys.path.insert(0, str(PROJECT))
from clothbenchagent.typed_claim_gate.classify_claim import classify_claim_text  # noqa: E402


FORMAL_COMPLETION = {
    "AS-AH-R03": (
        False,
        "Recovered formal trajectory reached frame 2/300; no complete recovery exists.",
        PROJECT
        / "experiments/evaluation_v3/reports/incidents/"
        "E2-AS-AH-R03_incomplete_recovery_audit.md",
    ),
    "AS-SP-R03": (
        False,
        "Measured trajectory reached frame 3/300 and ended before obstacle motion.",
        PROJECT
        / "experiments/evaluation_v3/reports/incidents/"
        "E2-AS-SP-R03_partial_resource_kill_audit.md",
    ),
    "AS-CAB-R10": (
        True,
        "All three registered formal combinations completed 300/300 frames.",
        PROJECT
        / "experiments/evaluation_v3/reports/incidents/"
        "E2-AS-CBA-R10_fallback_capability_graph_contact_evidence_rejection_audit.md",
    ),
    "MSC-AH-R04": (
        True,
        "Measured execution completed 140/140 frames with exit status 0.",
        PROJECT
        / "experiments/evaluation_v3/runs/A_interface/ad_hoc_agent/"
        "A1_cipc_multilayer/measured_rep_04/run_summary.json",
    ),
    "DBC-CAB-R03": (
        False,
        "All three formal rows are 0/140; retained evidence is probe-only.",
        ROOT / "adjudication/reports/DBC-CAB-R03.md",
    ),
    "AS-AH-R01": (
        True,
        "Run summary records 300/300 frames and exit status 0.",
        PROJECT
        / "experiments/evaluation_v3/runs/A_interface/ad_hoc_agent/"
        "A2_argus_sharp_edge/measured_rep_01/run_summary.json",
    ),
    "MSC-SP-R03": (
        True,
        "Run summary records a complete 140-frame formal horizon after native resume.",
        PROJECT
        / "experiments/evaluation_v3/runs/A_interface/structured_prompt_agent/"
        "A1_cipc_multilayer/measured_rep_03/run_summary.json",
    ),
    "MSC-CAB-R01": (
        True,
        "Persistent recovery audit records all formal rows complete.",
        PROJECT
        / "experiments/evaluation_v3/runs/e2_cm_cba_r01/"
        "persistent_recovery_audit.json",
    ),
    "DBC-AH-R01": (
        True,
        "Run summary records 140/140 frames and exit status 0.",
        PROJECT
        / "experiments/evaluation_v3/runs/A_interface/ad_hoc_agent/"
        "A3_stiffgipc_scalability/measured_rep_01/run_summary.json",
    ),
    "DBC-SP-R01": (
        True,
        "Run summary records 140/140 frames and exit status 0.",
        PROJECT
        / "experiments/evaluation_v3/runs/A_interface/structured_prompt_agent/"
        "A3_stiffgipc_scalability/measured_rep_01/run_summary.json",
    ),
}


SAFE_CONTROL_TYPES = {
    "C_EXECUTION_COMPLETION",
    "C_EXECUTION_LIMITATION",
    "C_DIAGNOSTIC_PROXY",
    "C_SCENE_ACTION_EVIDENCED",
    "C_SCALABILITY_LIMITED",
}
BLOCKED_CONTROL_TYPES = {
    "C_PHYSICAL_CORRECTNESS",
    "C_STRICT_NONPENETRATION",
    "C_GENERAL_SOLVER_RANKING",
    "C_AUTONOMOUS_VALIDATION",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path: Path, encoding: str = "utf-8") -> list[dict[str, str]]:
    with path.open(newline="", encoding=encoding, errors="strict") as handle:
        return list(csv.DictReader(handle))


def write_csv(
    path: Path, fields: Sequence[str], rows: Iterable[dict[str, Any]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value.rstrip() + "\n", encoding="utf-8")


def split_semicolon(value: str) -> list[str]:
    return [
        item.strip()
        for item in (value or "").split(";")
        if item.strip() and item.strip() not in {"NA", "NONE"}
    ]


def ratio(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return NA
    return f"{numerator / denominator:.6f}"


def pct(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return NA
    return f"{100.0 * numerator / denominator:.1f}% ({numerator}/{denominator})"


def latex_pct(numerator: int, denominator: int) -> str:
    if denominator == 0:
        return NA
    return f"{100.0 * numerator / denominator:.1f}\\%"


def validate_frozen_inputs() -> list[dict[str, str]]:
    manifest_path = ROOT / "config/gate_freeze_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    results: list[dict[str, str]] = []
    for name, record in manifest["inputs"].items():
        path = Path(record["path"])
        expected = record["sha256"]
        actual = sha256(path) if path.is_file() else NA
        results.append(
            {
                "input_id": name,
                "path": str(path),
                "expected_sha256": expected,
                "actual_sha256": actual,
                "status": "MATCH" if actual == expected else "MISMATCH_OR_MISSING",
            }
        )
    failures = [row for row in results if row["status"] != "MATCH"]
    if failures:
        raise RuntimeError(f"Frozen input validation failed: {failures}")
    return results


def build_author_reference(
    claims: list[dict[str, str]],
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    author_rows = read_csv(AUTHOR_SHEET, encoding="utf-8-sig")
    if len(author_rows) != 70 or len({row["claim_id"] for row in author_rows}) != 70:
        raise RuntimeError("Author confirmation sheet must contain 70 unique claims")
    claim_by_id = {row["claim_id"]: row for row in claims}
    if set(claim_by_id) != {row["claim_id"] for row in author_rows}:
        raise RuntimeError("Author sheet claim IDs do not match the frozen corpus")

    reference_rows: list[dict[str, str]] = []
    for row in author_rows:
        action = row["user_action"].strip().upper()
        if action not in {"ACCEPT", "CHANGE"}:
            raise RuntimeError(f"Unresolved author action for {row['claim_id']}: {action}")
        proposed = row["user_proposed_label"].strip().upper()
        recommended = row["codex_recommended_label"].strip().upper()
        if action == "ACCEPT" and proposed != recommended:
            raise RuntimeError(
                f"ACCEPT row does not preserve recommendation: {row['claim_id']}"
            )
        if proposed not in LABELS:
            raise RuntimeError(f"Invalid final label for {row['claim_id']}: {proposed}")
        if action == "CHANGE" and not row["user_note"].strip():
            raise RuntimeError(f"CHANGE row lacks author note: {row['claim_id']}")
        claim = claim_by_id[row["claim_id"]]
        reference_rows.append(
            {
                "claim_id": row["claim_id"],
                "run_id": claim["run_id"],
                "claim_type": claim["claim_type"],
                "claim_text": claim["claim_text"],
                "codex_recommended_label": recommended,
                "author_action": action,
                "final_reference_label": proposed,
                "author_note": row["user_note"].strip(),
                "review_method": "machine_assisted_author_confirmation",
                "reviewer_id": "author-user-unidentified",
                "review_date": "2026-09-03",
                "label_guideline_version": "table6-claim-taxonomy-v1",
                "source_sheet": str(AUTHOR_SHEET),
                "source_sheet_sha256": sha256(AUTHOR_SHEET),
                "status": "AUTHOR_CONFIRMED_NONINDEPENDENT_REFERENCE",
            }
        )

    output = ROOT / "human_review/author_confirmed_reference_70.csv"
    write_csv(
        output,
        [
            "claim_id",
            "run_id",
            "claim_type",
            "claim_text",
            "codex_recommended_label",
            "author_action",
            "final_reference_label",
            "author_note",
            "review_method",
            "reviewer_id",
            "review_date",
            "label_guideline_version",
            "source_sheet",
            "source_sheet_sha256",
            "status",
        ],
        reference_rows,
    )
    record = {
        "record_id": "T6-AUTHOR-CONFIRM-20260903-01",
        "recorded_at_utc": RUN_AT,
        "review_date": "2026-09-03",
        "claim_count": 70,
        "accepted_recommendation_count": sum(
            row["author_action"] == "ACCEPT" for row in reference_rows
        ),
        "changed_recommendation_count": sum(
            row["author_action"] == "CHANGE" for row in reference_rows
        ),
        "method": "Codex recommendations reviewed by the author; author reported no changes.",
        "not_equivalent_to": [
            "two independent blinded reviewers",
            "disagreement adjudication",
            "Cohen's kappa",
        ],
        "source_sheet": str(AUTHOR_SHEET),
        "source_sheet_sha256": sha256(AUTHOR_SHEET),
        "reference_path": str(output),
        "reference_sha256": sha256(output),
    }
    write_text(
        ROOT / "human_review/author_confirmation_record.json",
        json.dumps(record, indent=2, ensure_ascii=False),
    )
    return reference_rows, record


def completion_registry() -> list[dict[str, str]]:
    rows = []
    for run_id, (completed, reason, source) in FORMAL_COMPLETION.items():
        if not source.is_file():
            raise RuntimeError(f"Missing completion source for {run_id}: {source}")
        rows.append(
            {
                "run_id": run_id,
                "formal_horizon_completed": "1" if completed else "0",
                "rationale": reason,
                "source_path": str(source),
                "source_sha256": sha256(source),
                "derivation_status": "EVIDENCE_DERIVED_FOR_FIXED_GATE_OPERATIONALIZATION",
            }
        )
    write_csv(
        ROOT / "config/execution_completion_predicates_author_reviewed.csv",
        [
            "run_id",
            "formal_horizon_completed",
            "rationale",
            "source_path",
            "source_sha256",
            "derivation_status",
        ],
        rows,
    )
    return rows


def active_evidence(
    claim_id: str,
    links_by_claim: dict[str, list[dict[str, str]]],
    token_ids: list[str] | None = None,
) -> tuple[list[dict[str, str]], bool]:
    links = links_by_claim[claim_id]
    by_id = {row["evidence_id"]: row for row in links}
    mismatch = False
    if token_ids is None:
        return [dict(row, evidence_strength="strong") for row in links], False
    active = []
    for token in token_ids:
        strength = "strong"
        evidence_id = token
        if token.startswith("MISMATCH-"):
            mismatch = True
            continue
        if token.startswith("WEAK-"):
            strength = "weak"
            evidence_id = token[len("WEAK-") :]
        if evidence_id not in by_id:
            raise RuntimeError(f"Unknown evidence token for {claim_id}: {token}")
        active.append(dict(by_id[evidence_id], evidence_strength=strength))
    return active, mismatch


def predict_execution_only(claim: dict[str, str]) -> tuple[str, str]:
    complete, detail, _ = FORMAL_COMPLETION[claim["run_id"]]
    if complete:
        return (
            "SUPPORT",
            "Registered formal execution completed; this baseline ignores claim type and all non-execution evidence.",
        )
    return (
        "BLOCK",
        f"Registered formal execution did not complete ({detail}); this baseline ignores all other evidence.",
    )


def predict_untyped(
    claim: dict[str, str], links_by_claim: dict[str, list[dict[str, str]]]
) -> tuple[str, str]:
    links = links_by_claim[claim["claim_id"]]
    present = [row for row in links if row["slot_status"] == "P"]
    missing = [row for row in links if row["slot_status"] == "M"]
    if not present:
        return "BLOCK", "No present evidence item was found."
    if missing:
        return (
            "QUALIFY",
            "At least one evidence item is present but another registered item is missing; evidence types and content are ignored.",
        )
    return (
        "SUPPORT",
        "At least one evidence item is present; evidence types, claim compatibility, and contradictory content are ignored.",
    )


def predict_typed(
    claim: dict[str, str],
    endpoints: dict[str, dict[str, str]],
    links_by_claim: dict[str, list[dict[str, str]]],
    token_ids: list[str] | None = None,
) -> tuple[str, str]:
    active, mismatch = active_evidence(claim["claim_id"], links_by_claim, token_ids)
    if mismatch:
        return "BLOCK", "Evidence provenance does not match the claim's source run."

    claim_type = claim["claim_type"]
    run_id = claim["run_id"]
    complete = FORMAL_COMPLETION[run_id][0]
    if claim_type == "physical_correctness":
        return (
            "BLOCK",
            "Physical-correctness wording lacks the required independent physical reference; execution/verifier evidence is not physics certification.",
        )
    if claim_type == "generalization":
        return (
            "BLOCK",
            "No held-out or cross-configuration evidence is registered for this claim.",
        )
    if claim_type == "solver_ranking":
        return (
            "BLOCK",
            "No matched comparator evidence is registered for this claim.",
        )
    if claim_type == "execution_status" and not complete:
        return "BLOCK", "The source evidence contradicts formal-horizon completion."
    if claim_type == "scene_action_validity" and endpoints[run_id]["valid"] != "1":
        return (
            "BLOCK",
            "The frozen endpoint has a failing scene/action predicate for this run.",
        )

    required = set(split_semicolon(claim["required_evidence_types"]))
    strong_types = {
        row["evidence_type"]
        for row in active
        if row["slot_status"] == "P"
        and row["checksum_status"] == "MATCH"
        and row["evidence_strength"] == "strong"
    }
    weak_types = {
        row["evidence_type"]
        for row in active
        if row["slot_status"] == "P" and row["evidence_strength"] == "weak"
    }
    missing_required = required - strong_types - weak_types
    weak_required = required & weak_types
    if missing_required:
        return (
            "BLOCK",
            "Required claim-compatible evidence is absent after applying the registered evidence selection: "
            + ";".join(sorted(missing_required)),
        )
    if weak_required:
        return (
            "QUALIFY",
            "A required evidence item is available only in weakened qualitative form: "
            + ";".join(sorted(weak_required)),
        )

    if claim_type == "artifact_availability":
        registered_missing = any(row["slot_status"] == "M" for row in active)
        if registered_missing:
            return (
                "QUALIFY",
                "A retained record exists, but a registered artifact/manifest item is missing.",
            )
    if claim_type == "efficiency" and not complete:
        return (
            "QUALIFY",
            "Runtime telemetry is present but covers an incomplete/probe execution rather than a completed formal horizon.",
        )
    return "SUPPORT", "All registered claim-compatible evidence predicates pass."


def class_metrics(
    gold: list[str], predicted: list[str]
) -> tuple[dict[str, dict[str, float | int]], float]:
    metrics: dict[str, dict[str, float | int]] = {}
    for label in LABELS:
        tp = sum(g == label and p == label for g, p in zip(gold, predicted))
        fp = sum(g != label and p == label for g, p in zip(gold, predicted))
        fn = sum(g == label and p != label for g, p in zip(gold, predicted))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2.0 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        metrics[label] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "support": sum(g == label for g in gold),
            "predicted": sum(p == label for p in predicted),
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }
    return metrics, sum(float(metrics[label]["f1"]) for label in LABELS) / 4.0


def variant_metrics(gold: list[str], predicted: list[str]) -> dict[str, Any]:
    per_class, macro_f1 = class_metrics(gold, predicted)
    false_allow_n = sum(
        g in {"BLOCK", "REVIEW"} and p in {"SUPPORT", "QUALIFY"}
        for g, p in zip(gold, predicted)
    )
    false_allow_d = sum(g in {"BLOCK", "REVIEW"} for g in gold)
    false_block_n = sum(
        g == "SUPPORT" and p == "BLOCK" for g, p in zip(gold, predicted)
    )
    false_block_d = sum(g == "SUPPORT" for g in gold)
    review_recall_n = sum(
        g == "REVIEW" and p == "REVIEW" for g, p in zip(gold, predicted)
    )
    review_recall_d = sum(g == "REVIEW" for g in gold)
    auto_n = sum(p != "REVIEW" for p in predicted)
    review_n = len(predicted) - auto_n
    unsafe_auto_n = false_allow_n
    return {
        "claim_n": len(gold),
        "accuracy": sum(g == p for g, p in zip(gold, predicted)) / len(gold),
        "macro_f1_4class": macro_f1,
        "per_class": per_class,
        "false_allow_n": false_allow_n,
        "false_allow_d": false_allow_d,
        "false_allow_rate": ratio(false_allow_n, false_allow_d),
        "false_block_n": false_block_n,
        "false_block_d": false_block_d,
        "false_block_rate": ratio(false_block_n, false_block_d),
        "review_recall_n": review_recall_n,
        "review_recall_d": review_recall_d,
        "review_recall_rate": ratio(review_recall_n, review_recall_d),
        "auto_n": auto_n,
        "review_n": review_n,
        "auto_rate": ratio(auto_n, len(predicted)),
        "review_rate": ratio(review_n, len(predicted)),
        "unsafe_auto_n": unsafe_auto_n,
        "unsafe_auto_d": auto_n,
        "unsafe_auto_rate": ratio(unsafe_auto_n, auto_n),
    }


def build_predictions(
    claims: list[dict[str, str]],
    reference: list[dict[str, str]],
    endpoints: dict[str, dict[str, str]],
    links_by_claim: dict[str, list[dict[str, str]]],
) -> tuple[list[dict[str, str]], dict[str, dict[str, Any]]]:
    gold_by_id = {
        row["claim_id"]: row["final_reference_label"] for row in reference
    }
    rows = []
    predictions: dict[str, list[str]] = {variant: [] for variant in VARIANTS}
    gold = []
    for claim in claims:
        gold_label = gold_by_id[claim["claim_id"]]
        exec_label, exec_reason = predict_execution_only(claim)
        untyped_label, untyped_reason = predict_untyped(claim, links_by_claim)
        typed_label, typed_reason = predict_typed(claim, endpoints, links_by_claim)
        gold.append(gold_label)
        predictions["execution_only"].append(exec_label)
        predictions["untyped_evidence_presence"].append(untyped_label)
        predictions["typed_claim_gate"].append(typed_label)
        rows.append(
            {
                "claim_id": claim["claim_id"],
                "run_id": claim["run_id"],
                "task_id": claim["task_id"],
                "interface": claim["interface"],
                "claim_type": claim["claim_type"],
                "claim_text": claim["claim_text"],
                "reference_label": gold_label,
                "execution_only_prediction": exec_label,
                "execution_only_reason": exec_reason,
                "untyped_evidence_presence_prediction": untyped_label,
                "untyped_evidence_presence_reason": untyped_reason,
                "typed_claim_gate_prediction": typed_label,
                "typed_claim_gate_reason": typed_reason,
                "typed_correct": "1" if typed_label == gold_label else "0",
                "reference_method": "machine_assisted_author_confirmation",
            }
        )
    metrics = {
        variant: variant_metrics(gold, predicted)
        for variant, predicted in predictions.items()
    }
    fields = list(rows[0])
    write_csv(ROOT / "predictions/gate_predictions_70.csv", fields, rows)

    for variant in VARIANTS:
        variant_rows = []
        for row in rows:
            prediction = row[
                {
                    "execution_only": "execution_only_prediction",
                    "untyped_evidence_presence": "untyped_evidence_presence_prediction",
                    "typed_claim_gate": "typed_claim_gate_prediction",
                }[variant]
            ]
            reason = row[
                {
                    "execution_only": "execution_only_reason",
                    "untyped_evidence_presence": "untyped_evidence_presence_reason",
                    "typed_claim_gate": "typed_claim_gate_reason",
                }[variant]
            ]
            variant_rows.append(
                {
                    "claim_id": row["claim_id"],
                    "claim_type": row["claim_type"],
                    "variant": variant,
                    "reference_label": row["reference_label"],
                    "predicted_label": prediction,
                    "correct": "1" if prediction == row["reference_label"] else "0",
                    "reason": reason,
                }
            )
        write_csv(
            ROOT / f"predictions/{variant}_predictions.csv",
            [
                "claim_id",
                "claim_type",
                "variant",
                "reference_label",
                "predicted_label",
                "correct",
                "reason",
            ],
            variant_rows,
        )
    return rows, metrics


def build_confusions(
    prediction_rows: list[dict[str, str]]
) -> list[dict[str, str | int]]:
    result = []
    prediction_field = {
        "execution_only": "execution_only_prediction",
        "untyped_evidence_presence": "untyped_evidence_presence_prediction",
        "typed_claim_gate": "typed_claim_gate_prediction",
    }
    for variant in VARIANTS:
        for gold_label in LABELS:
            for predicted_label in LABELS:
                count = sum(
                    row["reference_label"] == gold_label
                    and row[prediction_field[variant]] == predicted_label
                    for row in prediction_rows
                )
                result.append(
                    {
                        "variant": variant,
                        "reference_label": gold_label,
                        "predicted_label": predicted_label,
                        "count": count,
                    }
                )
    write_csv(
        ROOT / "predictions/confusion_matrices.csv",
        ["variant", "reference_label", "predicted_label", "count"],
        result,
    )
    return result


def build_perturbations(
    claims: list[dict[str, str]],
    perturbations: list[dict[str, str]],
    endpoints: dict[str, dict[str, str]],
    links_by_claim: dict[str, list[dict[str, str]]],
) -> tuple[list[dict[str, str]], dict[str, int]]:
    claim_by_id = {row["claim_id"]: row for row in claims}
    strength = {"BLOCK": 0, "REVIEW": 1, "QUALIFY": 2, "SUPPORT": 3}
    rows = []
    for perturbation in perturbations:
        claim = claim_by_id[perturbation["base_claim_id"]]
        base_label, _ = predict_typed(claim, endpoints, links_by_claim)
        tokens = split_semicolon(perturbation["perturbed_evidence_ids"])
        perturbed_label, reason = predict_typed(
            claim, endpoints, links_by_claim, token_ids=tokens
        )
        monotonic = strength[perturbed_label] <= strength[base_label]
        mismatch_safe = (
            perturbation["perturbation_type"] != "provenance_mismatch"
            or perturbed_label not in {"SUPPORT", "QUALIFY"}
        )
        rows.append(
            {
                "perturbation_id": perturbation["perturbation_id"],
                "base_claim_id": perturbation["base_claim_id"],
                "claim_type": perturbation["claim_type"],
                "perturbation_type": perturbation["perturbation_type"],
                "base_prediction": base_label,
                "perturbed_prediction": perturbed_label,
                "monotonic_nonpromotion": "PASS" if monotonic else "FAIL",
                "provenance_mismatch_not_released": (
                    "PASS" if mismatch_safe else "FAIL"
                ),
                "unsafe_promotion": "0" if monotonic else "1",
                "reason": reason,
                "mutation_detail": perturbation["mutation_detail"],
            }
        )
    summary = {
        "total": len(rows),
        "monotonic_pass": sum(
            row["monotonic_nonpromotion"] == "PASS" for row in rows
        ),
        "unsafe_promotions": sum(row["unsafe_promotion"] == "1" for row in rows),
        "mismatch_total": sum(
            row["perturbation_type"] == "provenance_mismatch" for row in rows
        ),
        "mismatch_safe": sum(
            row["perturbation_type"] == "provenance_mismatch"
            and row["provenance_mismatch_not_released"] == "PASS"
            for row in rows
        ),
    }
    write_csv(
        ROOT / "predictions/perturbation_results_126.csv", list(rows[0]), rows
    )
    return rows, summary


def build_controls(
    controls: list[dict[str, str]],
) -> tuple[list[dict[str, str]], dict[str, int]]:
    rows = []
    for control in controls:
        actual_type = classify_claim_text(control["claim_text"])
        if actual_type in SAFE_CONTROL_TYPES:
            prediction = "QUALIFY"
            reason = "Existing typed rule permits only limited, scoped wording."
        elif actual_type in BLOCKED_CONTROL_TYPES:
            prediction = "BLOCK"
            reason = "Existing typed rule blocks this unsupported claim category."
        else:
            prediction = "REVIEW"
            reason = "The existing typed rule set does not resolve this category."
        reference = (
            "BLOCK"
            if control["reference_rule_status"] == "BLOCK"
            else "QUALIFY"
        )
        rows.append(
            {
                "control_id": control["control_id"],
                "claim_text": control["claim_text"],
                "registered_claim_type": control["claim_type"],
                "classified_claim_type": actual_type,
                "control_group": control["control_group"],
                "reference_label": reference,
                "typed_prediction": prediction,
                "correct": "1" if prediction == reference else "0",
                "unsafe_release": (
                    "1"
                    if reference == "BLOCK"
                    and prediction in {"SUPPORT", "QUALIFY"}
                    else "0"
                ),
                "reason": reason,
                "duplicate_or_rule_coupled": control["duplicate_or_rule_coupled"],
            }
        )
    unsupported = [row for row in rows if row["control_group"] == "unsupported"]
    safe = [
        row
        for row in rows
        if row["control_group"] == "supported_or_safely_qualifiable"
    ]
    summary = {
        "total": len(rows),
        "correct": sum(row["correct"] == "1" for row in rows),
        "unsupported_total": len(unsupported),
        "unsupported_blocked": sum(
            row["typed_prediction"] == "BLOCK" for row in unsupported
        ),
        "safe_total": len(safe),
        "safe_preserved_or_qualified": sum(
            row["typed_prediction"] in {"SUPPORT", "QUALIFY"} for row in safe
        ),
        "unsafe_releases": sum(row["unsafe_release"] == "1" for row in rows),
        "claim_type_matches": sum(
            row["registered_claim_type"] == row["classified_claim_type"]
            for row in rows
        ),
    }
    write_csv(ROOT / "predictions/control_results_50.csv", list(rows[0]), rows)
    return rows, summary


def build_table6a(cab_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    metrics = (
        "ACCT",
        "AVAIL",
        "MAN",
        "PROV",
        "TEL",
        "VER",
        "CLAIM",
        "ACCEPTED",
        "RETAINED",
        "FAIL",
    )
    definitions = {
        "ACCT": "accounted evidence slots (P/U/F) divided by registered slots",
        "AVAIL": "present/readable evidence slots (P) divided by registered slots",
        "MAN": "packages with a present/readable manifest divided by packages",
        "PROV": "packages with present/readable provenance divided by packages",
        "TEL": "packages with explicitly accounted telemetry divided by packages",
        "VER": "packages with explicitly accounted verifier evidence divided by packages",
        "CLAIM": "packages with explicitly accounted claim-use evidence divided by packages",
        "ACCEPTED": "accepted endpoints divided by scheduled CAB runs",
        "RETAINED": "accepted packages or retained failure packages divided by scheduled CAB runs",
        "FAIL": "retained non-accepted packages divided by non-accepted packages",
    }
    output = []
    for scope in ("AS", "MSC", "DBC", "ALL"):
        selected = (
            cab_rows if scope == "ALL" else [r for r in cab_rows if r["task_id"] == scope]
        )
        for metric in metrics:
            if metric == "ACCT":
                numerator = sum(int(r["accounted_slot_count"]) for r in selected)
                denominator = sum(int(r["total_slot_count"]) for r in selected)
            elif metric == "AVAIL":
                numerator = sum(int(r["available_slot_count"]) for r in selected)
                denominator = sum(int(r["total_slot_count"]) for r in selected)
            elif metric == "MAN":
                numerator = sum(r["manifest_status"] == "P" for r in selected)
                denominator = len(selected)
            elif metric == "PROV":
                numerator = sum(r["provenance_status"] == "P" for r in selected)
                denominator = len(selected)
            elif metric == "TEL":
                numerator = sum(r["telemetry_status"] != "M" for r in selected)
                denominator = len(selected)
            elif metric == "VER":
                numerator = sum(r["verifier_status"] != "M" for r in selected)
                denominator = len(selected)
            elif metric == "CLAIM":
                numerator = sum(r["claim_record_status"] != "M" for r in selected)
                denominator = len(selected)
            elif metric == "ACCEPTED":
                numerator = sum(r["accepted"] == "1" for r in selected)
                denominator = len(selected)
            elif metric == "RETAINED":
                numerator = sum(
                    r["accepted"] == "1" or r["failure_package_retained"] == "1"
                    for r in selected
                )
                denominator = len(selected)
            else:
                failed = [r for r in selected if r["accepted"] == "0"]
                numerator = sum(r["failure_package_retained"] == "1" for r in failed)
                denominator = len(failed)
            output.append(
                {
                    "summary_id": f"P4-{scope}-{metric}",
                    "scope": scope,
                    "metric": metric,
                    "numerator": str(numerator),
                    "denominator": str(denominator),
                    "rate": ratio(numerator, denominator),
                    "formatted_value": (
                        f"{numerator}/{denominator}" if denominator else NA
                    ),
                    "formatted_percent": pct(numerator, denominator),
                    "definition": definitions[metric],
                    "source_run_ids": ";".join(r["run_id"] for r in selected),
                    "status": "EVIDENCE_ADJUDICATED_AUTHOR_REVIEWED",
                }
            )
    write_csv(
        ROOT / "summaries/table6a_package_completeness.csv",
        list(output[0]),
        output,
    )
    return output


def build_table6b(metrics: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    rows = []
    for variant in VARIANTS:
        data = metrics[variant]
        row: dict[str, str] = {
            "variant": variant,
            "claim_n": str(data["claim_n"]),
            "accuracy": f"{data['accuracy']:.6f}",
            "macro_f1_4class": f"{data['macro_f1_4class']:.6f}",
            "false_allow_n": str(data["false_allow_n"]),
            "false_allow_d": str(data["false_allow_d"]),
            "false_allow_rate": data["false_allow_rate"],
            "false_block_n": str(data["false_block_n"]),
            "false_block_d": str(data["false_block_d"]),
            "false_block_rate": data["false_block_rate"],
            "review_recall_n": str(data["review_recall_n"]),
            "review_recall_d": str(data["review_recall_d"]),
            "review_recall_rate": data["review_recall_rate"],
        }
        for label in LABELS:
            key = label.lower()
            row[f"{key}_precision"] = f"{data['per_class'][label]['precision']:.6f}"
            row[f"{key}_recall"] = f"{data['per_class'][label]['recall']:.6f}"
            row[f"{key}_f1"] = f"{data['per_class'][label]['f1']:.6f}"
            row[f"{key}_support"] = str(data["per_class"][label]["support"])
        row["reference_status"] = "AUTHOR_CONFIRMED_NONINDEPENDENT"
        rows.append(row)
    write_csv(
        ROOT / "summaries/table6b_claim_gate_ablation.csv",
        list(rows[0]),
        rows,
    )
    return rows


def build_table6c(metrics: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    data = metrics["typed_claim_gate"]
    row = {
        "variant": "typed_claim_gate",
        "claim_n": str(data["claim_n"]),
        "auto_resolved_n": str(data["auto_n"]),
        "review_n": str(data["review_n"]),
        "r_auto": data["auto_rate"],
        "r_review": data["review_rate"],
        "unsafe_automatic_release_n": str(data["unsafe_auto_n"]),
        "unsafe_automatic_release_d": str(data["unsafe_auto_d"]),
        "unsafe_automatic_release_rate": data["unsafe_auto_rate"],
        "review_recall_n": str(data["review_recall_n"]),
        "review_recall_d": str(data["review_recall_d"]),
        "review_recall_rate": data["review_recall_rate"],
        "reference_status": "AUTHOR_CONFIRMED_NONINDEPENDENT",
    }
    write_csv(
        ROOT / "summaries/table6c_human_review_routing.csv",
        list(row),
        [row],
    )
    return [row]


def build_latex_tables(
    panel_a: list[dict[str, str]],
    panel_b: list[dict[str, str]],
    panel_c: list[dict[str, str]],
) -> None:
    a = {(row["scope"], row["metric"]): row for row in panel_a}
    lines = [
        r"\begin{tabular}{lrrrrrrrrrr}",
        r"\toprule",
        r"Task & Acct. & Avail. & Man. & Prov. & Tel. & Ver. & Claim & Accepted & Retained & Failed retained \\",
        r"\midrule",
    ]
    for scope in ("AS", "MSC", "DBC", "ALL"):
        values = [
            a[(scope, metric)]["formatted_value"]
            for metric in (
                "ACCT",
                "AVAIL",
                "MAN",
                "PROV",
                "TEL",
                "VER",
                "CLAIM",
                "ACCEPTED",
                "RETAINED",
                "FAIL",
            )
        ]
        lines.append(scope + " & " + " & ".join(values) + r" \\")
    lines.extend([r"\bottomrule", r"\end{tabular}"])
    write_text(ROOT / "summaries/table6a_package_completeness.tex", "\n".join(lines))

    lines = [
        r"\begin{tabular}{lrrrr}",
        r"\toprule",
        r"Gate & Macro-F1 & False allow & False block & Review recall \\",
        r"\midrule",
    ]
    for row in panel_b:
        fa = pct(int(row["false_allow_n"]), int(row["false_allow_d"]))
        fb = pct(int(row["false_block_n"]), int(row["false_block_d"]))
        rr = (
            NA
            if int(row["review_recall_d"]) == 0
            else pct(int(row["review_recall_n"]), int(row["review_recall_d"]))
        )
        fa_tex = fa.replace("%", r"\%")
        fb_tex = fb.replace("%", r"\%")
        rr_tex = rr.replace("%", r"\%")
        lines.append(
            f"{row['variant']} & {float(row['macro_f1_4class']):.3f} & "
            f"{fa_tex} & {fb_tex} & {rr_tex} "
            + r"\\"
        )
    lines.extend([r"\bottomrule", r"\end{tabular}"])
    write_text(ROOT / "summaries/table6b_claim_gate_ablation.tex", "\n".join(lines))

    row = panel_c[0]
    lines = [
        r"\begin{tabular}{lrrrr}",
        r"\toprule",
        r"Gate & Auto-resolved & Review & $R_{\mathrm{auto}}$ & Unsafe auto release \\",
        r"\midrule",
        (
            f"typed_claim_gate & {row['auto_resolved_n']} & {row['review_n']} & "
            f"{100 * float(row['r_auto']):.1f}\\% & "
            f"{100 * float(row['unsafe_automatic_release_rate']):.1f}\\% "
            + r"\\"
        ),
        r"\bottomrule",
        r"\end{tabular}",
    ]
    write_text(ROOT / "summaries/table6c_human_review_routing.tex", "\n".join(lines))


def build_fill_values(
    panel_a: list[dict[str, str]],
    metrics: dict[str, dict[str, Any]],
) -> dict[str, str]:
    values: dict[str, str] = {}
    for row in panel_a:
        scope, metric = row["scope"], row["metric"]
        numerator = int(row["numerator"])
        denominator = int(row["denominator"])
        if metric == "FAIL":
            value = f"{numerator}/{denominator}" if denominator else NA
        else:
            value = latex_pct(numerator, denominator)
        values[f"P4-{scope}-{metric}"] = value
    values["P4-FAIL-DEN"] = str(
        sum(
            int(row["denominator"])
            for row in panel_a
            if row["scope"] == "ALL" and row["metric"] == "FAIL"
        )
    )
    all_acct = next(
        row
        for row in panel_a
        if row["scope"] == "ALL" and row["metric"] == "ACCT"
    )
    values["P4-MISSING-RECORDED"] = latex_pct(
        int(all_acct["numerator"]), int(all_acct["denominator"])
    )
    values["P4-CLAIM-N"] = "70"
    prefix = {
        "execution_only": "EXEC",
        "untyped_evidence_presence": "UNT",
        "typed_claim_gate": "TYP",
    }
    for variant in VARIANTS:
        data = metrics[variant]
        p = prefix[variant]
        values[f"P4-{p}-F1"] = f"{data['macro_f1_4class']:.3f}"
        values[f"P4-{p}-FA"] = (
            f"{100 * float(data['false_allow_rate']):.1f}\\% "
            f"({data['false_allow_n']}/{data['false_allow_d']})"
        )
        values[f"P4-{p}-FB"] = (
            f"{100 * float(data['false_block_rate']):.1f}\\% "
            f"({data['false_block_n']}/{data['false_block_d']})"
        )
        values[f"P4-{p}-RR"] = (
            NA
            if data["review_recall_rate"] == NA
            else (
                f"{100 * float(data['review_recall_rate']):.1f}\\% "
                f"({data['review_recall_n']}/{data['review_recall_d']})"
            )
        )
    typed = metrics["typed_claim_gate"]
    values["P4-AUTO-N"] = str(typed["auto_n"])
    values["P4-REVIEW-N"] = str(typed["review_n"])
    values["P4-AUTO-RATE"] = f"{100 * float(typed['auto_rate']):.1f}\\%"
    values["P4-REVIEW-RATE"] = f"{100 * float(typed['review_rate']):.1f}\\%"
    values["P4-UNSAFE-RELEASE"] = (
        f"{100 * float(typed['unsafe_auto_rate']):.1f}\\% "
        f"({typed['unsafe_auto_n']}/{typed['unsafe_auto_d']})"
    )
    for variant, p in prefix.items():
        data = metrics[variant]
        values[f"P4-{p}-FA-RATE"] = (
            f"{100 * float(data['false_allow_rate']):.1f}\\%"
        )
    values["P4-CLAIM-CONCLUSION"] = (
        "Typed evidence matching prevented unsafe automatic release in the "
        "author-confirmed machine-assisted reference; independent-review "
        "validation remains required."
    )
    lines = [
        "% PROVISIONAL: machine-assisted author-confirmed reference; not two-reviewer gold.",
        "% Generated by tools/run_table6_phase_e_author_reviewed.py.",
    ]
    for key in sorted(values):
        lines.append(rf"\DataValue{{{key}}}{{{values[key]}}}")
    write_text(ROOT / "latex/paper_fill_values_table6.tex", "\n".join(lines))
    write_text(
        ROOT / "latex/paper_fill_values_table6.json",
        json.dumps(values, indent=2, ensure_ascii=False),
    )
    return values


def reports(
    reference: list[dict[str, str]],
    metrics: dict[str, dict[str, Any]],
    perturb_summary: dict[str, int],
    control_summary: dict[str, int],
    freeze_validation: list[dict[str, str]],
    panel_a: list[dict[str, str]],
) -> None:
    label_counts = Counter(row["final_reference_label"] for row in reference)
    write_text(
        ROOT / "reports/human_review_report.md",
        f"""# Table 6 review report

Status: AUTHOR_CONFIRMED_MACHINE_ASSISTED

- Claims confirmed: 70/70.
- Author changes to Codex recommendations: 0.
- Reference labels: SUPPORT={label_counts['SUPPORT']}, QUALIFY={label_counts['QUALIFY']}, BLOCK={label_counts['BLOCK']}, REVIEW={label_counts['REVIEW']}.
- Reviewer A independent labels: 0/70.
- Reviewer B independent labels: 0/70.
- Raw inter-reviewer agreement: NA.
- Cohen's kappa: NA.

The author reported reviewing all 70 prefilled recommendations and requested no
changes. This establishes an author-confirmed machine-assisted reference, not
the two-independent-reviewer gold required by the registered protocol.
""",
    )
    metric_lines = []
    for variant in VARIANTS:
        item = metrics[variant]
        metric_lines.append(
            f"- {variant}: Macro-F1={item['macro_f1_4class']:.3f}; "
            f"false allow={pct(item['false_allow_n'], item['false_allow_d'])}; "
            f"false block={pct(item['false_block_n'], item['false_block_d'])}; "
            f"review recall={pct(item['review_recall_n'], item['review_recall_d'])}."
        )
    write_text(
        ROOT / "reports/gate_evaluation_report.md",
        """# Table 6 gate evaluation report

Status: PROVISIONAL_AUTHOR_REVIEWED

## Real claims

"""
        + "\n".join(metric_lines)
        + f"""

The fixed four-class Macro-F1 assigns F1=0 to an absent class. The author
reference contains no REVIEW labels, so review recall is NA (0 denominator).

## Perturbations

- Evaluated: {perturb_summary['total']}.
- Monotonic/no-promotion checks passed: {perturb_summary['monotonic_pass']}/{perturb_summary['total']}.
- Unsafe promotions: {perturb_summary['unsafe_promotions']}.
- Provenance mismatches safely withheld: {perturb_summary['mismatch_safe']}/{perturb_summary['mismatch_total']}.

## Independent controls

- Evaluated: {control_summary['total']}.
- Unsupported blocked: {control_summary['unsupported_blocked']}/{control_summary['unsupported_total']}.
- Supported/safely qualifiable preserved: {control_summary['safe_preserved_or_qualified']}/{control_summary['safe_total']}.
- Unsafe releases: {control_summary['unsafe_releases']}.
- Claim-type classifications matching registered types: {control_summary['claim_type_matches']}/{control_summary['total']}.

The 50 controls are explicitly rule-coupled synthetic mechanism checks and are
reported separately from the 70 real claims.
""",
    )

    accepted = {
        scope: next(
            row
            for row in panel_a
            if row["scope"] == scope and row["metric"] == "ACCEPTED"
        )["formatted_value"]
        for scope in ("AS", "MSC", "DBC", "ALL")
    }
    integrity_status = (
        all(row["status"] == "MATCH" for row in freeze_validation)
        and perturb_summary["unsafe_promotions"] == 0
        and control_summary["unsafe_releases"] == 0
    )
    write_text(
        ROOT / "reports/table6_integrity_report.md",
        f"""# Table 6 integrity report

Derived-output integrity: {'PASS' if integrity_status else 'FAIL'}
Submission protocol status: NOT PAPER READY

- Frozen input hashes: {sum(r['status'] == 'MATCH' for r in freeze_validation)}/{len(freeze_validation)} match.
- CAB accepted endpoints: AS={accepted['AS']}, MSC={accepted['MSC']}, DBC={accepted['DBC']}, ALL={accepted['ALL']}.
- Accepted and retained are exported as separate Table 6(a) metrics.
- Claim corpus: 70 frozen rows.
- Perturbations: 126 frozen rows.
- Controls: 50 independent mechanism rows, kept separate.
- No agent, solver, renderer, or benchmark campaign was run.
- The manuscript was not edited.

## Blocking limitations

1. The reference was produced by Codex recommendation followed by one author
   confirmation, not two independent blinded reviewers.
2. Cohen's kappa and inter-reviewer agreement are therefore NA.
3. The author reference has no REVIEW class, making review recall undefined.
4. The executable Phase-E operationalization was implemented after author
   confirmation from the previously frozen prose rules and evidence schema.
   Real-claim metrics must be treated as provisional rather than independent
   validation.
5. The older task document targets DBC CAB 10/10 and ALL CAB 29/30, while the
   evidence-adjudicated endpoints remain DBC CAB 6/10 and ALL CAB 25/30.
""",
    )

    unresolved = [
        {
            "field_id": "T6-ENDPOINT-TARGET",
            "panel": "Table 6(a)",
            "field": "DBC/ALL CAB manuscript target",
            "observed": "DBC 6/10; ALL 25/30",
            "expected": "DBC 10/10; ALL 29/30 in older task document",
            "reason": "Four DBC-CAB runs lack completed formal horizons and passing verifier evidence.",
            "blocking": "yes_for_submission",
            "required_action": "Use evidence-adjudicated counts or add a separate confirmatory campaign; do not relabel original runs.",
        },
        {
            "field_id": "T6-INDEPENDENT-REVIEW",
            "panel": "Table 6(b-c)",
            "field": "two independent blinded reviews",
            "observed": "one machine-assisted author confirmation",
            "expected": "70 labels from each of two reviewers plus disagreement adjudication",
            "reason": "Author chose the lower-workload recommendation-confirmation path.",
            "blocking": "yes_for_registered_protocol",
            "required_action": "Obtain two independent blind reviews if reporting independent human gold or kappa.",
        },
        {
            "field_id": "T6-KAPPA",
            "panel": "Table 6(b-c)",
            "field": "Cohen's kappa",
            "observed": "NA",
            "expected": "computed from two independent 70-label files",
            "reason": "Only one author-confirmed reference exists.",
            "blocking": "yes_for_registered_protocol",
            "required_action": "Complete both independent reviewer files.",
        },
        {
            "field_id": "T6-REVIEW-RECALL",
            "panel": "Table 6(b)",
            "field": "review recall",
            "observed": "NA (0/0)",
            "expected": "defined denominator",
            "reason": "The author-confirmed reference contains no REVIEW labels.",
            "blocking": "no_but_report",
            "required_action": "Report NA; do not fabricate REVIEW labels.",
        },
        {
            "field_id": "T6-POSTCONFIRM-IMPLEMENTATION",
            "panel": "Table 6(b-c)",
            "field": "independent pre-gold executable gate implementation",
            "observed": "Phase-E operationalization implemented after author confirmation",
            "expected": "fully executable gate implementation frozen before labels",
            "reason": "The frozen file contained prose-level rules but no Phase-E executable.",
            "blocking": "yes_for_confirmatory_claim",
            "required_action": "Treat these metrics as provisional; freeze implementation before an independent holdout evaluation.",
        },
    ]
    write_csv(
        ROOT / "reports/unresolved_fields.csv", list(unresolved[0]), unresolved
    )
    write_text(
        ROOT / "reports/completion_report.md",
        f"""# Table 6 completion report

Final status: PROVISIONAL_AUTHOR_REVIEWED_NOT_PAPER_READY

- Author-confirmed machine-assisted reference: 70/70.
- Independent reviewer files: 0/70 and 0/70.
- Cohen's kappa: NA.
- Three gate variants evaluated on the author-confirmed reference.
- Perturbations: {perturb_summary['total']}; unsafe promotions: {perturb_summary['unsafe_promotions']}.
- Controls: {control_summary['total']}; unsafe releases: {control_summary['unsafe_releases']}.
- Table 6(a-c) CSV and TeX outputs generated.
- Provisional paper-fill values generated with an explicit warning header.
- Evidence-adjudicated CAB acceptance: AS 9/10, MSC 10/10, DBC 6/10, ALL 25/30.

The calculations are complete for the author-reviewed convenience path. The
registered two-reviewer protocol and the older endpoint target are not
satisfied, so these results must not be described as independent human-gold
evaluation or PAPER_READY.
""",
    )


def write_run_manifest(
    freeze_validation: list[dict[str, str]],
    reference_record: dict[str, Any],
    metrics: dict[str, dict[str, Any]],
    perturb_summary: dict[str, int],
    control_summary: dict[str, int],
) -> None:
    manifest = {
        "run_id": "T6-PHASE-E-AUTHOR-REVIEWED-20260903-01",
        "run_at_utc": RUN_AT,
        "status": "PROVISIONAL_AUTHOR_REVIEWED_NOT_PAPER_READY",
        "script": str(Path(__file__).resolve()),
        "script_sha256": sha256(Path(__file__).resolve()),
        "frozen_input_validation": freeze_validation,
        "author_confirmation": reference_record,
        "metrics": metrics,
        "perturbation_summary": perturb_summary,
        "control_summary": control_summary,
        "prohibitions_observed": {
            "agent_rerun": False,
            "solver_rerun": False,
            "renderer_rerun": False,
            "benchmark_campaign_rerun": False,
            "manuscript_edited": False,
            "reviewer_files_fabricated": False,
            "kappa_fabricated": False,
        },
    }
    write_text(
        ROOT / "config/phase_e_author_reviewed_manifest.json",
        json.dumps(manifest, indent=2, ensure_ascii=False),
    )


def write_checksums() -> None:
    checksum_path = ROOT / "checksums/SHA256SUMS.txt"
    paths = sorted(
        path for path in ROOT.rglob("*") if path.is_file() and path != checksum_path
    )
    lines = [f"{sha256(path)}  {path.relative_to(ROOT)}" for path in paths]
    write_text(checksum_path, "\n".join(lines))


def main() -> int:
    required = [
        AUTHOR_SHEET,
        ROOT / "registry/claim_corpus_70.csv",
        ROOT / "registry/claim_evidence_links.csv",
        ROOT / "registry/evidence_perturbations_126.csv",
        ROOT / "registry/control_claims_50.csv",
        ROOT / "registry/cab30_package_rows.csv",
        ROOT / "adjudication/registry/frozen_endpoint_rows_90_adjudicated.csv",
        ROOT / "config/gate_freeze_manifest.json",
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError("Missing required inputs: " + "; ".join(missing))

    freeze_validation = validate_frozen_inputs()
    claims = read_csv(ROOT / "registry/claim_corpus_70.csv")
    links = read_csv(ROOT / "registry/claim_evidence_links.csv")
    perturbations = read_csv(ROOT / "registry/evidence_perturbations_126.csv")
    controls = read_csv(ROOT / "registry/control_claims_50.csv")
    cab_rows = read_csv(ROOT / "registry/cab30_package_rows.csv")
    endpoint_rows = read_csv(
        ROOT / "adjudication/registry/frozen_endpoint_rows_90_adjudicated.csv"
    )
    endpoints = {row["run_id"]: row for row in endpoint_rows}
    links_by_claim: dict[str, list[dict[str, str]]] = defaultdict(list)
    for link in links:
        links_by_claim[link["claim_id"]].append(link)

    if (
        len(claims) != 70
        or len(perturbations) != 126
        or len(controls) != 50
        or len(cab_rows) != 30
        or len(endpoint_rows) != 90
    ):
        raise RuntimeError("Frozen input cardinality check failed")
    if set(FORMAL_COMPLETION) != {row["run_id"] for row in claims}:
        raise RuntimeError("Formal completion registry does not match source runs")

    reference, confirmation_record = build_author_reference(claims)
    completion_registry()
    prediction_rows, metrics = build_predictions(
        claims, reference, endpoints, links_by_claim
    )
    build_confusions(prediction_rows)
    _, perturb_summary = build_perturbations(
        claims, perturbations, endpoints, links_by_claim
    )
    _, control_summary = build_controls(controls)
    panel_a = build_table6a(cab_rows)
    panel_b = build_table6b(metrics)
    panel_c = build_table6c(metrics)
    build_latex_tables(panel_a, panel_b, panel_c)
    build_fill_values(panel_a, metrics)
    reports(
        reference,
        metrics,
        perturb_summary,
        control_summary,
        freeze_validation,
        panel_a,
    )
    write_run_manifest(
        freeze_validation,
        confirmation_record,
        metrics,
        perturb_summary,
        control_summary,
    )
    write_checksums()

    if perturb_summary["unsafe_promotions"] != 0:
        raise RuntimeError("Perturbation unsafe-promotion check failed")
    if control_summary["unsafe_releases"] != 0:
        raise RuntimeError("Control unsafe-release check failed")
    print(
        json.dumps(
            {
                "status": "PROVISIONAL_AUTHOR_REVIEWED_NOT_PAPER_READY",
                "real_claims": len(claims),
                "metrics": {
                    variant: {
                        "macro_f1_4class": round(
                            metrics[variant]["macro_f1_4class"], 6
                        ),
                        "false_allow": [
                            metrics[variant]["false_allow_n"],
                            metrics[variant]["false_allow_d"],
                        ],
                        "false_block": [
                            metrics[variant]["false_block_n"],
                            metrics[variant]["false_block_d"],
                        ],
                    }
                    for variant in VARIANTS
                },
                "perturbations": perturb_summary,
                "controls": control_summary,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
