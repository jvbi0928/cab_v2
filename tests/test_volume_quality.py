"""Analytic geometry labels are not labeled normal/abnormal solver trajectories."""
import copy
from fractions import Fraction
import random

import pytest

from clothbenchagent.scene_verifier.volume_quality import (TetrahedralQuality, determinant6, integer_grid,
                                                          tetrahedral_deformation)
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from clothbenchagent.scene_verifier.quality_reports import evaluate_quality_profiles
from tests.test_cloth_benchmark_transfer import protocol, profile
from tests.test_scene_package_pipeline import tmp_path
from tools.calibrate_geometry_diagnostics import make_plan, evaluate
from clothbenchagent.contracts.scene_package import file_digest


def fixture(points=None, clock=0., cell=None):
    row = {"kind": "vertex_positions", "subjects": ["cloth-runtime"], "time": clock, "unit": "m",
           "value": {str(i):p for i,p in enumerate(points or [[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]])},
           "component_complete": True, "vertex_identity": "stable_material_vertex_ids", "identity_source_ref": "analytic-fixture-v1"}
    top = dict(row, kind="mesh_topology", value={"complete": True, "faces": [], "tets": [cell or [0,1,2,3]]})
    return row, top


@pytest.mark.parametrize("scale,expected", [(1.,1.),(.5,.125),(2.,8.),(-1.,-1.),(0.,0.)])
def test_closed_form_uniform_scale(scale, expected):
    a, ta = fixture()
    b, tb = fixture([[0,0,0],[scale,0,0],[0,scale,0],[0,0,scale]], 1.)
    result = tetrahedral_deformation([a,b],[ta,tb])
    sample = result["samples"][-1]
    assert sample["minimum_signed_volume_ratio"] == expected
    assert sample["inverted_relative_to_reference_count"] == int(scale < 0)
    assert sample["exactly_collapsed_count"] == int(scale == 0)
    assert sample["sum_absolute_tetrahedron_volumes_m3"] == pytest.approx(abs(expected)/6)


def test_rigid_translation_and_right_angle_rotation_preserve_volume():
    a, ta = fixture()
    b, tb = fixture([[p[2]+3,p[1]-7,-p[0]+2] for p in a["value"].values()], 1.)
    assert tetrahedral_deformation([a,b],[ta,tb])["samples"][-1]["minimum_signed_volume_ratio"] == 1


def test_negative_reference_order_does_not_mean_inversion():
    a,ta = fixture(cell=[1,0,2,3])
    b,tb = fixture(clock=1.,cell=[1,0,2,3])
    result = tetrahedral_deformation([a,b],[ta,tb])
    assert result["maximum_inverted_count"] == 0
    assert result["minimum_signed_volume_ratio"] == 1


@pytest.mark.parametrize("sign", [-1,1])
def test_nearly_coplanar_exact_sign_survives_float_cancellation(sign):
    epsilon = 2.**-40
    a,ta = fixture()
    b,tb = fixture([[0.,0.,0.],[1.,1.,1.],[1.,1.+epsilon,1.],[1.,1.,1.+sign*epsilon]],1.)
    # Naive float arithmetic loses the epsilon squared term for both signs.
    assert determinant6(b["value"], [0,1,2,3]) == 0.
    result = tetrahedral_deformation([a,b],[ta,tb])["samples"][-1]
    assert result["minimum_signed_volume_ratio"] == sign*epsilon**2
    assert result["exactly_collapsed_count"] == 0
    assert result["inverted_relative_to_reference_count"] == int(sign < 0)


def test_integer_predicate_matches_independent_fraction_leibniz_oracle():
    generator = random.Random(271828)
    # An independent 6-permutation determinant, no production determinant call.
    permutations = [((0,1,2),1),((1,2,0),1),((2,0,1),1),((0,2,1),-1),((2,1,0),-1),((1,0,2),-1)]
    for unused in range(40):
        points = {str(i):[generator.uniform(-2.,2.) for k in range(3)] for i in range(4)}
        f = [[Fraction.from_float(x) for x in points[str(i)]] for i in range(4)]
        matrix = [[f[i][k]-f[0][k] for k in range(3)] for i in (1,2,3)]
        oracle = sum(sign*matrix[0][p[0]]*matrix[1][p[1]]*matrix[2][p[2]] for p,sign in permutations)
        grid, denominator = integer_grid(points)
        assert Fraction(determinant6(grid,[0,1,2,3]), denominator**3) == oracle


