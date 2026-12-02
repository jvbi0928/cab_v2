from pathlib import Path

from .claim_rules import claim_rule_definitions, claim_rule_rows, evaluate_claim, rule_rows
from .evidence import collect_typed_claims, collect_typed_evidence
from .fields import (
    CLAIM_REWRITE_FIELDS,
    CLAIM_RULE_FIELDS,
    EVIDENCE_RULE_FIELDS,
    TYPED_CLAIM_FIELDS,
    TYPED_CLAIM_REPORT_FIELDS,
    TYPED_EVIDENCE_FIELDS,
)
from ..utils import ensure_dir, read_json, write_csv, write_json, write_text


def _mode(run_dir=None, artifact_pack=None):
    return "artifact_pack" if artifact_pack else "run"


def _root(run_dir=None, artifact_pack=None):
    return Path(artifact_pack or run_dir).resolve()


def _report_row(claim, evaluation):
    row = {
        "claim_id": claim.get("claim_id", ""),
        "claim_text": claim.get("claim_text", ""),
        "claim_type": claim.get("claim_type", ""),
        "evidence_ids": evaluation.get("evidence_ids", "unavailable"),
        "evidence_types": evaluation.get("evidence_types", "E_UNAVAILABLE"),
        "evidence_scope_match": evaluation.get("evidence_scope_match", "no_match"),
        "rule_status": evaluation.get("rule_status", "INSUFFICIENT_EVIDENCE"),
        "paper_use_decision": evaluation.get("paper_use_decision", "not_used"),
        "safe_wording": evaluation.get("safe_wording", ""),
        "blocked_wording": evaluation.get("blocked_wording", ""),
        "reason": evaluation.get("reason", ""),
        "human_review_required": evaluation.get("human_review_required", "yes"),
        "human_review_status": evaluation.get("human_review_status", "unavailable"),
        "source_artifacts": evaluation.get("source_artifacts", "unavailable"),
        "claim_rule_id": evaluation.get("claim_rule_id", "unavailable"),
        "claim_rule_version": evaluation.get("claim_rule_version", "unavailable"),
        "decision_trace": evaluation.get("decision_trace", "unavailable"),
    }
    return {field: row.get(field, "") for field in TYPED_CLAIM_REPORT_FIELDS}


def _rewrite_row(report_row):
    if report_row.get("rule_status") not in ("BLOCK", "REVIEW", "REQUIRES_AUTHOR_DECISION", "INSUFFICIENT_EVIDENCE"):
        return None
    return {
        "claim_id": report_row.get("claim_id", ""),
        "unsafe_or_original_wording": report_row.get("claim_text", ""),
        "risk_type": report_row.get("claim_type", "C_UNKNOWN"),
        "recommended_safe_wording": report_row.get("safe_wording", "use conservative benchmark-artifact wording"),
        "required_evidence_type": "compatible typed evidence plus accepted human review for main text",
        "available_evidence_type": report_row.get("evidence_types", "E_UNAVAILABLE"),
        "human_review_required": report_row.get("human_review_required", "yes"),
    }


def build_typed_claim_gate(run_dir=None, artifact_pack=None):
    root = _root(run_dir=run_dir, artifact_pack=artifact_pack)
    mode = _mode(run_dir=run_dir, artifact_pack=artifact_pack)
    evidence_rows = collect_typed_evidence(root, mode=mode)
    claim_rows = collect_typed_claims(root, mode=mode)
    report_rows = []
    rewrite_rows = []
    for claim in claim_rows:
        evaluation = evaluate_claim(claim, evidence_rows)
        report_row = _report_row(claim, evaluation)
        report_rows.append(report_row)
        rewrite = _rewrite_row(report_row)
        if rewrite:
            rewrite_rows.append(rewrite)
    return {
        "root": root,
        "mode": mode,
        "evidence_rows": evidence_rows,
        "claim_rows": claim_rows,
        "rule_rows": rule_rows(),
        "claim_rule_rows": claim_rule_rows(),
        "claim_rule_definitions": claim_rule_definitions(),
        "report_rows": report_rows,
        "rewrite_rows": rewrite_rows,
    }


