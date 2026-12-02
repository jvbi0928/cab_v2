"""Audit ALL predeclared MSC development attempts, including incomplete ones.

Native snapshots are independently decoded; stored derived 'observations' are
not trusted. Partial runs retain valid prefix measurements without becoming a
successful run. No acceleration/strain cutoff is learned from this one scene.
"""
import argparse
import copy
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined, load
from clothbenchagent.scene_verifier.observations import _cipc_frames
from clothbenchagent.scene_verifier.cloth_quality import edge_deformation, temporal_motion
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable, _require_coverage
from clothbenchagent.scene_verifier.quality_stream import StreamingClothQuality
from clothbenchagent.scene_verifier.volume_quality import TetrahedralQuality
from clothbenchagent.scene_verifier.versioning import checker_code_digest
from tools.audit_cipc_observation_probe import check


REPRESENTATIONS = {"shell:"+str(i): "cloth" for i in range(6)}
REPRESENTATIONS["volume:0"] = "deformable"
MAPPING = {"roles": {"base": {"object_ids": ["shell:0"]}, "layers": {"object_ids": ["shell:"+str(i) for i in range(1,6)]},
                     "body": {"object_ids": ["volume:0"]}}}


def planned_times(dt, steps):
    # Match the integrator's accumulated double clock, not rounded filenames.
    times = [0.]
    for unused in range(steps):
        times.append(times[-1] + dt)
    return times


def audited_execution(path, plan, case):
    record = load(path/"execution.json")
    if record["plan_digest"] != digest(plan) or record["case_id"] != case["case_id"]:
        raise ValueError("execution belongs to a different plan/case")
    reasons = {"completed", "child_failed", "wall_budget_exhausted", "output_budget_exhausted", "supervisor_exception"}
    if (record["termination_reason"] not in reasons or
            record["timed_out"] != (record["termination_reason"] == "wall_budget_exhausted") or
            (record["termination_reason"] == "completed" and record["returncode"] != 0) or
            record["execution_succeeded"] != (record["termination_reason"] == "completed" and not record["input_changes_during_run"])):
        raise ValueError("inconsistent execution outcome")
    required = {"attempt.json", "config.json", "stdout.txt", "stderr.txt"}
    if not required.issubset(record["artifacts"]):
        raise ValueError("missing execution artifacts")
    for relative, expected in record["artifacts"].items():
        if file_digest(confined(path, relative)) != expected:
            raise ValueError("raw output changed: " + relative)
    actual_files = {p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file() and p != path/"execution.json"}
    if actual_files != set(record["artifacts"]):
        raise ValueError("unmanifested or missing execution artifact")
    if digest(load(path/"config.json")) != plan["config_digest"]:
        raise ValueError("configuration differs from predeclared plan")
    attempt = load(path/"attempt.json")
    if attempt["plan_digest"] != digest(plan) or attempt["case"] != case:
        raise ValueError("attempt differs from case allocation")
    if record["binary_sha256"] != plan["input_sha256"][plan["binary"]] or record["input_changes_during_run"]:
        raise ValueError("native inputs changed")
    if (path/"child_result.json").exists():
        if "child_result.json" not in record["artifacts"]:
            raise ValueError("unmanifested child result")
        if load(path/"child_result.json")["binary_sha256"] != record["binary_sha256"]:
            raise ValueError("executed binary differs from plan")
    return record


