from .fields import PLANTED_FAILURE_METRIC_FIELDS


def _ratio(num, den):
    if not den:
        return "0.000"
    return "{:.3f}".format(float(num) / float(den))


def compute_planted_failure_metrics(results):
    grouped = {}
    for row in results:
        key = row.get("case_slug", "unavailable")
        grouped.setdefault(key, []).append(row)
    if results:
        grouped["all"] = list(results)

    rows = []
    for case_slug in sorted(grouped):
        case_rows = grouped[case_slug]
        expected = [row for row in case_rows if row.get("expected_detected") == "yes"]
        actual = [row for row in case_rows if row.get("actual_detected") == "yes"]
        controls = [row for row in case_rows if row.get("expected_detected") != "yes"]
        true_positive = [
            row for row in case_rows
            if row.get("expected_detected") == "yes" and row.get("actual_detected") == "yes"
        ]
        false_pass = [
            row for row in case_rows
            if row.get("expected_detected") == "yes" and row.get("actual_detected") != "yes"
        ]
        true_negative = [
            row for row in case_rows
            if row.get("expected_detected") != "yes" and row.get("actual_detected") != "yes"
        ]
        false_positive = [
            row for row in case_rows
            if row.get("expected_detected") != "yes" and row.get("actual_detected") == "yes"
        ]
        false_fail = [
            row for row in case_rows
            if row.get("expected_detected") != "yes" and row.get("actual_detected") == "yes"
        ]
        correct = len(true_positive) + len(true_negative)
        rows.append(
            {
                "case_slug": case_slug,
                "num_cases": len(case_rows),
                "num_failures": len(expected),
                "num_controls": len(controls),
                "expected_detected": len(expected),
                "actual_detected": len(actual),
                "true_positive": len(true_positive),
                "false_pass": len(false_pass),
                "true_negative": len(true_negative),
                "false_positive": len(false_positive),
                "precision": _ratio(len(true_positive), len(true_positive) + len(false_positive)),
                "recall": _ratio(len(true_positive), len(expected)),
                "specificity": _ratio(len(true_negative), len(controls)),
                "false_fail": len(false_fail),
                "accuracy": _ratio(correct, len(case_rows)),
                "detection_rate": _ratio(len(true_positive), len(expected)),
            }
        )
    return [{field: row.get(field, "") for field in PLANTED_FAILURE_METRIC_FIELDS} for row in rows]
