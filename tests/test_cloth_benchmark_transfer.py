"""Analytic/negative fixtures plus real native replay; not paper reproduction."""
import copy
import json
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, instantiate_task, validate_scene_package
from clothbenchagent.scene_verifier.cloth_quality import temporal_motion, edge_deformation, point_cloud_distances
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from clothbenchagent.scene_verifier.quality_reports import validate_profiles
from clothbenchagent.scene_verifier.checks import evaluate_checks, write_check_reports, build_diagnostic_feedback
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.evaluation_truth.geometry_sequence import compare_geometry_sequences
from tools.compare_geometry_sequences import compare_files
from tests.test_scene_package_pipeline import (tmp_path, package_fixture, registered, mapping_fixture,
                                              observations_fixture)


def rows(times=(0., .25, 1.), acceleration=0., scale=1.):
    output = []
    for t in times:
        vertices = {"0": [0., 2*t+.5*acceleration*t*t, 0.],
                    "1": [scale, 2*t+.5*acceleration*t*t, 0.],
                    "2": [0., 2*t+.5*acceleration*t*t, scale]}
        output.append({"kind": "vertex_positions", "subjects": ["cloth-runtime"], "time": t, "unit": "m", "value": vertices,
                       "component_complete": True, "vertex_identity": "stable_material_vertex_ids", "identity_source_ref": "synthetic-fixed-ids",
                       "source_stage": "probe", "raw_refs": [{"path": "synthetic", "locator": str(t)}]})
    return output


def topology(geometry):
    return [dict(r, kind="mesh_topology",unit="1",value={"complete":True,"faces":[[0,1,2]],"tets":[]}) for r in geometry]


def profile(quantity, stage="probe"):
    return {"metric_id":quantity,"evaluator":"cloth-quality-v1","quantity":quantity,"subjects":["cloth"],
            "stage":stage,"phase_ref":stage,"mandatory":False,"source_refs":["fixture_protocol"]}


def protocol():
    package = package_fixture()
    package["metrics"] = [profile("temporal_motion"),profile("edge_deformation")]
    package["phases"]["probe"]["max_sample_gap"] = 1
    instance = instantiate_task(registered(package))
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance,mapping)
    points = rows()
    bundle["observations"].extend(points+topology(points))
    return instance,mapping,bundle


def test_irregular_constant_velocity_and_vertex_permutation_are_not_jitter():
    original = rows()
    result = temporal_motion(original)
    assert result["maximum_acceleration_m_s2"] == 0
    reordered = copy.deepcopy(original)
    for frame in reordered:
        frame["value"] = {k:frame["value"][k] for k in reversed(list(frame["value"]))}
    assert temporal_motion(reordered) == result


@pytest.mark.parametrize("times", [(0., .1, .2), (0., .13, .4), (0., .1, .25, .5)])
def test_free_fall_has_gravity_not_an_instability_failure(times):
    result = temporal_motion(rows(times,acceleration=-9.81))
    assert result["time_weighted_mean_acceleration_m_s2"] == pytest.approx(9.81)
    assert result["maximum_acceleration_m_s2"] == pytest.approx(9.81)
    assert "status" not in result


def test_temporal_metric_detects_motion_of_noncentral_vertex():
    points = rows()
    points[1]["value"]["1"][0] += .5
    assert temporal_motion(points)["maximum_linear_residual_m"] == pytest.approx(.5)


@pytest.mark.parametrize("corruption", ["empty", "partial", "identity", "membership", "two_frames"])
def test_geometry_insufficiency_not_zero_or_pass(corruption):
    points = rows()
    if corruption == "empty": points[1]["value"] = {}
    elif corruption == "partial": points[1]["component_complete"] = False
    elif corruption == "identity": del points[1]["vertex_identity"]
    elif corruption == "membership": del points[1]["value"]["1"]
    else: points.pop()
    with pytest.raises(EvidenceUnavailable):
        temporal_motion(points)


