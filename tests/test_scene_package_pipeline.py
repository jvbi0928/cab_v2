"""v0.9 acceptance contracts. All generated records are synthetic, not physics experiments."""
import copy
import json
from pathlib import Path
import sys

import pytest

from clothbenchagent.contracts.scene_package import (digest, file_digest, immutable_json, instantiate_task,
    register_scene_package, validate_scene_package, validate_instance)
from clothbenchagent.capability_graph.adapter_check import check_adapter_against_graph, validate_mapping_bindings
from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback, evaluate_checks
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.session import SceneSession, BudgetExhausted, invalidate_evidence, validate_checkpoint
from clothbenchagent.scene_verifier.skill_handoff import select_procedures


@pytest.fixture
def tmp_path(tmpdir):
    # The existing environment uses pytest 3.x (before built-in tmp_path).
    return Path(str(tmpdir))


def package_fixture():
    def check(cid, predicate, subjects, phase, parameters, evidence, mandatory=True, dependencies=None):
        return {"check_id": cid, "requirement_refs": [cid], "predicate_id": predicate, "predicate_version": "1.0",
                "subjects": subjects, "stage": phase, "phase_ref": phase, "parameters": parameters,
                "evidence_requirements": evidence, "mandatory": mandatory, "dependencies": dependencies or [],
                "source_refs": ["fixture_protocol"]}
    checks = [
        check("objects", "object.inventory", ["ball", "cloth"], "loaded", {}, ["object_state"]),
        check("alignment", "spatial.transverse_alignment", ["ball", "cloth"], "loaded",
              {"axis": "y", "center_definition": "centroid", "tolerance": {"parameter_ref": "tolerance"}, "unit": "m"}, ["position"], dependencies=["objects"]),
        check("motion", "motion.displacement", ["ball"], "probe", {"axis": "y", "sign": -1, "minimum": .1,
              "maximum": 5, "unit": "m", "reduction": "excursion", "center_definition": "centroid"}, ["position"], dependencies=["objects"]),
        check("contact", "interaction.contact_occurrence", ["ball", "cloth"], "probe",
              {"metric": "contact_count", "threshold": 0, "scope": "sampled"}, ["contact"], dependencies=["objects"]),
        check("final_contact", "interaction.contact_occurrence", ["ball", "cloth"], "formal",
              {"metric": "contact_count", "threshold": 0, "scope": "sampled"}, ["contact"], dependencies=["objects"]),
    ]
    return {"schema_version": "1.0", "package_id": "synthetic_pipeline_fixture", "package_version": "1.0.0",
            "definition_status": "confirmed", "sources": {"fixture_protocol": {"kind": "synthetic_test_protocol", "visibility": "construction", "description": "invented unit-test values, not MSC acceptance"}},
            "parameters": {"tolerance": {"type": "number", "unit": "m", "required": True, "override_allowed": True,
                             "default": .1, "minimum": .01, "maximum": .2, "source_refs": ["fixture_protocol"], "default_source_refs": ["fixture_protocol"]}},
            "roles": {"ball": {"count": 1, "mode": "free_dynamics", "representations": ["deformable"], "source_refs": ["fixture_protocol"]},
                      "cloth": {"count": 1, "mode": "free_dynamics", "representations": ["cloth"], "source_refs": ["fixture_protocol"]}},
            "requirements": [{"requirement_id": c["check_id"], "mandatory": c["mandatory"], "source_refs": ["fixture_protocol"]} for c in checks],
            "phases": {s: {"stage": s, "time_unit": "s", "start": 0, "end": e, "max_sample_gap": .5, "time_tolerance": 0,
                           "dependencies": [], "source_refs": ["fixture_protocol"]} for s, e in (("loaded", 0), ("probe", 1), ("formal", 2))},
            "checks": checks, "assets": [], "references": [], "metrics": [],
            "access": {"cohort": "shared_task", "construction_asset_ids": []},
            "budgets": {"max_repair_attempts": 3, "max_solver_executions": 12, "max_solver_seconds": 30,
                        "max_agent_calls": 8, "max_agent_seconds": 10}}


def registered(package):
    return {"package": package, "package_digest": digest(package),
            "confirmation": {"author": "synthetic test author", "confirmed_at": "2026-09-14", "package_digest": digest(package)}}


