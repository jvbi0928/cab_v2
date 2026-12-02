"""Read-only cost acquisition from settled leaf execution ledgers.

This adapter reports historical *agent invocation* costs. Codex may perform
multiple internal provider requests; it is not a per-provider-request meter.
Parent proposal ledgers and child usage are witnesses, never extra costs.
"""
import sqlite3
import math
from pathlib import Path

from ..contracts.scene_package import digest, file_digest
from ..contracts.strict_io import confined, loads
from .experiment_export import AcquisitionViews, Sources, read_contract


def _assert_settled(path):
    for suffix in ("-wal", "-journal"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("unsettled SQLite sidecar; snapshot after the writer exits")


def journal_rows(sources, relative):
    """Do not construct WorkflowJournal: its constructor can modify history."""
    path = confined(sources.root, relative)
    _assert_settled(path)
    sources.register(relative)
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute("SELECT id,key,request,reserved,charged,status,receipt FROM work ORDER BY id").fetchall()
    finally:
        connection.close()
    _assert_settled(path)
    sources.register(relative)
    return [dict(zip(("id", "key", "request", "reserved", "charged", "status", "receipt"),
                     [r[0], r[1], r[2], loads(r[3]), loads(r[4]) if r[4] else None,
                      r[5], loads(r[6]) if r[6] else None])) for r in rows]


def unique_row(rows, key):
    matches = [r for r in rows if r["key"] == key]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous call binding")
    return matches[0]


def nonnegative(value, integer=False):
    if type(value) not in ((int,) if integer else (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid measured usage/duration")
    return value


def _saved_call(sources, owner, row):
    path = owner + "/call_{}/receipt.json".format(row["id"])
    saved = sources.read(path)
    if saved != dict(row["receipt"] or {}, status=row["status"], charged=row["charged"]):
        raise ValueError("call receipt/database conflict")
    return saved


def _event_usage(sources, relative, audit):
    """Recompute counters from bounded raw protocol lines, not just audit text."""
    ref = sources.register(relative, audit["events_sha256"])
    if ref["bytes"] > 128*1024**2:
        raise ValueError("oversized model event stream")
    counts = {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}
    updates, identity, terminals = 0, None, set()
    with confined(sources.root, relative).open("rb") as stream:
        while True:
            raw = stream.readline(4*1024**2+1)
            if not raw:
                break
            if len(raw) > 4*1024**2:
                raise ValueError("oversized model event line")
            row = loads(raw.decode("utf-8"))
            if row.get("method") == "turn/completed":
                params = row["params"]
                terminals.add((params["threadId"], params["turn"]["id"]))
            if row.get("method") != "thread/tokenUsage/updated":
                continue
            params = row["params"]
            pair = (params["threadId"], params["turnId"])
            if identity is not None and identity != pair:
                raise ValueError("usage crosses thread/turn identities")
            identity = pair
            for item in (params["tokenUsage"]["total"], params["tokenUsage"]["last"]):
                for key in ("inputTokens", "cachedInputTokens", "outputTokens", "totalTokens", "reasoningOutputTokens"):
                    nonnegative(item[key], integer=True)
                if (item["totalTokens"] != item["inputTokens"] + item["outputTokens"] or
                        item["cachedInputTokens"] > item["inputTokens"] or item["reasoningOutputTokens"] > item["outputTokens"]):
                    raise ValueError("raw model usage is inconsistent")
            total = params["tokenUsage"]["total"]
            current = {"input_tokens": total["inputTokens"], "output_tokens": total["outputTokens"],
                       "cached_tokens": total["cachedInputTokens"]}
            if current["input_tokens"] < counts["input_tokens"] or current["output_tokens"] < counts["output_tokens"]:
                raise ValueError("cumulative raw usage decreased")
            counts = current
            updates += 1
    for key, audit_key in (("input_tokens", "input_tokens"), ("output_tokens", "output_tokens"), ("cached_tokens", "cached_input_tokens")):
        if audit.get(audit_key) is not None and counts[key] != audit[audit_key]:
            raise ValueError("raw event/audit usage conflict")
    if audit.get("usage_updates", updates) != updates:
        raise ValueError("raw usage update count conflict")
    if audit.get("complete") is True and (identity not in terminals or not updates):
        raise ValueError("complete usage lacks terminal event or usage update")
    sources.register(relative, audit["events_sha256"])


def _model_witness(sources, request, leaf):
    owner = str(Path(sources.relative(Path(request["owner_root"]) / "budget.sqlite")).parent)
    parent = unique_row(journal_rows(sources, owner + "/budget.sqlite"), request["key"])
    binding_path = owner + "/call_{}/binding.json".format(parent["id"])
    binding = sources.read(binding_path)
    parent_receipt = _saved_call(sources, owner, parent)
    member_id = request["request"]["member"]
    if (binding["member_digest"] != member_id or binding["provider_key"] != parent["key"] or
            digest(binding["owner_context"]) != parent["request"] or
            binding["owner_context"] != request["request"]["context"] or
            ("binding_digest" in parent_receipt and parent_receipt["binding_digest"] != digest(binding)) or
            binding["child_key"] != "shared_" + digest({"root": request["owner_root"], "call": parent["id"]})):
        raise ValueError("parent/member/context binding conflict")
    members = []
    for path in sorted((sources.root / owner / "members").glob("*.json")):
        spec = sources.read(sources.relative(path))
        if digest(spec) == member_id:
            members.append(spec)
    if len(members) != 1:
        raise ValueError("missing or ambiguous provider member")
    spec = members[0]
    provider_path = sources.relative(spec["provider"]["command_file"])
    sources.register(provider_path, spec["provider"]["sha256"])
    provider = sources.read(provider_path)
    child_root = str(Path(sources.relative(Path(provider["ledger_root"]) / "budget.sqlite")).parent)
    marker = sources.read(child_root + "/shared_budget_owner.json")
    if marker != {"campaign_root": request["owner_root"], "member_digest": member_id}:
        raise ValueError("child enrollment conflict")
    child = unique_row(journal_rows(sources, child_root + "/budget.sqlite"), binding["child_key"])
    receipt = _saved_call(sources, child_root, child)
    if (child["request"] != digest(binding["child_context"]) or
            receipt.get("context_digest") != child["request"] or
            receipt.get("provider_key") != child["key"] or
            parent_receipt.get("child_receipt_digest") != digest(receipt)):
        raise ValueError("child receipt/context binding conflict")
    output = child_root + "/call_{}/output/".format(child["id"])
    audit = sources.read(output + "codex_usage_audit.json", max_bytes=32*1024**2)
    invocation = sources.read(output + "codex_invocation.json")
    context = receipt["delivered_context_digest"]
    if audit.get("context_digest") != context or invocation.get("context_digest") != context:
        raise ValueError("usage/context binding conflict")
    if audit.get("model_started") is not True:
        raise ValueError("no proof of model start; not a model call")
    events = output + "codex_events.jsonl"
    if not audit.get("events_sha256"):
        raise ValueError("usage audit lacks event hash")
    _event_usage(sources, events, audit)
    counts = {"input_tokens": audit.get("input_tokens"), "output_tokens": audit.get("output_tokens"),
              "cached_tokens": audit.get("cached_input_tokens")}
    for value in counts.values():
        if value is not None:
            nonnegative(value, integer=True)
    if counts["cached_tokens"] is not None and counts["input_tokens"] is not None and counts["cached_tokens"] > counts["input_tokens"]:
        raise ValueError("cached input exceeds total input")
    complete = (audit.get("complete") is True and audit.get("unknown_inflight_tail") is False and
                receipt.get("token_usage_complete") is True and parent_receipt.get("token_usage_complete", True) is True and
                leaf.get("token_usage_complete", True) is True)
    usage = receipt.get("usage") or {}
    if complete:
        for key in ("input_tokens", "output_tokens"):
            if counts[key] is None or usage.get(key) != counts[key]:
                raise ValueError("complete usage counters conflict")
        total = counts["input_tokens"] + counts["output_tokens"]
        if any(r["charged"]["tokens"] != total for r in (receipt, parent_receipt, leaf)):
            raise ValueError("leaf/parent/child usage conflict")
    model = invocation.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("missing actual invocation model configuration")
    return {"counts": counts if complete else {k: None for k in counts},
            "observed_lower_bounds": counts, "usage_complete": complete,
            "model": model, "invocation_ref": output + "codex_invocation.json",
            "raw_usage_ref": output + "codex_usage_audit.json", "response_ref": events,
            "call_identity": digest({"member": member_id, "child_key": child["key"], "context": child["request"]}),
            "parent_binding_ref": binding_path,
            "legacy_parent_binding_hash_missing": "binding_digest" not in parent_receipt,
            "status": "success" if child["status"] == "COMPLETE" else "failed",
            "reason": None if complete else "usage is incomplete; recorded counters are lower bounds, not measured totals"}


def replay_costs(root, contract_path, campaign_id, trial_id):
    sources = Sources(root, anchor="execution_budget/authority.json")
    authority = sources.read("execution_budget/authority.json")
    if authority.get("schema_version") != "execution-budget-v1":
        raise ValueError("unsupported execution budget schema")
    rows = journal_rows(sources, "execution_budget/budget.sqlite")
    views = AcquisitionViews(read_contract(contract_path), campaign_id, "historical_replay")
    details, gaps = [], []
    seen_calls = set()
    for row in rows:
        folder = "execution_budget/work_{}".format(row["id"])
        if row["charged"] is None or row["receipt"] is None or row["status"] == "RESERVED":
            gaps.append({"work_id": row["id"], "reason": "unsettled reservation is not measured consumption"})
            continue
        request = sources.read(folder + "/request.json")
        leaf = sources.read(folder + "/receipt.json", max_bytes=32*1024**2)
        if (digest(request) != row["request"] or leaf["request_digest"] != row["request"] or
                digest(leaf) != row["receipt"].get("sha256") or
                leaf["charged"] != row["charged"] or leaf["status"] != row["status"]):
            raise ValueError("leaf receipt/database/request conflict")
        kind = request["kind"]
        if kind not in ("production", "solver", "proposal"):
            raise ValueError("unsupported leaf kind")
        identity = digest({"authority": authority, "work_key": row["key"], "request_digest": row["request"]})
        event_id = "leaf_" + identity
        duration = leaf["charged"]["active_seconds"] if leaf.get("basis", "").startswith("leaf wall time;") else None
        if duration is not None:
            nonnegative(duration)
        values = {"cost_event_id": event_id, "trial_id": trial_id,
                  "category": {"proposal": "model", "solver": "solver", "production": "tool"}[kind],
                  "duration_seconds": duration, "duration_kind": "inclusive",
                  "status": "success" if leaf["status"] == "COMPLETE" else "failed"}
        extra = {"cost_event_id": event_id, "kind": kind, "usage_complete": None,
                 "wrapper_status": leaf["status"], "source_receipt": folder + "/receipt.json",
                 "timing_scope": "leaf wrapper inclusive, not whole-workflow wall time or native advance time",
                 "reason": None, "observed_lower_bounds": {}}
        missing = {"money": "no bill or frozen price snapshot; not zero",
                   "currency": "no registered monetary basis", "price_snapshot_ref": "no registered price snapshot",
                   "provider_request_id": "provider request IDs unavailable; local invocation IDs are not substitutes",
                   "duration_seconds": "reservation or reconstructed parent charge is not measured leaf duration"}
        if kind == "proposal":
            witness = _model_witness(sources, request, leaf)
            if witness["call_identity"] in seen_calls:
                raise ValueError("same physical model call attributed to multiple leaf rows")
            seen_calls.add(witness["call_identity"])
            values.update(witness["counts"], model_version=witness["model"],
                          raw_usage_ref=witness["raw_usage_ref"], status=witness["status"])
            extra.update({k: v for k, v in witness.items() if k not in ("counts", "model", "status")})
            for key in witness["counts"]:
                missing[key] = witness["reason"] or "cached breakdown not reported"
            views.add_partial("model_calls", {"model_call_id": "invocation_" + witness["call_identity"],
                "trial_id": trial_id, "model_id": witness["model"],
                "sampling_config_ref": witness["invocation_ref"], "response_ref": witness["response_ref"],
                "cost_event_id": event_id, "status": witness["status"]}, sources.origin(witness["raw_usage_ref"]),
                {"provider_request_id": missing["provider_request_id"],
                 "messages_ref": "internal per-provider requests are not acquired; bootstrap is not full conversation",
                 "tool_schema_sha256": "complete internal tool schema was not captured",
                 "retrieval_event_refs_json": "no normalized retrieval-event acquisition; missing is not empty"})
        else:
            for key in ("input_tokens", "cached_tokens", "output_tokens", "model_version", "raw_usage_ref"):
                missing[key] = "not applicable to this non-model leaf"
        views.add_partial("cost_events", values, sources.origin(folder + "/receipt.json"), missing)
        details.append(extra)
    for relative in sources.files:
        if relative.endswith("/budget.sqlite"):
            _assert_settled(confined(sources.root, relative))
    sources.verify_unchanged()
    summary = summarize_costs(views.rows["cost_events"])
    summary.update({"schema_version": "leaf-cost-acquisition-v1", "formal_ready": False,
        "collector_sha256": file_digest(__file__),
        "evidence_level": "historical_replay", "unsettled_work": gaps, "work_details": details,
        "coverage_complete": not gaps, "cached_tokens_included_in_input": True,
        "model_call_granularity": "Codex agent invocation, not individual internal provider request",
        "new_model_calls": 0, "scope": "only leaf ledger costs; other uninstrumented work remains missing"})
    if gaps:
        summary["confirmed_total_tokens"] = None
        summary["usage_complete"] = False
    return views, {"root": str(sources.root), "files": list(sources.files.values())}, summary


def summarize_costs(events):
    """Deduplicate physical IDs; reject contradictory attribution, never sum caches twice."""
    unique = {}
    for event in events:
        eid = event["cost_event_id"]
        if eid in unique and event != unique[eid]:
            raise ValueError("conflicting duplicate cost event; use links for shared allocation")
        unique[eid] = event
    rows = list(unique.values())
    model = [r for r in rows if r["category"] == "model"]
    known = [r for r in model if r.get("input_tokens") is not None and r.get("output_tokens") is not None]
    confirmed = sum(nonnegative(r["input_tokens"], True) + nonnegative(r["output_tokens"], True) for r in known)
    duration = [r["duration_seconds"] for r in rows if r.get("duration_seconds") is not None]
    return {"unique_cost_events": len(rows), "model_invocations": len(model),
            "known_usage_invocations": len(known), "usage_complete": len(known) == len(model),
            "confirmed_total_tokens": confirmed if len(known) == len(model) else None,
            "known_complete_calls_tokens": confirmed,
            "leaf_wrapper_seconds_sum": sum(nonnegative(v) for v in duration) if len(duration) == len(rows) else None,
            "workflow_wall_seconds": None, "money": None,
            "money_missing_reason": "no bill or frozen pricing; summing missing costs as zero is prohibited"}
