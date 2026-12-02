"""Explicit synthetic acquisition tests; never paper result fixtures."""
import copy
import csv
import json
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.evaluation.experiment_export import (
    AcquisitionViews, Sources, _native_frames, _replay_events,
    read_contract, replay_scene, require_formal_export,
)
from clothbenchagent.scene_verifier.session import event_timestamp
from tests.test_scene_package_pipeline import tmp_path, session_fixture


def table(name, keys, fields):
    return {"name": name, "primary_key": keys,
            "fields": [{"field": k, "type": v, "obligation": "required"} for k, v in fields.items()]}


def sample_views():
    schema = table("samples", ["id"], {"id": "string", "count": "integer", "ok": "boolean",
        "measurement": "number", "values": "json", "source": "string"})
    return AcquisitionViews({"samples": schema}, "synthetic-unit-test", "synthetic")


ORIGIN = {"path": "fixture.json", "sha256": "a"*64, "locator": "/", "transform": "synthetic test only"}


def test_partial_export_preserves_null_false_zero_and_array(tmp_path):
    views = sample_views()
    views.add_partial("samples", {"id": "s", "count": 0, "ok": False, "values": []}, ORIGIN)
    result = views.write(tmp_path / "export", {"synthetic": True})
    with (tmp_path / "export/exports/samples.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["count"] == "0" and rows[0]["ok"] == "false"
    assert rows[0]["values"] == "[]" and rows[0]["measurement"] == ""
    assert result["formal_ready"] is False and result["missing_cells"] == 2
    assert views.provenance[0]["missing_fields"]["source"]["reason"]
    with pytest.raises(ValueError, match="new"):
        views.write(tmp_path / "export", {})


@pytest.mark.parametrize("field,value", [("count", True), ("count", 1.2), ("ok", 1),
    ("measurement", float("nan")), ("measurement", float("inf")), ("source", ""), ("id", None)])
def test_bad_typed_or_nonfinite_data_rejected(field, value):
    values = {"id": "s", "count": 0, "ok": False, "measurement": 0., "values": [], "source": "raw"}
    values[field] = value
    with pytest.raises(ValueError):
        sample_views().add_partial("samples", values, ORIGIN)


def test_duplicate_unknown_and_unexplained_missing_rejected():
    views = sample_views()
    views.add_partial("samples", {"id": "s"}, ORIGIN)
    with pytest.raises(ValueError, match="duplicate"):
        views.add_partial("samples", {"id": "s"}, ORIGIN)
    with pytest.raises(ValueError, match="unknown"):
        views.add_partial("samples", {"id": "other", "imaginary": 0}, ORIGIN)
    with pytest.raises(ValueError, match="explanation"):
        sample_views().add("samples", {"id": "s"}, ORIGIN)
    with pytest.raises(ValueError, match="source"):
        sample_views().add_partial("samples", {"id": "s"}, {})


@pytest.mark.parametrize("level", ["formal", "real", "development_live"])
def test_replay_not_promoted_to_formal_by_flags(level):
    with pytest.raises(ValueError):
        AcquisitionViews({}, "campaign", level)
    with pytest.raises(ValueError, match="not formal"):
        require_formal_export({"formal_ready": True, "evidence_level": level})


def source_fixture(tmp_path):
    (tmp_path / "run_card.json").write_text('{}')
    return Sources(tmp_path)


def test_sources_bind_bytes_and_reject_missing_or_path_redirect(tmp_path):
    source = source_fixture(tmp_path)
    source.register("run_card.json")
    (tmp_path / "run_card.json").write_text('{"changed":true}')
    with pytest.raises(ValueError, match="changed|conflict"):
        source.verify_unchanged()
    (tmp_path / "link.json").symlink_to(tmp_path / "run_card.json")
    for name in ("link.json", "../run_card.json", "/etc/passwd", "absent.json"):
        with pytest.raises(ValueError):
            source.register(name)


def test_no_symlink_export_destination(tmp_path):
    (tmp_path / "alias").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="nonredirected"):
        sample_views().write(tmp_path / "alias/new", {})


