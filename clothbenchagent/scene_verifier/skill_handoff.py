"""Conditional procedure selection and evidence-backed proposals, not fixes by solver name."""
import copy
import difflib
import json
import re
from pathlib import Path

from ..contracts.scene_package import approved_file, canonical_bytes, digest, file_digest
from ..skill_runtime import load_procedures


def select_procedures(feedback, mapping, procedures=None):
    from .checks import inventory_mode_mismatches
    procedures = load_procedures() if procedures is None else procedures
    results = []
    for issue in feedback["issues"]:
        eligible, excluded = [], []
        if issue["route"] != "investigate_mapping":
            results.append({"check_id": issue["check_id"], "route": issue["route"], "eligible": [], "excluded": []})
            continue
        bindings = issue["binding_refs"]
        capabilities = set(c for b in bindings for c in b.get("verified_features", []))
        # A combined inventory failure may be only a known runtime-mode
        # violation. Re-derive that narrow classification from actual report
        # fields; an arbitrary investigation_family label grants nothing.
        family = "motion" if issue["family"] == "objects" and inventory_mode_mismatches(issue) else issue["family"]
        from ..capability_graph.operations import CONTRACT, mode_bindings
        operation_route = mapping.get('capability_contract_version') == CONTRACT and inventory_mode_mismatches(issue)
        if operation_route:
            family = 'object_mode'
            bindings = mode_bindings(issue, mapping)
        for procedure in procedures:
            reasons = []
            if issue.get("stage") not in procedure.get("stages", []):
                reasons.append("stage precondition unverified")
            if procedure.get("repository_versions") and mapping.get("repository_version") not in procedure["repository_versions"]:
                reasons.append("repository version mismatch")
            if procedure.get("knowledge_scope") not in ("generic_mechanism", "reviewed_development_evidence"):
                reasons.append("unapproved or masked knowledge scope")
            if family not in procedure["families"]:
                reasons.append("check family mismatch")
            if any(b.get("representation") not in procedure["representations"] for b in bindings):
                reasons.append("representation precondition unverified")
            feature_key = 'verified_operations' if operation_route else 'verified_features'
            if not bindings or any(not set(procedure["required_capabilities"]).issubset(set(b.get(feature_key, []))) for b in bindings):
                reasons.append("required source-verified capability missing")
            if not issue["evidence_refs"]:
                reasons.append("no actual observation evidence")
            if not set(procedure["evidence_kinds"]).intersection(issue.get("observed_evidence_kinds", [])):
                reasons.append("required observation kind not established")
            if reasons:
                excluded.append({"procedure_id": procedure["procedure_id"], "reasons": reasons})
            else:
                eligible.append(copy.deepcopy(procedure))
        results.append({"check_id": issue["check_id"], "route": "investigate_before_patch" if eligible else "bounded_investigation_or_review",
                        "eligible": eligible, "excluded": excluded,
                        "selected_skill_ids": [p["procedure_id"]+"@"+p["version"] for p in eligible],
                        "selection_basis": "hard stage/version/representation/capability/evidence filters before ranking",
                        "stop_condition": "no new causal evidence or bounded investigation budget exhausted"})
    return results


def _pointer(document, pointer):
    if not pointer.startswith("/") or pointer == "/":
        raise ValueError("exact non-root JSON pointer required")
    keys = [p.replace("~1", "/").replace("~0", "~") for p in pointer[1:].split("/")]
    parent = document
    for key in keys[:-1]:
        parent = parent[int(key)] if isinstance(parent, list) else parent[key]
    key = int(keys[-1]) if isinstance(parent, list) else keys[-1]
    return parent, key


_MISSING = object()


def _changed_json_fields(before, after, parts=()):
    if type(before) is type(after) and before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        return [p for key in set(before) | set(after)
                for p in _changed_json_fields(before.get(key, _MISSING), after.get(key, _MISSING), parts + (str(key),))]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [p for i, (a, b) in enumerate(zip(before, after)) for p in _changed_json_fields(a, b, parts + (str(i),))]
    # Replacing a whole object must still expose protected leaves below it.
    leaves = []
    for value in (before, after):
        if isinstance(value, dict):
            leaves.extend(p for key, val in value.items() for p in _changed_json_fields(_MISSING, val, parts + (str(key),)))
        elif isinstance(value, list):
            leaves.extend(p for key, val in enumerate(value) for p in _changed_json_fields(_MISSING, val, parts + (str(key),)))
    return leaves or [parts]