def instance_fixture():
    return instantiate_task(registered(package_fixture()))


def mapping_fixture(instance):
    return {"instance_digest": instance["instance_digest"], "candidate_digest": "synthetic-candidate", "combo_id": "fixture", "repository_version": "fixture-v1",
            "roles": {role: {"object_ids": [role + "-runtime"], "capability_id": role + ".loader", "field_path": role + ".position",
                              "mode": "free_dynamics", "representation": representation, "data_type": "vector3", "unit": "m",
                              "entrypoint": "make_observations", "verified_features": ["world_transform", "motion_driver"]}
                      for role, representation in (("ball", "deformable"), ("cloth", "cloth"))}}


def observations_fixture(instance, mapping, axis="y", unit="m", offset=0., contact=1):
    rows = []
    def row(kind, ids, t, value, stage, **kwargs):
        return dict(kind=kind, subjects=ids, time=t, value=value, unit="1" if kind in ("object_state", "contact") else unit,
                    source_stage=stage, raw_refs=[{"path": "synthetic.json", "locator": "row:{}".format(len(rows)), "sha256": "fixture"}], **kwargs)
    for stage, times in (("loaded", [0]), ("probe", [0, .5, 1]), ("formal", [0, .5, 1, 1.5, 2])):
        for t in times:
            for role, representation in (("ball", "deformable"), ("cloth", "cloth")):
                oid = role + "-runtime"
                rows.append(row("object_state", [oid], t, {"present": True, "mode": "free_dynamics", "representation": representation}, stage))
                position = [0., 0., 0.]
                if role == "ball":
                    position["xyz".index(axis)] = 2 - t
                    position[0] = offset
                if unit == "cm":
                    position = [v * 100 for v in position]
                rows.append(row("position", [oid], t, position, stage, center_definition="centroid"))
            rows.append(row("contact", ["ball-runtime", "cloth-runtime"], t, contact, stage,
                            metric="contact_count", basis="native_pair_metric"))
    return {"instance_digest": instance["instance_digest"], "candidate_digest": mapping["candidate_digest"], "combo_id": mapping["combo_id"],
            "mapping_digest": digest(mapping), "observations": rows, "errors": []}


def status(report, cid):
    return next(r["status"] for r in report["checks"] if r["check_id"] == cid)


def refreeze(instance):
    instance.pop("instance_digest", None)
    instance["instance_digest"] = digest(instance)
    return instance


def test_T01_draft_and_missing_defaults():
    package = package_fixture()
    package["definition_status"] = "draft"
    assert not validate_scene_package(package)["execution_ready"]
    with pytest.raises(ValueError):
        instantiate_task(registered(package))
    package["definition_status"] = "confirmed"
    del package["parameters"]["tolerance"]["default"]
    with pytest.raises(ValueError, match="missing required"):
        instantiate_task(registered(package))


def test_T02_T03_stable_registration_and_allowed_parameters(tmp_path):
    package = package_fixture()
    record = registered(package)
    path = register_scene_package(package, tmp_path, record["confirmation"])
    assert register_scene_package(package, tmp_path, dict(record["confirmation"], confirmed_at="later")) == path
    first = instantiate_task(path)
    assert first == instantiate_task(path)
    second = instantiate_task(path, {"tolerance": {"value": 15, "unit": "cm"}})
    assert second["parameters"]["tolerance"] == pytest.approx(.15)
    assert first["instance_digest"] != second["instance_digest"]
    assert second["parameter_provenance"]["tolerance"]["origin"] == "explicit_override"


@pytest.mark.parametrize("override", [{"tolerance": .3}, {"unregistered": 1}, {"tolerance": True}, {"tolerance": float("nan")}])
def test_T04_override_domain(override):
    with pytest.raises(ValueError):
        instantiate_task(registered(package_fixture()), override)


def test_T04_nonoverridable():
    package = package_fixture()
    package["parameters"]["tolerance"]["override_allowed"] = False
    with pytest.raises(ValueError, match="not overridable"):
        instantiate_task(registered(package), {"tolerance": .1})


def test_T05_T06_coverage_and_predicate_gap():
    package = package_fixture()
    package["checks"].pop()
    assert any("no check" in i["reason"] for i in validate_scene_package(package)["issues"])
    package = package_fixture()
    package["checks"][0]["predicate_version"] = "99"
    report = validate_scene_package(package)
    assert report["definition_valid"] and not report["execution_ready"]
    assert any(i["category"] == "predicate_gap" for i in report["issues"])


