"""Stage A synthetic controls and opt-in immutable historical replay, not trials."""
import copy
import json
import os
import sqlite3
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.evaluation.experiment_export import Sources
from clothbenchagent.evaluation.paper_costs import journal_rows, replay_costs, summarize_costs
from clothbenchagent.evaluation.paper_terminal import load_reference, terminal_evaluate
from tests.test_scene_package_pipeline import tmp_path


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "output/experiment_handoff_20261008/source/experiment_execution_20261008/export_contract.json"


@pytest.fixture(autouse=True)
def synthetic_contract(monkeypatch, request):
    # Unit controls work without the private downloaded handoff package. The
    # explicitly enabled real replay below still validates the pinned contract.
    if request.node.name.startswith("test_opt_in_real"):
        return
    from tests.test_experiment_export import table
    import clothbenchagent.evaluation.paper_costs as module
    cost_fields = {k: "string" for k in ("cost_event_id", "trial_id", "category", "provider_request_id", "model_version",
        "raw_usage_ref", "duration_kind", "currency", "price_snapshot_ref", "status")}
    cost_fields.update({k: "integer" for k in ("input_tokens", "cached_tokens", "output_tokens")})
    cost_fields.update({k: "number" for k in ("duration_seconds", "money")})
    model_fields = {k: "string" for k in ("model_call_id", "trial_id", "provider_request_id", "model_id", "sampling_config_ref",
        "messages_ref", "response_ref", "tool_schema_sha256", "cost_event_id", "status")}
    model_fields["retrieval_event_refs_json"] = "json"
    tables = {t["name"]: t for t in (table("cost_events", ["cost_event_id"], cost_fields),
                                     table("model_calls", ["model_call_id"], model_fields))}
    monkeypatch.setattr(module, "read_contract", lambda path: tables)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def make_journal(path, key, request, charged, status, receipt):
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE work(id INTEGER PRIMARY KEY,key TEXT UNIQUE,request TEXT,reserved TEXT,charged TEXT,status TEXT,receipt TEXT)")
    connection.execute("INSERT INTO work VALUES(1,?,?,?,?,?,?)", (key, digest(request), '{}',
                       json.dumps(charged) if charged is not None else None, status,
                       json.dumps(receipt) if receipt is not None else None))
    connection.commit()
    connection.close()


