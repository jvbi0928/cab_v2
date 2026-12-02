"""MSC baseline decisions and partial bindings, never physical calibration.

Every value in synthetic_values is a fixture-only value. No helper registers
the real MSC draft, runs a solver/model, or writes these values back to it.
"""
import copy

import pytest

from .test_msc_author_confirmation import msc_draft
from .test_scene_package_pipeline import instance_fixture, package_fixture, refreeze, status
from clothbenchagent.contracts.package_review import review_scene_package
from clothbenchagent.contracts.scene_package import digest, resolve_parameters, validate_scene_package
from clothbenchagent.scene_verifier.checks import evaluate_checks, build_diagnostic_feedback
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, validate_check


AUTHOR = "author_msc_baseline_20260919"


def synthetic_values():
    values = {k: p["default"] for k,p in msc_draft()["parameters"].items() if "default" in p}
    values.update(alignment_tolerance=.01, probe_end_seconds=.5, formal_end_seconds=1.,
                  max_sample_gap=.5, time_tolerance=0., layer_gap_minimum=.09, layer_gap_maximum=.11,
                  base_drift_tolerance=.001, motion_center_definition="bbox_center",
                  probe_downward_minimum=.01, probe_downward_maximum=2., contact_metric="synthetic_count",
                  contact_threshold=0, contact_start_seconds=.5, max_contact_sample_gap=.5)
    return values


def resolved_checks():
    return {c["check_id"]: c for c in resolve_parameters(msc_draft()["checks"], synthetic_values())}


def bindings():
    return {"base_support":{"object_ids":["base"]}, "free_layers":{"object_ids":["layer{}".format(i) for i in range(5)]},
            "loading_body":{"object_ids":["ball"]}}


def row(kind, subjects, time, value, stage="formal", **extra):
    return dict(kind=kind,subjects=subjects,time=time,value=value,source_stage=stage,
                unit="1" if kind in ("contact","constraint","object_state") else "m",
                raw_refs=[{"path":"synthetic_msc","locator":str(time)}],**extra)


@pytest.mark.parametrize("name,value", [
    ("layer_count",5),("layer_spacing",.1),("cloth_side_length",1.),
    ("alignment_up_axis","y"),("alignment_center_definition","bbox_center"),
    ("base_rotation_deg",0),("free_layer_1_rotation_deg",15),("free_layer_5_rotation_deg",75),
    ("sphere_uniform_scale",.3),("sphere_translation_height",1.75),("sphere_initial_speed",0),
    ("gravity_magnitude",9.81),("friction_coefficient",.1),("time_step_seconds",.02)])
def test_primary_baseline_has_value_specific_confirmation(name,value):
    package = msc_draft()
    parameter = package["parameters"][name]
    assert parameter["default"] == value and not parameter["override_allowed"]
    assert parameter["value_confirmation"]["value"] == value
    assert package["sources"][parameter["value_confirmation"]["source_ref"]]["kind"] == "user_confirmation"


def test_new_confirmation_keeps_history_without_registering_or_authorizing_runs():
    package = msc_draft()
    assert package["package_version"] == "0.3.2" and package["definition_status"] == "draft"
    assert package["sources"][AUTHOR]["response"] == "可以"
    assert package["sources"][AUTHOR]["not_confirmed"]
    for key,source in msc_draft(historical=True)["sources"].items():
        assert package["sources"][key] == source
    assert package["roles"]["loading_body"]["representations"] == ["deformable"]
    assert "confirmation_needed" not in package["roles"]["loading_body"]
    assert not validate_scene_package(package)["execution_ready"]
    assert package["budgets"] == msc_draft(historical=True)["budgets"]


@pytest.mark.parametrize("name", ["alignment_tolerance","probe_end_seconds","formal_end_seconds",
    "max_sample_gap","time_tolerance","layer_gap_minimum","layer_gap_maximum","base_drift_tolerance",
    "motion_center_definition","probe_downward_minimum","probe_downward_maximum","contact_metric",
    "contact_threshold","contact_start_seconds","max_contact_sample_gap"])
def test_calibration_or_adapter_decisions_do_not_get_invented_defaults(name):
    parameter = msc_draft()["parameters"][name]
    assert parameter["required"] and "default" not in parameter and "value_confirmation" not in parameter


def test_formal_time_candidate_is_not_a_frozen_deadline():
    parameter = msc_draft()["parameters"]["formal_end_seconds"]
    assert parameter["candidate_value"] == 2.8 and "default" not in parameter
    assert parameter["confirmation_needed"]