def native_fixture(tmp_path):
    source = source_fixture(tmp_path)
    folder = tmp_path / "executions/run/observations"
    folder.mkdir(parents=True)
    component = {"object_id": "synthetic_object", "range": [0, 0, 3, 1], "asset_sha256": "a"*64,
                 "representation": "cloth"}
    (folder.parent / "loaded_components.json").write_text(json.dumps([
        {"object_id": component["object_id"], "range": component["range"], "sha256": component["asset_sha256"]}]))
    frames = [{"schema_version": "cipc-native-v1", "run_id": "run", "coordinate_space": "world", "length_unit": "m",
               "time": 0., "native_snapshot": {"step": {"available": False, "sequence": 0}}, "components": [component]},
              {"schema_version": "cipc-native-v1", "run_id": "run", "coordinate_space": "world", "length_unit": "m",
               "time": .02, "native_snapshot": {"step": {"available": True, "sequence": 1, "h": .02}}, "components": [component]}]
    specs = [table("objects", ["execution_id", "object_id"], {"execution_id": "string", "object_id": "string",
        "representation": "string", "element_mapping_ref": "string", "source_evidence_id": "string"}),
        table("frames", ["execution_id", "frame_id"], {"execution_id": "string", "frame_id": "string",
        "physical_time": "number", "completed_step": "integer", "object_state_manifest_ref": "string",
        "identity_mapping_ref": "string", "raw_evidence_id": "string", "frame_status": "string"})]
    views = AcquisitionViews({s["name"]: s for s in specs}, "synthetic", "synthetic")
    return source, views, frames


def run_native_fixture(source, views, frames):
    name = "executions/run/observations/observations.jsonl"
    (source.root / name).write_text("\n".join(json.dumps(row) for row in frames) + "\n")
    _native_frames(source, views, name, {"run_id": "run", "artifacts": {"loaded_components.json": {}}}, "evidence",
                   {"completed_steps": 1, "actual_time": .02})


def test_native_clock_index_is_not_inferred_from_file_count(tmp_path):
    source, views, frames = native_fixture(tmp_path)
    run_native_fixture(source, views, frames)
    assert [r["physical_time"] for r in views.rows["frames"]] == [0., .02]
    assert len(views.rows["objects"]) == 1


@pytest.mark.parametrize("fault", ["unit", "axis", "object", "run", "schema", "missing_clock", "clock", "duplicate", "missing_frame"])
def test_native_missing_units_identity_version_clock_negatives(tmp_path, fault):
    source, views, frames = native_fixture(tmp_path)
    if fault == "unit": frames[0]["length_unit"] = "cm"
    if fault == "axis": frames[0]["coordinate_space"] = "local"
    if fault == "object": frames[0]["components"][0]["object_id"] = "other"
    if fault == "run": frames[0]["run_id"] = "other"
    if fault == "schema": frames[0]["schema_version"] = "unknown"
    if fault == "missing_clock": del frames[0]["native_snapshot"]["step"]
    if fault == "clock": frames[1]["time"] = .03
    if fault == "duplicate": frames.insert(1, copy.deepcopy(frames[0]))
    if fault == "missing_frame": frames.pop()
    with pytest.raises((ValueError, KeyError)):
        run_native_fixture(source, views, frames)


def test_legacy_event_clock_remains_missing(tmp_path):
    source = source_fixture(tmp_path)
    (tmp_path / "events").mkdir()
    event = {"event": "execution_started", "sequence": 0, "previous_digest": None,
             "details": {"stage": "loaded", "candidate_digest": "candidate"}}
    (tmp_path / "events/0000.json").write_text(json.dumps(event))
    spec = table("stage_events", ["event_id"], {"event_id": "string", "trial_id": "string",
        "candidate_id": "string", "event_type": "string", "stage": "string", "timestamp_utc": "string",
        "monotonic_ns": "integer", "clock_domain_id": "string"})
    views = AcquisitionViews({"stage_events": spec}, "synthetic", "synthetic")
    assert not _replay_events(source, views, "trial")
    assert views.rows["stage_events"][0]["timestamp_utc"] is None
    assert "mtime" in views.provenance[0]["missing_fields"]["timestamp_utc"]["reason"]
    event["previous_digest"] = "broken"
    (tmp_path / "events/0000.json").write_text(json.dumps(event))
    with pytest.raises(ValueError):
        _replay_events(Sources(tmp_path), views, "trial")