def cost_fixture(root, complete=True, reserved=False, basis=None):
    parent, child = root / "proposal", root / "provider"
    provider = {"ledger_root": str(child)}
    save(root / "provider.json", provider)
    member = {"provider": {"command_file": str(root / "provider.json"), "sha256": file_digest(root / "provider.json")}}
    member_id = digest(member)
    save(parent / "members/model.json", member)
    child_key = "shared_" + digest({"root": str(parent), "call": 1})
    context = {"synthetic": True}
    binding = {"owner_context": context, "child_context": context, "member_digest": member_id,
               "provider_key": "one", "child_key": child_key}
    counts = {"input_tokens": 100, "output_tokens": 20}
    usage = dict(counts, context_digest=digest(context)) if complete else None
    receipt = {"provider_key": child_key, "context_digest": digest(context),
               "delivered_context_digest": digest(context), "token_usage_complete": complete, "usage": usage}
    charge = {"calls": 1, "tokens": 120 if complete else 0, "seconds": 1.}
    status = "COMPLETE" if complete else "SERVICE_UNAVAILABLE"
    make_journal(child / "budget.sqlite", child_key, context, charge, status, receipt)
    saved = dict(receipt, charged=charge, status=status)
    save(child / "call_1/receipt.json", saved)
    save(child / "shared_budget_owner.json", {"campaign_root": str(parent), "member_digest": member_id})
    output = child / "call_1/output"
    output.mkdir(parents=True)
    counters = {"inputTokens": 100, "outputTokens": 20, "cachedInputTokens": 80,
                "totalTokens": 120, "reasoningOutputTokens": 0}
    events = [{"method": "thread/tokenUsage/updated", "params": {"threadId": "synthetic-thread", "turnId": "one",
               "tokenUsage": {"total": counters, "last": counters}}}]
    if complete:
        events.append({"method": "turn/completed", "params": {"threadId": "synthetic-thread", "turn": {"id": "one"}}})
    (output / "codex_events.jsonl").write_text("\n".join(json.dumps(e) for e in events)+"\n")
    audit = dict(counts, cached_input_tokens=80, context_digest=digest(context), complete=complete,
                 unknown_inflight_tail=not complete, model_started=True,
                 events_sha256=file_digest(output / "codex_events.jsonl"))
    save(output / "codex_usage_audit.json", audit)
    save(output / "codex_invocation.json", {"context_digest": digest(context), "model": "synthetic-model"})
    parent_receipt = {"binding_digest": digest(binding), "child_receipt_digest": digest(saved),
                      "token_usage_complete": complete}
    save(parent / "call_1/binding.json", binding)
    save(parent / "call_1/receipt.json", dict(parent_receipt, charged=charge, status=status))
    make_journal(parent / "budget.sqlite", "one", context, charge, status, parent_receipt)
    request = {"owner_root": str(parent), "key": "one", "kind": "proposal",
               "request": {"member": member_id, "context": context}}
    charged = {"tokens": charge["tokens"], "active_seconds": 1.1}
    leaf = {"charged": charged, "status": "COMPLETE" if complete else "ERROR", "token_usage_complete": complete,
            "request_digest": digest(request), "basis": basis or "leaf wall time; tokens/tool counts from owner receipt or full reservation"}
    save(root / "execution_budget/authority.json", {"schema_version": "execution-budget-v1", "task_id": "synthetic"})
    save(root / "execution_budget/work_1/request.json", request)
    save(root / "execution_budget/work_1/receipt.json", leaf)
    make_journal(root / "execution_budget/budget.sqlite", "physical-leaf", request,
                 None if reserved else charged, "RESERVED" if reserved else leaf["status"],
                 None if reserved else {"sha256": digest(leaf)})
    return root


def costs(root, trial="synthetic"):
    return replay_costs(root, CONTRACT, "synthetic-acquisition-controls", trial)


def test_cost_dedup_caches_and_identity_independent_of_export_name(tmp_path):
    root = cost_fixture(tmp_path)
    views, _, summary = costs(root)
    assert summary["unique_cost_events"] == summary["model_invocations"] == 1
    assert summary["confirmed_total_tokens"] == 120  # includes, not plus, 80 cached input
    assert summary["money"] is None and summary["workflow_wall_seconds"] is None
    assert summary["leaf_wrapper_seconds_sum"] == 1.1
    rows = views.rows["cost_events"]
    assert summarize_costs(rows + rows)["confirmed_total_tokens"] == 120
    other = costs(root, "other-export")[0].rows["cost_events"]
    assert other[0]["cost_event_id"] == rows[0]["cost_event_id"]
    with pytest.raises(ValueError, match="conflicting duplicate"):
        summarize_costs(rows + other)


def test_unknown_usage_preserves_lower_bound_not_false_zero(tmp_path):
    views, _, summary = costs(cost_fixture(tmp_path, complete=False))
    row = views.rows["cost_events"][0]
    assert row["input_tokens"] is None and row["output_tokens"] is None
    assert summary["confirmed_total_tokens"] is None and not summary["usage_complete"]
    assert summary["work_details"][0]["observed_lower_bounds"]["input_tokens"] == 100
    assert row["status"] == "failed" and len(views.rows["model_calls"]) == 1


def test_reserved_work_is_not_measured_consumption(tmp_path):
    views, _, summary = costs(cost_fixture(tmp_path, reserved=True))
    assert not views.rows["cost_events"]
    assert summary["confirmed_total_tokens"] is None
    assert not summary["coverage_complete"] and summary["unsettled_work"]


