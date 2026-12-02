"""Supervisor unit fixtures are not counted as actual solver experiments."""
import copy
import json
import os
from pathlib import Path
import sys

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.run_msc_contact_calibration import make_plan, run_case, supervise, validate_plan
from clothbenchagent.scene_verifier.quality_stream import StreamingClothQuality
from clothbenchagent.scene_verifier.cloth_quality import temporal_motion, edge_deformation
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from clothbenchagent.scene_verifier.observations import _cipc_frames
from tools.report_msc_contact_calibration import analyze_case, audited_execution, audited_history, observation_control, planned_times, replay_counterexamples, report
from tests.test_cloth_benchmark_transfer import rows, topology
from tests.test_native_observations import native_fixture, with_step


def fixture_plan(tmp_path):
    repo, build = tmp_path/"repo", tmp_path/"build"
    (repo/"Python/Drivers").mkdir(parents=True)
    (repo/"Python/Drivers/FEMDiscreteShellBase.py").write_text("# test fixture\n")
    build.mkdir()
    (build/"JGSL.fixture.so").write_bytes(b"not a native binary")
    asset = tmp_path/"mesh.fixture"
    asset.write_bytes(b"not a mesh")
    config = tmp_path/"source.json"
    immutable_json(config, {"free_layer_angles_deg": [15,30,45,60,75], "dt": .02, "frame_dt": .02,
                           "assets": {"base": str(asset), "layer": str(asset), "sphere": str(asset)}})
    root = tmp_path/"campaign"
    plan = make_plan(root, repo, build, config)
    return root, plan


def test_plan_pins_inputs_and_shared_allocations(tmp_path):
    root, plan = fixture_plan(tmp_path)
    validate_plan(plan)
    assert len(plan["cases"]) == plan["budgets"]["max_solver_executions"] == 4
    assert sum(c["wall_seconds"] for c in plan["cases"]) == 1260
    assert plan["analysis"]["acceleration_hard_threshold"] is None
    assert plan["formal_msc_accepted"] is False
    with pytest.raises(ValueError, match="already exists"):
        make_plan(root, plan["repository"], plan["build_directory"], tmp_path/"source.json")


def test_controls_continuation_preserves_prior_attempts_and_parameters(tmp_path):
    old_root, old = fixture_plan(tmp_path)
    for case in old["cases"]:
        immutable_json(old_root/case["case_id"]/"execution.json", {"plan_digest": digest(old), "test_fixture": True})
    new = make_plan(tmp_path/"continuation", old["repository"], old["build_directory"], tmp_path/"source.json",
                    normal_wall_seconds=3600, case_set="controls", parent_plan_path=old_root/"plan.json")
    validate_plan(new)
    assert [c["case_id"] for c in new["cases"]] == ["normal_on", "normal_off"]
    assert new["budgets"]["allocated_wall_seconds"] == 7200
    assert new["budgets"]["max_solver_executions"] == 2
    assert new["config"] == old["config"]
    assert new["continuation"]["restart_mode"] == "from_initial_state_not_checkpoint"
    assert len(new["continuation"]["execution_records_sha256"]) == 4
    (old_root/"normal_on/execution.json").write_text("{}")
    with pytest.raises(ValueError, match="earlier execution"):
        validate_plan(new)


@pytest.mark.parametrize("budget", [0, True, -1, 7201, 3.5])
def test_normal_wall_budget_is_explicit_bounded_integer(tmp_path, budget):
    root, old = fixture_plan(tmp_path)
    with pytest.raises(ValueError, match="budget"):
        make_plan(tmp_path/"new", old["repository"], old["build_directory"], tmp_path/"source.json", budget)


def test_continuation_refuses_unfinished_parent(tmp_path):
    root, old = fixture_plan(tmp_path)
    with pytest.raises(ValueError, match="unfinished"):
        make_plan(tmp_path/"new", old["repository"], old["build_directory"], tmp_path/"source.json",
                  3600, "controls", root/"plan.json")


