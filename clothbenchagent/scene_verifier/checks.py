"""Frozen checks -> six-state, requirement-linked diagnostics -> reports."""
import copy
import json
from pathlib import Path

from ..contracts.scene_package import MODES, STAGES, digest, topological_order, validate_instance
from ..utils import write_json, write_text
from .predicates import EvidenceUnavailable, PredicateUnsupported, PREDICATES, evaluate_predicate


STATUSES = ("PASS", "FAIL", "UNAVAILABLE", "NOT_APPLICABLE", "UNSUPPORTED", "ERROR")


def evaluate_checks(instance, observation_bundle, mapping, stage, visual_findings=None, semantic_bindings=None):
    from .versioning import checker_code_digest
    validate_instance(instance)
    from .applicability import applicability_verdict
    if stage not in STAGES:
        raise ValueError("unknown evaluation stage")
    results = {}
    checks = {c["check_id"]: c for c in instance["checks"]}
    observations = observation_bundle.get("observations", [])
    bindings = mapping.get("roles", {})
    identity_valid = (observation_bundle.get("instance_digest") == instance["instance_digest"]
                      and observation_bundle.get("candidate_digest") == mapping.get("candidate_digest")
                      and observation_bundle.get("combo_id") == mapping.get("combo_id")
                      and observation_bundle.get("mapping_digest") == digest(mapping))
    for check_id in topological_order({k: c["dependencies"] for k, c in checks.items()}):
        check = checks[check_id]
        result = {"check_id": check_id, "requirement_refs": check["requirement_refs"],
                  "predicate_id": check["predicate_id"], "predicate_version": check["predicate_version"],
                  "stage": check["stage"], "mandatory": check["mandatory"], "expected": check["parameters"],
                  "observed": None, "evidence_refs": [], "binding_refs": [bindings.get(s, {"role": s}) for s in check["subjects"]],
                  "missing_evidence": [], "evidence_gaps": [], "related_check_ids": check["dependencies"], "source_refs": check["source_refs"],
                  "status": "UNAVAILABLE", "reason": "not evaluated", "sufficiency": "insufficient"}
        results[check_id] = result
        if check["predicate_id"] == "object.inventory":
            # Diagnostic context from the frozen task, never from an agent's
            # proposed mode. Keep predicate parameters/verdicts unchanged.
            result["inventory_expectations"] = [dict(role=s, **copy.deepcopy(instance["roles"][s]))
                                                for s in check["subjects"]]
        if STAGES.index(check["stage"]) > STAGES.index(stage):
            result["reason"] = "not_due_until_" + check["stage"]
            continue
        applicable = applicability_verdict(check, instance)
        if applicable is False:
            result.update(status='NOT_APPLICABLE', reason='frozen_requirement_outside_registered_predicate_domain',
                          sufficiency='not_applicable', applicability=check['applicability'])
            continue
        if applicable is None:
            result.update(reason='frozen_representation_domain_ambiguous',
                          missing_evidence=['unambiguous frozen predicate applicability'])
            continue
        if not identity_valid:
            result["reason"] = "stale_or_cross_candidate_instance_mapping_or_combo"
            result["missing_evidence"] = ["matching harness-bound observation bundle"]
            continue
        errors = [error for error in observation_bundle.get("errors", [])
                  if not error.get("check_ids") or check_id in error["check_ids"]]
        if errors:
            result.update(status="ERROR", reason="raw_evidence_or_parser_error", missing_evidence=errors)
            continue
        blockers = [k for k in check["dependencies"] if results[k]["status"] != "PASS"]
        if blockers:
            result.update(reason="dependency_not_established", missing_evidence=blockers,
                          evidence_gaps=[{"code": "dependency_not_established", "check_ids": blockers}])
            continue
        try:
            semantic = (semantic_bindings or {}).get(check_id)
            if 'native_binding' in mapping and semantic is None:
                raise EvidenceUnavailable('current check has no verified repository semantic binding')
            if semantic:
                result['native_semantic_binding'] = semantic
            missing = [s for s in check["subjects"] if s not in bindings or not bindings[s].get("object_ids")]
            if missing:
                raise EvidenceUnavailable("missing runtime role binding: " + ", ".join(missing))
            accepted = set(check["evidence_requirements"])
            relevant = [o for o in observations if o["kind"] in accepted
                        and o.get("source_stage", check["stage"]) == check["stage"]]
            if check['predicate_id']=='execution.stage_policy' and check['parameters'].get('restart_from_initial') and check['stage']!='loaded':
                relevant += [o for o in observations if o['kind']=='execution_state' and o.get('source_stage')=='loaded']
            phase = dict(instance["phases"][check["phase_ref"]])
            for bound in ("start", "end"):
                anchor = phase[bound]
                if isinstance(anchor, dict):
                    parent = results[anchor["event_ref"]]
                    if parent["predicate_version"] == "1.1" and (not parent["observed"] or any(item.get("event_time") is None for item in parent["observed"])):
                        result["anchor_stage"] = parent["stage"]
                        raise EvidenceUnavailable("contact occurrence is proven but the first sampled event anchor is not established", "event_anchor_unresolved")
                    times = [item["event_time"] for item in parent["observed"] if item.get("event_time") is not None]
                    if not times:
                        raise EvidenceUnavailable("required event anchor not established")
                    phase[bound] = max(times) + anchor["offset"]
            if phase["start"] < 0 or phase["end"] < phase["start"]:
                raise EvidenceUnavailable("resolved event window is outside frozen valid chronology")
            status, observed, used = evaluate_predicate(check, relevant, bindings, instance["roles"], phase)
            # Every predicate, including its negative branch, must deliver the
            # same strict interchange format used by report hashes/events.
            # Catch malformed diagnostics here, before assigning them to the
            # report, so a checker defect becomes a persistable ERROR rather
            # than tearing down the report/repair transaction.
            from ..contracts.strict_io import validate_data
            validate_data(observed)
            if status not in STATUSES: raise ValueError('invalid predicate verdict')
            if semantic:
                from ..capability_graph.native_binding import enforce_observation_semantics
                enforce_observation_semantics(semantic, used)
            result.update(status=status, observed=observed, reason="predicate_satisfied" if status == "PASS" else
                          "bounded_measurement_straddles_threshold" if status == "UNAVAILABLE" else "observed_requirement_violation",
                          sufficiency="sufficient" if status in ("PASS", "FAIL") else "insufficient")
            result["evidence_refs"] = [ref for o in used for ref in o["raw_refs"]]
            result["observed_evidence_kinds"] = sorted({o["kind"] for o in used})
            if status == "UNAVAILABLE":
                if check["predicate_id"] == "interaction.contact_occurrence" and check["predicate_version"] == "1.1":
                    result["evidence_gaps"] = [dict(item["evidence_gap"], pair=item["pair"]) for item in observed
                                               if item["pair_status"] == "UNAVAILABLE"]
                    result["reason"] = "contact_evidence_incomplete_or_ambiguous"
                    result["missing_evidence"] = [gap["reason"] for gap in result["evidence_gaps"]]
                else:
                    result["missing_evidence"] = ["measurement precision sufficient to resolve registered boundary"]
                    result["evidence_gaps"] = [{"code": "insufficient_precision"}]
        except EvidenceUnavailable as exc:
            result.update(reason=str(exc), missing_evidence=[str(exc)], evidence_gaps=[{"code": exc.code, "reason": str(exc)}])
        except PredicateUnsupported as exc:
            result.update(status="UNSUPPORTED", reason=str(exc))
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            result.update(status="ERROR", reason="{}: {}".format(type(exc).__name__, exc))
    # Auxiliary visuals can expose identity/provenance conflicts, never overwrite numerical FAIL.
    for finding in visual_findings or []:
        result = results.get(finding.get("check_id"))
        if not result:
            continue
        result.setdefault("visual_findings", []).append(finding)
        if (finding.get("conflict") in ("identity", "provenance", "geometry") and finding.get("evidence_refs")
                and result["status"] == "PASS"):
            result["numerical_status"] = "PASS"
            result.update(status="UNAVAILABLE", sufficiency="conflicted", reason="unresolved_visual_evidence_conflict")
    rows = list(results.values())
    from .states import check_axes
    for row in rows:
        row["state_axes"] = check_axes(row)
    due = [r for r in rows if r["mandatory"] and STAGES.index(r["stage"]) <= STAGES.index(stage)]
    blocking = [r["check_id"] for r in due if r["status"] not in ("PASS", "NOT_APPLICABLE")]
    remaining = [r["check_id"] for r in rows if r["mandatory"] and STAGES.index(r["stage"]) > STAGES.index(stage)]
    summary = {"stage": stage, "stage_pass": bool(due) and not blocking,
               "final_accepted": bool(due) and stage == "formal" and not blocking and not remaining,
               "blocking_check_ids": blocking, "remaining_check_ids": remaining,
               "mandatory_status_counts": {s: sum(r["status"] == s for r in due) for s in STATUSES}}
    from .quality_reports import evaluate_quality_profiles
    quality = evaluate_quality_profiles(instance, observation_bundle, mapping, stage)
    return {"instance_digest": instance["instance_digest"], "candidate_digest": mapping.get("candidate_digest"),
            "combo_id": mapping.get("combo_id"), "checker_version": "1.0", "checker_code_digest": checker_code_digest(),
            "state_axes_version": "1.0", "observation_digest": digest(observation_bundle), "checks": rows, "summary": summary,
            "quality_diagnostics": quality}