def test_reconstructed_parent_time_is_not_measured_duration(tmp_path):
    views, _, summary = costs(cost_fixture(tmp_path, basis="unknown parent time fully charged"))
    assert views.rows["cost_events"][0]["duration_seconds"] is None
    assert summary["leaf_wrapper_seconds_sum"] is None


@pytest.mark.parametrize("fault", ["leaf", "events", "context", "counter", "binding", "cached", "cached_within", "wal", "symlink"])
def test_cost_tamper_and_live_database_rejected(tmp_path, fault):
    root = cost_fixture(tmp_path)
    if fault == "wal":
        (root / "execution_budget/budget.sqlite-wal").write_text("unsettled")
    elif fault == "symlink":
        p = root / "provider/call_1/output/codex_events.jsonl"
        p.rename(root / "moved.jsonl")
        p.symlink_to(root / "moved.jsonl")
    elif fault == "events":
        (root / "provider/call_1/output/codex_events.jsonl").write_text('{}\n')
    else:
        names = {"leaf": "execution_budget/work_1/receipt.json", "events": "provider/call_1/output/codex_events.jsonl",
                 "context": "provider/call_1/output/codex_usage_audit.json", "counter": "provider/call_1/output/codex_usage_audit.json",
                 "cached": "provider/call_1/output/codex_usage_audit.json", "cached_within": "provider/call_1/output/codex_usage_audit.json",
                 "binding": "proposal/call_1/binding.json"}
        p = root / names[fault]
        value = json.loads(p.read_text())
        if fault == "counter": value["input_tokens"] += 1
        elif fault == "cached": value["cached_input_tokens"] = 1000
        elif fault == "cached_within": value["cached_input_tokens"] = 70
        elif fault == "context": value["context_digest"] = "changed"
        else: value["changed"] = True
        save(p, value)
    with pytest.raises(ValueError):
        costs(root)


def reference_fixture(root):
    (root / "request.md").write_text("Original synthetic request: fixed base and completed trajectory.\n", encoding="utf-8")
    (root / "evaluator.py").write_text("# synthetic independent test evaluator, not physical truth\n")
    save(root / "raw.json", {"synthetic": True})
    anchor = {"path": "request.md", "sha256": file_digest(root / "request.md"),
              "source_kind": "original_request", "line_start": 1, "line_end": 1,
              "quote": (root / "request.md").read_text().strip()}
    reference = {"schema_version": "paper-independent-reference-v1", "state": "DEVELOPMENT_UNREVIEWED",
                 "request_id": "synthetic", "derivation": "original_sources_not_candidate", "requirements": [],
                 "evaluators": [{"evaluator_id": "synthetic-offline", "role": "independent_offline",
                 "source_path": "evaluator.py", "source_sha256": file_digest(root / "evaluator.py"),
                 "shared_raw_instrumentation": True, "independence_limitations": "test control, not native measurement"}]}
    for rid, cls in (("fixed", "setup"), ("trajectory", "quality")):
        reference["requirements"].append({"requirement_id": rid, "description": rid, "obligation_class": cls,
            "stage": "loaded" if cls == "setup" else "final", "mandatory": True, "criterion_frozen": True,
            "criterion": {"id": rid, "version": "synthetic-v1"}, "applicable": True,
            "applicability_reason": "synthetic control request", "source_anchor": anchor, "allowed_variation": "test only"})
    return reference


def registered(root, reference):
    save(root / "reference.json", reference)
    return load_reference(root, "reference.json", file_digest(root / "reference.json"))


def assertion_fixture(root, reg, verdicts=("PASS", "PASS")):
    context = {"candidate_id": "candidate-1", "input_digest": "inputs-1", "task_digest": "task-1",
               "evidence_view_id": "state-view", "reference_digest": reg["reference_digest"]}
    assertions = []
    for req, verdict in zip(reg["reference"]["requirements"], verdicts):
        assertions.append(dict(context, assertion_id=req["requirement_id"]+"-assertion", requirement_id=req["requirement_id"],
            evaluator_id="synthetic-offline", evaluator_source_sha256=file_digest(root / "evaluator.py"),
            origin="independent_offline", criterion_digest=digest(req["criterion"]), verdict=verdict,
            supported_verdicts=["PASS", "FAIL"], reason="synthetic control",
            evidence_refs=[{"path": "raw.json", "sha256": file_digest(root / "raw.json"), "locator": "/"}]))
    return context, assertions