def replay_counterexamples(frames):
    """Explicit derived-data interventions; no extra solver executions."""
    if len(frames) < 5:
        return {"status": "UNAVAILABLE", "reason": "five audited native frames required"}
    positions = [next(r for r in f if r["kind"] == "vertex_positions" and r["subjects"] == ["shell:5"]) for f in frames]
    tops = [next(r for r in f if r["kind"] == "mesh_topology" and r["subjects"] == ["shell:5"]) for f in frames]
    phase = {"start": positions[0]["time"], "end": positions[-1]["time"], "time_tolerance": 0.,
             "max_sample_gap": max(b["time"]-a["time"] for a,b in zip(positions,positions[1:]))}
    original = temporal_motion(positions)
    results = {}
    try:
        _require_coverage(positions[:2]+positions[3:], phase)
        results["remove_middle_frame"] = {"status": "UNEXPECTED_MEASURED"}
    except EvidenceUnavailable as exc:
        results["remove_middle_frame"] = {"status": "UNAVAILABLE", "evidence_gap": exc.code}
    changed = copy.deepcopy(tops)
    # Drop a triangle: known topology corruption, not a claim of solver remeshing.
    changed[2]["value"]["faces"].pop()
    try:
        edge_deformation(positions, changed)
        results["change_connectivity"] = {"status": "UNEXPECTED_MEASURED"}
    except EvidenceUnavailable as exc:
        results["change_connectivity"] = {"status": "UNAVAILABLE", "evidence_gap": exc.code}
    changed = copy.deepcopy(positions)
    vertex = min(changed[2]["value"], key=int)
    changed[2]["value"][vertex][0] += 1.
    measured = temporal_motion(changed)
    results["single_vertex_1m_jump"] = {"status": "MEASURED", "vertex_id": vertex, "axis": "x", "offset_m": 1.,
        "original_maximum_acceleration_m_s2": original["maximum_acceleration_m_s2"],
        "injected_maximum_acceleration_m_s2": measured["maximum_acceleration_m_s2"],
        "injected_maximum_relative_edge_strain": edge_deformation(changed, tops)["maximum_absolute_relative_edge_strain"],
        "hard_failure_issued": False, "interpretation": "known coordinate corruption increases diagnostics, not evidence for a universal instability cutoff"}
    return {"status": "REPLAY_ONLY", "new_solver_executions": 0, "source_times_seconds": [r["time"] for r in positions],
            "source_frame_digests": [digest(f) for f in frames], "results": results}


