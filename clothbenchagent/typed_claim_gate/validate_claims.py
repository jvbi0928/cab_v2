from pathlib import Path
import os

from .fields import TYPED_CLAIM_VALIDATION_FIELDS
from .report import build_typed_claim_gate
from ..utils import ensure_dir, read_csv, write_csv, write_json, write_text


UNSAFE_CLAIM_TYPES = {
    "C_PHYSICAL_CORRECTNESS",
    "C_STRICT_NONPENETRATION",
    "C_EXACT_FRICTION_VALIDATION",
    "C_AUTONOMOUS_VALIDATION",
    "C_GENERAL_SOLVER_RANKING",
}

SOLVER_CASE_SPECIFIC_CLAIM_TYPES = {
    "C_EXECUTION_COMPLETION",
    "C_EXECUTION_LIMITATION",
    "C_SCENE_ACTION_EVIDENCED",
    "C_DIAGNOSTIC_PROXY",
    "C_SCALABILITY_LIMITED",
    "C_REPOSITORY_CAPABILITY",
    "C_NATIVE_DRIVER_DISCOVERY",
}


def _root(run_dir=None, artifact_pack=None):
    return Path(artifact_pack or run_dir).resolve()


def _load_or_build(run_dir=None, artifact_pack=None):
    root = _root(run_dir=run_dir, artifact_pack=artifact_pack)
    report_path = root / "claim_gate" / "typed_claim_gate_report.csv"
    claims_path = root / "claim_gate" / "typed_claim_inventory.csv"
    rewrite_path = root / "claim_gate" / "claim_rewrite_suggestions.csv"
    if report_path.exists() and claims_path.exists():
        return {
            "root": root,
            "report_rows": read_csv(report_path),
            "claim_rows": read_csv(claims_path),
            "rewrite_rows": read_csv(rewrite_path),
        }
    result = build_typed_claim_gate(run_dir=run_dir, artifact_pack=artifact_pack)
    return result


def _paper_use(claims_by_id, report_row):
    claim = claims_by_id.get(report_row.get("claim_id"), {})
    return str(claim.get("paper_use_level", "") or "").strip().lower()


def _finding(findings, severity, claim_id, claim_type, rule_status, paper_use, scope, reason, action):
    findings.append(
        {
            "finding_id": "TCGVAL-{0:03d}".format(len(findings) + 1),
            "severity": severity,
            "claim_id": claim_id,
            "claim_type": claim_type,
            "rule_status": rule_status,
            "paper_use_level": paper_use or "unavailable",
            "evidence_scope_match": scope or "unavailable",
            "reason": reason,
            "recommended_action": action,
        }
    )