@pytest.mark.parametrize("fault", ["degenerate_reference", "partial", "identity", "missing_vertex", "duplicate_tet", "bad_index", "clock", "remesh", "wrong_object", "nan", "shell"])
def test_volume_invalid_or_insufficient_inputs_never_pass(fault):
    a,ta = fixture()
    b,tb = fixture(clock=1.)
    if fault == "degenerate_reference": a["value"]["3"] = [1.,1.,0.]
    if fault == "partial": tb["value"]["complete"] = False
    if fault == "identity": b["identity_source_ref"] = "other-source"
    if fault == "missing_vertex": del b["value"]["3"]
    if fault == "duplicate_tet": tb["value"]["tets"].append([1,0,3,2])
    if fault == "bad_index": tb["value"]["tets"][0][-1] = 5
    if fault == "clock": b["time"] = tb["time"] = 0.
    if fault == "remesh": tb["value"]["tets"] = [[1,0,2,3]]
    if fault == "wrong_object": b["subjects"] = ["other"]
    if fault == "nan": b["value"]["0"][0] = float("nan")
    if fault == "shell": tb["value"] = {"complete":True,"faces":[[0,1,2]],"tets":[]}
    with pytest.raises((ValueError, EvidenceUnavailable)):
        tetrahedral_deformation([a,b],[ta,tb])


@pytest.mark.parametrize("scale", [1.e-110, 1.e110])
def test_unreportable_magnitude_is_unavailable_not_invented_zero(scale):
    a,ta = fixture()
    b,tb = fixture([[0,0,0],[scale,0,0],[0,scale,0],[0,0,scale]],1.)
    with pytest.raises(EvidenceUnavailable, match="magnitude"):
        tetrahedral_deformation([a,b],[ta,tb])


def test_cm_conversion_and_report_snapshot():
    a,ta = fixture()
    a["unit"] = "cm"
    a["value"] = {k:[100*x for x in v] for k,v in a["value"].items()}
    metric = TetrahedralQuality()
    metric.append(a,ta)
    snapshot = metric.report()
    b,tb = fixture(clock=1.)
    metric.append(b,tb)
    assert snapshot["frame_count"] == len(snapshot["samples"]) == 1
    assert metric.report()["minimum_signed_volume_ratio"] == 1


def test_volume_profile_executes_without_changing_acceptance_authority():
    instance,mapping,bundle = protocol()
    instance["metrics"] = [profile("tetrahedral_deformation")]
    instance["phases"]["probe"].update(start=0.,end=1.,max_sample_gap=1.)
    pairs = [fixture(clock=t) for t in (0.,1.)]
    bundle["observations"] = [dict(r, source_stage="probe") for pair in pairs for r in pair]
    measured = evaluate_quality_profiles(instance,bundle,mapping,"probe")
    assert measured[0]["status"] == "MEASURED"
    assert measured[0]["objects"][0]["values"]["maximum_inverted_count"] == 0
    assert not measured[0]["affects_acceptance"] and not measured[0]["allows_physics_repair"]


def test_frozen_closed_form_calibration_reports_all_cases_without_physics_claim(tmp_path):
    path = tmp_path/"analytic.json"
    plan = make_plan(path)
    result = evaluate(path,file_digest(path))
    assert result["case_count"] == result["matched_count"] == 12
    assert result["new_solver_executions"] == 0
    assert result["empirical_physics_false_positive_rate"] is None
    assert not result["formal_msc_accepted"] and not result["promoted_physics_thresholds"]
    with pytest.raises(ValueError, match="hash mismatch"):
        evaluate(path, "0"*64)
    with pytest.raises(ValueError, match="new analytic"):
        make_plan(path)
