"""Owner-approved evidence recovery, never scene repair or a PASS override."""
from pathlib import Path

from ..contracts.scene_package import digest, number
from .observations import ADAPTERS


RECOVERABLE_GAPS = {"missing_observation", "incomplete_window", "sample_gap", "event_anchor_unresolved"}


def recovery_needs(report, stage):
    """Follow blocked dependencies to actual evidence gaps, not string guesses.

    Do not rerun complete negative evidence, change geometry for missing data,
    recover across stages implicitly, or suppress raw/parser/execution errors.
    """
    if report.get("execution_error"):
        return []
    checks = {c["check_id"]: c for c in report["checks"]}
    blocking = [c for c in checks.values() if c["mandatory"] and c["status"] != "PASS" and not c["reason"].startswith("not_due")]
    if not blocking:
        return []
    needs, visiting = set(), set()
    def visit(check):
        if check["status"] == "PASS":
            return True
        if check["check_id"] in visiting or check["status"] != "UNAVAILABLE":
            return False
        visiting.add(check["check_id"])
        try:
            if check["reason"] == "dependency_not_established":
                parents = check["missing_evidence"]
                return bool(parents) and all(p in checks and visit(checks[p]) for p in parents)
            gaps = check.get("evidence_gaps", [])
            if (check["stage"] != stage or check.get("anchor_stage", stage) != stage or
                    not gaps or any(g.get("code") not in RECOVERABLE_GAPS for g in gaps)):
                return False
            needs.add(check["check_id"])
            return True
        finally:
            visiting.remove(check["check_id"])
    return sorted(needs) if all(visit(check) for check in blocking) else []


def validate_recovery_policy(plan):
    additions = [source for stage in plan.get("stages", {}).values() for source in stage.get("reextract_sources", [])]
    policy = plan.get("observation_recovery")
    if policy is None:
        if additions:
            raise ValueError("re-extraction requires an explicit observation recovery budget")
        return
    if (not isinstance(policy, dict) or set(policy) != {"max_reextractions", "max_seconds"} or
            type(policy["max_reextractions"]) is not int or policy["max_reextractions"] < 1 or number(policy["max_seconds"]) <= 0):
        raise ValueError("positive explicit observation recovery count/time budgets required")
    for stage in plan.get("stages", {}).values():
        sources = stage.get("reextract_sources", [])
        if not isinstance(sources, list):
            raise ValueError("reextract_sources must be a list")
        seen = {digest(s) for s in stage.get("sources", [])}
        for source in sources:
            if not isinstance(source, dict):
                raise ValueError("source definition must be an object")
            relative = source.get("path")
            if not isinstance(relative, str) or not relative:
                raise ValueError("re-extraction source requires a relative output path")
            path = Path(relative)
            if path.is_absolute() or ".." in path.parts or str(path) != relative or relative == ".":
                raise ValueError("re-extraction source must remain inside the selected execution")
            if source.get("origin") != "runtime_export" or source.get("adapter_id") not in ADAPTERS:
                raise ValueError("re-extraction uses registered raw-output adapters only")
            identity = digest(source)
            if identity in seen:
                raise ValueError("duplicate recovery source definition")
            seen.add(identity)