def analyze_case(root, plan, case):
    path = root/case["case_id"]
    result = {"case_id": case["case_id"], "label": case["label"], "formal_msc_accepted": False}
    if not (path/"execution.json").exists():
        return dict(result, execution_status="UNFINISHED" if path.exists() else "NOT_RUN", window_complete=False)
    execution = audited_execution(path, plan, case)
    result.update(execution_status=execution["termination_reason"], execution_succeeded=execution["execution_succeeded"],
                  wall_seconds=execution["seconds"], raw_execution_sha256=file_digest(path/"execution.json"),
                  output_bytes=execution["output_bytes_before_execution_record"])
    expected = planned_times(plan["config"]["dt"], case["steps"])
    child = load(path/"child_result.json") if "child_result.json" in execution["artifacts"] else None
    result["child_completed_planned_window"] = bool(child and child["actual_time"] == expected[-1] and
        len(child["step_seconds"]) == case["steps"] and not child["termination_flag"])
    if case["observe"] == "off":
        return dict(result, window_complete=result["child_completed_planned_window"], diagnostic_status="NOT_REQUESTED_observation_control")
    relative = "observations/observations.jsonl"
    if relative not in execution["artifacts"]:
        return dict(result, window_complete=False, diagnostic_status="UNAVAILABLE", reason="no native snapshots")
    stream = StreamingClothQuality(REPRESENTATIONS)
    checks, contact_samples, replay_frames, parse_error = [], [], [], None
    volume = TetrahedralQuality()
    volume_error = None
    volume_error_status = None
    volume_evidence_gap = None
    try:
        frames = _cipc_frames(confined(path, relative), {"run_id": case["case_id"], "expected_subjects": list(REPRESENTATIONS)})
        for raw_frame, ref in frames:
            clock = raw_frame[0]["time"]
            frame = [dict(row, observation_id="{}:{}:{}".format(case["case_id"], ref, index)) for index, row in enumerate(raw_frame)]
            if len(stream.times) >= len(expected) or clock != expected[len(stream.times)]:
                raise ValueError("snapshot times differ from planned integrator steps")
            stream.append(frame)
            if volume_error is None:
                try:
                    position = next(r for r in frame if r["kind"] == "vertex_positions" and r["subjects"] == ["volume:0"])
                    topology = next(r for r in frame if r["kind"] == "mesh_topology" and r["subjects"] == ["volume:0"])
                    volume.append(position, topology)
                except EvidenceUnavailable as exc:
                    volume_error, volume_error_status, volume_evidence_gap = str(exc), "UNAVAILABLE", exc.code
                except (ValueError, KeyError, TypeError, OverflowError, StopIteration) as exc:
                    volume_error = type(exc).__name__+": "+str(exc)
                    volume_error_status = "ERROR"
            if len(replay_frames) < 5:
                replay_frames.append(frame)
            contacts = [r for r in frame if r["kind"] == "contact"]
            contact_samples.append({"time": clock, "pairs": [{"subjects": r["subjects"], "value": r["value"]} for r in contacts]})
            subset = {"observations": frame}
            checks.append({"time": clock, "base_fixed": check(subset, MAPPING, "boundary.component_selection", ["base"],
                          {"selection": "all", "constraint_type": "dirichlet"}, clock, clock)["status"],
                          "free_unpinned": check(subset, MAPPING, "boundary.component_selection", ["layers", "body"],
                          {"selection": "none", "constraint_type": "dirichlet"}, clock, clock)["status"]})
    except (ValueError, KeyError, TypeError, IndexError, OverflowError, EvidenceUnavailable) as exc:
        parse_error = type(exc).__name__ + ": " + str(exc)
    complete = stream.times == expected and parse_error is None and result["child_completed_planned_window"] and execution["execution_succeeded"]
    target = plan["analysis"]["target_pair"]
    target_rows = [(sample["time"], pair["value"]) for sample in contact_samples for pair in sample["pairs"] if pair["subjects"] == target]
    positives = [t for t,v in target_rows if v > plan["analysis"]["positive_threshold"]]
    missing_target_times = [t for t in expected[1:] if t not in {t for t,v in target_rows}]
    all_pairs = [(a,b) for index,a in enumerate(sorted(REPRESENTATIONS)) for b in sorted(REPRESENTATIONS)[index+1:]]
    pair_coverage = []
    for pair in all_pairs:
        observed_times = [s["time"] for s in contact_samples if any(tuple(p["subjects"]) == pair for p in s["pairs"])]
        pair_coverage.append({"subjects": list(pair), "observed_sample_count": len(observed_times),
                              "missing_planned_times_seconds": [t for t in expected[1:] if t not in observed_times]})
    result.update(window_complete=complete, planned_times_seconds=expected, geometry_diagnostics=stream.report(),
                  diagnostic_status="MEASURED_PLANNED_WINDOW" if complete else "INCOMPLETE_PREFIX_ONLY",
                  parser_error=parse_error, raw_native_sha256=execution["artifacts"][relative], boundary_checks=checks,
                  contact_samples=contact_samples, pair_coverage=pair_coverage,
                  target_contact={"subjects": target, "metric": plan["analysis"]["contact_metric"],
                                  "status": "WITNESSED_IN_OBSERVED_PREFIX" if positives else "NOT_WITNESSED_COMPLETE_WINDOW" if complete and not missing_target_times else "UNAVAILABLE_INCOMPLETE_WINDOW",
                                  "first_positive_time_seconds": min(positives) if positives else None,
                                  "positive_sample_count": len(positives), "observed_sample_count": len(target_rows), "missing_planned_times_seconds": missing_target_times,
                                  "expected_sample_count_excluding_unobservable_initial_state": case["steps"]},
                  replay_counterexamples=replay_counterexamples(replay_frames))
    volume_complete = complete and volume_error is None and len(volume.samples) == len(expected)
    result["volume_diagnostics"] = {"status": volume_error_status if volume_error else "MEASURED_PLANNED_WINDOW" if volume_complete else "MEASURED_OBSERVED_PREFIX" if volume.samples else "UNAVAILABLE",
                                    "reason": volume_error, "evidence_gap": volume_evidence_gap, "planned_coverage_complete":volume_complete,
                                    "values": volume.report() if volume.samples else None,
                                    "analysis_selection": "supplemental development diagnostic, not a frozen MSC acceptance check",
                                    "affects_acceptance": False}
    # Comparison of observed contact and non-contact motion is descriptive.
    # Do not label either group as independently validated physical ground truth.
    contact_by_time = {s["time"]: any(p["value"] > 0 for p in s["pairs"]) for s in contact_samples if s["pairs"]}
    groups = {"contact_in_three_frame_stencil": [], "no_contact_in_three_frame_stencil": [], "contact_evidence_incomplete": []}
    for values in result["geometry_diagnostics"]["objects"].values():
        for sample in values["motion_samples"]:
            index = stream.times.index(sample["time_seconds"])
            values_at_times = [contact_by_time.get(t) for t in stream.times[index-1:index+2]]
            group = "contact_in_three_frame_stencil" if any(v is True for v in values_at_times) else "contact_evidence_incomplete" if None in values_at_times else "no_contact_in_three_frame_stencil"
            groups[group].append(sample["max_acceleration_m_s2"])
    result["contact_motion_description"] = {k: {"object_stencil_count": len(v), "maximum_acceleration_m_s2": max(v) if v else None} for k,v in groups.items()}
    return result