def inventory_mode_mismatches(result):
    """Only classify a complete inventory whose sole violation is mode.

    Missing/ambiguous identities, counts, representations or unknown modes do
    not justify this route. Historical reports without frozen expectations
    remain unclassified. This diagnoses a symptom, not its physical cause.
    """
    if (result.get("predicate_id") != "object.inventory" or result.get("predicate_version") != "1.0"
            or result.get("status") != "FAIL" or result.get("sufficiency") != "sufficient"
            or result.get("reason") != "observed_requirement_violation"
            or not result.get("evidence_refs") or "object_state" not in result.get("observed_evidence_kinds", [])
            or result.get("missing_evidence") or result.get("evidence_gaps")):
        return []
    requirements, bindings = result.get("inventory_expectations", []), result.get("binding_refs", [])
    if not requirements or len(requirements) != len(bindings):
        return []
    expected, roles = {}, set()
    for requirement, binding in zip(requirements, bindings):
        role, count = requirement.get("role"), requirement.get("count")
        ids = binding.get("object_ids", [])
        if (not isinstance(role, str) or role in roles or type(count) is not int or count < 1
                or not isinstance(ids, list) or len(ids) != count
                or any(not isinstance(oid, str) or not oid for oid in ids)
                or len(set(ids)) != count or set(ids).intersection(expected)
                or requirement.get("mode") not in MODES or not requirement.get("representations")
                or binding.get("mode") != requirement["mode"]
                or binding.get("representation") not in requirement["representations"]):
            return []
        roles.add(role)
        expected.update((oid, requirement) for oid in ids)
    observed = result.get("observed")
    if not isinstance(observed, list) or not observed:
        return []
    seen, mismatches = set(), {}
    for row in observed:
        if not isinstance(row, dict) or not isinstance(row.get("object_id"), str):
            return []
        oid, state = row["object_id"], row.get("state")
        if oid not in expected or not isinstance(state, dict):
            return []
        requirement = expected[oid]
        if (state.get("present") is not True or state.get("representation") not in requirement["representations"]
                or state.get("mode") not in MODES):
            return []
        seen.add(oid)
        if state["mode"] != requirement["mode"]:
            mismatches.setdefault(oid, set()).add(state["mode"])
    if seen != set(expected):
        return []
    return [{"role": expected[oid]["role"], "object_id": oid, "expected_mode": expected[oid]["mode"],
             "observed_modes": sorted(mismatches[oid])} for oid in sorted(mismatches)]