def _markdown(result):
    blocked = [row for row in result["report_rows"] if row.get("rule_status") == "BLOCK"]
    pending = [row for row in result["report_rows"] if row.get("rule_status") == "REQUIRES_AUTHOR_DECISION"]
    review = [row for row in result["report_rows"] if row.get("rule_status") == "REVIEW"]
    insufficient = [row for row in result["report_rows"] if row.get("rule_status") == "INSUFFICIENT_EVIDENCE"]
    lines = [
        "# Typed Claim Gate Report",
        "",
        "## Summary",
        "",
        "- Evidence rows: {}".format(len(result["evidence_rows"])),
        "- Claim rows: {}".format(len(result["claim_rows"])),
        "- BLOCK: {}".format(len(blocked)),
        "- REQUIRES_AUTHOR_DECISION: {}".format(len(pending)),
        "- REVIEW: {}".format(len(review)),
        "- INSUFFICIENT_EVIDENCE: {}".format(len(insufficient)),
        "",
        "## Boundary",
        "",
        "Typed claim gate maps evidence artifacts to allowed manuscript claims. It does not validate physical correctness; it prevents unsupported wording from entering paper-facing materials.",
        "",
        "## Blocked Or Pending Claims",
        "",
    ]
    for row in blocked + review + pending + insufficient:
        lines.append(
            "- `{}` [{}]: {} -> {}".format(
                row.get("claim_id", ""),
                row.get("rule_status", ""),
                row.get("claim_text", ""),
                row.get("safe_wording", ""),
            )
        )
    return "\n".join(lines) + "\n"


def write_typed_claim_gate_reports(run_dir=None, artifact_pack=None):
    result = build_typed_claim_gate(run_dir=run_dir, artifact_pack=artifact_pack)
    root = result["root"]
    out = ensure_dir(root / "claim_gate")
    paper = ensure_dir(root / "paper_tables")
    write_csv(out / "typed_evidence_inventory.csv", TYPED_EVIDENCE_FIELDS, result["evidence_rows"])
    write_csv(out / "typed_claim_inventory.csv", TYPED_CLAIM_FIELDS, result["claim_rows"])
    write_csv(out / "evidence_to_claim_rules.csv", EVIDENCE_RULE_FIELDS, result["rule_rows"])
    write_csv(out / "claim_rules_v2.csv", CLAIM_RULE_FIELDS, result["claim_rule_rows"])
    write_json(
        out / "claim_rules_v2.json",
        {"claim_rule_version": "2.0", "rules": result["claim_rule_definitions"]},
    )
    claim_rule_schema = Path(__file__).resolve().parents[1] / "schemas" / "claim_rule.schema.json"
    write_json(out / "claim_rule.schema.json", read_json(claim_rule_schema))
    write_csv(out / "typed_claim_gate_report.csv", TYPED_CLAIM_REPORT_FIELDS, result["report_rows"])
    write_json(
        out / "typed_claim_gate_report.json",
        {
            "mode": result["mode"],
            "counts": {
                "evidence_rows": len(result["evidence_rows"]),
                "claim_rows": len(result["claim_rows"]),
                "blocked": len([row for row in result["report_rows"] if row.get("rule_status") == "BLOCK"]),
                "requires_author_decision": len([row for row in result["report_rows"] if row.get("rule_status") == "REQUIRES_AUTHOR_DECISION"]),
                "review": len([row for row in result["report_rows"] if row.get("rule_status") == "REVIEW"]),
                "insufficient_evidence": len([row for row in result["report_rows"] if row.get("rule_status") == "INSUFFICIENT_EVIDENCE"]),
            },
            "report_rows": result["report_rows"],
        },
    )
    write_text(out / "typed_claim_gate_report.md", _markdown(result))
    write_csv(out / "claim_rewrite_suggestions.csv", CLAIM_REWRITE_FIELDS, result["rewrite_rows"])
    write_csv(paper / "table_typed_claim_gate.csv", TYPED_CLAIM_REPORT_FIELDS, result["report_rows"])
    write_csv(paper / "table_evidence_to_claim_mapping.csv", EVIDENCE_RULE_FIELDS, result["rule_rows"])
    write_csv(paper / "table_claim_rules_v2.csv", CLAIM_RULE_FIELDS, result["claim_rule_rows"])
    write_csv(paper / "table_claim_rewrite_suggestions.csv", CLAIM_REWRITE_FIELDS, result["rewrite_rows"])
    from .validate_claims import write_typed_claim_validation_reports

    write_typed_claim_validation_reports(run_dir=run_dir, artifact_pack=artifact_pack)
    return result