def observation_control(root, cases):
    a, b = (next(r for r in cases if r["case_id"] == k) for k in ("normal_on", "normal_off"))
    prefix = {"status": "UNAVAILABLE"}
    if all(r.get("raw_execution_sha256") for r in (a,b)):
        records = [load(root/k/"execution.json") for k in ("normal_on", "normal_off")]
        inventories = [{name for name in r["artifacts"] if re.fullmatch(r"native/(shell|vol)[0-9]+\.obj", name)} for r in records]
        common = sorted(inventories[0] & inventories[1])
        differences = [name for name in common if records[0]["artifacts"][name] != records[1]["artifacts"][name]]
        frame_ids = sorted({int(re.search(r"([0-9]+)\.obj$", name).group(1)) for name in common})
        paired_frames = [i for i in frame_ids if all("native/{}{}.obj".format(prefix, i) in common for prefix in ("shell", "vol"))]
        observed_times = a.get("geometry_diagnostics", {}).get("sample_times_seconds", [])
        paired_times = [observed_times[i] for i in paired_frames if i < len(observed_times)]
        prefix = {"status": "IDENTICAL_COMMON_EXPORTS" if common and not differences else "DIFFERENT_OR_INCOMPLETE_EXPORT" if differences else "UNAVAILABLE",
                  "compared_file_count": len(common), "compared_files": common, "different_files": differences,
                  "common_shell_and_volume_frame_indices": paired_frames, "on_observed_times_for_paired_exports_seconds": paired_times,
                  "on_only_files": sorted(inventories[0]-inventories[1]), "off_only_files": sorted(inventories[1]-inventories[0]),
                  "interpretation": "hash equality of common native geometry exports only; not a complete window or final native-state comparison"}
    if not all(r.get("execution_succeeded") and r.get("child_completed_planned_window") for r in (a,b)):
        return {"status": "UNAVAILABLE", "reason": "both native controls must complete the same planned horizon", "common_export_comparison": prefix}
    left, right = root/"normal_on", root/"normal_off"
    on, off = load(left/"final_snapshot.json"), load(right/"final_snapshot.json")
    state = {key: on[key] == off.get(key) for key in on if key != "step"}
    same_state_fields = set(on)-{"step"} == set(off)-{"step"}
    # Off mode intentionally has no recorded Newton-step telemetry. Compare
    # actual node attributes, DBCs, material, topology and all exported geometry.
    left_files = {p.name for p in (left/"native").iterdir() if p.suffix in (".obj", ".vtk")}
    right_files = {p.name for p in (right/"native").iterdir() if p.suffix in (".obj", ".vtk")}
    same_files = left_files == right_files and bool(left_files)
    different = sorted(name for name in left_files & right_files if file_digest(left/"native"/name) != file_digest(right/"native"/name))
    return {"status": "IDENTICAL_STORED_STATE_AND_EXPORTS" if same_state_fields and all(state.values()) and same_files and not different else "DIFFERENT",
            "state_fields_equal": state, "same_state_field_inventory": same_state_fields,
            "same_geometry_file_inventory": same_files, "compared_file_count": len(left_files & right_files),
            "different_geometry_files": different, "common_export_comparison": prefix,
            "interpretation": "one deterministic same-binary pair, not a statistical overhead or all-solver guarantee"}


def audited_history(plan, seen=None):
    """Keep prior failed attempts in a separate cumulative execution account."""
    seen = set() if seen is None else set(seen)
    if digest(plan) in seen or len(seen) >= 16:
        raise ValueError("cyclic or excessive continuation lineage")
    seen.add(digest(plan))
    link = plan.get("continuation")
    if link is None:
        return []
    if link["restart_mode"] != "from_initial_state_not_checkpoint" or link["earlier_attempts_remain_in_history"] is not True:
        raise ValueError("undeclared restart/history policy")
    path = Path(link["plan_path"])
    if file_digest(path) != link["plan_sha256"]:
        raise ValueError("earlier plan changed")
    earlier = load(path)
    if digest(earlier) != link["plan_digest"] or earlier["config_digest"] != plan["config_digest"]:
        raise ValueError("earlier plan/configuration identity mismatch")
    physics_inputs = [plan["binary"], str(ROOT/"tools/run_cipc_observation_probe.py"), str(ROOT/"clothbenchagent/native_cipc.py")]
    physics_inputs += list(plan["config"]["assets"].values())
    if any(earlier["input_sha256"].get(p) != plan["input_sha256"].get(p) for p in physics_inputs):
        raise ValueError("same-configuration continuation changed physical driver/assets/binary")
    expected = {str(path.parent/c["case_id"]/"execution.json") for c in earlier["cases"]}
    if expected != set(link["execution_records_sha256"]):
        raise ValueError("earlier case omitted from history")
    records = audited_history(earlier, seen)
    for case in earlier["cases"]:
        record_path = path.parent/case["case_id"]/"execution.json"
        if file_digest(record_path) != link["execution_records_sha256"][str(record_path)]:
            raise ValueError("earlier execution record changed")
        record = audited_execution(record_path.parent, earlier, case)
        records.append({"plan_digest":digest(earlier), "case_id":case["case_id"], "execution_record":str(record_path),
                        "sha256":file_digest(record_path), "returncode":record["returncode"], "termination_reason":record["termination_reason"],
                        "seconds":record["seconds"], "execution_succeeded":record["execution_succeeded"]})
    return records


