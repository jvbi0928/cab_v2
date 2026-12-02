"""New-protocol adversarial tests; synthetic, never a native solver benchmark."""
import copy
import json
import multiprocessing
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts import strict_io
from clothbenchagent.contracts.records import RecordStore, seal, artifact_reference
from clothbenchagent.scene_verifier.ledger import RepairLedger, LedgerBudgetExhausted, atomic_projection
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback
from clothbenchagent.scene_verifier.skill_handoff import select_procedures
from tests.test_scene_package_pipeline import tmp_path, session_fixture, proposal_fixture


@pytest.mark.parametrize("text,fmt", [('{"a":1,"a":2}', "json"), ('a: 1\na: 2', 'yaml'),
    ('{"a":NaN}', 'json'), ('{"a":9007199254740992}', 'json'), ('a: !!python/object:dict {}', 'yaml')])
def test_X08_strict_interchange_rejects_ambiguity(text, fmt):
    with pytest.raises(Exception):
        strict_io.loads(text, fmt)


def test_X07_semantic_identity_does_not_reorder_actions(tmp_path):
    assert strict_io.content_hash({"b": 2, "a": 1}) == strict_io.content_hash({"a": 1, "b": 2})
    assert strict_io.content_hash([1, 2]) != strict_io.content_hash([2, 1])
    payload = {"package_ref": artifact_reference("0"*64, "application/test"), "production_ref": None, "intent_audit_ref": None}
    a = seal("S", "test", payload, "fixture", ["fixture"], {"timestamp": "one"})
    b = seal("S", "test", payload, "fixture", ["fixture"], {"timestamp": "two"})
    assert a["content_digest"] == b["content_digest"]
    store = RecordStore(tmp_path / "records")
    assert store.put(a) == store.put(b)
    assert store.get(store.put(a))["audit"]["timestamp"] == "one"
    with pytest.raises(ValueError):
        seal("S", "test", dict(payload, mandatory_typo=True), "fixture", ["fixture"])


def test_path_and_size_rejection(tmp_path):
    path = tmp_path / "record.json"
    path.write_text('{}')
    with pytest.raises(ValueError):
        strict_io.load(path, max_bytes=1)
    link = tmp_path / "link"
    link.symlink_to(tmp_path, target_is_directory=True)
    for value in ("../record.json", "link/record.json", "/tmp/record.json"):
        with pytest.raises(ValueError):
            strict_io.confined(tmp_path, value)


def _reserve_child(path, key, barrier, result):
    ledger = RepairLedger(path, {"test": "concurrent"})
    barrier.wait()
    try:
        reservation = ledger.reserve(key, {"proposal": key}, "base")
        result.put(reservation["number"])
    except LedgerBudgetExhausted:
        result.put("EXHAUSTED")


def test_X01_X02_transactional_idempotency_and_concurrent_reservations(tmp_path):
    path = tmp_path / "ledger.sqlite"
    ledger = RepairLedger(path, {"test": "concurrent"})
    barrier, result = multiprocessing.Barrier(6), multiprocessing.Queue()
    children = [multiprocessing.Process(target=_reserve_child, args=(str(path), "key-"+str(i), barrier, result)) for i in range(6)]
    for child in children:
        child.start()
    values = [result.get(timeout=10) for child in children]
    for child in children:
        child.join(10)
        assert child.exitcode == 0
    assert sorted(v for v in values if isinstance(v, int)) == [1, 2, 3]
    assert values.count("EXHAUSTED") == 3 and ledger.count == 3


def _crash_reservation(path):
    ledger = RepairLedger(path, {"test": "crash"})
    with ledger.writer():
        ledger.reserve("crashed", {"proposal": 1}, "base")
        os._exit(17)


def test_X03_process_crash_does_not_refund_or_keep_lock(tmp_path):
    path = tmp_path / "ledger.sqlite"
    RepairLedger(path, {"test": "crash"})
    child = multiprocessing.Process(target=_crash_reservation, args=(str(path),))
    child.start()
    child.join(10)
    assert child.exitcode == 17
    ledger = RepairLedger(path, {"test": "crash"})
    with ledger.writer(timeout=.1):
        assert ledger.count == 1
        assert ledger.reserve("crashed", {"proposal": 1}, "base")["replayed"]
        ledger.finish(1, "INTERRUPTED", {"applied": False})
        replay = ledger.reserve("crashed", {"proposal": 1}, "base")
        assert replay["receipt"]["status"] == "INTERRUPTED"
        assert ledger.reserve("next", {"proposal": 2}, "base")["number"] == 2
    with pytest.raises(ValueError, match="different request"):
        ledger.reserve("crashed", {"proposal": 3}, "base")


def _repair_context(session):
    report = session.evaluate_stage("loaded")
    feedback = build_diagnostic_feedback(report)
    return feedback, select_procedures(feedback, session.current_mapping)