def terminal(root, reg, context, assertions, **kw):
    return terminal_evaluate(reg, context, assertions, Sources(root, "raw.json"), **kw)


def test_reference_left_join_missing_does_not_disappear(tmp_path):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg)
    result = terminal(tmp_path, reg, context, assertions[:1])
    assert result["setup_status"] == "PASS" and result["overall_status"] == "UNRESOLVED"
    assert result["unresolved_requirements"] == ["trajectory"]


@pytest.mark.parametrize("verdicts,expected", [(("FAIL", "TOOL_ERROR"), "FAIL"), (("TOOL_ERROR", "UNRESOLVED"), "TOOL_ERROR"),
    (("PASS", "UNRESOLVED"), "UNRESOLVED"), (("PASS", "PASS"), "PASS")])
def test_terminal_priority_and_multiple_axes(tmp_path, verdicts, expected):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg, verdicts)
    result = terminal(tmp_path, reg, context, assertions)
    assert result["overall_status"] == expected
    assert result["formal_ready"] is False
    if expected == "FAIL":
        assert result["tool_error_requirements"] == ["trajectory"]


@pytest.mark.parametrize("field,value", [("candidate_id", "other"), ("input_digest", "old"), ("task_digest", "old"),
    ("evidence_view_id", "static"), ("criterion_digest", "old"), ("reference_digest", "old"),
    ("evaluator_source_sha256", "old"), ("origin", "online"), ("supported_verdicts", ["FAIL"]),
    ("evidence_refs", [])])
def test_stale_or_online_or_directionally_unsupported_pass_rejected(tmp_path, field, value):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg)
    assertions[0][field] = value
    result = terminal(tmp_path, reg, context, assertions)
    assert result["overall_status"] == "UNRESOLVED" and result["rejected_assertions"]


def test_conflicting_current_labels_require_adjudication(tmp_path):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg)
    assertions.append(dict(assertions[0], assertion_id="other-review", verdict="FAIL"))
    result = terminal(tmp_path, reg, context, assertions)
    assert result["overall_status"] == "UNRESOLVED" and not result["failed_requirements"]


def test_legality_is_separate_from_physics_and_blocked_proposal_is_not_execution(tmp_path):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg)
    for unauthorized, expected in ((None, None), (False, True), (True, False)):
        result = terminal(tmp_path, reg, context, assertions, legality=unauthorized, recovery_endpoint=True)
        assert result["overall_status"] == "PASS" and result["complete_recovery"] is expected


@pytest.mark.parametrize("fault", ["quote", "online_reference", "duplicate", "empty", "formal", "exclusion_without_source"])
def test_invalid_reference_not_admitted(tmp_path, fault):
    ref = reference_fixture(tmp_path)
    if fault == "quote": ref["requirements"][0]["source_anchor"]["quote"] = "invented"
    if fault == "online_reference": ref["derivation"] = "online_check_report"
    if fault == "duplicate": ref["requirements"].append(copy.deepcopy(ref["requirements"][0]))
    if fault == "empty": ref["requirements"] = []
    if fault == "formal": ref["state"] = "FORMAL_APPROVED"
    if fault == "exclusion_without_source": ref["requirements"][0]["applicable"] = False
    with pytest.raises((ValueError, KeyError)):
        registered(tmp_path, ref)


@pytest.mark.parametrize("change", ["criterion", "applicability"])
def test_unfrozen_reference_cannot_pass_even_with_pass_assertion(tmp_path, change):
    ref = reference_fixture(tmp_path)
    ref["requirements"][0]["criterion_frozen" if change == "criterion" else "applicable"] = False if change == "criterion" else None
    reg = registered(tmp_path, ref)
    context, assertions = assertion_fixture(tmp_path, reg)
    assert terminal(tmp_path, reg, context, assertions)["overall_status"] == "UNRESOLVED"