def report(root):
    root = Path(root).resolve()
    plan = load(root/"plan.json")
    cases = []
    for case in plan["cases"]:
        try:
            cases.append(analyze_case(root, plan, case))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            cases.append({"case_id": case["case_id"], "label": case["label"], "execution_status": "AUDIT_ERROR", "window_complete": False,
                          "error": type(exc).__name__+": "+str(exc)})
    result = {"scope": plan["scope"], "plan_digest": digest(plan), "plan_sha256": file_digest(root/"plan.json"),
              "checker_code_digest": checker_code_digest(),
              "analysis_code_sha256": {str(p.relative_to(ROOT)): file_digest(p) for p in (Path(__file__).resolve(), ROOT/"clothbenchagent/scene_verifier/quality_stream.py")},
              "cases": cases, "planned_case_count": len(plan["cases"]),
              "attempt_reservation_count": sum((root/c["case_id"]/"attempt.json").exists() for c in plan["cases"]),
              "successful_execution_count": sum(c.get("execution_succeeded", False) for c in cases),
              "complete_window_count": sum(c.get("window_complete", False) for c in cases),
              "formal_msc_accepted": False, "empirical_false_positive_rate": None,
              "false_positive_rate_unavailable_reason": "no independent ground-truth trajectory labels or held-out scene set; diagnostic reports do not issue physics failures",
              "thresholds_promoted_to_acceptance": [], "material_or_solver_parameters_retuned": False}
    result["observation_on_off_comparison"] = observation_control(root, cases)
    # Known injected boundary errors have independent labels. These labels
    # certify neither the physical trajectory nor a general false-alarm rate.
    expected = {"normal_on": ("PASS", "PASS"), "injected_all_fixed": ("PASS", "FAIL"),
                "injected_base_unfixed": ("FAIL", "PASS")}
    validation = []
    for case in cases:
        if case["case_id"] not in expected:
            continue
        observed = case.get("boundary_checks", [])
        target = expected[case["case_id"]]
        validation.append({"case_id": case["case_id"], "expected_base_fixed": target[0], "expected_free_unpinned": target[1],
                           "observed_frame_count": len(observed),
                           "status": "LABEL_MATCH_IN_OBSERVED_FRAMES" if observed and all((v["base_fixed"], v["free_unpinned"]) == target for v in observed) else "LABEL_MISMATCH" if observed else "UNAVAILABLE",
                           "dynamic_execution_status": case["execution_status"]})
    result["boundary_label_validation"] = validation
    try:
        previous = audited_history(plan)
        result["execution_history"] = {"status":"AUDITED", "prior_attempt_count":len(previous), "prior_executions":previous,
            "current_plan_attempt_count":result["attempt_reservation_count"],
            "cumulative_attempt_count":len(previous)+result["attempt_reservation_count"],
            "cumulative_successful_exit_count":sum(r["execution_succeeded"] for r in previous)+result["successful_execution_count"],
            "cumulative_wall_seconds":sum(r["seconds"] for r in previous)+sum(c.get("wall_seconds",0.) for c in cases),
            "interpretation":"execution accounting only; correct scene/physical acceptance is separate"}
    except (ValueError, KeyError, TypeError, OSError) as exc:
        result["execution_history"] = {"status":"AUDIT_ERROR", "reason":type(exc).__name__+": "+str(exc),
                                       "cumulative_attempt_count":None}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if Path(args.output).exists():
        raise ValueError("new report path required; preserve earlier reports")
    result = report(args.root)
    immutable_json(args.output, result)
    print("completed planned windows: {}/{}; formal_msc_accepted=False".format(result["complete_window_count"], result["planned_case_count"]))
    return 0 if result["complete_window_count"] == result["planned_case_count"] and result["execution_history"]["status"] == "AUDITED" else 2


if __name__ == "__main__":
    sys.exit(main())