def _protected_path(parts, policy, file_id):
    from ..contracts.fields import REQUIRED_PROTECTED_REPAIR_FIELDS
    pointer = "/" + "/".join(parts)
    if pointer in policy.get("protected_json_fields", {}).get(file_id, []):
        return True
    for part in parts:
        normalized = re.sub(r"([a-z])([A-Z])", r"\1_\2", part).lower().replace("-", "_")
        if any(re.search(r"(?<![a-z0-9])" + re.escape(field) + r"(?![a-z0-9])", normalized)
               for field in REQUIRED_PROTECTED_REPAIR_FIELDS):
            return True
    return False


def repairable_check_ids(feedback):
    """Harness eligibility only: no recipes, registry or inferred root cause."""
    return {issue["check_id"] for issue in feedback["issues"]
            if issue.get("mandatory") is True and issue.get("status") == "FAIL"
            and issue["route"] == "investigate_mapping" and issue.get("evidence_refs")
            and issue.get("binding_refs") and issue.get("observed_evidence_kinds")}


def _approved_restoration(file_id, pointer, after, policy, frozen_instance, investigation_root):
    """Owner-frozen exception: restore an exact sourced target, never tune it."""
    from ..contracts.strict_io import exact_fields
    from ..contracts.scene_package import validate_instance, convert
    for record in policy.get("frozen_value_restorations", []):
        exact_fields(record, {"file_id", "pointer", "parameter_ref", "model_pointer", "consumer", "approved_by"})
        if record["file_id"] != file_id or record["pointer"] != pointer:
            continue
        if frozen_instance is None or not record["approved_by"]:
            raise ValueError("restoration lacks frozen task/owner approval")
        validate_instance(frozen_instance)
        name = record["parameter_ref"]
        target = frozen_instance["parameters"][name]
        provenance = frozen_instance["parameter_provenance"][name]
        if not provenance["source_refs"]:
            raise ValueError("restoration target lacks task provenance")
        parent, key = _pointer(frozen_instance, record["model_pointer"])
        consumer = record["consumer"]
        exact_fields(consumer, {"path", "sha256", "locator", "unit", "model_id"})
        if consumer["model_id"] != parent[key] or not consumer["locator"]:
            raise ValueError("restoration material/model consumer mismatch")
        source = approved_file(investigation_root, consumer["path"])
        if file_digest(source) != consumer["sha256"]:
            raise ValueError("restoration consumer source changed")
        if type(after) not in (int, float) or after != convert(target, provenance["unit"], consumer["unit"]):
            raise ValueError("restoration must exactly restore frozen physical value and unit, not tune it")
        return True
    return False