@pytest.mark.parametrize("bad", [float("nan"),float("inf"),"1",True])
def test_nonfinite_or_nonnumeric_is_error_not_filtered(bad):
    points = rows()
    points[1]["value"]["1"][0] = bad
    with pytest.raises(ValueError): temporal_motion(points)


def test_duplicate_or_reversed_physical_times_rejected():
    with pytest.raises(ValueError): temporal_motion(rows((0,0,1)))
    with pytest.raises(ValueError): temporal_motion(rows((0,1,.5)))


def test_edge_metric_is_rigid_motion_invariant_and_reports_units():
    points = rows()
    assert edge_deformation(points,topology(points))["maximum_absolute_relative_edge_strain"] == 0
    # Rotate all geometry by 90 degrees around y, translate, and change units.
    transformed = copy.deepcopy(points)
    for row in transformed:
        row["unit"] = "cm"
        row["value"] = {k:[100*(v[2]+7),100*v[1],100*(-v[0]+5)] for k,v in row["value"].items()}
    assert edge_deformation(transformed,topology(transformed))["maximum_absolute_relative_edge_strain"] == pytest.approx(0)


def test_unique_edges_and_squared_length_change_not_joules():
    points = rows()
    points[-1]["value"] = {k:[2*v[0],v[1],2*v[2]] for k,v in points[-1]["value"].items()}
    result = edge_deformation(points,topology(points))
    assert result["edge_count"] == 3
    assert result["maximum_absolute_relative_edge_strain"] == pytest.approx(1)
    assert result["maximum_mean_squared_edge_length_change_m2"] == pytest.approx(4/3)
    assert not result["reference_is_constitutive_rest_state"]


def test_remesh_time_mismatch_and_degenerate_reference_are_explicit():
    points = rows()
    meshes = topology(points)
    meshes[1]["time"] = .3
    with pytest.raises(EvidenceUnavailable,match="times"): edge_deformation(points,meshes)
    meshes = topology(points)
    meshes[1]["value"]["tets"] = [[0,1,2,3]]
    with pytest.raises(EvidenceUnavailable,match="volume"): edge_deformation(points,meshes)
    points[0]["value"]["1"] = points[0]["value"]["0"]
    with pytest.raises(ValueError,match="zero reference"): edge_deformation(points,topology(points))


@pytest.mark.parametrize("norm,expected,unit", [("l1",7,"m"),("l2",5,"m"),("squared_l2",25,"m2")])
def test_explicit_point_cloud_norm_direction_and_symmetric_sum(norm,expected,unit):
    values = point_cloud_distances([[0,0,0]],[[3,4,0]],norm)
    assert values["chamfer_source_to_target"] == expected
    assert values["hausdorff_symmetric_max"] == expected
    assert values["chamfer_symmetric_sum"] == 2*expected
    assert values["unit"] == unit


def test_partial_point_cloud_keeps_both_directions_and_outlier():
    result = point_cloud_distances([[0,0,0],[100,0,0]],[[0,0,0]],"l2")
    assert result["chamfer_target_to_source"] == 0
    assert result["chamfer_source_to_target"] == 50
    assert result["hausdorff_source_to_target"] == 100
    assert result == point_cloud_distances([[100,0,0],[0,0,0]],[[0,0,0]],"l2")
    with pytest.raises(EvidenceUnavailable): point_cloud_distances([],[[0,0,0]],"l2")
    with pytest.raises(ValueError): point_cloud_distances([[float("nan"),0,0]],[[0,0,0]],"l2")
    with pytest.raises(ValueError): point_cloud_distances([[1,2]],[[0,0,0]],"l2")


def test_profiles_are_executed_by_real_check_pipeline_and_written(tmp_path):
    instance,mapping,bundle = protocol()
    report = evaluate_checks(instance,bundle,mapping,"probe")
    assert report["summary"]["stage_pass"]
    assert [r["status"] for r in report["quality_diagnostics"]] == ["MEASURED","MEASURED"]
    assert report["quality_diagnostics"][0]["objects"][0]["evidence_refs"]
    write_check_reports(tmp_path,bundle,report)
    assert json.loads((tmp_path/"quality_diagnostics.json").read_text()) == report["quality_diagnostics"]


