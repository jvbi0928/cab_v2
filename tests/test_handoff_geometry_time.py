import copy
from pathlib import Path

import numpy as np
import pytest

from clothbenchagent.asset_formats import read_mesh, inspect_mesh, read_motion, remap_region
from clothbenchagent.scene_verifier.predicates import evaluate_predicate
from tests.test_scene_package_pipeline import tmp_path


def _contact_check(predicate, params, version="1.0"):
    return {"check_id": "test", "predicate_id": predicate, "predicate_version": version,
            "subjects": ["a", "b"], "parameters": params}


def _contacts(times, values):
    return [{"kind": "contact", "subjects": ["a0", "b0"], "time": t, "unit": "1", "value": v,
             "metric": "count", "basis": "native_pair_metric"} for t, v in zip(times, values)]


BINDINGS = {key: {"object_ids": [key+"0"]} for key in ("a", "b")}
PHASE = {"start": 0, "end": 10, "time_tolerance": 0, "max_sample_gap": 10}


def test_X12_duration_not_frame_count_and_uncertainty():
    check = _contact_check("interaction.contact_fraction", {"metric": "count", "threshold": 0,
        "minimum_fraction": .5, "scope": "sampled", "interpolation": "previous"}, "1.1")
    rows = _contacts([0, .1, .2, 10], [1, 1, 0, 0])
    status, result, used = evaluate_predicate(check, rows, BINDINGS, {}, PHASE)
    assert status == "FAIL" and result[0]["positive_duration_fraction_bounds"] == [.02, .02]
    old = dict(check, predicate_version="1.0")
    assert evaluate_predicate(old, rows, BINDINGS, {}, PHASE)[0] == "PASS"
    rows = _contacts([0, 10], [0, 0])
    rows[0].update(error_bound=1, error_source_ref="fixture uncertainty")
    assert evaluate_predicate(check, rows, BINDINGS, {}, PHASE)[0] == "UNAVAILABLE"
    with pytest.raises(ValueError, match="interpolation"):
        del check["parameters"]["interpolation"]
        evaluate_predicate(check, rows, BINDINGS, {}, PHASE)


def test_pair_coverage_zero_is_present_but_missing_is_not_zero():
    check = _contact_check("evidence.pair_coverage", {"pairs": [[{"role": "a", "index": 0}, {"role": "b", "index": 0}]], "metric": "count"})
    assert evaluate_predicate(check, _contacts([0, 10], [0, 0]), BINDINGS, {}, PHASE)[0] == "PASS"
    assert evaluate_predicate(check, [], BINDINGS, {}, PHASE)[0] == "UNAVAILABLE"


def test_effective_dofs_detect_missing_extra_and_wrong_target():
    entry = {"role": "a", "index": 0, "vertex_id": 0, "axis": "x", "kind": "position", "target": 1}
    check = _contact_check("boundary.effective_dofs", {"expected": [entry], "allowed": [entry], "unit": "m", "target_tolerance": .01})
    runtime = {k:v for k,v in entry.items() if k not in ("role", "index")}
    rows = [{"kind": "constraint_dofs", "subjects": [oid], "time": t, "unit": "m",
             "value": {"complete": True, "dofs": [copy.deepcopy(runtime)] if oid == "a0" else []}}
            for oid in ("a0", "b0") for t in (0, 10)]
    assert evaluate_predicate(check, rows, BINDINGS, {}, PHASE)[0] == "PASS"
    rows[0]["value"]["dofs"][0]["axis"] = "y"
    status, result, _ = evaluate_predicate(check, rows, BINDINGS, {}, PHASE)
    assert status == "FAIL" and result[0]["missing"] and result[0]["extra"]
    # Known violation is retained even if another object's inventory is absent.
    assert evaluate_predicate(check, rows[:2], BINDINGS, {}, PHASE)[0] == "FAIL"
    rows[0]["value"]["dofs"][0] = dict(runtime, target=2)
    assert evaluate_predicate(check, rows, BINDINGS, {}, PHASE)[1][0]["wrong_target"]
    for invalid_axis in ("", "xy", "xyz", None):
        rows[0]["value"]["dofs"][0] = dict(runtime, axis=invalid_axis)
        with pytest.raises(ValueError, match="DOF identity"):
            evaluate_predicate(check, rows, BINDINGS, {}, PHASE)


