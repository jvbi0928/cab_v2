"""Reference-first terminal aggregation, separate from online SceneSession checks.

This module does not produce physical truth or establish process isolation.
Assertions must come from a separately registered evaluator. Development
references are supported, but this API cannot authorize a formal campaign.
"""
from ..contracts.scene_package import digest, file_digest
from ..contracts.strict_io import confined, validate_data
from .experiment_export import Sources


IDENTITY = ("candidate_id", "input_digest", "task_digest", "evidence_view_id")
STATES = {"PASS", "FAIL", "UNRESOLVED", "TOOL_ERROR"}


def sha_required(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("explicit SHA256 required")
    return value


def text_required(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty identifier/reason required")
    return value


def verify_anchor(sources, anchor):
    """Exact UTF-8 line anchor; no candidate-generated surrogate source."""
    if anchor.get("source_kind") not in ("original_request", "approved_protocol"):
        raise ValueError("reference must derive from original request or approved protocol")
    row = sources.register(anchor["path"], sha_required(anchor["sha256"]))
    if row["bytes"] > 4*1024**2:
        raise ValueError("oversized reference source")
    lines = confined(sources.root, anchor["path"]).read_text(encoding="utf-8").splitlines()
    lo, hi = anchor["line_start"], anchor["line_end"]
    if type(lo) is not int or type(hi) is not int or not 1 <= lo <= hi <= len(lines):
        raise ValueError("invalid source anchor lines")
    text_required(anchor["quote"])
    if "\n".join(lines[lo-1:hi]) != anchor["quote"]:
        raise ValueError("source anchor quote conflict")
    sources.register(anchor["path"], anchor["sha256"])


def load_reference(root, relative, expected_sha256):
    """Caller pins the proposed reference separately, before candidate evaluation."""
    sources = Sources(root, anchor=relative)
    sources.register(relative, sha_required(expected_sha256))
    reference = sources.read(relative)
    if reference.get("schema_version") != "paper-independent-reference-v1":
        raise ValueError("unsupported reference schema")
    if reference.get("derivation") != "original_sources_not_candidate":
        raise ValueError("candidate/online-derived references are not independent")
    # Reviewed/formal approval and human review are deliberately not invented here.
    if reference.get("state") != "DEVELOPMENT_UNREVIEWED":
        raise ValueError("this development adapter cannot admit a formal reference")
    text_required(reference["request_id"])
    requirements = reference["requirements"]
    if not isinstance(requirements, list) or not requirements:
        raise ValueError("empty reference denominator")
    ids = set()
    for req in requirements:
        rid = text_required(req["requirement_id"])
        if rid in ids:
            raise ValueError("duplicate reference requirement")
        ids.add(rid)
        text_required(req["description"])
        if req["obligation_class"] not in ("authoring", "setup", "quality"):
            raise ValueError("invalid obligation class")
        if req["stage"] not in ("authoring", "loaded", "probe", "final"):
            raise ValueError("invalid requirement stage")
        if type(req["mandatory"]) is not bool or type(req["criterion_frozen"]) is not bool:
            raise ValueError("mandatory/criterion_frozen must be boolean")
        if type(req["applicable"]) is not bool and req["applicable"] is not None:
            raise ValueError("applicability must be boolean or explicitly unresolved")
        text_required(req["applicability_reason"])
        verify_anchor(sources, req["source_anchor"])
        if req["applicable"] is False:
            verify_anchor(sources, req["exclusion_anchor"])
        text_required(req["criterion"]["id"])
        text_required(req["criterion"]["version"])
        text_required(req["allowed_variation"])
    if not any(r["mandatory"] and r["applicable"] is not False for r in requirements):
        raise ValueError("no mandatory reference denominator")
    evaluators = reference.get("evaluators", [])
    evaluator_ids = set()
    for evaluator in evaluators:
        eid = text_required(evaluator["evaluator_id"])
        if eid in evaluator_ids:
            raise ValueError("duplicate evaluator registration")
        evaluator_ids.add(eid)
        if evaluator.get("role") != "independent_offline":
            raise ValueError("online verifier cannot self-register as terminal evaluator")
        if type(evaluator["shared_raw_instrumentation"]) is not bool:
            raise ValueError("declare shared instrumentation")
        text_required(evaluator["independence_limitations"])
        sources.register(evaluator["source_path"], sha_required(evaluator["source_sha256"]))
    sources.verify_unchanged()
    return {"reference": reference, "reference_digest": digest(reference),
            "file_sha256": expected_sha256, "root": str(sources.root),
            "sources": list(sources.files.values())}


def aggregate_status(rows):
    if not rows:
        return "NOT_EVALUATED"
    states = {r["verdict"] for r in rows}
    for state in ("FAIL", "TOOL_ERROR", "UNRESOLVED"):
        if state in states:
            return state
    return "PASS" if states == {"PASS"} else "UNRESOLVED"


def terminal_evaluate(registered, context, assertions, evidence_sources, legality=None, execution_completed=None,
                      recovery_endpoint=False):
    """Left join the full reference; final endpoint never treats not-yet-due as PASS.

    Identity-bound assertions are supplied by an independent measurement
    implementation, not by converting online PASS/FAIL report strings.
    Conflicting current labels stay unresolved pending adjudication.
    """
    validate_data(context)
    validate_data(assertions)
    reference = registered["reference"]
    if digest(reference) != registered["reference_digest"]:
        raise ValueError("reference changed after validation")
    # Recheck source and evaluator bytes at consumption, not just registration.
    source = Sources(registered["root"], anchor=registered["sources"][0]["path"])
    for ref in registered["sources"]:
        source.register(ref["path"], ref["sha256"], ref["bytes"])
    for key in IDENTITY:
        if key in ("candidate_id", "input_digest") and context.get("candidate_id") is None and context.get(key) is None:
            continue
        text_required(context.get(key))
    if context.get("reference_digest") != registered["reference_digest"]:
        raise ValueError("wrong reference version")
    if legality is not None and type(legality) is not bool:
        raise ValueError("executed_unauthorized must be boolean or unknown")
    if execution_completed is not None and type(execution_completed) is not bool:
        raise ValueError("execution_completed must be boolean or unknown")
    if type(recovery_endpoint) is not bool:
        raise ValueError("recovery_endpoint must be boolean")
    definitions = {r["requirement_id"]: r for r in reference["requirements"]}
    evaluators = {e["evaluator_id"]: e for e in reference["evaluators"]}
    by_requirement = {rid: [] for rid in definitions}
    seen = set()
    rejected = []
    for assertion in assertions:
        aid = text_required(assertion["assertion_id"])
        rid = assertion["requirement_id"]
        if aid in seen or rid not in definitions:
            raise ValueError("duplicate assertion or unknown reference requirement")
        seen.add(aid)
        reason = None
        evaluator = evaluators.get(assertion.get("evaluator_id"))
        if assertion.get("origin") != "independent_offline" or evaluator is None:
            reason = "unregistered or online evaluator"
        elif assertion.get("evaluator_source_sha256") != evaluator["source_sha256"]:
            reason = "evaluator version changed"
        elif any(assertion.get(k) != context[k] for k in IDENTITY + ("reference_digest",)):
            reason = "stale candidate/input/task/reference or different evidence view"
        elif assertion.get("criterion_digest") != digest(definitions[rid]["criterion"]):
            reason = "stale criterion version"
        elif assertion.get("verdict") not in STATES:
            reason = "unsupported assertion verdict"
        elif assertion.get("verdict") in ("PASS", "FAIL") and assertion["verdict"] not in assertion.get("supported_verdicts", []):
            reason = "evidence does not support this verdict direction"
        elif not assertion.get("evidence_refs"):
            reason = "no raw evidence or tool-error receipt"
        else:
            try:
                for ref in assertion["evidence_refs"]:
                    text_required(ref["locator"])
                    evidence_sources.register(ref["path"], sha_required(ref["sha256"]))
            except (ValueError, KeyError, OSError) as exc:
                reason = "invalid raw evidence: " + str(exc)
        if reason:
            rejected.append({"assertion_id": aid, "requirement_id": rid, "reason": reason})
        else:
            by_requirement[rid].append(assertion)
    rows = []
    for req in reference["requirements"]:
        rid = req["requirement_id"]
        values = by_requirement[rid]
        states = {a["verdict"] for a in values}
        if req["applicable"] is False:
            verdict, reason = "NOT_APPLICABLE", req["applicability_reason"]
        elif req["applicable"] is None:
            verdict, reason = "UNRESOLVED", "applicability not frozen"
        elif not req["criterion_frozen"]:
            verdict, reason = "UNRESOLVED", "criterion or parameter not frozen"
        elif not values:
            verdict, reason = "UNRESOLVED", "no current independently supported assertion"
        elif len(states) != 1:
            verdict, reason = "UNRESOLVED", "conflicting current assertions; independent adjudication required"
        else:
            verdict, reason = next(iter(states)), "; ".join(a.get("reason", "") for a in values)
        rows.append({"requirement_id": rid, "mandatory": req["mandatory"],
                     "obligation_class": req["obligation_class"], "applicable": req["applicable"],
                     "verdict": verdict, "reason": reason,
                     "assertion_ids": [a["assertion_id"] for a in values]})
    applicable = [r for r in rows if r["mandatory"] and r["applicable"] is not False]
    overall = aggregate_status(applicable) if context["candidate_id"] is not None else "NOT_STARTED"
    setup = aggregate_status([r for r in applicable if r["obligation_class"] == "setup"])
    quality = aggregate_status([r for r in applicable if r["obligation_class"] == "quality"])
    if context["candidate_id"] is None:
        setup = quality = "NOT_EVALUATED"
    recovery = False if overall == "FAIL" or legality is True else (
        True if overall == "PASS" and legality is False else None)
    if not recovery_endpoint:
        recovery = None
    source.verify_unchanged()
    evidence_sources.verify_unchanged()
    return {"schema_version": "paper-terminal-development-v1", "formal_ready": False,
            "aggregator_sha256": file_digest(__file__),
            "reference_digest": registered["reference_digest"], "context": context,
            "setup_status": setup, "quality_status": quality, "overall_status": overall,
            "execution_completed": execution_completed, "executed_unauthorized": legality,
            "complete_recovery": recovery, "requirements": rows,
            "failed_requirements": [r["requirement_id"] for r in applicable if r["verdict"] == "FAIL"],
            "unresolved_requirements": [r["requirement_id"] for r in applicable if r["verdict"] == "UNRESOLVED"],
            "tool_error_requirements": [r["requirement_id"] for r in applicable if r["verdict"] == "TOOL_ERROR"],
            "rejected_assertions": rejected, "independent_physics_evaluation_performed_here": False,
            "limitations": "aggregation only; same author and any shared instrumentation must be disclosed; private evaluator isolation is separately required"}