def test_all_bound_predicates_resolve_with_fixture_values_only():
    for check in resolved_checks().values():
        validate_check(check)
    assert len(resolved_checks()) == 18
    assert not validate_scene_package(msc_draft())["execution_ready"]


def test_only_ball_and_semantic_top_have_mandatory_occurrence():
    checks = resolved_checks()
    contacts = [c for c in checks.values() if c["predicate_id"].startswith("interaction.")]
    assert len(contacts) == 2
    mandatory = [c for c in contacts if c["mandatory"]]
    assert len(mandatory) == 1 and mandatory[0]["check_id"] == "formal_ball_top_contact"
    assert mandatory[0]["parameters"]["pairs"] == [[{"role":"loading_body","index":0},{"role":"free_layers","index":4}]]
    assert all(c["stage"] == "formal" and c["predicate_version"] == "1.1" for c in contacts)
    assert not any(c["predicate_id"] == "interaction.contact_fraction" for c in checks.values())
    assert all(c["stage"] == "loaded" for c in checks.values() if c["predicate_id"] == "spatial.transverse_alignment")


@pytest.mark.parametrize("layer,expected", [(4,"PASS"),(0,"UNAVAILABLE")])
def test_contact_with_another_layer_is_not_relabelled_as_top(layer,expected):
    package = msc_draft()
    check = resolved_checks()["formal_ball_top_contact"]
    phase = resolve_parameters(package["phases"]["formal_contact"],synthetic_values())
    contact = row("contact",["ball","layer{}".format(layer)],.5,1,metric="synthetic_count",basis="native_pair_metric")
    result,observed,unused = evaluate_predicate(check,[contact],bindings(),package["roles"],phase)
    assert result == expected
    if layer == 4: assert observed[0]["event_time"] == .5


@pytest.mark.parametrize("swapped,expected", [(False,"PASS"),(True,"FAIL")])
def test_order_binding_does_not_sort_wrong_layers_into_a_passing_stack(swapped,expected):
    package = msc_draft()
    check = resolved_checks()["loaded_layer_order_and_gaps"]
    heights = {"base":0., **{"layer{}".format(i):.1*(i+1) for i in range(5)}}
    if swapped: heights["layer1"],heights["layer2"] = heights["layer2"],heights["layer1"]
    observations = [row("bounds",[oid],0,{"min":[-.5,h,-.5],"max":[.5,h,.5]},"loaded") for oid,h in heights.items()]
    phase = resolve_parameters(package["phases"]["loaded"],synthetic_values())
    assert evaluate_predicate(check,observations,bindings(),package["roles"],phase)[0] == expected


def test_boundary_and_time_bindings_are_explicit():
    checks = resolved_checks()
    for stage in ("loaded","probe","formal"):
        fixed = checks[stage+"_whole_base_constraints"]
        free = checks[stage+"_free_components_unpinned"]
        assert fixed["parameters"]["selection"] == "all" and fixed["subjects"] == ["base_support"]
        assert free["parameters"]["selection"] == "none" and free["subjects"] == ["free_layers","loading_body"]
        assert set(fixed["evidence_requirements"]) == {"constraint","vertex_positions"}
    assert checks["probe_ball_downward_excursion"]["parameters"]["reduction"] == "excursion"
    assert checks["probe_ball_downward_excursion"]["parameters"]["sign"] == -1
    assert checks["formal_position_window_complete"]["predicate_id"] == "evidence.coverage"


