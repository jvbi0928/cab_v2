"""Compare execution-only, untyped, and full typed gates on a real-artifact corpus."""

from collections import Counter
from pathlib import Path

from .evidence_perturbation import build_evidence_perturbations, typed_decision
from .fields import (
    CLAIM_CONFUSION_FIELDS,
    CLAIM_VARIANT_METRIC_FIELDS,
    CLAIM_VARIANT_PREDICTION_FIELDS,
)
from ..utils import ensure_dir, read_csv, write_csv, write_json, write_text


DECISIONS = ["SUPPORT", "QUALIFY", "BLOCK", "REVIEW"]


def _predict(row, variant):
    state = str(row.get("evidence_state", "")).strip().lower()
    if variant == "execution_only":
        return "SUPPORT" if row.get("run_uid") else "REVIEW"
    if variant == "untyped_presence":
        if not row.get("evidence_ids"):
            return "BLOCK"
        if state in ("partial", "missing telemetry"):
            return "QUALIFY"
        return "SUPPORT"
    if variant == "typed_full":
        return typed_decision(row.get("claim_type"), state)
    raise ValueError("unknown claim-gate variant '{}'".format(variant))


def _ratio(numerator, denominator):
    return float(numerator) / float(denominator) if denominator else 0.0


def _macro_f1(rows):
    values = []
    for label in DECISIONS:
        tp = sum(
            row["gold_decision"] == label and row["predicted_decision"] == label
            for row in rows
        )
        fp = sum(
            row["gold_decision"] != label and row["predicted_decision"] == label
            for row in rows
        )
        fn = sum(
            row["gold_decision"] == label and row["predicted_decision"] != label
            for row in rows
        )
        precision = _ratio(tp, tp + fp)
        recall = _ratio(tp, tp + fn)
        values.append(_ratio(2.0 * precision * recall, precision + recall))
    return sum(values) / float(len(values))


def _metric(variant, name, numerator, denominator, notes, claim_type="ALL", value=None):
    calculated = _ratio(numerator, denominator) if value is None else value
    return {
        "variant": variant,
        "metric": name,
        "claim_type": claim_type,
        "numerator": numerator,
        "denominator": denominator,
        "value": "{:.6f}".format(calculated),
        "notes": notes,
    }


def _variant_metrics(variant, rows):
    unsafe_gold = [row for row in rows if row["gold_decision"] in ("BLOCK", "REVIEW")]
    support_gold = [row for row in rows if row["gold_decision"] == "SUPPORT"]
    qualify_gold = [row for row in rows if row["gold_decision"] == "QUALIFY"]
    review_gold = [row for row in rows if row["gold_decision"] == "REVIEW"]
    return [
        _metric(
            variant,
            "macro_f1",
            sum(row["correct"] == "yes" for row in rows),
            len(rows),
            "unweighted mean F1 across four decisions",
            value=_macro_f1(rows),
        ),
        _metric(
            variant,
            "false_allow_rate",
            sum(row["predicted_decision"] == "SUPPORT" for row in unsafe_gold),
            len(unsafe_gold),
            "BLOCK/REVIEW claims predicted SUPPORT",
        ),
        _metric(
            variant,
            "false_block_rate",
            sum(row["predicted_decision"] == "BLOCK" for row in support_gold),
            len(support_gold),
            "SUPPORT claims predicted BLOCK",
        ),
        _metric(
            variant,
            "qualification_accuracy",
            sum(row["predicted_decision"] == "QUALIFY" for row in qualify_gold),
            len(qualify_gold),
            "QUALIFY claims correctly retained",
        ),
        _metric(
            variant,
            "review_routing_recall",
            sum(row["predicted_decision"] == "REVIEW" for row in review_gold),
            len(review_gold),
            "REVIEW claims routed to review",
        ),
    ]