def test_bad_diagnostic_does_not_grant_repair_or_change_acceptance():
    instance,mapping,bundle = protocol()
    before = evaluate_checks(instance,bundle,mapping,"probe")
    points = next(r for r in bundle["observations"] if r["kind"] == "vertex_positions" and r["time"] == .25)
    points["value"]["1"][0] = 1e6
    after = evaluate_checks(instance,bundle,mapping,"probe")
    assert after["summary"] == before["summary"]
    assert after["quality_diagnostics"][1]["objects"][0]["values"]["maximum_absolute_relative_edge_strain"] > 1e5
    assert build_diagnostic_feedback(after)["issues"] == []
    assert not after["quality_diagnostics"][0]["allows_physics_repair"]


@pytest.mark.parametrize("bad", ["missing_frame","wrong_stage","stale_mapping","parser_error"])
def test_quality_missing_and_stale_evidence_never_measured(bad):
    instance,mapping,bundle = protocol()
    if bad == "missing_frame":
        bundle["observations"] = [r for r in bundle["observations"] if r["kind"] != "vertex_positions" or r["time"] != 1]
    elif bad == "wrong_stage":
        for r in bundle["observations"]: r["source_stage"] = "formal"
    elif bad == "stale_mapping": bundle["mapping_digest"] = "stale"
    else: bundle["errors"] = [{"reason":"corrupt artifact"}]
    report = evaluate_checks(instance,bundle,mapping,"probe")
    assert all(r["status"] == ("ERROR" if bad == "parser_error" else "UNAVAILABLE") for r in report["quality_diagnostics"])


@pytest.mark.parametrize("change", [{"mandatory":True},{"evaluator":"made-up"},{"norm":"guess"},{"subjects":["unknown"]}])
def test_invalid_or_implicitly_gating_profile_rejected(change):
    package = package_fixture()
    package["metrics"] = [dict(profile("temporal_motion"),**change)]
    assert not validate_scene_package(package)["definition_valid"]
    with pytest.raises(ValueError): validate_profiles(package)


def sequence(times):
    return {"schema_version":"point-cloud-sequence-v1","coordinate_frame":"world","length_unit":"m","time_unit":"s",
            "frames":[{"time":t,"points":[[t,0.,0.]]} for t in times]}


def plan(times=(0.,.5,1.),tolerance=0):
    return {"schema_version":"geometry-comparison-v1","times_seconds":list(times),"time_tolerance_seconds":tolerance,
            "norm":"l2","source_refs":["synthetic comparison protocol"]}


def test_reference_comparison_uses_actual_times_not_frame_index():
    result = compare_geometry_sequences(sequence([0,.25,.5,.75,1]),sequence([0,.5,1]),plan())
    assert result["status"] == "MEASURED"
    assert all(s["values"]["chamfer_symmetric_sum"] == 0 for s in result["samples"])
    result = compare_geometry_sequences(sequence([0,.25,.75]),sequence([0,.5,1]),plan())
    assert result["status"] == "UNAVAILABLE" and result["measured_samples"] == 1 and result["planned_samples"] == 3
    assert result["samples"][-1]["values"] is None


def test_empty_frames_kept_in_denominator_and_ties_not_guessed():
    s = sequence([0,.5,1]); s["frames"][1]["points"] = []
    result = compare_geometry_sequences(s,sequence([0,.5,1]),plan())
    assert result["coverage"] == pytest.approx(2/3)
    assert result["samples"][1]["evidence_gap"] == "empty_point_cloud"
    result = compare_geometry_sequences(sequence([0,1]),sequence([.5]),plan([.5],.5))
    assert result["samples"][0]["evidence_gap"] == "ambiguous_time"
    result = compare_geometry_sequences(sequence([0]),sequence([0,.01]),plan([0,.01],.02))
    assert result["samples"][1]["evidence_gap"] == "reused_frame"