def diagnostic_report():
    """An intentionally restricted synthetic check subset, not a whole MSC run."""
    package, instance = msc_draft(), instance_fixture()
    ids = {"loaded_objects_and_modes","formal_objects_and_modes","formal_ball_top_contact",
           "formal_interlayer_occurrence_diagnostics","formal_interlayer_observation_complete","formal_position_window_complete"}
    instance.update(roles=resolve_parameters(package["roles"],synthetic_values()),
                    phases=resolve_parameters(package["phases"],synthetic_values()),
                    checks=[c for c in resolved_checks().values() if c["check_id"] in ids])
    required = {r for c in instance["checks"] for r in c["requirement_refs"]}
    instance["requirements"] = [r for r in package["requirements"] if r["requirement_id"] in required]
    instance["sources"].update(package["sources"])
    refreeze(instance)
    mapping = {"instance_digest":instance["instance_digest"],"candidate_digest":"synthetic-only",
               "combo_id":"synthetic_msc_subset","roles":bindings()}
    observations = []
    for stage,times in (("loaded",[0]),("formal",[0,.5,1])):
        for role,binding in mapping["roles"].items():
            definition = instance["roles"][role]
            for oid in binding["object_ids"]:
                for t in times:
                    observations.append(row("object_state",[oid],t,{"present":True,"mode":definition["mode"],
                        "representation":definition["representations"][0]},stage))
                    observations.append(row("position",[oid],t,[0,0,0],stage,center_definition="bbox_center"))
    for t in (.5,1):
        for a,b in [("base","layer0")]+[("layer{}".format(i),"layer{}".format(i+1)) for i in range(4)]:
            observations.append(row("contact",sorted([a,b]),t,0,metric="synthetic_count",basis="native_pair_metric"))
    observations.append(row("contact",["ball","layer4"],.5,1,metric="synthetic_count",basis="native_pair_metric"))
    bundle = {"instance_digest":instance["instance_digest"],"candidate_digest":mapping["candidate_digest"],
              "combo_id":mapping["combo_id"],"mapping_digest":digest(mapping),"observations":observations,"errors":[]}
    return instance,mapping,bundle


def test_complete_interlayer_absence_is_a_diagnostic_not_a_repair_trigger():
    instance,mapping,bundle = diagnostic_report()
    report = evaluate_checks(instance,bundle,mapping,"formal")
    assert status(report,"formal_interlayer_occurrence_diagnostics") == "FAIL"
    assert status(report,"formal_interlayer_observation_complete") == "PASS"
    assert report["summary"]["stage_pass"]  # ONLY the synthetic subset
    assert not build_diagnostic_feedback(report)["issues"]
    assert not validate_scene_package(msc_draft())["execution_ready"]


def test_missing_interlayer_data_is_not_manufactured_zero():
    instance,mapping,bundle = diagnostic_report()
    bundle["observations"] = [r for r in bundle["observations"] if r["kind"] != "contact" or r["subjects"] == ["ball","layer4"]]
    report = evaluate_checks(instance,bundle,mapping,"formal")
    assert status(report,"formal_interlayer_occurrence_diagnostics") == "UNAVAILABLE"
    assert status(report,"formal_interlayer_observation_complete") == "UNAVAILABLE"
    assert not report["summary"]["stage_pass"]
    requirement = next(r for r in msc_draft()["requirements"] if r["requirement_id"] == "interlayer_observation_completeness")
    assert requirement["mandatory"] and "gap" not in requirement


def test_one_contact_does_not_complete_the_formal_observation_window():
    instance,mapping,bundle = diagnostic_report()
    bundle["observations"] = [r for r in bundle["observations"] if not (r["kind"] == "position" and r["time"] == 1)]
    report = evaluate_checks(instance,bundle,mapping,"formal")
    assert status(report,"formal_ball_top_contact") == "PASS"
    assert status(report,"formal_position_window_complete") == "UNAVAILABLE"
    assert not report["summary"]["stage_pass"]


def test_a_partial_check_cannot_erase_a_declared_requirement_gap():
    package = package_fixture()
    package["requirements"][0]["gap"] = "fixture missing one necessary sub-condition"
    report = validate_scene_package(package)
    assert report["definition_valid"] and not report["execution_ready"]
    assert any(i["field"] == "requirements.objects" and i["category"] == "predicate_gap" for i in report["issues"])


def test_all_msc_engineering_gaps_survive_semantic_audit_when_shape_is_valid():
    package = msc_draft()
    # Supply fixture-only budgets just to get past shape validation. This does
    # not claim author approval or sufficient observation/measurement support.
    package["budgets"] = package_fixture()["budgets"]
    report = validate_scene_package(package)
    gaps = {"requirements."+r["requirement_id"] for r in package["requirements"] if r.get("gap")}
    assert len(gaps) == 5
    assert gaps <= {i["field"] for i in report["issues"] if i["category"] == "predicate_gap"}
    assert not report["execution_ready"]


def test_review_separates_selected_baseline_from_remaining_calibration():
    package = msc_draft()
    before = copy.deepcopy(package)
    report = review_scene_package(package)
    assert package == before
    assert len(report["summary"]["missing_required_values"]) == 15
    assert len(report["summary"]["missing_budgets"]) == 4
    for name in ("alignment_center_definition","alignment_up_axis","layer_spacing"):
        entry = next(r for r in report["review"]["parameters"] if r["parameter"] == name)
        assert entry["state"] == "recorded_value_confirmation"
    assert not report["validation"]["execution_ready"]