def test_changed_raw_bytes_or_missing_hash_not_accepted(tmp_path):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg)
    assertions[0]["evidence_refs"][0]["sha256"] = None
    save(tmp_path / "raw.json", {"changed": True})
    result = terminal(tmp_path, reg, context, assertions)
    assert result["overall_status"] == "UNRESOLVED" and len(result["rejected_assertions"]) == 2


def test_changed_registered_evaluator_rejected(tmp_path):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, assertions = assertion_fixture(tmp_path, reg)
    (tmp_path / "evaluator.py").write_text("# changed\n")
    with pytest.raises(ValueError, match="conflict"):
        terminal(tmp_path, reg, context, assertions)


def test_not_started_preserves_planned_denominator(tmp_path):
    reg = registered(tmp_path, reference_fixture(tmp_path))
    context, _ = assertion_fixture(tmp_path, reg)
    context["candidate_id"] = None
    result = terminal(tmp_path, reg, context, [])
    assert result["overall_status"] == "NOT_STARTED" and len(result["requirements"]) == 2


@pytest.mark.parametrize("name,total,known", [("msc_asset_revision_20261007_r05", 453592, 453592),
    ("msc_asset_revision_20261005_r04", None, 147793), ("msc_asset_revision_20261005_r03", None, 0)])
def test_opt_in_real_leaf_cost_history(name, total, known):
    if os.environ.get("CBA_PAPER_COST_REPLAY") != "1":
        pytest.skip("historical cost replay explicitly enabled only")
    views, source, summary = costs(ROOT / "output" / name)
    assert summary["confirmed_total_tokens"] == total
    assert summary["known_complete_calls_tokens"] == known
    assert summary["new_model_calls"] == 0 and summary["formal_ready"] is False
    if total is None:
        assert any(r["input_tokens"] is None for r in views.rows["cost_events"] if r["category"] == "model")
    for item in source["files"]:
        assert file_digest(Path(source["root"]) / item["path"]) == item["sha256"]


@pytest.mark.parametrize("fault", [None, "summary", "export", "source", "code_lock"])
def test_incremental_report_is_bound_and_never_closes_e00(tmp_path, fault):
    from tools.build_handoff_evidence import code_lock
    from tools.paper_experiment_stage_a import evaluation_report
    native = tmp_path / "synthetic_history"
    views, source, summary = costs(cost_fixture(native))
    output = tmp_path / "cost_export"
    source["cost_summary"] = summary
    views.write(output, source)
    save(output / "cost_summary.json", summary)
    reference_root = tmp_path / "reference"
    reference_root.mkdir()
    reg = registered(reference_root, reference_fixture(reference_root))
    save(reference_root / "registration.json", {"file_sha256": reg["file_sha256"], "reference_digest": reg["reference_digest"]})
    lock = code_lock(ROOT)
    save(tmp_path / "lock.json", lock)
    # This XML is a synthetic input exercising report ingestion, never a run result.
    (tmp_path / "suite.xml").write_text('<testsuite><testcase name="synthetic_report_input"/></testsuite>')
    if fault == "summary":
        summary["confirmed_total_tokens"] += 1
        save(output / "cost_summary.json", summary)
    if fault == "export": (output / "exports/cost_events.csv").write_text("changed")
    if fault == "source": save(native / "provider/call_1/output/codex_events.jsonl", {"changed": True})
    if fault == "code_lock":
        lock["digest"] = "changed"
        save(tmp_path / "lock.json", lock)
    args = (tmp_path / "suite.xml", tmp_path / "lock.json", [output], reference_root, tmp_path / "report.json")
    if fault:
        with pytest.raises(ValueError):
            evaluation_report(*args)
    else:
        result = evaluation_report(*args)
        assert result["stage"] == "A_IN_PROGRESS" and result["e00_passed"] is False
        assert result["cost_replays"] == 1