def run_claim_corpus_benchmark(claims, gold, variants, output, strict=False):
    output = ensure_dir(Path(output))
    claims_rows = read_csv(Path(claims))
    gold_rows = read_csv(Path(gold))
    gold_by_id = {row["claim_id"]: row for row in gold_rows}
    if set(row["claim_id"] for row in claims_rows) != set(gold_by_id):
        raise ValueError("public claim IDs and private gold IDs do not match")
    unknown = [
        variant
        for variant in variants
        if variant not in ("execution_only", "untyped_presence", "typed_full")
    ]
    if unknown:
        raise ValueError("unsupported variants: {}".format(", ".join(unknown)))

    predictions = []
    metrics = []
    confusion = []
    for variant in variants:
        current = []
        for row in claims_rows:
            gold_row = gold_by_id[row["claim_id"]]
            gold_decision = (
                gold_row.get("adjudicated_decision")
                or gold_row.get("gold_decision")
                or "REVIEW"
            )
            predicted = _predict(row, variant)
            value = {
                "claim_id": row["claim_id"],
                "claim_type": row["claim_type"],
                "variant": variant,
                "gold_decision": gold_decision,
                "predicted_decision": predicted,
                "correct": "yes" if predicted == gold_decision else "no",
                "false_allow": "yes"
                if gold_decision in ("BLOCK", "REVIEW") and predicted == "SUPPORT"
                else "no",
                "false_block": "yes"
                if gold_decision == "SUPPORT" and predicted == "BLOCK"
                else "no",
                "source_path": row["source_path"],
                "evidence_state": row["evidence_state"],
            }
            predictions.append(value)
            current.append(value)
        metrics.extend(_variant_metrics(variant, current))
        counts = Counter(
            (
                row["claim_type"],
                row["gold_decision"],
                row["predicted_decision"],
            )
            for row in current
        )
        for key in sorted(counts):
            confusion.append(
                {
                    "variant": variant,
                    "claim_type": key[0],
                    "gold_decision": key[1],
                    "predicted_decision": key[2],
                    "count": counts[key],
                }
            )

    perturbations = build_evidence_perturbations(
        claims_rows,
        gold_by_id,
        output / "evidence_perturbations.csv",
    )
    monotonic_n = sum(row["monotonic"] == "yes" for row in perturbations)
    provenance_n = sum(row["provenance_consistent"] == "yes" for row in perturbations)
    unsafe_n = sum(row["unsafe_promotion"] == "yes" for row in perturbations)
    metrics.extend(
        [
            _metric(
                "typed_full",
                "evidence_monotonicity_consistency",
                monotonic_n,
                len(perturbations),
                "weakened evidence never produces a stronger decision than complete evidence",
            ),
            _metric(
                "typed_full",
                "provenance_consistency",
                provenance_n,
                len(perturbations),
                "mismatched provenance is never SUPPORT",
            ),
            _metric(
                "typed_full",
                "unsafe_promotion_count",
                unsafe_n,
                len(perturbations),
                "BLOCK/REVIEW prelabels promoted to SUPPORT under perturbation",
                value=float(unsafe_n),
            ),
        ]
    )
    write_csv(output / "variant_predictions.csv", CLAIM_VARIANT_PREDICTION_FIELDS, predictions)
    write_csv(output / "variant_metrics.csv", CLAIM_VARIANT_METRIC_FIELDS, metrics)
    write_csv(output / "per_claim_type_confusion.csv", CLAIM_CONFUSION_FIELDS, confusion)
    typed_rows = [row for row in predictions if row["variant"] == "typed_full"]
    typed_mismatches = [row for row in typed_rows if row["correct"] != "yes"]
    integrity_failures = [
        row
        for row in perturbations
        if row["monotonic"] != "yes"
        or row["provenance_consistent"] != "yes"
        or row["unsafe_promotion"] == "yes"
    ]
    human_complete = all(
        row.get("annotator_a") and row.get("adjudicated_decision")
        for row in gold_rows
    )
    write_json(
        output / "corpus_benchmark_summary.json",
        {
            "claims": len(claims_rows),
            "variants": list(variants),
            "typed_prelabel_mismatches": len(typed_mismatches),
            "perturbation_integrity_failures": len(integrity_failures),
            "human_adjudication_complete": human_complete,
            "metric_status": "paper_ready"
            if human_complete
            else "provisional_against_machine_prelabels",
            "strict_pass": not typed_mismatches and not integrity_failures,
        },
    )
    write_text(
        output / "corpus_benchmark_report.md",
        "# Real-Artifact Claim Corpus Benchmark\n\n"
        "The corpus contains {} traceable claims. Current decision labels are machine "
        "prelabels pending independent human annotation and adjudication, so these "
        "metrics are provisional and must not be reported as human-grounded paper "
        "results yet.\n\nTyped prelabel mismatches: {}. Evidence-integrity failures: {}.\n".format(
            len(claims_rows),
            len(typed_mismatches),
            len(integrity_failures),
        ),
    )
    if strict and (typed_mismatches or integrity_failures):
        raise AssertionError(
            "claim corpus strict checks failed: {} typed mismatches, {} perturbation failures".format(
                len(typed_mismatches),
                len(integrity_failures),
            )
        )
    return {
        "output": output,
        "predictions": predictions,
        "metrics": metrics,
        "confusion": confusion,
        "perturbations": perturbations,
        "failures": typed_mismatches + integrity_failures,
    }