def test_X16_open_cloth_valid_but_not_closed_body(tmp_path):
    path = tmp_path / "mesh.obj"
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    mesh = read_mesh(path, "obj-tri-v1")
    assert inspect_mesh(mesh, "shell")["boundary_edges"] == 3
    with pytest.raises(ValueError, match="open"):
        inspect_mesh(mesh, "rigid_surface")
    with pytest.raises(ValueError, match="cell type"):
        inspect_mesh(mesh, "tet")


def test_X15_gmsh_explicit_node_ids_not_row_numbers(tmp_path):
    path = tmp_path / "mesh.msh"
    path.write_text("$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$Nodes\n4\n10 0 0 0\n20 1 0 0\n40 0 1 0\n90 0 0 1\n$EndNodes\n$Elements\n1\n1 4 0 10 20 40 90\n$EndElements\n")
    mesh = read_mesh(path, "gmsh-2-ascii-tet4-v1")
    assert mesh["tets"] == [[0, 1, 2, 3]]
    assert inspect_mesh(mesh, "tet")["volume"] == pytest.approx(1/6)
    mesh["tets"][0] = [1, 0, 2, 3]
    with pytest.raises(ValueError, match="inverted"):
        inspect_mesh(mesh, "tet")
    path.write_text(path.read_text().replace("1 4 0", "1 11 0"))
    with pytest.raises(ValueError, match="high-order"):
        read_mesh(path, "gmsh-2-ascii-tet4-v1")


def test_real_canonical_assets_are_reread_not_declared():
    root = Path(__file__).resolve().parents[1]/"clothbenchagent/assets/canonical"
    assert inspect_mesh(read_mesh(root/"square21.obj", "obj-tri-v1"), "shell")["vertex_count"] == 441
    result = inspect_mesh(read_mesh(root/"sphere1K.vtk", "vtk-legacy-ascii-tet4-v1"), "tet")
    assert result["vertex_count"] == 1760 and result["tet_count"] == 6851 and result["boundary_edges"] == 0


def test_GEN_T11_region_requires_bijective_current_mesh_mapping():
    region = {"asset_sha256": "old", "indices": [0, 2]}
    assert remap_region(region, "old", "new", [2, 0, 1])["indices"] == [1, 2]
    with pytest.raises(ValueError):
        remap_region(region, "old", "new", [0, 0, 1])
    with pytest.raises(ValueError):
        remap_region(region, "stale", "new", [2, 0, 1])


def test_GEN_T36_npz_shapes_pickle_and_multiturn_path(tmp_path):
    path = tmp_path/"motion.npz"
    np.savez(str(path), time=np.array([0., 1., 2.]), translation=np.zeros((3,3)),
             rotation_axis=np.array([0., 1., 0.]), angle=np.array([0., 2*np.pi, 4*np.pi]))
    assert read_motion(path, "rigid-pose-npz-v1")["frames"] == 3
    np.savez(str(path), time=np.array([0., 1., 2.]), translation=np.zeros((2,3)),
             rotation_axis=np.array([0., 1., 0.]), angle=np.array([0., 2*np.pi, 4*np.pi]))
    with pytest.raises(ValueError, match="shapes"):
        read_motion(path, "rigid-pose-npz-v1")
    np.savez(str(path), time=np.array([0., 1.]), translation=np.array([{}, {}], dtype=object),
             rotation_axis=np.array([0., 1., 0.]), angle=np.array([0., 1.]))
    with pytest.raises(ValueError):
        read_motion(path, "rigid-pose-npz-v1")
