"""Run the independent checksum-and-evidence holdout verifier."""

import time
from pathlib import Path

from ..evaluation.fields import (
    MUTATION_METRIC_FIELDS,
    MUTATION_PREDICTION_FIELDS,
)
from ..utils import read_csv, read_json, write_csv, write_json
from .artifact_mutations import _sha256_file, generate_artifact_holdout


VERIFIER_VERSION = "artifact-holdout-verifier-v1"


def verify_public_case(case_root):
    started = time.monotonic()
    case_root = Path(case_root)
    contract = read_json(case_root / "audit_contract.json")
    public = read_json(case_root / "case_public.json")
    package = case_root / "package"
    mismatches = []
    axes = []
    evidence = []
    for check in contract.get("checks", []):
        path = package / check["relative_path"]
        evidence.append(check["relative_path"])
        actual = _sha256_file(path) if path.exists() and path.is_file() else "missing"
        if actual != check["sha256"]:
            mismatches.append(check["relative_path"])
            axes.append(check["audit_axis"])
    predicted = "INVALID" if mismatches else "VALID"
    return {
        "case_id": public["case_id"],
        "source_run_uid": public["source_run_uid"],
        "source_hash": public["source_hash"],
        "predicted_label": predicted,
        "review_required": "no",
        "detected_axes": ";".join(sorted(set(axes))),
        "evidence_ids": ";".join(evidence),
        "runtime_ms": "{:.3f}".format((time.monotonic() - started) * 1000.0),
    }


def _metric(metric, axis, numerator, denominator, notes):
    value = float(numerator) / float(denominator) if denominator else 0.0
    return {
        "metric": metric,
        "audit_axis": axis,
        "numerator": numerator,
        "denominator": denominator,
        "value": "{:.6f}".format(value),
        "notes": notes,
    }


def _metrics(rows):
    invalid = [row for row in rows if row["expected_label"] == "INVALID"]
    valid = [row for row in rows if row["expected_label"] == "VALID"]
    output = [
        _metric(
            "failure_detection_recall",
            "ALL",
            sum(row["predicted_label"] == "INVALID" for row in invalid),
            len(invalid),
            "artifact-grounded invalid mutations",
        ),
        _metric(
            "valid_control_specificity",
            "CONTROL",
            sum(row["predicted_label"] == "VALID" for row in valid),
            len(valid),
            "valid controls preserved",
        ),
        _metric(
            "false_pass_rate",
            "ALL",
            sum(row["predicted_label"] == "VALID" for row in invalid),
            len(invalid),
            "invalid cases predicted valid",
        ),
        _metric(
            "false_alarm_rate",
            "CONTROL",
            sum(row["predicted_label"] == "INVALID" for row in valid),
            len(valid),
            "valid controls predicted invalid",
        ),
        _metric(
            "review_routing_rate",
            "ALL",
            sum(row["review_required"] == "yes" for row in rows),
            len(rows),
            "deterministic contract mismatches require no ambiguity routing",
        ),
    ]
    for axis in ["V{}".format(index) for index in range(1, 10)]:
        cases = [row for row in invalid if row["audit_axis"] == axis]
        output.append(
            _metric(
                "per_axis_recall",
                axis,
                sum(row["predicted_label"] == "INVALID" for row in cases),
                len(cases),
                "axis-specific artifact mutations",
            )
        )
    return output


def run_artifact_holdout_benchmark(
    source_registry,
    output,
    seed=20260727,
    invalid_per_axis=2,
    valid_controls=6,
    strict=False,
):
    generated = generate_artifact_holdout(
        source_registry,
        output,
        seed=seed,
        invalid_per_axis=invalid_per_axis,
        valid_controls=valid_controls,
    )
    private = {row["case_id"]: row for row in generated["private_rows"]}
    predictions = []
    for public in generated["public_rows"]:
        raw = verify_public_case(generated["output"] / "cases" / public["case_id"])
        gold = private[public["case_id"]]
        predictions.append(
            {
                "case_id": raw["case_id"],
                "source_run_uid": raw["source_run_uid"],
                "source_hash": raw["source_hash"],
                "audit_axis": gold["audit_axis"],
                "mutation_family": gold["mutation_family"],
                "expected_label": gold["expected_label"],
                "predicted_label": raw["predicted_label"],
                "review_required": raw["review_required"],
                "evidence_ids": raw["evidence_ids"],
                "changed_files": gold["changed_files"],
                "diff_hash": gold["diff_hash"],
                "verifier_version": VERIFIER_VERSION,
                "runtime_ms": raw["runtime_ms"],
            }
        )
    metrics = _metrics(predictions)
    write_csv(generated["output"] / "predictions.csv", MUTATION_PREDICTION_FIELDS, predictions)
    write_csv(generated["output"] / "metrics.csv", MUTATION_METRIC_FIELDS, metrics)
    failures = [
        row
        for row in predictions
        if row["expected_label"] != row["predicted_label"]
    ]
    write_json(
        generated["output"] / "benchmark_summary.json",
        {
            "verifier_version": VERIFIER_VERSION,
            "cases": len(predictions),
            "invalid_cases": sum(row["expected_label"] == "INVALID" for row in predictions),
            "valid_controls": sum(row["expected_label"] == "VALID" for row in predictions),
            "mismatches": len(failures),
            "strict_pass": not failures,
            "gold_labels_read_after_public_case_prediction": True,
        },
    )
    if strict and failures:
        raise AssertionError("{} holdout predictions disagree with gold".format(len(failures)))
    return {
        "output": generated["output"],
        "predictions": predictions,
        "metrics": metrics,
        "failures": failures,
    }