def test_T07_tampered_registration_and_instance(tmp_path):
    package = package_fixture()
    record = registered(package)
    record["package"]["parameters"]["tolerance"]["default"] = .2
    with pytest.raises(ValueError, match="digest"):
        instantiate_task(record)
    instance = instance_fixture()
    instance["checks"][0]["mandatory"] = False
    with pytest.raises(ValueError, match="changed"):
        validate_instance(instance)
    immutable_json(tmp_path / "record.json", {"a": 1})
    with pytest.raises(ValueError):
        immutable_json(tmp_path / "record.json", {"a": 2})


def test_T07_asset_tamper_and_path_escape(tmp_path):
    asset = tmp_path / "asset.obj"
    asset.write_text("v 0 0 0\n")
    package = package_fixture()
    package["assets"] = [{"asset_id": "cloth", "path": "asset.obj", "sha256": file_digest(asset), "visibility": "construction"}]
    instantiate_task(registered(package), asset_root=tmp_path)
    asset.write_text("v 1 0 0\n")
    with pytest.raises(ValueError, match="digest"):
        instantiate_task(registered(package), asset_root=tmp_path)
    package["assets"][0]["path"] = "../asset.obj"
    with pytest.raises(ValueError, match="traversal"):
        instantiate_task(registered(package), asset_root=tmp_path)


@pytest.mark.parametrize("unit", ["m", "cm"])
def test_T08_units_and_legal_offset(unit):
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    report = evaluate_checks(instance, observations_fixture(instance, mapping, unit=unit, offset=.05), mapping, "formal")
    assert report["summary"]["final_accepted"]


def test_T08_axis_covariance_and_wrong_axis():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping, axis="z")
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "motion") == "FAIL"
    for check in instance["checks"]:
        if "axis" in check["parameters"]:
            check["parameters"]["axis"] = "z"
    refreeze(instance)
    mapping = mapping_fixture(instance)
    report = evaluate_checks(instance, observations_fixture(instance, mapping, axis="z"), mapping, "formal")
    assert report["summary"]["final_accepted"]


def test_T09_missing_identity_and_T10_wrong_pair():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    for row in bundle["observations"]:
        if row["kind"] == "contact":
            row["subjects"] = ["other-a", "other-b"]
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "contact") == "UNAVAILABLE"
    bundle = observations_fixture(instance, mapping, contact=0)
    bundle["observations"].append({"kind": "contact", "subjects": ["unrelated-a", "unrelated-b"], "time": .5, "value": 999, "unit": "1", "source_stage": "probe"})
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "contact") == "FAIL"
    mapping["roles"]["ball"]["object_ids"] = ["wrong-object"]
    bundle["mapping_digest"] = digest(mapping)
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "objects") == "UNAVAILABLE"


@pytest.mark.parametrize("remove,expected", [(1, "UNAVAILABLE"), (.5, "UNAVAILABLE"), (None, "FAIL")])
def test_T11_T12_T13_event_window_and_sampling(remove, expected):
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping, contact=0)
    bundle["observations"] = [r for r in bundle["observations"] if not (r["kind"] == "contact" and r["source_stage"] == "probe" and r["time"] == remove)]
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "contact") == expected


def test_round_trip_motion_uses_phase_excursion_not_last_minus_first():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    for row in bundle["observations"]:
        if row["kind"] == "position" and row["subjects"] == ["ball-runtime"] and row["time"] == 1:
            row["value"][1] = 2
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "motion") == "PASS"


def test_T14_T15_T16_visual_conflicts():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping, offset=1)
    visual = [{"check_id": "alignment", "observation": "looks normal", "conflict": None}]
    assert status(evaluate_checks(instance, bundle, mapping, "loaded", visual), "alignment") == "FAIL"
    bundle = observations_fixture(instance, mapping)
    visual = [{"check_id": "alignment", "conflict": "identity", "evidence_refs": [{"frame": "real.png"}]}]
    assert status(evaluate_checks(instance, bundle, mapping, "loaded", visual), "alignment") == "UNAVAILABLE"
    visual[0] = {"check_id": "alignment", "occluded": True}
    assert status(evaluate_checks(instance, bundle, mapping, "loaded", visual), "alignment") == "PASS"