def build_diagnostic_feedback(report):
    from .diagnosis import classify_issue, classify_execution
    rows = []
    for result in report["checks"]:
        if not result["mandatory"] or result["status"] in ("PASS", "NOT_APPLICABLE") or result["reason"].startswith("not_due"):
            continue
        family = PREDICATES.get(result["predicate_id"], {}).get("family", "unknown")
        route = {"FAIL": "investigate_mapping", "UNAVAILABLE": "recover_observation",
                 "UNSUPPORTED": "capability_gap", "ERROR": "repair_tool"}.get(result["status"], "review")
        if family == "measurement" and result["status"] == "FAIL":
            route = "retain_simulation_result"
        issue = dict(result, family=family, route=route, root_cause="not_established")
        issue['divergence'] = classify_issue(result, family)
        mismatches = inventory_mode_mismatches(result)
        if mismatches:
            issue.update(diagnostic_scope="runtime_mode_only", investigation_family="motion",
                         mode_mismatches=mismatches)
        rows.append(issue)
    return {"instance_digest": report["instance_digest"], "candidate_digest": report["candidate_digest"],
            "check_report_digest": digest(report), "issues": rows, "summary": report["summary"],
            'execution_divergences': classify_execution(report.get('execution_error'))}


def write_check_reports(output, observations, report):
    output = Path(output)
    write_json(output / "observations.json", observations)
    write_json(output / "check_results.json", report)
    write_json(output / "check_summary.json", report["summary"])
    write_json(output / "diagnostic_feedback.json", build_diagnostic_feedback(report))
    write_json(output / "quality_diagnostics.json", report.get("quality_diagnostics", []))
    lines = ["# Scene checks", "", "Stage: {}. Stage pass: {}. Final accepted: {}.".format(
        report["summary"]["stage"], report["summary"]["stage_pass"], report["summary"]["final_accepted"]), ""]
    for row in report["checks"]:
        lines.append("- {}: {} ({}); {}".format(row["check_id"], row["status"], "required" if row["mandatory"] else "diagnostic", row["reason"]))
        lines.append("  Expected: {}; observed: {}".format(json.dumps(row["expected"], ensure_ascii=False), json.dumps(row["observed"], ensure_ascii=False)))
    if report.get("quality_diagnostics"):
        lines.extend(["", "## Quality diagnostics (not acceptance gates)", ""])
        for metric in report["quality_diagnostics"]:
            lines.append("- {}: {}; see quality_diagnostics.json. No physics-repair permission.".format(metric["metric_id"], metric["status"]))
    write_text(output / "check_report.md", "\n".join(lines) + "\n")
    return report["summary"]