def test_X01_actual_session_same_request_same_receipt(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    feedback, selections = _repair_context(session)
    proposal = proposal_fixture(session, {"feedback": feedback})
    proposal["idempotency_key"] = "one"
    assert session.attempt_repair(proposal, feedback, selections)
    candidate = session.candidate_digest
    assert session.attempt_repair(proposal, feedback, selections)
    assert session.attempts == 1 and session.candidate_digest == candidate
    assert not session.has_permit("loaded")
    old = json.loads(next((session.root / "candidates").glob("*.json")).read_text())
    for entry in old["inputs"].values():
        assert (session.root / "input_blobs" / entry["sha256"]).is_file()


def test_X03_actual_session_resume_retains_budget_and_stage_cache(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    feedback, selections = _repair_context(session)
    proposal = proposal_fixture(session, {"feedback": feedback}, value=1)
    assert not session.attempt_repair(proposal, feedback, selections)
    resumed = SceneSession.resume(session.root)
    assert resumed.attempts == 1 and resumed.solver_executions == 1
    assert resumed.evaluate_stage("loaded")["summary"]["stage_pass"] is False
    assert resumed.solver_executions == 1
    with pytest.raises(ValueError, match="stale"):
        session.evaluate_stage("loaded")
    good = proposal_fixture(resumed, {"feedback": feedback}, value=0)
    assert resumed.attempt_repair(good, feedback, selections)
    assert resumed.run()["status"] == "ACCEPTED"
    assert resumed.attempts == 2 and resumed.solver_executions == 4


def test_X03_partial_projection_is_recovered_without_refund(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    feedback, selections = _repair_context(session)
    path = Path(session.files["config"]["path"])
    before = path.read_text()
    after = json.dumps({"offset": 0, "speed": 1, "late_contact": 1})
    reservation = session.ledger.reserve("interrupted", {"patch": "test"}, session.candidate_digest)
    session.ledger.journal(reservation["number"], [{"path": str(path), "before": before, "after": after}])
    atomic_projection(path, after)
    resumed = SceneSession.resume(session.root)
    assert path.read_text() == before and resumed.attempts == 1
    assert not resumed.ledger.unfinished()


def test_state_axes_preserve_pending_and_known_failure(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    report = session.evaluate_stage("loaded")
    rows = {r["check_id"]: r for r in report["checks"]}
    assert rows["alignment"]["state_axes"]["verdict"] == "FAIL"
    assert rows["motion"]["state_axes"] == {"execution": "not_due", "verdict": None, "capability": "unknown"}
    result = session.finish("FAIL", "fixture", "loaded")
    assert result["state_axes"]["conformance"] == "violated"
    assert result["state_axes"]["behavior"] == "unresolved"


def _competing_patch(root, proposal, feedback, selections, barrier, result):
    owner = SceneSession.resume(root)
    barrier.wait()
    result.put(owner.attempt_repair(proposal, feedback, selections))


def test_X02_real_competing_workers_count_stale_base_without_overwrite(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    feedback, selections = _repair_context(session)
    first = proposal_fixture(session, {"feedback":feedback}, value=0)
    second = copy.deepcopy(first)
    first["idempotency_key"], second["idempotency_key"] = "worker1", "worker2"
    barrier, result = multiprocessing.Barrier(2), multiprocessing.Queue()
    children = [multiprocessing.Process(target=_competing_patch, args=(str(session.root), p, feedback, selections, barrier, result)) for p in (first,second)]
    for child in children:
        child.start()
    values = [result.get(timeout=15) for child in children]
    for child in children:
        child.join(15)
        assert child.exitcode == 0
    assert sorted(values) == [False, True]
    assert session.ledger.count == 2
    assert json.loads(Path(session.files["config"]["path"]).read_text())["offset"] == 0
    resumed = SceneSession.resume(session.root)
    assert resumed.attempts == 2
    assert resumed.run()["status"] == "ACCEPTED"


def test_X09_frozen_value_restoration_requires_model_unit_and_consumer(tmp_path):
    from tests.test_scene_package_pipeline import instance_fixture, refreeze
    from clothbenchagent.scene_verifier.skill_handoff import validate_patch
    from clothbenchagent.contracts.scene_package import file_digest
    instance = instance_fixture()
    instance["parameters"]["young_modulus"] = 42.
    instance["parameter_provenance"]["young_modulus"] = {"origin":"confirmed_default", "input":42., "unit":"Pa", "source_refs":["fixture_protocol"]}
    instance["roles"]["ball"]["model_id"] = "fixture_elasticity"
    refreeze(instance)
    session = session_fixture(tmp_path, offset=1, instance=instance, skill_mode="off")
    path = Path(session.files["config"]["path"])
    config = json.loads(path.read_text())
    config["young_modulus"] = 10.
    path.write_text(json.dumps(config))
    feedback, selections = _repair_context(session)
    proposal = proposal_fixture(session, {"feedback":feedback})
    proposal.pop("procedure_id")
    proposal.pop("procedure_version")
    proposal["operations"] = [{"operation":"json_field_replace", "file_id":"config", "pointer":"/young_modulus", "before":10., "after":42.}]
    policy = {"allowed_json_fields":{"config":["/young_modulus"]}, "frozen_value_restorations":[{
        "file_id":"config", "pointer":"/young_modulus", "parameter_ref":"young_modulus", "model_pointer":"/roles/ball/model_id",
        "approved_by":"synthetic protocol owner", "consumer":{"path":"driver.py", "sha256":file_digest(session.files["driver"]["path"]),
        "locator":"synthetic approved consumer", "unit":"Pa", "model_id":"fixture_elasticity"}}]}
    assert validate_patch(proposal, feedback, [], session.files, policy, session.repository_root, "off", instance)["status"] == "READY"
    proposal["operations"][0]["after"] = 43.
    with pytest.raises(ValueError, match="exactly restore"):
        validate_patch(proposal, feedback, [], session.files, policy, session.repository_root, "off", instance)
    proposal["operations"][0]["after"] = 42.
    policy["frozen_value_restorations"][0]["consumer"]["model_id"] = "another_model"
    with pytest.raises(ValueError, match="model"):
        validate_patch(proposal, feedback, [], session.files, policy, session.repository_root, "off", instance)