def test_boundary_uncertainty_not_universal_near_threshold_escape():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping, offset=.100001)
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "alignment") == "FAIL"
    for row in bundle["observations"]:
        if row["kind"] == "position":
            row.update(error_bound=.00001, error_source_ref="instrument calibration fixture")
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "alignment") == "UNAVAILABLE"


def test_T17_T18_skill_preconditions_and_all_failures_retained():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    report = evaluate_checks(instance, observations_fixture(instance, mapping, offset=1, contact=0), mapping, "probe")
    feedback = build_diagnostic_feedback(report)
    assert {r["check_id"] for r in feedback["issues"]} == {"alignment", "contact"}
    assert all(r["root_cause"] == "not_established" for r in feedback["issues"])
    assert any(r["eligible"] for r in select_procedures(feedback, mapping))
    for row in feedback["issues"]:
        for binding in row["binding_refs"]:
            binding["verified_features"] = []
    assert not any(r["eligible"] for r in select_procedures(feedback, mapping))


def test_T19_diagnostics_do_not_trigger_repairs():
    instance = instance_fixture()
    instance["checks"][1]["mandatory"] = False
    refreeze(instance)
    mapping = mapping_fixture(instance)
    report = evaluate_checks(instance, observations_fixture(instance, mapping, offset=1), mapping, "formal")
    assert report["summary"]["final_accepted"]
    assert not build_diagnostic_feedback(report)["issues"]


def test_T21_cross_combo_and_candidate_blocked():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    bundle["candidate_digest"] = "previous"
    assert not evaluate_checks(instance, bundle, mapping, "formal")["summary"]["final_accepted"]
    bundle["candidate_digest"] = mapping["candidate_digest"]
    bundle["combo_id"] = "different"
    assert not evaluate_checks(instance, bundle, mapping, "formal")["summary"]["final_accepted"]


def test_T22_T25_invalidation_and_mismatched_checkpoint():
    assert not invalidate_evidence("extractor_only")["new_solver_required"]
    assert invalidate_evidence("geometry")["new_solver_required"]
    assert not validate_checkpoint({"candidate_digest": "old"}, "new", "binary", "seconds")


def test_T26_access_manifest_cannot_expose_private_reference():
    package = package_fixture()
    package["references"] = [{"asset_id": "answer", "path": "driver.py", "sha256": "0" * 64,
                              "visibility": "evaluation", "kind": "target_driver"}]
    package["access"]["construction_asset_ids"] = ["answer"]
    assert not validate_scene_package(package)["execution_ready"]


def test_T31_free_dynamics_cannot_be_animation():
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    for row in bundle["observations"]:
        if row["kind"] == "object_state" and row["subjects"] == ["ball-runtime"]:
            row["value"]["mode"] = "prescribed"
    assert status(evaluate_checks(instance, bundle, mapping, "formal"), "objects") == "FAIL"


def test_parent_keyword_is_not_capability_support():
    graph = {"nodes": [{"node_id": "material", "status": "supported", "evidence": [{"location_label": "source"}]}]}
    rows = check_adapter_against_graph(graph, {"material": {"invented_contact": 1}})
    assert rows[0]["status"] == "FAIL"


def test_raw_json_csv_numbers_and_corrupt_data(tmp_path):
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    source = {"path": "contacts.csv", "origin": "runtime_export", "adapter_id": "runtime-csv-v1", "kind": "contact",
              "unit": "1", "time_unit": "s", "metric": "contact_count", "basis": "native_pair_metric",
              "columns": {"time": "seconds", "subjects": ["a", "b"], "value": "contacts"}}
    path = tmp_path / "contacts.csv"
    path.write_text("seconds,a,b,contacts\n0,ball-runtime,cloth-runtime,0\n0.5,ball-runtime,cloth-runtime,0\n1,ball-runtime,cloth-runtime,0\n")
    execution = {"run_id": "fixture", "stage": "probe", "instance_digest": instance["instance_digest"], "candidate_digest": mapping["candidate_digest"],
                 "combo_id": mapping["combo_id"], "mapping_digest": digest(mapping), "artifacts": {"contacts.csv": {"sha256": file_digest(path)}}}
    bundle = extract_observations(instance, mapping, execution, tmp_path, [source])
    assert len(bundle["observations"]) == 3 and all(r["value"] == 0 for r in bundle["observations"])
    assert bundle["observations"][0]["raw_refs"][0]["locator"] == "line:2"
    path.write_text("seconds,a,b,contacts\n0,ball-runtime,cloth-runtime,banana\n")
    execution["artifacts"]["contacts.csv"]["sha256"] = file_digest(path)
    assert extract_observations(instance, mapping, execution, tmp_path, [source])["errors"]


