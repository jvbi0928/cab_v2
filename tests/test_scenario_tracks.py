"""Prospective plan and pure-shell controls; not formal experiment results."""
import copy
import csv
import os
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_observations import native_fixture
from clothbenchagent.contracts.scene_package import digest, file_digest, instantiate_task, validate_scene_package
from clothbenchagent.cipc_shell_driver import validate_config
from clothbenchagent.asset_briefing import mesh_briefing
from clothbenchagent.evaluation.scenario_tracks import build_plan, validate_split, write_plan
from clothbenchagent.native_cipc import snapshot_rows
from tools.run_cipc_gallery_pilot import material, s01_protocol


def config_fixture(tmp_path):
    path = tmp_path/"cloth.obj"
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n")
    config = material()
    config.update(schema="cipc-world-shell-regions-v1", objects=[{"object_id": "cloth", "path": str(path),
        "sha256": file_digest(path), "representation": "cloth", "mode": "dynamic_constraint",
        "constraint_box": {"minimum": [0,0,0], "maximum": [0,1,1], "coordinate_space": "native_normalized_component_bounds"}}])
    return config


@pytest.mark.parametrize("mode", ["static", "free_dynamics", "dynamic_constraint"])
def test_no_fake_volume_required_for_pure_shell(tmp_path, mode):
    config = config_fixture(tmp_path)
    config["objects"][0]["mode"] = mode
    if mode != "dynamic_constraint": config["objects"][0]["constraint_box"] = None
    validate_config(config)


def test_public_briefing_measures_asset_not_private_expected_geometry(tmp_path):
    config = config_fixture(tmp_path)
    obj = config['objects'][0]
    report = mesh_briefing(Path(obj['path']), obj['sha256'], 'obj-tri-v1', 'm', 'world')
    assert report['vertex_count'] == 3 and report['triangle_count'] == 1
    assert report['bounds'] == {'min': [0., 0., 0.], 'max': [1., 0., 1.]}
    assert report['coordinate_extrema'][0]['vertex_ids'] == [0, 2]
    assert 'vertices' not in report and 'faces' not in report and 'PASS' not in report.values()
    with pytest.raises(ValueError): mesh_briefing(Path(obj['path']), 'stale', 'obj-tri-v1', 'm', 'world')
    with pytest.raises(ValueError): mesh_briefing(Path(obj['path']), obj['sha256'], 'obj-tri-v1', 'cm', 'world')
    with pytest.raises(ValueError): mesh_briefing(Path(obj['path']), obj['sha256'], 'obj-tri-v1', 'm', 'local')


def test_public_briefing_withholds_large_extreme_vertex_arrays(tmp_path):
    path = tmp_path/'large.obj'
    path.write_text(''.join('v {} 0 {}\n'.format(i, j) for j in range(2) for i in range(40)) +
        ''.join('f {} {} {}\nf {} {} {}\n'.format(i+1, i+41, i+2, i+2, i+41, i+42) for i in range(39)))
    report = mesh_briefing(path, file_digest(path), 'obj-tri-v1', 'm', 'world')
    y_min = next(r for r in report['coordinate_extrema'] if r['axis'] == 'y' and r['side'] == 'min')
    assert y_min['vertex_count'] == 80 and y_min['vertex_ids'] is None
    assert y_min['vertex_ids_sha256'] == digest(list(range(80)))


@pytest.mark.parametrize("fault", ["duplicate", "mode", "volume", "space", "box", "extra", "hash", "symlink", "dt", "density", "nu", "nan", "bool"])
def test_shell_bridge_rejects_unsupported_or_ambiguous_configs(tmp_path, fault):
    config = config_fixture(tmp_path)
    obj = config["objects"][0]
    if fault == "duplicate": config["objects"].append(copy.deepcopy(obj))
    if fault == "mode": obj["mode"] = "prescribed"
    if fault == "volume": obj["representation"] = "deformable"
    if fault == "space": obj["constraint_box"]["coordinate_space"] = "world"
    if fault == "box": obj["constraint_box"]["maximum"][0] = -1
    if fault == "extra": config["sphere_material"] = {}
    if fault == "hash": obj["sha256"] = "old"
    if fault == "symlink":
        (tmp_path/"link.obj").symlink_to(obj["path"])
        obj["path"] = str(tmp_path/"link.obj")
    if fault == "dt": config["dt"] = 0
    if fault == "density": config["cloth"]["density"] = -1
    if fault == "nu": config["cloth"]["poisson_ratio"] = 1
    if fault == "nan": config["gravity"][0] = float("nan")
    if fault == "bool": config["dt"] = True
    with pytest.raises(ValueError): validate_config(config)