def validate_typed_claim_gate(run_dir=None, artifact_pack=None):
    result = _load_or_build(run_dir=run_dir, artifact_pack=artifact_pack)
    rows = result["report_rows"]
    claims_by_id = {row.get("claim_id"): row for row in result.get("claim_rows", [])}
    rewrite_ids = {row.get("claim_id") for row in result.get("rewrite_rows", [])}
    findings = []
    strict = os.environ.get("CAB_FRAMEWORK_STRICT") == "1"
    for row in rows:
        claim_id = row.get("claim_id", "")
        status = row.get("rule_status", "")
        claim_type = row.get("claim_type", "")
        paper = _paper_use(claims_by_id, row)
        scope = row.get("evidence_scope_match", "")
        is_main = paper in ("main_text", "main_text_candidate")

        if status.startswith("ALLOW") and scope == "no_match":
            _finding(findings, "FAIL", claim_id, claim_type, status, paper, scope, "allowed claim has no compatible scoped evidence", "filter evidence by solver/case/combo or mark claim not used")
        if status.startswith("ALLOW") and scope == "cross_case_framework_evidence" and claim_type in SOLVER_CASE_SPECIFIC_CLAIM_TYPES:
            _finding(findings, "FAIL", claim_id, claim_type, status, paper, scope, "solver/case-specific claim uses cross-case framework evidence", "use matching run evidence or downgrade the claim")

        if status == "BLOCK" and is_main:
            _finding(findings, "FAIL", claim_id, claim_type, status, paper, scope, "blocked claim is marked for main text", "rewrite claim using safe wording or remove from main text")
        elif status == "BLOCK":
            severity = "PASS" if claim_id in rewrite_ids or row.get("safe_wording") else "WARN"
            _finding(findings, severity, claim_id, claim_type, status, paper, scope, "unsafe claim safely blocked outside main text", "keep rewrite suggestion with paper-facing artifacts")

        if status == "REQUIRES_AUTHOR_DECISION" and is_main:
            _finding(
                findings,
                "FAIL" if strict else "WARN",
                claim_id,
                claim_type,
                status,
                paper,
                scope,
                "main-text claim requires final author decision",
                "close author review or move claim out of main text",
            )
        if status == "REVIEW":
            _finding(
                findings,
                "FAIL" if strict and is_main else "WARN",
                claim_id,
                claim_type,
                status,
                paper,
                scope,
                "claim has warning-only or ambiguous mandatory evidence",
                "resolve the ambiguous evidence, obtain review, or remove the claim from main text",
            )
        if status == "INSUFFICIENT_EVIDENCE" and is_main:
            _finding(findings, "FAIL", claim_id, claim_type, status, paper, scope, "main-text claim has insufficient typed evidence", "collect compatible evidence or remove the claim from main text")
        if claim_type in UNSAFE_CLAIM_TYPES and status != "BLOCK":
            _finding(findings, "FAIL", claim_id, claim_type, status, paper, scope, "unsafe claim type is not blocked", "block physical/ranking/autonomy overclaim or provide separate author-approved evidence")
        if is_main and scope == "case_level":
            _finding(findings, "WARN", claim_id, claim_type, status, paper, scope, "main-text claim uses case-level rather than combo-level evidence", "confirm combo-level evidence before final submission if the claim is combo-specific")

    fail_count = len([row for row in findings if row["severity"] == "FAIL"])
    warn_count = len([row for row in findings if row["severity"] == "WARN"])
    return {
        "status": "FAIL" if fail_count else "WARN" if warn_count else "PASS",
        "findings": findings,
        "rows": rows,
        "claim_rows": result.get("claim_rows", []),
    }


def _markdown(validation):
    lines = [
        "# Typed Claim Gate Validation Report",
        "",
        "## Summary",
        "",
        "- Status: {}".format(validation.get("status", "FAIL")),
        "- Findings: {}".format(len(validation.get("findings", []))),
        "- FAIL: {}".format(len([row for row in validation.get("findings", []) if row.get("severity") == "FAIL"])),
        "- WARN: {}".format(len([row for row in validation.get("findings", []) if row.get("severity") == "WARN"])),
        "",
        "## Boundary",
        "",
        "Validation checks evidence-to-claim safety and scope. It does not certify physical correctness.",
        "",
        "## Findings",
        "",
    ]
    for row in validation.get("findings", []):
        lines.append(
            "- [{severity}] {claim_id}: {reason} ({recommended_action})".format(**row)
        )
    return "\n".join(lines) + "\n"


def write_typed_claim_validation_reports(run_dir=None, artifact_pack=None, validation=None):
    root = _root(run_dir=run_dir, artifact_pack=artifact_pack)
    validation = validation or validate_typed_claim_gate(run_dir=run_dir, artifact_pack=artifact_pack)
    out = ensure_dir(root / "claim_gate")
    findings = [
        {field: row.get(field, "") for field in TYPED_CLAIM_VALIDATION_FIELDS}
        for row in validation.get("findings", [])
    ]
    write_csv(out / "typed_claim_gate_validation_findings.csv", TYPED_CLAIM_VALIDATION_FIELDS, findings)
    write_json(
        out / "typed_claim_gate_validation_report.json",
        {
            "status": validation.get("status", "FAIL"),
            "counts": {
                "findings": len(findings),
                "fail": len([row for row in findings if row.get("severity") == "FAIL"]),
                "warn": len([row for row in findings if row.get("severity") == "WARN"]),
                "pass": len([row for row in findings if row.get("severity") == "PASS"]),
            },
            "findings": findings,
        },
    )
    write_text(out / "typed_claim_gate_validation_report.md", _markdown(validation))
    return validation