def test_cumulative_history_keeps_timeouts_and_failures(tmp_path, monkeypatch):
    root, old = fixture_plan(tmp_path)
    def simulate(argv, output, *unused):
        (output/"stdout.txt").write_text("SYNTHETIC_SUPERVISOR_FIXTURE")
        (output/"stderr.txt").write_text("")
        timeout = output.name.startswith("normal_")
        rc = -9 if timeout else 1 if output.name == "injected_all_fixed" else 0
        return {"returncode":rc, "timed_out":timeout, "termination_reason":"wall_budget_exhausted" if timeout else "child_failed" if rc else "completed",
                "seconds":.2, "output_bytes_before_execution_record":100}
    monkeypatch.setattr("tools.run_msc_contact_calibration.supervise",simulate)
    for case in old["cases"]: run_case(root,case["case_id"])
    new_root = tmp_path/"continuation"
    new = make_plan(new_root,old["repository"],old["build_directory"],tmp_path/"source.json",3600,"controls",root/"plan.json")
    history = audited_history(new)
    assert len(history) == 4 and sum(r["execution_succeeded"] for r in history) == 1
    result = report(new_root)
    assert result["execution_history"]["cumulative_attempt_count"] == 4
    assert result["attempt_reservation_count"] == 0
    # Removing one failed run from lineage cannot improve the cumulative score.
    del new["continuation"]["execution_records_sha256"][str(root/"normal_on/execution.json")]
    with pytest.raises(ValueError,match="omitted"):
        audited_history(new)


@pytest.mark.parametrize("mutation", ["budget", "duplicate", "traversal", "steps", "bool", "config", "unpinned"])
def test_invalid_plan_rejected(tmp_path, mutation):
    root, plan = fixture_plan(tmp_path)
    if mutation == "budget": plan["cases"][0]["wall_seconds"] += 1
    if mutation == "duplicate": plan["cases"][1]["case_id"] = plan["cases"][0]["case_id"]
    if mutation == "traversal": plan["cases"][0]["case_id"] = "../case"
    if mutation == "steps": plan["cases"][0]["steps"] = 141
    if mutation == "bool": plan["cases"][0]["steps"] = True
    if mutation == "config": plan["config"]["dt"] = .01
    if mutation == "unpinned": del plan["input_sha256"][plan["binary"]]
    with pytest.raises(ValueError): validate_plan(plan)