RUNTIME_FIXTURE = '''def make_observations():
    import json, os, pathlib
    config = json.loads(pathlib.Path("config.json").read_text())
    stage = os.environ["CBA_STAGE"]
    times = {"loaded": [0], "probe": [0, .5, 1], "formal": [0, .5, 1, 1.5, 2]}[stage]
    rows = []
    for t in times:
        for role, representation in (("ball", "deformable"), ("cloth", "cloth")):
            rows.append(dict(kind="object_state", subjects=[role + "-runtime"], time=t, time_unit="s", unit="1", value=dict(present=True, mode="free_dynamics", representation=representation)))
            position = [config["offset"], 2 - t * config["speed"], 0] if role == "ball" else [0, 0, 0]
            rows.append(dict(kind="position", subjects=[role + "-runtime"], time=t, time_unit="s", unit="m", value=position, center_definition="centroid"))
        count = config.get("late_contact", 1) if stage == "formal" else 1
        rows.append(dict(kind="contact", subjects=["ball-runtime", "cloth-runtime"], time=t, time_unit="s", unit="1", value=count, metric="contact_count", basis="native_pair_metric"))
    pathlib.Path(os.environ["CBA_OUTPUT_DIR"], "raw.json").write_text(json.dumps(dict(observations=rows)))
make_observations()
'''


def session_fixture(tmp_path, offset=0, speed=1, late_contact=1, instance=None, skill_mode="on"):
    repository = tmp_path / "fixture_repo"
    repository.mkdir()
    script = repository / "driver.py"
    script.write_text(RUNTIME_FIXTURE)
    config = repository / "config.json"
    config.write_text(json.dumps({"offset": offset, "speed": speed, "late_contact": late_contact}))
    instance = instance or instance_fixture()
    mapping = mapping_fixture(instance)
    mapping.pop("candidate_digest")
    capabilities = {"repository_version": "fixture-v1", "capabilities": [
        {"capability_id": b["capability_id"], "status": "supported", "field_path": b["field_path"], "data_type": b["data_type"],
         "unit": "m", "entrypoint": "make_observations", "modes": ["free_dynamics"], "representations": [b["representation"]],
         "features": b["verified_features"], "source_refs": [{"path": "driver.py", "sha256": file_digest(script), "symbol": "make_observations", "line": 1}]}
        for b in mapping["roles"].values()]}
    executable = str(Path(sys.executable).resolve())
    files = {"config": {"path": str(config), "category": "config"}, "driver": {"path": str(script), "category": "source"},
             "python": {"path": executable, "category": "executable"}}
    plan = {"evidence_basis": "synthetic_fixture", "dependency_inventory_confirmed": True,
            "repair_policy": {"allowed_json_fields": {"config": ["/offset", "/speed"]}},
            "stages": {stage: {"argv": [executable, str(script)], "cwd": str(repository), "timeout_seconds": 5,
                               "sources": [{"path": "raw.json", "origin": "runtime_export", "adapter_id": "runtime-json-v1"}]} for stage in ("loaded", "probe", "formal")}}
    return SceneSession(tmp_path / "run", instance, files, mapping, capabilities, plan, repository, skill_mode=skill_mode)


def proposal_fixture(session, context, value=0):
    before = json.loads(Path(session.files["config"]["path"]).read_text())["offset"]
    return {"type": "patch", "candidate_digest": context["feedback"]["candidate_digest"],
            "check_report_digest": context["feedback"]["check_report_digest"], "procedure_id": "mapping.world_transform", "procedure_version": "1.2",
            "selection_reason": "synthetic config field explicitly controls observed offset", "alternatives": [], "check_ids": ["alignment"],
            "cause": "fixture offset field", "causal_argument": "driver reads config.offset for ball X; this is a controlled test, not a physical causal finding",
            "cause_evidence": [{"path": "driver.py", "sha256": file_digest(session.files["driver"]["path"]), "locator": "position assignment"}],
            "expected_effect": "loaded transverse offset reduced", "recheck_ids": [c["check_id"] for c in session.instance["checks"]],
            "operations": [{"operation": "json_field_replace", "file_id": "config", "pointer": "/offset", "before": before, "after": value}]}