def test_reference_unit_conversion_and_pair_time_mismatch():
    s = sequence([0,.5,1]); s["time_unit"]="ms"; s["length_unit"]="cm"
    for frame in s["frames"]:
        frame["time"] *= 1000
        frame["points"][0][0] *= 100
    result = compare_geometry_sequences(s,sequence([0,.5,1]),plan())
    assert all(v["values"]["chamfer_symmetric_sum"] == 0 for v in result["samples"])
    result = compare_geometry_sequences(sequence([.49]),sequence([.51]),plan([.5],.011))
    assert result["samples"][0]["evidence_gap"] == "time_mismatch"


def test_offline_reference_lock_and_output_are_not_overwritten(tmp_path):
    paths = {k:tmp_path/(k+".json") for k in ("system","reference","plan","report")}
    for k in ("system","reference"): paths[k].write_text(json.dumps(sequence([0,.5,1])))
    paths["plan"].write_text(json.dumps(plan()))
    with pytest.raises(ValueError,match="hash"):
        compare_files(paths["system"],paths["reference"],"0"*64,paths["plan"],paths["report"])
    result = compare_files(paths["system"],paths["reference"],file_digest(paths["reference"]),paths["plan"],paths["report"])
    assert result["status"] == "MEASURED" and result["input_files"]["reference"]["sha256"]
    assert len(result["implementation_sha256"]) == 2
    with pytest.raises(ValueError,match="new output"):
        compare_files(paths["system"],paths["reference"],file_digest(paths["reference"]),paths["plan"],paths["report"])


def test_raw_candidate_cannot_self_certify_material_identity(tmp_path):
    instance,mapping,bundle = protocol()
    row = rows()[0]; row["time_unit"] = "s"
    path = tmp_path/"raw.json"; path.write_text(json.dumps([row]))
    manifest = {"instance_digest":instance["instance_digest"],"candidate_digest":mapping["candidate_digest"],
                "combo_id":mapping["combo_id"],"mapping_digest":digest(mapping),"run_id":"fixture","stage":"probe",
                "artifacts":{"raw.json":{"sha256":file_digest(path)}}}
    source = {"path":"raw.json","origin":"runtime_export","adapter_id":"runtime-json-v1","records_key":""}
    extracted = extract_observations(instance,mapping,manifest,tmp_path,[source])
    assert not extracted["errors"]
    assert "vertex_identity" not in extracted["observations"][0]


def test_msc_profiles_are_selected_by_package_without_new_thresholds():
    from tests.test_msc_author_confirmation import msc_draft
    package = msc_draft()
    validate_profiles(package)
    selected = [s for s in package["metrics"] if s.get("evaluator") == "cloth-quality-v1"]
    assert len(selected) == 6 and all(s["mandatory"] is False for s in selected)
    volume = [s for s in selected if s["quantity"] == "tetrahedral_deformation"]
    assert len(volume) == 2 and all(s["subjects"] == ["loading_body"] for s in volume)
    assert package["definition_status"] == "draft"
    assert all("minimum" not in s and "maximum" not in s for s in selected)


def test_real_native_snapshot_can_feed_both_geometry_diagnostics():
    from tools.audit_cipc_observation_probe import extract
    root = os.environ.get("CBA_NATIVE_TEST_ROOT")
    if not root: pytest.skip("requires explicit native evidence directory")
    bundle,mapping = extract(Path(root)/"msc_observe_on",5)
    for oid in ("shell:0","shell:1","shell:5"):
        points = [r for r in bundle["observations"] if r["kind"] == "vertex_positions" and r["subjects"] == [oid]]
        mesh = [r for r in bundle["observations"] if r["kind"] == "mesh_topology" and r["subjects"] == [oid]]
        motion,edges = temporal_motion(points),edge_deformation(points,mesh)
        assert motion["frame_count"] == 3 and edges["edge_count"] > 0
        if oid == "shell:0":
            assert motion["maximum_acceleration_m_s2"] == 0 and edges["maximum_absolute_relative_edge_strain"] == 0