def validate_patch(proposal, feedback, selections, input_files, policy, investigation_root, skill_mode="on", frozen_instance=None, mapping=None):
    """Produce an applicable patch only after validating all operations together.

    Supports exact JSON fields and owner-frozen Python driver literal slots.
    Arbitrary source edits/readers/kernels remain outside this executable API.
    """
    from ..skill_runtime import validate_skill_mode
    validate_skill_mode(skill_mode)
    if proposal.get("type") != "patch":
        raise ValueError("structured patch proposal required")
    if proposal.get("candidate_digest") != feedback["candidate_digest"] or proposal.get("check_report_digest") != feedback["check_report_digest"]:
        raise ValueError("proposal refers to old candidate or diagnosis")
    if not proposal.get("selection_reason") or "alternatives" not in proposal:
        raise ValueError("procedure selection rationale and alternatives required")
    targets = set(proposal.get("check_ids", []))
    eligible_checks = repairable_check_ids(feedback)
    if mapping is not None:
        from ..capability_graph.operations import repair_capability_check_ids
        eligible_checks &= repair_capability_check_ids(feedback, mapping)
    procedure = None
    if skill_mode == "on":
        eligible = {p["procedure_id"]: p for s in selections for p in s["eligible"]}
        procedure = eligible.get(proposal.get("procedure_id"))
        if not procedure or proposal.get("procedure_version") != procedure["version"]:
            raise ValueError("no applicable versioned Skill procedure")
        eligible_checks &= {s["check_id"] for s in selections if any(p["procedure_id"] == procedure["procedure_id"] for p in s["eligible"])}
    elif selections or proposal.get("procedure_id") is not None or proposal.get("procedure_version") is not None:
        raise ValueError("Skill-off proposal must not claim a Skill procedure")
    if not targets or not targets.issubset(eligible_checks):
        raise ValueError("proposal targets a nonmandatory, unsupported or unrelated diagnosis")
    if not proposal.get("cause") or not proposal.get("cause_evidence"):
        raise ValueError("cause hypothesis needs source/observation evidence, not only a symptom")
    for ref in proposal["cause_evidence"]:
        path = approved_file(investigation_root, ref["path"])
        if file_digest(path) != ref["sha256"] or not ref.get("locator"):
            raise ValueError("cause evidence changed or lacks a locator")
    # A matching byte hash does not prove the cause; retain an explicit argument.
    if not proposal.get("causal_argument") or not proposal.get("expected_effect") or not proposal.get("recheck_ids"):
        raise ValueError("causal argument, expected effect and regression obligations required")
    if not targets.issubset(set(proposal["recheck_ids"])):
        raise ValueError("target check omitted from revalidation")
    operations = proposal.get("operations", [])
    if not operations:
        return {"status": "NO_OP", "changes": []}
    documents, before, paths = {}, {}, {}
    source_operations = []
    for op in operations:
        if op.get('operation') == 'python_driver_literal_replace':
            source_operations.append(op)
            continue
        if op.get("operation") != "json_field_replace":
            raise ValueError("unsupported patch operation; arbitrary source/reader/kernel edits require offline review")
        file_id, pointer = op["file_id"], op["pointer"]
        from ..contracts.fields import REQUIRED_PROTECTED_REPAIR_FIELDS
        pointer_fields = {part.replace("~1", "/").replace("~0", "~").lower() for part in pointer.split("/")}
        if pointer_fields.intersection(REQUIRED_PROTECTED_REPAIR_FIELDS) and not _approved_restoration(file_id, pointer, op["after"], policy, frozen_instance, investigation_root):
            raise ValueError("protected physical/solver field cannot be made mutable by a repair allowlist")
        if pointer not in policy.get("allowed_json_fields", {}).get(file_id, []):
            raise ValueError("field outside approved repair boundary: {}{}".format(file_id, pointer))
        entry = input_files[file_id]
        if entry["category"] != "config":
            raise ValueError("only approved configuration fields may be modified")
        path = Path(entry["path"])
        if path.is_symlink():
            raise ValueError("patching symlinks is forbidden")
        if file_id not in documents:
            before[file_id] = path.read_text(encoding="utf-8")
            documents[file_id] = json.loads(before[file_id])
            paths[file_id] = path
        parent, key = _pointer(documents[file_id], pointer)
        if parent[key] != op["before"] or type(parent[key]) is not type(op["before"]):
            raise ValueError("actual original field does not match proposal")
        old, new = parent[key], op["after"]
        if type(old) is not type(new) and not (type(old) in (int, float) and type(new) in (int, float)):
            raise ValueError("patch changes the declared configuration value type")
        parent[key] = op["after"]
    changes = []
    for file_id, doc in documents.items():
        from ..contracts.fields import REQUIRED_PROTECTED_REPAIR_FIELDS
        changed_fields = _changed_json_fields(json.loads(before[file_id]), doc)
        for parts in changed_fields:
            if _protected_path(parts, policy, file_id):
                pointer = "/"+"/".join(part.replace("~", "~0").replace("/", "~1") for part in parts)
                parent, key = _pointer(doc, pointer)
                if not _approved_restoration(file_id, pointer, parent[key], policy, frozen_instance, investigation_root):
                    raise ValueError("nested patch changes protected physical/solver field")
        new = json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if canonical_bytes(json.loads(before[file_id])) == canonical_bytes(doc):
            continue
        changes.append({"file_id": file_id, "path": str(paths[file_id]), "before": before[file_id], "after": new,
                        "diff": "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                                        for line in difflib.unified_diff(before[file_id].splitlines(True), new.splitlines(True),
                                                                        fromfile=file_id + ":before", tofile=file_id + ":after"))})
    if source_operations:
        from .driver_patch import prepare_operations
        source_changes = prepare_operations(source_operations, policy, input_files, frozen_instance,
                                            investigation_root, targets)
        if set(documents).intersection(c['file_id'] for c in source_changes):
            raise ValueError('a file cannot be both configuration and driver source')
        for change in source_changes:
            change['diff'] = ''.join(difflib.unified_diff(change['before'].splitlines(True),
                change['after'].splitlines(True),fromfile=change['file_id']+':before',tofile=change['file_id']+':after'))
        changes.extend(source_changes)
    return {"status": "READY" if changes else "NO_OP", "changes": changes,
            "skill_mode": skill_mode,
            "procedure_id": procedure["procedure_id"] if procedure else None,
            "procedure_version": procedure["version"] if procedure else None,
            "proposal_digest": digest(proposal), "cause_status": "evidence_backed_hypothesis_not_checker_proven"}