def test_s01_declares_partial_fixed_cloth_and_pre_run_geometry():
    request, package, intent = s01_protocol("synthetic-contract-control")
    assert validate_scene_package(package)["definition_valid"]
    assert not validate_scene_package(package)["execution_ready"]
    assert set(package["roles"]) == {"cloth"}
    assert package["roles"]["cloth"]["mode"] == "dynamic_constraint"
    refs = next(c for c in package["checks"] if c["check_id"] == "loaded_geometry")["parameters"]["references"]
    assert len(refs[0]["vertices"]) == 441 and len(refs[0]["faces"]) == 800 and refs[0]["tets"] == []
    selected = next(c for c in package["checks"] if c["check_id"] == "loaded_fixed_edge")["parameters"]["vertex_ids"]
    assert selected == list(range(0,441,21))
    assert all(refs[0]["vertices"][i][0] == -.5 for i in selected)
    assert intent["request_digest"] == digest(request)
    package["definition_status"] = "confirmed"
    instance = instantiate_task({"package": package, "package_digest": digest(package),
        "confirmation": {"author": "synthetic test", "confirmed_at": "2026-10-08", "package_digest": digest(package)}})
    assert instance["budgets"]["max_repair_attempts"] == 3
    assert instance["phases"]["formal"]["end"] == .6


def test_native_finite_measurement_requires_all_fields_not_cached_flags():
    raw, components, settings = native_fixture()
    rows = snapshot_rows(raw, components, 0, settings, "bbox_center")
    finite = [r for r in rows if r["kind"] == "numerical_state"]
    assert len(finite) == 3 and all(r["value"]["finite"] is True for r in finite)
    del raw["nodes"][0]["body_force"]
    rows = snapshot_rows(raw, components, 0, settings, "bbox_center")
    assert not any(r["kind"] == "numerical_state" and r["subjects"] == ["shell:0"] for r in rows)


@pytest.mark.parametrize("field", ["position", "velocity", "body_force", "mass"])
def test_native_nonfinite_state_is_not_silently_passed(field):
    raw, components, settings = native_fixture()
    if field == "mass": raw["nodes"][0][field] = float("inf")
    else: raw["nodes"][0][field][0] = float("inf")
    with pytest.raises(ValueError): snapshot_rows(raw, components, 0, settings, "bbox_center")


@pytest.mark.parametrize("fault", ["source_overlap", "family_overlap", "missing_source", "duplicate", "empty"])
def test_split_freeze_rejects_leakage_and_placeholder_groups(fault):
    rows = [{"candidate_id": "S01", "family_id": "f1", "source_group_id": "a1", "split": "development"},
            {"candidate_id": "S05", "family_id": "f2", "source_group_id": "a2", "split": "confirmatory"}]
    if fault == "source_overlap": rows[1]["source_group_id"] = "a1"
    if fault == "family_overlap": rows[1]["family_id"] = "f1"
    if fault == "missing_source": rows[1]["source_group_id"] = None
    if fault == "duplicate": rows.append(copy.deepcopy(rows[0]))
    if fault == "empty": rows = []
    with pytest.raises(ValueError): validate_split(rows)


def test_split_accepts_distinct_reviewed_groups():
    assert validate_split([{"candidate_id": "S01", "family_id": "f", "source_group_id": "a", "split": "development"}])


def test_three_track_plan_preserves_drafts_and_holdout_gates(tmp_path, monkeypatch):
    import clothbenchagent.evaluation.scenario_tracks as module
    monkeypatch.setattr(module, "inspect_cipc", lambda *args: {"synthetic": True})
    path = tmp_path/"candidates.csv"
    fields = ["candidate_id", "proposed_family", "name", "natural_language_template", "required_capabilities", "must_resolve_before_run", "status"]
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
        families = ["约束悬垂", "曲面接触", "边缘驱动", "摩擦运动", "多层交互", "服装应用"]
        for i in range(24):
            writer.writerow(dict(zip(fields, ["S{:02d}".format(i+1), families[i//4], "synthetic", "synthetic prompt", "test", "parameters", "DRAFT_NOT_REGISTERED"])))
    decision = tmp_path/"decision.md"; decision.write_text("synthetic approved direction\n")
    plan = build_plan(path, decision, tmp_path, tmp_path)
    assert len(plan["candidates"]) == 24 and not plan["formal_ready"]
    assert all(not r["execution_ready"] and r["source_group_id"] is None for r in plan["candidates"])
    assert all(r["gallery_generation_gate"] == "WAIT_FOR_COMPONENT_FREEZE" for r in plan["candidates"] if r["split_proposal"] != "development")
    result = write_plan(plan, tmp_path/"out")
    assert result["tracks"] == {"gallery": 24, "framework_ablation": 5, "solver_benchmark": 4}
    with pytest.raises(ValueError): write_plan(plan, tmp_path/"out")
    plan["formal_ready"] = True
    with pytest.raises(ValueError): write_plan(plan, tmp_path/"changed")
