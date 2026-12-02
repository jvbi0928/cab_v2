"""Explicit new axes while preserving the historical status field verbatim."""


def check_axes(result):
    reason, status = result.get("reason", ""), result["status"]
    if reason.startswith("not_due_until_"):
        return {"execution": "not_due", "verdict": None, "capability": "unknown"}
    if reason == "dependency_not_established":
        return {"execution": "blocked_by_dependency", "verdict": None, "capability": "unknown"}
    verdict = {"UNAVAILABLE": "UNRESOLVED", "ERROR": "TOOL_ERROR", "UNSUPPORTED": "UNRESOLVED"}.get(status, status)
    return {"execution": "completed", "verdict": verdict,
            "capability": "adapter_gap" if status == "UNSUPPORTED" else
                          "observation_gap" if status == "UNAVAILABLE" else "verified" if status in ("PASS", "FAIL") else "unknown"}


def run_axes(status, reports, executions):
    current = reports[-1]["checks"] if reports else []
    required = [r for r in current if r["mandatory"]]
    loaded = [r for r in required if r["stage"] == "loaded"]
    behavior = [r for r in required if r["stage"] != "loaded"]
    def axis(rows, yes):
        if rows and all(r['status'] == 'NOT_APPLICABLE' for r in rows):
            return 'not_applicable'
        rows = [r for r in rows if r['status'] != 'NOT_APPLICABLE']
        if any(r["status"] == "FAIL" for r in rows):
            return "violated"
        return yes if rows and all(r["status"] == "PASS" for r in rows) else "unresolved"
    execution = "not_started" if not executions else "completed"
    if executions and executions[-1].get("timed_out"):
        execution = "timeout"
    elif executions and (executions[-1].get("returncode") != 0 or executions[-1].get('error') or
                         executions[-1].get('inputs_unchanged') is False):
        execution = "solver_failed"
    return {"conformance": axis(loaded, "conformant"), "behavior": axis(behavior, "satisfied"),
            "execution": execution,
            "stop_reason": {"ACCEPTED": "accepted", "FAIL": "known_violation", "UNAVAILABLE": "evidence_unresolved",
                            "BUDGET_EXHAUSTED": "budget_exhausted", "ERROR": "tool_error", "CANCELLED": "cancelled"}.get(status, "evidence_unresolved")}