def test_changed_planned_binary_rejected(tmp_path):
    root, plan = fixture_plan(tmp_path)
    Path(plan["binary"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="input changed"): validate_plan(plan)
    assert not (root/"normal_on").exists()


def test_failed_attempt_retained_and_cannot_retry(tmp_path, monkeypatch):
    root, plan = fixture_plan(tmp_path)
    def fail(*args):
        return {"returncode": 7, "timed_out": False, "termination_reason": "child_failed", "seconds": .01}
    monkeypatch.setattr("tools.run_msc_contact_calibration.supervise", fail)
    result = run_case(root, "normal_on")
    assert not result["execution_succeeded"]
    assert load(root/"normal_on/attempt.json")["solver_execution_allocation_consumed"]
    assert file_digest(root/"normal_on/attempt.json") == result["artifacts"]["attempt.json"]
    with pytest.raises(FileExistsError): run_case(root, "normal_on")


@pytest.mark.parametrize("mode", ["success", "failure", "timeout", "disk", "launch_error"])
def test_supervisor_records_real_process_outcome(tmp_path, mode):
    code = {"success": "print('fixture')", "failure": "raise SystemExit(9)",
            "timeout": "import time; time.sleep(5)",
            "disk": "from pathlib import Path; [Path(str(i)).write_bytes(b'x'*800000) for i in range(3)]"}
    argv = [str(tmp_path/"nonexistent")] if mode == "launch_error" else [sys.executable, "-c", code[mode]]
    result = supervise(argv, tmp_path, dict(os.environ), 1, 256, 1)
    expected = {"success": "completed", "failure": "child_failed", "timeout": "wall_budget_exhausted",
                "disk": "output_budget_exhausted", "launch_error": "supervisor_exception"}
    assert result["termination_reason"] == expected[mode]
    assert result["seconds"] < 4
    if mode == "timeout": assert result["timed_out"]
    if mode == "disk": assert result["output_budget_overshoot_bytes"] > 0


def test_stream_matches_batch_formulas_and_keeps_three_geometries():
    positions = rows((0., .13, .4, .6, 1.), acceleration=-9.81)
    positions[-1]["value"]["1"][0] += .02
    topologies = topology(positions)
    stream = StreamingClothQuality({"cloth-runtime": "cloth"})
    for p, t in zip(positions, topologies): stream.append([p,t])
    values = stream.report()["objects"]["cloth-runtime"]
    motion, edges = temporal_motion(positions), edge_deformation(positions, topologies)
    assert values["motion_samples"] == motion["samples"]
    assert values["edge_samples"] == edges["samples"]
    assert values["maximum_acceleration_m_s2"] == motion["maximum_acceleration_m_s2"]
    assert values["time_weighted_mean_acceleration_m_s2"] == motion["time_weighted_mean_acceleration_m_s2"]
    assert values["maximum_absolute_relative_edge_strain"] == edges["maximum_absolute_relative_edge_strain"]
    assert len(stream.recent["cloth-runtime"]) == 3
    assert stream.report()["affects_acceptance"] is False


@pytest.mark.parametrize("fault", ["duplicate", "missing", "clock", "membership", "topology", "partial", "nan"])
def test_stream_rejects_bad_frame_without_committing_it(fault):
    positions = rows()
    topologies = topology(positions)
    stream = StreamingClothQuality({"cloth-runtime": "cloth"})
    stream.append([positions[0],topologies[0]])
    frame = [positions[1],topologies[1]]
    if fault == "duplicate": frame.append(positions[1])
    if fault == "missing": frame.pop()
    if fault == "clock": frame[0]["time"] = frame[1]["time"] = 0
    if fault == "membership": del frame[0]["value"]["2"]
    if fault == "topology": frame[1]["value"]["faces"] = [[0,2,1]]
    if fault == "partial": frame[1]["value"]["complete"] = False
    if fault == "nan": frame[0]["value"]["0"][0] = float("nan")
    with pytest.raises((ValueError, EvidenceUnavailable)): stream.append(frame)
    assert stream.times == [0.]
    assert stream.report()["objects"]["cloth-runtime"]["motion_status"] == "UNAVAILABLE"


def native_records():
    raw, components, settings = native_fixture()
    def record(clock):
        return {"schema_version": "cipc-native-v1", "run_id": "fixture", "time": clock,
                "native_snapshot": copy.deepcopy(raw), "components": components, "settings": settings,
                "center_definition": "centroid", "coordinate_space": "world", "length_unit": "m"}
    initial = record(0.)
    with_step(raw)
    return [initial, record(.1)]


def test_atomic_native_frames_preserve_complete_prefix_before_truncated_tail(tmp_path):
    path = tmp_path/"native.jsonl"
    path.write_text("".join(json.dumps(r)+"\n" for r in native_records()) + '{"truncated":')
    frames = _cipc_frames(path, {"run_id": "fixture", "expected_subjects": []})
    assert next(frames)[0][0]["time"] == 0
    assert next(frames)[0][0]["time"] == .1
    with pytest.raises(ValueError): next(frames)


def test_native_frames_reject_duplicate_json_keys(tmp_path):
    path = tmp_path/"native.jsonl"
    path.write_text(json.dumps(native_records()[0])[:-1] + ', "time": 0}\n')
    with pytest.raises(ValueError, match="duplicate key"):
        next(_cipc_frames(path, {"run_id": "fixture", "expected_subjects": []}))


def test_replay_counterexamples_are_labeled_and_not_native_runs():
    positions = rows((0.,.02,.04,.06,.08))
    for row in positions:
        row["subjects"] = ["shell:5"]
        row["value"]["3"] = [1.,row["value"]["1"][1],1.]
    tops = topology(positions)
    for top in tops: top["value"]["faces"].append([1,3,2])
    replay = replay_counterexamples([[p,t] for p,t in zip(positions,tops)])
    assert replay["status"] == "REPLAY_ONLY" and replay["new_solver_executions"] == 0
    assert replay["results"]["remove_middle_frame"]["evidence_gap"] == "sample_gap"
    assert replay["results"]["change_connectivity"]["evidence_gap"] == "topology_changed"
    injected = replay["results"]["single_vertex_1m_jump"]
    assert injected["injected_maximum_acceleration_m_s2"] > 4000
    assert not injected["hard_failure_issued"]
    assert positions[2]["value"]["0"][0] == 0  # raw source not modified


def test_unexecuted_cases_remain_in_denominator(tmp_path):
    root, plan = fixture_plan(tmp_path)
    result = report(root)
    assert result["planned_case_count"] == 4 and result["complete_window_count"] == 0
    assert all(c["execution_status"] == "NOT_RUN" for c in result["cases"])
    assert result["empirical_false_positive_rate"] is None
    assert result["observation_on_off_comparison"]["status"] == "UNAVAILABLE"


def test_planned_clock_uses_integrator_accumulation_not_rounded_indices():
    times = planned_times(.02, 60)
    assert len(times) == 61
    assert all(b == a+.02 for a,b in zip(times,times[1:]))
    assert times[-1] != 60*.02


def synthetic_recorded_attempt(tmp_path, monkeypatch, mode):
    """Explicit native-schema fixture; does not load JGSL or run a solver."""
    root, plan = fixture_plan(tmp_path)
    plan["cases"][0]["steps"] = 2
    (root/"plan.json").write_text(json.dumps(plan))
    def simulate(argv, output, *unused):
        (output/"stdout.txt").write_text("SYNTHETIC_TEST_FIXTURE_NOT_NATIVE_EXECUTION")
        (output/"stderr.txt").write_text("")
        initial, step = native_records()
        frames = [initial]
        for index in (1,2):
            frame = copy.deepcopy(step)
            frame["time"] = .02*index
            frame["native_snapshot"]["step"].update(h=.02, sequence=index, converged=mode != "missing_contact")
            frames.append(frame)
        for frame in frames:
            frame["run_id"] = "normal_on"
            frame["settings"]["dt"] = .02
        (output/"observations").mkdir()
        payload = "".join(json.dumps(f)+"\n" for f in frames)
        if mode == "truncated": payload += '{"broken":'
        (output/"observations/observations.jsonl").write_text(payload)
        if mode != "truncated":
            immutable_json(output/"child_result.json", {"binary_sha256": plan["input_sha256"][plan["binary"]],
                "actual_time": .04, "step_seconds": [.1,.1], "termination_flag": False})
        return {"returncode": -9 if mode == "truncated" else 0, "timed_out": mode == "truncated",
                "termination_reason": "wall_budget_exhausted" if mode == "truncated" else "completed",
                "seconds": .2, "output_bytes_before_execution_record": 100}
    monkeypatch.setattr("tools.run_msc_contact_calibration.supervise", simulate)
    monkeypatch.setattr("tools.report_msc_contact_calibration.REPRESENTATIONS", {"shell:0":"cloth", "shell:1":"cloth", "volume:0":"deformable"})
    monkeypatch.setattr("tools.report_msc_contact_calibration.MAPPING", {"roles": {"base": {"object_ids":["shell:0"]},
        "layers":{"object_ids":["shell:1"]},"body":{"object_ids":["volume:0"]}}})
    plan["analysis"]["target_pair"] = ["shell:1", "volume:0"]
    (root/"plan.json").write_text(json.dumps(plan))
    run_case(root, "normal_on")
    return root, plan


def test_truncated_run_retains_all_complete_frames_but_never_completes_window(tmp_path, monkeypatch):
    root, plan = synthetic_recorded_attempt(tmp_path, monkeypatch, "truncated")
    result = analyze_case(root, plan, plan["cases"][0])
    assert result["geometry_diagnostics"]["sample_times_seconds"] == [0,.02,.04]
    assert result["parser_error"] and not result["window_complete"]
    assert result["execution_status"] == "wall_budget_exhausted"
    assert result["target_contact"]["status"] == "WITNESSED_IN_OBSERVED_PREFIX"
    assert not result["formal_msc_accepted"]


def test_completed_geometry_does_not_turn_unobserved_contacts_into_zero(tmp_path, monkeypatch):
    root, plan = synthetic_recorded_attempt(tmp_path, monkeypatch, "missing_contact")
    result = analyze_case(root, plan, plan["cases"][0])
    assert result["window_complete"]
    assert result["target_contact"]["status"] == "UNAVAILABLE_INCOMPLETE_WINDOW"
    assert result["target_contact"]["missing_planned_times_seconds"] == [.02,.04]
    assert all(pair["missing_planned_times_seconds"] for pair in result["pair_coverage"])


@pytest.mark.parametrize("corruption", ["changed", "extra", "redirect", "plan", "false_success"])
def test_calibration_audit_rejects_corrupted_evidence(tmp_path, monkeypatch, corruption):
    root, plan = synthetic_recorded_attempt(tmp_path, monkeypatch, "complete")
    path = root/"normal_on"
    audited_execution(path, plan, plan["cases"][0])
    if corruption == "changed": (path/"stdout.txt").write_text("changed")
    if corruption == "extra": (path/"unmanifested.txt").write_text("extra")
    if corruption == "redirect":
        (path/"stdout.txt").rename(path/"moved.txt")
        (path/"stdout.txt").symlink_to(path/"moved.txt")
    if corruption == "plan": plan["cases"][0]["steps"] += 1
    if corruption == "false_success":
        record = load(path/"execution.json")
        record["returncode"] = 9
        (path/"execution.json").write_text(json.dumps(record))
    with pytest.raises(ValueError): audited_execution(path, plan, plan["cases"][0])


def test_actual_msc_contact_calibration_evidence():
    selected = os.environ.get("CBA_CONTACT_CALIBRATION_ROOT")
    if not selected:
        pytest.skip("requires explicit real four-case MSC native experiment artifacts")
    result = report(Path(selected))
    assert result["attempt_reservation_count"] == result["planned_case_count"] == 4
    assert not result["formal_msc_accepted"] and result["empirical_false_positive_rate"] is None
    cases = {c["case_id"]:c for c in result["cases"]}
    assert all(c["execution_status"] not in ("NOT_RUN", "UNFINISHED", "AUDIT_ERROR") for c in cases.values())
    normal = cases["normal_on"]
    assert normal["target_contact"]["positive_sample_count"] > 0
    assert normal["geometry_diagnostics"]["objects"]["shell:0"]["maximum_vertex_displacement_from_reference_m"] == 0
    assert all(v["status"] == "LABEL_MATCH_IN_OBSERVED_FRAMES" for v in result["boundary_label_validation"])
    assert result["observation_on_off_comparison"]["common_export_comparison"]["status"] == "IDENTICAL_COMMON_EXPORTS"
    if normal["execution_status"] != "completed":
        assert not normal["window_complete"]
        assert normal["target_contact"]["missing_planned_times_seconds"]
    replay = normal["replay_counterexamples"]
    assert replay["new_solver_executions"] == 0
    assert replay["results"]["remove_middle_frame"]["status"] == "UNAVAILABLE"


@pytest.mark.parametrize("different", [False, True])
def test_common_export_comparison_never_upgrades_partial_control(tmp_path, different):
    cases = []
    for name in ("normal_on", "normal_off"):
        path = tmp_path/name
        path.mkdir()
        immutable_json(path/"execution.json", {"artifacts": {"native/shell0.obj": "fixture_hash_1",
                       "native/vol0.obj": "fixture_hash_2" if different and name == "normal_off" else "fixture_hash_1"}})
        cases.append({"case_id": name, "execution_succeeded": False, "raw_execution_sha256": file_digest(path/"execution.json"),
                      "geometry_diagnostics": {"sample_times_seconds": [0.]}})
    result = observation_control(tmp_path, cases)
    assert result["status"] == "UNAVAILABLE"
    prefix = result["common_export_comparison"]
    assert prefix["status"] == ("DIFFERENT_OR_INCOMPLETE_EXPORT" if different else "IDENTICAL_COMMON_EXPORTS")
    assert prefix["on_observed_times_for_paired_exports_seconds"] == [0.]
    assert prefix["compared_file_count"] == 2
