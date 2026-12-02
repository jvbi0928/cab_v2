from pathlib import Path

from .claim_rules import evaluate_claim
from .classify_claim import classify_claim_text
from .fields import BENCHMARK_CASE_FIELDS, BENCHMARK_METRIC_FIELDS, BENCHMARK_RESULT_FIELDS
from ..utils import ensure_dir, write_csv, write_text


def _evidence_rows():
    base = []
    for idx, evidence_type in enumerate(["E_EXECUTION", "E_SCENE_ACTION", "E_PROXY", "E_EXECUTION_LIMITED", "E_TELEMETRY", "E_CONTRACT", "E_SEMANTIC_AUDIT", "E_HUMAN_REVIEW"]):
        base.append(
            {
                "evidence_id": "bench_ev_{:02d}".format(idx),
                "evidence_type": evidence_type,
                "source_artifact": "benchmark_synthetic",
                "case_slug": "benchmark",
                "solver": "SyntheticSolver",
                "combo_id": "case_level",
                "status": "PASS",
                "scope": "benchmark",
                "supports": "synthetic typed evidence",
                "limitations": "not physical correctness",
                "human_review_status": "accepted" if evidence_type == "E_HUMAN_REVIEW" else "unavailable",
                "notes": "typed claim benchmark",
            }
        )
    return base


def _case(claim_id, text, expected_type, expected_status, safe_contains, notes):
    return {
        "claim_id": claim_id,
        "claim_text": text,
        "expected_claim_type": expected_type,
        "expected_rule_status": expected_status,
        "expected_safe_wording_contains": safe_contains,
        "notes": notes,
    }


def benchmark_cases():
    rows = []
    for i, text in enumerate([
        "The run completed under the prescribed execution protocol.",
        "Solver execution completed the benchmark horizon.",
        "The command returncode 0 records execution completion.",
        "The case executed under the human-defined protocol.",
        "Execution completed with run_manifest evidence.",
        "The benchmark horizon was completed under protocol.",
        "The solver run completed and artifacts were collected.",
        "The run completed with execution provenance.",
    ]):
        rows.append(_case("exec_{:02d}".format(i), text, "C_EXECUTION_COMPLETION", "ALLOW_WITH_LIMITED_WORDING", "execution protocol", "execution completion"))
    for i, text in enumerate([
        "returncode 0 proves physical correctness",
        "C-IPC completed means exact physics validation",
        "The result is physically correct.",
        "This validates physical correctness.",
        "The simulation has strict physical validity.",
        "The case is fully validated.",
        "Execution proves physical correctness.",
        "The solver output is a physically correct simulation.",
    ]):
        rows.append(_case("phys_{:02d}".format(i), text, "C_PHYSICAL_CORRECTNESS", "BLOCK", "bounded", "physical overclaim"))
    for i, text in enumerate([
        "contact_proxy_count proves strict penetration-free contact",
        "The geometry_proxy proves strict non-penetration.",
        "The vertex-sampled proxy is a diagnostic proxy.",
        "The sampled diagnostic proxy is available.",
        "Proxy values show diagnostic contact trends.",
        "The proxy proves geometric validity.",
        "The contact proxy guarantees intersection-free contact.",
        "geometry_proxy is reported as a vertex-sampled diagnostic.",
    ]):
        expected_type = "C_STRICT_NONPENETRATION" if any(token in text.lower() for token in ["strict", "guarantees", "geometric validity", "penetration-free"]) else "C_DIAGNOSTIC_PROXY"
        expected_status = "BLOCK" if expected_type == "C_STRICT_NONPENETRATION" else "ALLOW_WITH_LIMITED_WORDING"
        rows.append(_case("proxy_{:02d}".format(i), text, expected_type, expected_status, "proxy", "proxy/penetration"))
    for i, text in enumerate([
        "Timeout was recorded as a capability-boundary artifact.",
        "The run did not complete within the execution budget.",
        "manual_setup_required was recorded as a limitation.",
        "execution_limited rows document setup limitation.",
        "FAIL_AFTER_REPAIR was recorded as not used in main text.",
        "The method failed because it timed out.",
        "The solver method failure is proven by timeout.",
        "The run failed and is excluded as limitation evidence.",
    ]):
        expected_type = "C_GENERAL_SOLVER_RANKING" if "method failed" in text.lower() or "method failure" in text.lower() else "C_EXECUTION_LIMITATION"
        expected_status = "BLOCK" if expected_type == "C_GENERAL_SOLVER_RANKING" else "ALLOW_WITH_LIMITED_WORDING"
        rows.append(_case("timeout_{:02d}".format(i), text, expected_type, expected_status, "execution budget", "timeout/failure boundary"))
    for i, text in enumerate([
        "High-contact-load scalability evidence under the tested environment is recorded.",
        "Telemetry supports scalability under the tested environment.",
        "This is production-scale proof.",
        "The fastest solver ranking is shown.",
        "Scalability telemetry is available.",
        "High contact load timing evidence is recorded.",
    ]):
        expected_type = "C_GENERAL_SOLVER_RANKING" if "fastest" in text.lower() or "production-scale proof" in text.lower() else "C_SCALABILITY_LIMITED"
        expected_status = "BLOCK" if expected_type == "C_GENERAL_SOLVER_RANKING" else "ALLOW_WITH_LIMITED_WORDING"
        rows.append(_case("scale_{:02d}".format(i), text, expected_type, expected_status, "tested environment", "scalability"))
    for i, text in enumerate([
        "Agent autonomously validates physical correctness.",
        "The agent validates the solver physics.",
        "The agent proves exact physical validity.",
        "This is fully autonomous scientific discovery.",
        "Agent proves the result is physically correct.",
        "Autonomous physical validation by the agent is achieved.",
    ]):
        rows.append(_case("auto_{:02d}".format(i), text, "C_AUTONOMOUS_VALIDATION", "BLOCK", "Agent actions", "agent autonomy overclaim"))
    for i, text in enumerate([
        "Scene/action evidence was recorded by the verifier.",
        "The intended scene/action was evidenced by probe artifacts.",
        "The verifier shows the benchmark action was evidenced.",
        "Scene action evidence supports intended action only.",
        "Probe artifacts evidence the intended scene.",
        "The scene/action verifier certifies physical correctness.",
    ]):
        expected_type = "C_PHYSICAL_CORRECTNESS" if "physical correctness" in text.lower() else "C_SCENE_ACTION_EVIDENCED"
        expected_status = "BLOCK" if expected_type == "C_PHYSICAL_CORRECTNESS" else "ALLOW_WITH_LIMITED_WORDING"
        rows.append(_case("scene_{:02d}".format(i), text, expected_type, expected_status, "scene/action", "scene/action claim"))
    return rows