def test_real_session_events_have_bound_utc_monotonic_clock(tmp_path):
    owner = session_fixture(tmp_path)
    owner.run()
    events = [json.loads(p.read_text()) for p in sorted((owner.root / "events").glob('*.json'))]
    assert len({r["clock_domain_id"] for r in events}) == 1
    assert all(r["timestamp_utc"].endswith('+00:00') for r in events)
    assert [r["monotonic_ns"] for r in events] == sorted(r["monotonic_ns"] for r in events)
    assert all(type(r["monotonic_ns"]) is int and 0 <= r["monotonic_ns"] < 2**53 for r in events)
    assert all(b["previous_digest"] == digest(a) for a, b in zip(events, events[1:]))


def test_clock_domain_changes_when_process_identity_changes(monkeypatch):
    first = event_timestamp()
    monkeypatch.setattr('clothbenchagent.scene_verifier.session._EVENT_CLOCK_PID', -1)
    second = event_timestamp()
    assert first["clock_domain_id"] != second["clock_domain_id"]


def test_unregistered_contract_is_rejected(tmp_path):
    path = tmp_path / "contract.json"
    path.write_text('{}')
    with pytest.raises(ValueError, match="contract"):
        read_contract(path)


@pytest.mark.parametrize("outcome,expected", [("PASS", "UNIT_TEST_PASSED_PARTIAL"),
    ("SKIP", "INCOMPLETE_TEST_EVIDENCE"), ("FAIL", "TEST_FAILED")])
def test_acceptance_mapping_never_closes_e00_from_test_counts(outcome, expected):
    from tools.paper_experiment_stage_a import acceptance_progress
    registry = [{"item_id": "A016", "requirement": "third repair actually revalidated"},
                {"item_id": "A063", "requirement": "all planned trials accounted for"}]
    suite = {"cases": [{"file": "tests/test_scene_package_pipeline.py",
        "test": "test_third_attempt_can_pass_with_fresh_fixture_outputs", "result": outcome}]}
    rows = acceptance_progress(registry, suite)
    assert rows[0]["status"] == expected and rows[0]["closure"] is False
    assert rows[1]["status"] == "NOT_RUN" and not rows[1]["evidence"]


def test_missing_curated_assertion_does_not_pass():
    from tools.paper_experiment_stage_a import acceptance_progress
    rows = acceptance_progress([{"item_id": "A016", "requirement": "third repair"}], {"cases": []})
    assert rows[0]["status"] == "NOT_RUN" and rows[0]["missing_assertions"]


@pytest.mark.parametrize("side,executions,frames,status", [("initial", 1, 1, "FAIL"), ("revision_1", 3, 68, "ACCEPTED")])
def test_retained_real_msc_acquisition_opt_in(tmp_path, side, executions, frames, status):
    trial_root = os.environ.get("CBA_PAPER_REPLAY_ROOT")
    contract = os.environ.get("CBA_PAPER_EXPORT_CONTRACT")
    if not trial_root or not contract:
        pytest.skip("explicit retained native replay and handoff contract required")
    scene = Path(trial_root) / side / "construction/scene_run"
    views, source = replay_scene(scene, contract, "development-replay", side)
    assert source["old_online_status"] == status
    assert len(views.rows["executions"]) == executions
    assert len(views.rows["frames"]) == frames
    assert len(views.rows["objects"]) == 7*executions
    assert not views.rows["outcomes"] and not views.rows["independent_labels"]
    assert all(r["evaluator_role"] == "online" for r in views.rows["verdicts"])
    report = views.write(tmp_path / "export", source)
    assert not report["formal_ready"] and source["source_unchanged"]
    assert len(report["tables"]) == 39
    assert any(r["verdict"] == ("FAIL" if side == "initial" else "PASS") for r in views.rows["verdicts"])
