"""Freeze closed-form geometry examples, then evaluate WITHOUT fitting cutoffs.

These examples validate formulas/abstention, not physical realism. They are
neither extra solver runs nor independent real-world normal/abnormal labels.
"""
import argparse
import datetime
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.cloth_quality import temporal_motion
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from clothbenchagent.scene_verifier.volume_quality import tetrahedral_deformation
from clothbenchagent.scene_verifier.versioning import checker_code_digest


POINTS = [[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]


def make_plan(path):
    if Path(path).exists():
        raise ValueError("new analytic plan required")
    cases = []
    def volume(name, points, ratio, explanation, cell=None):
        cases.append({"case_id": name, "quantity": "tetrahedral_deformation", "times": [0.,1.],
                      "points": [POINTS, points], "cell": cell or [0,1,2,3],
                      "expected": {"status": "MEASURED", "ratio": ratio, "inverted": int(ratio < 0), "collapsed": int(ratio == 0)},
                      "oracle": explanation})
    volume("rigid_translation", [[x+2,y-4,z+8] for x,y,z in POINTS], 1., "translation determinant is one")
    volume("right_angle_rotation", [[z,y,-x] for x,y,z in POINTS], 1., "proper axis rotation determinant is one")
    volume("uniform_compression", [[x/2,y/2,z/2] for x,y,z in POINTS], .125, "diagonal determinant (1/2)^3")
    volume("anisotropic_deformation", [[2*x,y/4,4*z] for x,y,z in POINTS], 2., "diagonal determinant 2*(1/4)*4")
    volume("inverted_x", [[-x,y,z] for x,y,z in POINTS], -1., "reflection determinant -1")
    volume("collapsed_z", [[x,y,0.] for x,y,z in POINTS], 0., "one zero column implies exact zero determinant")
    volume("reversed_reference_order", POINTS, 1., "same negative vertex ordering at both times has relative determinant one", [1,0,2,3])
    epsilon = 2.**-40
    for sign in (-1,1):
        volume("near_coplanar_"+str(sign), [[0.,0.,0.],[1.,1.,1.],[1.,1.+epsilon,1.],[1.,1.,1.+sign*epsilon]],
               sign*epsilon**2, "subtract first nonzero row from the other two: determinant = sign*(2^-40)^2")
    for acceleration in (0.,-9.81):
        times = [0.,.13,.4,1.]
        points = [[[x+2*t,y+.5*acceleration*t*t,z] for x,y,z in POINTS] for t in times]
        cases.append({"case_id": "constant_velocity" if acceleration == 0 else "analytic_free_fall", "quantity": "temporal_motion",
                      "times": times, "points": points,
                      "expected": {"status": "MEASURED", "maximum_acceleration_m_s2": abs(acceleration), "arithmetic_tolerance_m_s2": 1.e-9},
                      "oracle": "second divided difference of x0+v*t+(a/2)*t^2 is a; tolerance only for formula rounding, not physics acceptance"})
    cases.append({"case_id": "insufficient_motion_frames", "quantity": "temporal_motion", "times": [0.,1.], "points": [POINTS,POINTS],
                  "expected": {"status": "UNAVAILABLE", "evidence_gap": "too_few_frames"}, "oracle": "second divided difference requires at least three times"})
    plan = {"schema": "analytic-geometry-calibration-v1", "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "scope": "closed-form arithmetic and evidence validation; not physical trajectory ground truth or a held-out scene study",
            "cases": cases, "new_solver_executions": 0, "threshold_fitting_allowed": False,
            "unit": "m", "time_unit": "s", "generator_sha256": file_digest(__file__)}
    immutable_json(path, plan)
    return plan


def evaluate(plan_path, expected_sha256):
    if file_digest(plan_path) != expected_sha256:
        raise ValueError("analytic plan hash mismatch")
    plan = load(plan_path)
    if plan["schema"] != "analytic-geometry-calibration-v1" or plan["threshold_fitting_allowed"] is not False:
        raise ValueError("frozen analytic-only calibration plan required")
    results = []
    for case in plan["cases"]:
        rows = [{"kind": "vertex_positions", "subjects": ["analytic-volume"], "time": t, "unit": plan["unit"],
                 "value": {str(i):point for i,point in enumerate(points)}, "component_complete": True,
                 "vertex_identity": "stable_material_vertex_ids", "identity_source_ref": "analytic-plan:"+expected_sha256}
                for t,points in zip(case["times"],case["points"])]
        if len(case["times"]) != len(case["points"]):
            raise ValueError("all planned times need explicit geometry; no zip truncation")
        actual = {}
        try:
            if case["quantity"] == "temporal_motion":
                actual = {"status": "MEASURED", "maximum_acceleration_m_s2": temporal_motion(rows)["maximum_acceleration_m_s2"]}
            elif case["quantity"] == "tetrahedral_deformation":
                topologies = [dict(r,kind="mesh_topology",value={"complete":True,"faces":[],"tets":[case["cell"]]}) for r in rows]
                values = tetrahedral_deformation(rows,topologies)["samples"][-1]
                actual = {"status":"MEASURED", "ratio":values["minimum_signed_volume_ratio"],
                          "inverted":values["inverted_relative_to_reference_count"], "collapsed":values["exactly_collapsed_count"]}
            else:
                raise ValueError("unregistered analytic quantity")
        except EvidenceUnavailable as exc:
            actual = {"status": "UNAVAILABLE", "evidence_gap": exc.code}
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            actual = {"status": "ERROR", "reason": type(exc).__name__+": "+str(exc)}
        expected = dict(case["expected"])
        tolerance = expected.pop("arithmetic_tolerance_m_s2", None)
        if tolerance is None:
            matched = actual == expected
        else:
            matched = (actual.get("status") == expected["status"] and "maximum_acceleration_m_s2" in actual and
                       abs(actual["maximum_acceleration_m_s2"]-expected["maximum_acceleration_m_s2"]) <= tolerance)
        results.append({"case_id":case["case_id"], "oracle":case["oracle"], "expected":case["expected"], "actual":actual, "label_matched":matched})
    if file_digest(plan_path) != expected_sha256:
        raise ValueError("analytic plan changed during evaluation")
    return {"scope":plan["scope"], "plan_sha256":expected_sha256, "checker_code_digest":checker_code_digest(),
            "evaluator_sha256":file_digest(__file__), "case_count":len(results), "matched_count":sum(r["label_matched"] for r in results),
            "cases":results, "new_solver_executions":0, "empirical_physics_false_positive_rate":None,
            "promoted_physics_thresholds":[], "formal_msc_accepted":False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan",required=True)
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("create")
    run = sub.add_parser("evaluate")
    run.add_argument("--plan-sha256",required=True)
    run.add_argument("--output",required=True)
    args = parser.parse_args()
    if args.action == "create":
        make_plan(args.plan)
        print("plan_sha256="+file_digest(args.plan))
        return 0
    if args.action != "evaluate":
        parser.error("create or evaluate required")
    if Path(args.output).exists():
        raise ValueError("new report path required")
    result = evaluate(args.plan,args.plan_sha256)
    immutable_json(args.output,result)
    print("analytic labels matched: {}/{}; physical false-positive rate not estimated".format(result["matched_count"],result["case_count"]))
    return 0 if result["matched_count"] == result["case_count"] else 2


if __name__ == "__main__":
    sys.exit(main())