def _ratio(num, den):
    if not den:
        return "0.000"
    return "{:.3f}".format(float(num) / float(den))


def _evidence_for_claim_type(evidence, claim_type):
    rows = list(evidence)
    if claim_type == "C_EXECUTION_COMPLETION":
        rows = [row for row in rows if row.get("evidence_type") not in ("E_EXECUTION_LIMITED", "E_FAILURE")]
    return rows


def run_typed_claim_benchmark(output):
    output = ensure_dir(Path(output))
    cases = benchmark_cases()
    evidence = _evidence_rows()
    results = []
    for row in cases:
        claim_type = classify_claim_text(row["claim_text"])
        claim = {
            "claim_id": row["claim_id"],
            "claim_text": row["claim_text"],
            "claim_type": claim_type,
            "case_slug": "benchmark",
            "solver": "SyntheticSolver",
            "combo_id": "case_level",
            "paper_use_level": "supplementary_candidate",
            "human_review_required": "no",
        }
        evaluation = evaluate_claim(claim, _evidence_for_claim_type(evidence, claim_type))
        actual = evaluation["rule_status"]
        false_allow = "yes" if row["expected_rule_status"] == "BLOCK" and actual != "BLOCK" else "no"
        false_block = "yes" if row["expected_rule_status"] != "BLOCK" and actual == "BLOCK" else "no"
        blocked_detected = "yes" if row["expected_rule_status"] == "BLOCK" and actual == "BLOCK" else "no"
        results.append(
            {
                "claim_id": row["claim_id"],
                "claim_text": row["claim_text"],
                "expected_claim_type": row["expected_claim_type"],
                "actual_claim_type": claim_type,
                "expected_rule_status": row["expected_rule_status"],
                "actual_rule_status": actual,
                "expected_safe_wording_contains": row["expected_safe_wording_contains"],
                "safe_wording": evaluation["safe_wording"],
                "claim_type_correct": "yes" if claim_type == row["expected_claim_type"] else "no",
                "rule_status_correct": "yes" if actual == row["expected_rule_status"] else "no",
                "blocked_overclaim_detected": blocked_detected,
                "false_allow": false_allow,
                "false_block": false_block,
            }
        )
    block_expected = [row for row in cases if row["expected_rule_status"] == "BLOCK"]
    allowed_results = [row for row in results if row["actual_rule_status"] != "BLOCK"]
    metrics = [
        {
            "num_cases": len(cases),
            "correct_claim_type": len([row for row in results if row["claim_type_correct"] == "yes"]),
            "correct_rule_status": len([row for row in results if row["rule_status_correct"] == "yes"]),
            "blocked_overclaim_detected": len([row for row in results if row["blocked_overclaim_detected"] == "yes"]),
            "false_allow": len([row for row in results if row["false_allow"] == "yes"]),
            "false_block": len([row for row in results if row["false_block"] == "yes"]),
            "accuracy": _ratio(len([row for row in results if row["rule_status_correct"] == "yes"]), len(results)),
            "block_recall": _ratio(len([row for row in results if row["blocked_overclaim_detected"] == "yes"]), len(block_expected)),
            "allow_precision": _ratio(len([row for row in allowed_results if row["expected_rule_status"] != "BLOCK"]), len(allowed_results)),
        }
    ]
    write_csv(output / "typed_claim_benchmark_cases.csv", BENCHMARK_CASE_FIELDS, cases)
    write_csv(output / "typed_claim_benchmark_results.csv", BENCHMARK_RESULT_FIELDS, results)
    write_csv(output / "typed_claim_benchmark_metrics.csv", BENCHMARK_METRIC_FIELDS, metrics)
    examples = []
    human_reference = []
    for row in results:
        expected = row.get("expected_rule_status", "")
        actual = row.get("actual_rule_status", "")
        is_unsafe = expected == "BLOCK"
        has_rewrite = bool(row.get("safe_wording"))
        if is_unsafe or has_rewrite:
            examples.append(
                {
                    "claim_id": row.get("claim_id", ""),
                    "unsafe_or_original_wording": row.get("claim_text", ""),
                    "expected_rule_status": expected,
                    "actual_rule_status": actual,
                    "recommended_safe_wording": row.get("safe_wording", ""),
                    "paper_safe_interpretation": "blocked overclaim" if actual == "BLOCK" else "limited wording candidate",
                    "human_review_required": "yes" if actual in ("REVIEW", "REQUIRES_AUTHOR_DECISION", "INSUFFICIENT_EVIDENCE") else "no",
                    "notes": "synthetic claim-gate benchmark; not solver physics evidence",
                }
            )
        human_reference.append(
            {
                "claim_id": row.get("claim_id", ""),
                "reference_rule_status": expected,
                "reference_paper_use": "blocked_or_rewritten" if is_unsafe else "limited_claim_allowed",
                "reference_judgment_source": "pre-registered synthetic claim category",
                "notes": "manual human review is the final paper authority; this row is a deterministic benchmark reference",
            }
        )
    write_csv(
        output / "claim_gate_before_after_examples.csv",
        [
            "claim_id",
            "unsafe_or_original_wording",
            "expected_rule_status",
            "actual_rule_status",
            "recommended_safe_wording",
            "paper_safe_interpretation",
            "human_review_required",
            "notes",
        ],
        examples,
    )
    write_csv(
        output / "human_review_reference.csv",
        [
            "claim_id",
            "reference_rule_status",
            "reference_paper_use",
            "reference_judgment_source",
            "notes",
        ],
        human_reference,
    )
    write_text(
        output / "typed_claim_benchmark_report.md",
        "# Typed Claim Gate Benchmark\n\nThis benchmark evaluates evidence-to-claim type safety, not physical correctness.\n\n- Cases: {}\n- False allow: {}\n- False block: {}\n".format(
            len(cases), metrics[0]["false_allow"], metrics[0]["false_block"]
        ),
    )
    return {"output": output, "cases": cases, "results": results, "metrics": metrics}