def test_T19_real_subprocess_fixture_first_pass_no_repair(tmp_path):
    session = session_fixture(tmp_path)
    result = session.run()
    assert result["status"] == "ACCEPTED"
    assert result["evidence_basis"] == "synthetic_fixture"
    assert result["repair_attempts"] == 0 and result["solver_executions"] == 3
    session.evaluate_stage("probe")
    assert session.solver_executions == 3


def test_T20_three_noops_rejected_fourth_and_no_extra_execution(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    result = session.run(lambda context: proposal_fixture(session, context, value=1))
    assert result["status"] == "BUDGET_EXHAUSTED" and result["repair_attempts"] == 3
    assert result["solver_executions"] == 1
    with pytest.raises(BudgetExhausted):
        session.attempt_repair({}, {}, [])
    assert (session.root / "run_card.json").is_file()


def test_third_attempt_can_pass_with_fresh_fixture_outputs(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    calls = []
    def provider(context):
        calls.append(1)
        return proposal_fixture(session, context, value=0 if len(calls) == 3 else 1)
    result = session.run(provider)
    assert result["status"] == "ACCEPTED" and result["repair_attempts"] == 3
    assert result["solver_executions"] == 4
    assert len({e["candidate_digest"] for e in session.executions}) == 2


def test_T21_changed_source_or_config_invalidates_permit(tmp_path):
    session = session_fixture(tmp_path)
    assert session.run()["status"] == "ACCEPTED"
    assert session.has_permit("probe")
    path = Path(session.files["driver"]["path"])
    path.write_text(path.read_text() + "\n# modified\n")
    assert not session.has_permit("probe")


def test_T23_target_fixed_but_new_regression_not_accepted(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    def provider(context):
        proposal = proposal_fixture(session, context)
        proposal["operations"].append({"operation": "json_field_replace", "file_id": "config", "pointer": "/speed", "before": 1, "after": 0})
        return proposal
    result = session.run(provider)
    assert result["status"] != "ACCEPTED"
    assert status(session.reports[-1], "alignment") == "PASS"
    assert status(session.reports[-1], "motion") == "FAIL"


def test_T24_late_failure_is_not_final_acceptance(tmp_path):
    session = session_fixture(tmp_path, late_contact=0)
    result = session.run()
    assert result["status"] == "FAIL" and result["stage"] == "formal"
    assert result["repair_attempts"] == 0


def test_T25_execution_budget_and_checkpoint_rejection(tmp_path):
    instance = instance_fixture()
    instance["budgets"]["max_solver_executions"] = 1
    refreeze(instance)
    session = session_fixture(tmp_path, instance=instance)
    assert session.run()["status"] == "BUDGET_EXHAUSTED"
    assert session.solver_executions == 1


def test_protected_patch_rejected_and_counted_without_solver(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    def provider(context):
        proposal = proposal_fixture(session, context)
        proposal["operations"][0]["pointer"] = "/gravity"
        return proposal
    result = session.run(provider)
    assert result["repair_attempts"] == 3 and result["solver_executions"] == 1
    assert json.loads(Path(session.files["config"]["path"]).read_text())["offset"] == 1


def test_T30_T31_source_binding_preserves_modes(tmp_path):
    session = session_fixture(tmp_path)
    session.mapping_definition["roles"]["ball"]["mode"] = "prescribed"
    report = validate_mapping_bindings(session.instance, session.mapping_definition, session.capabilities, session.repository_root)
    assert any(r["status"] == "FAIL" and "mode" in r["reason"] for r in report["issues"])


def test_dependency_cycles_and_executable_package_content_rejected():
    package = package_fixture()
    package["checks"][0]["dependencies"] = ["alignment"]
    assert not validate_scene_package(package)["execution_ready"]
    package = package_fixture()
    package["checks"][0]["parameters"]["eval"] = "return True"
    assert not validate_scene_package(package)["execution_ready"]
