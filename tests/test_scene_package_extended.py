"""Additional numerical, provenance, CLI and fairness regressions; synthetic unless labeled."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from .test_scene_package_pipeline import (tmp_path, package_fixture, registered, instance_fixture, mapping_fixture,
    observations_fixture, refreeze, status, session_fixture, proposal_fixture)
from clothbenchagent.contracts.scene_package import digest, file_digest, instantiate_task, validate_scene_package
from clothbenchagent.scene_verifier.checks import evaluate_checks, build_diagnostic_feedback


def _extra_check(instance, predicate, params, kind, stage="loaded", subjects=None):
    check = {"check_id": "extra", "requirement_refs": ["extra"], "predicate_id": predicate, "predicate_version": "1.0",
             "subjects": subjects or ["ball"], "stage": stage, "phase_ref": stage, "parameters": params,
             "evidence_requirements": [kind], "mandatory": True, "dependencies": [], "source_refs": ["fixture_protocol"]}
    instance["checks"].append(check)
    instance["requirements"].append({"requirement_id": "extra", "mandatory": True, "source_refs": ["fixture_protocol"]})
    refreeze(instance)
    mapping = mapping_fixture(instance)
    return mapping, observations_fixture(instance, mapping)


def _row(kind, value, time=0, stage="loaded", subjects=None, unit="1", **kwargs):
    return dict(kind=kind, subjects=subjects or ["ball-runtime"], time=time, value=value, unit=unit,
                source_stage=stage, raw_refs=[{"path": "synthetic", "locator": str(time)}], **kwargs)


@pytest.mark.parametrize("selection,expected", [([1, 2], "PASS"), ([1], "FAIL"), ([], "FAIL"), ([1, 2, 3], "FAIL")])
def test_constraint_selection_exact_not_presence(selection, expected):
    instance = instance_fixture()
    mapping, bundle = _extra_check(instance, "boundary.selection", {"vertex_ids": [1, 2], "constraint_type": "fixed"}, "constraint")
    bundle["observations"].append(_row("constraint", {"vertex_ids": selection, "constraint_type": "fixed"}))
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "extra") == expected


def test_boundary_tracks_all_vertices_over_window():
    instance = instance_fixture()
    mapping, bundle = _extra_check(instance, "boundary.stationary", {"vertex_ids": [1, 2], "tolerance": .01, "unit": "m"}, "vertex_positions", "probe")
    for t in (0, .5, 1):
        bundle["observations"].append(_row("vertex_positions", {"1": [0, 0, 0], "2": [t, 0, 0]}, t, "probe", unit="m"))
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "extra") == "FAIL"
    bundle["observations"][-1]["value"].pop("2")
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "extra") == "UNAVAILABLE"


def test_signed_surface_gap_not_equal_up_coordinates():
    instance = instance_fixture()
    mapping, bundle = _extra_check(instance, "spatial.order_gap", {"axis": "y", "sign": 1, "minimum": .1, "maximum": .3, "unit": "m"}, "bounds", subjects=["cloth", "ball"])
    bundle["observations"].extend([_row("bounds", {"min": [-1, 0, -1], "max": [1, .01, 1]}, subjects=["cloth-runtime"], unit="m"),
                                   _row("bounds", {"min": [-.1, .21, -.1], "max": [.1, .41, .1]}, unit="m")])
    report = evaluate_checks(instance, bundle, mapping, "loaded")
    assert status(report, "extra") == "PASS"
    bundle["observations"][-1]["value"]["min"][1] = -.1
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "extra") == "FAIL"


def test_contact_fraction_is_explicitly_sampled_not_continuous():
    instance = instance_fixture()
    mapping, bundle = _extra_check(instance, "interaction.contact_fraction", {"metric": "contact_count", "threshold": 0,
        "minimum_fraction": .8, "scope": "sampled"}, "contact", "probe", ["ball", "cloth"])
    for row in bundle["observations"]:
        if row["kind"] == "contact" and row["source_stage"] == "probe" and row["time"] == 0:
            row["value"] = 0
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "extra") == "FAIL"
    instance["checks"][-1]["parameters"]["scope"] = "continuous"
    refreeze(instance)
    mapping = mapping_fixture(instance)
    bundle.update(instance_digest=instance["instance_digest"], mapping_digest=digest(mapping))
    assert status(evaluate_checks(instance, bundle, mapping, "probe"), "extra") == "UNSUPPORTED"


def test_T08_merged_mesh_semantic_components_not_file_count():
    instance = instance_fixture()
    instance["roles"]["cloth"]["count"] = 2
    refreeze(instance)
    mapping = mapping_fixture(instance)
    mapping["roles"]["cloth"]["object_ids"] = ["mesh0/layer0", "mesh0/layer1"]
    bundle = observations_fixture(instance, mapping)
    for component in mapping["roles"]["cloth"]["object_ids"]:
        bundle["observations"].append(_row("object_state", {"present": True, "mode": "free_dynamics", "representation": "cloth"}, subjects=[component]))
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "objects") == "PASS"


def test_event_anchor_dependency_and_absence():
    instance = instance_fixture()
    instance["phases"]["after_contact"] = dict(instance["phases"]["probe"], start={"event_ref": "contact", "offset": .5})
    check = dict(copy.deepcopy(instance["checks"][2]), check_id="after", phase_ref="after_contact", dependencies=["contact"])
    instance["checks"].append(check)
    refreeze(instance)
    mapping = mapping_fixture(instance)
    report = evaluate_checks(instance, observations_fixture(instance, mapping), mapping, "probe")
    assert status(report, "after") == "PASS"
    report = evaluate_checks(instance, observations_fixture(instance, mapping, contact=0), mapping, "probe")
    assert status(report, "contact") == "FAIL" and status(report, "after") == "UNAVAILABLE"
    assert next(c for c in report["checks"] if c["check_id"] == "after")["reason"] == "dependency_not_established"


def test_T28_new_package_and_repository_keep_predicate_semantics(tmp_path):
    package = package_fixture()
    package["package_id"] = "another_synthetic_scene"
    instance = instantiate_task(registered(package))
    mapping = mapping_fixture(instance)
    mapping["repository_version"] = "different-fixture-repo"
    report = evaluate_checks(instance, observations_fixture(instance, mapping), mapping, "formal")
    assert report["summary"]["final_accepted"]
    assert {c["predicate_id"] for c in instance["checks"]} == {c["predicate_id"] for c in instance_fixture()["checks"]}


def test_T29_rigid_sequence_conversion_and_deformation_rejection(tmp_path):
    from clothbenchagent.capability_graph.trajectory_adapter import rigid_sequence_to_transforms
    first, second = tmp_path / "a.obj", tmp_path / "b.obj"
    first.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    second.write_text("v 2 0 0\nv 3 0 0\nv 2 1 0\nf 1 2 3\n")
    frames = [{"path": str(first), "time_seconds": 0}, {"path": str(second), "time_seconds": 1}]
    args = (frames, "cm", "m", [[1, 0, 0], [0, 0, 1], [0, 1, 0]], 1e-10, "synthetic fit tolerance", "linear",
            {"status": "supported", "modes": ["prescribed"], "interpolations": ["linear"]})
    result = rigid_sequence_to_transforms(*args)
    assert result["transforms"][1]["translation"][0] == pytest.approx(.02)
    assert result["interpolation"] == "linear" and result["mode"] == "prescribed"
    with pytest.raises(ValueError, match="free dynamics"):
        rigid_sequence_to_transforms(*args, body_mode="free_dynamics")
    second.write_text("v 2 0 0\nv 4 0 0\nv 2 1 0\nf 1 2 3\n")
    with pytest.raises(ValueError, match="deforming"):
        rigid_sequence_to_transforms(*args)
    second.write_text("v 0 0 0\nv 0 1 0\nv -1 0 0\nf 1 2 3\n")
    with pytest.raises(ValueError, match="intermediate geometry"):
        rigid_sequence_to_transforms(*args)


def test_T32_staged_motion_is_not_automatically_physics_extension():
    from clothbenchagent.capability_graph.trajectory_adapter import classify_motion_adaptation
    requirement = {"mode": "prescribed", "staged": True}
    capability = {"status": "supported", "modes": ["prescribed"], "features": ["staged_motion"]}
    assert classify_motion_adaptation(requirement, capability)["status"] == "ADAPT_SUPPORTED"
    assert classify_motion_adaptation({"mode": "free_dynamics"}, capability)["route"] == "separate_physics_authorization"
    assert classify_motion_adaptation(requirement, {})["status"] == "UNAVAILABLE"


def test_T33_poor_solver_metric_not_automatic_mapping_patch():
    instance = instance_fixture()
    mapping, bundle = _extra_check(instance, "metric.range", {"metric": "native_residual", "minimum": 0, "maximum": .01, "unit": "1"}, "metric", "formal")
    for t in (0, .5, 1, 1.5, 2):
        bundle["observations"].append(_row("metric", .5, t, "formal", metric="native_residual"))
    report = evaluate_checks(instance, bundle, mapping, "formal")
    assert not report["summary"]["final_accepted"]
    issue = next(i for i in build_diagnostic_feedback(report)["issues"] if i["check_id"] == "extra")
    assert issue["status"] == "FAIL" and issue["route"] == "retain_simulation_result"


def test_render_real_mesh_and_structured_visual_provenance(tmp_path):
    from clothbenchagent.scene_verifier.visual import render_geometry_views, validate_visual_observation
    mesh = tmp_path / "triangle.obj"
    mesh.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    execution = {"run_id": "synthetic-render-fixture", "candidate_digest": "candidate", "output_dir": str(tmp_path),
                 "artifacts": {"triangle.obj": {"sha256": file_digest(mesh)}}}
    frames = [{"time_seconds": 0, "objects": [{"path": "triangle.obj", "object_id": "ball-runtime", "coordinate_space": "world", "runtime_binding_ref": "fixture export map"}]}]
    cameras = [{"elevation_degrees": 90, "azimuth_degrees": 0, "dpi": 60}]
    renders = render_geometry_views(execution, frames, cameras, tmp_path / "renders")
    assert renders[0]["geometry_transforms_applied"] == []
    finding = {"check_id": "alignment", "objects": ["ball-runtime"], "frame_path": renders[0]["path"], "time_seconds": 0,
               "visible_observation": "triangle visible", "invisible_parts": [], "conflict": "identity", "confidence": 1, "status": "PASS"}
    result = validate_visual_observation(finding, renders, tmp_path / "renders", instance_fixture(), "candidate")
    assert "confidence" not in result and "status" not in result
    finding["time_seconds"] = 5
    with pytest.raises(ValueError, match="provenance"):
        validate_visual_observation(finding, renders, tmp_path / "renders", instance_fixture(), "candidate")


def test_masked_source_payload_not_in_agent_context():
    from clothbenchagent.agent_run import build_scene_agent_context
    instance = instance_fixture()
    instance["sources"]["private"] = {"visibility": "evaluation", "text": "hidden exact answer"}
    refreeze(instance)
    view = build_scene_agent_context(instance)
    assert "hidden exact answer" not in json.dumps(view)


def test_summary_keeps_fixture_separate_and_independent_denominators(tmp_path):
    from clothbenchagent.evaluation.scene_packages import summarize_scene_runs, score_independent_labels
    session = session_fixture(tmp_path)
    session.run()
    summary = summarize_scene_runs([session.root])
    assert summary["cohorts"]["synthetic_fixture"]["runs"] == 1
    assert summary["cohorts"]["synthetic_fixture"]["complete_final_observations"] == 1
    assert summary["cohorts"]["synthetic_fixture"]["checking_seconds"] > 0
    assert "measured_solver_run" not in summary["cohorts"]
    with pytest.raises(ValueError):
        summarize_scene_runs([session.root, session.root])
    scores = score_independent_labels([{"case_id": "a", "status": "UNAVAILABLE"}], [{"case_id": "a", "truth": "FAIL", "reviewer": "independent fixture"}])
    assert scores["failure_detection"]["numerator"] == 0 and scores["decidable_coverage"]["value"] == 0


def test_old_inputs_without_new_probe_do_not_grant_new_protocol_gate(tmp_path):
    from clothbenchagent.scene_verifier.repair_guard import validate_formal_execution_gate
    from .test_repair_guard import _fixture
    from clothbenchagent.utils import read_json, write_json, write_yaml
    from clothbenchagent.contracts.validate_contract import load_contract
    root, agent, solver = _fixture(tmp_path)
    contract = load_contract(root / "contracts" / "task_contract.yaml")
    contract["execution_policy"]["evidence_protocol"] = "frozen-scene-v1"
    write_yaml(root / "contracts" / "task_contract.yaml", contract)
    write_json(agent / "formal_execution_gate.json", {"formal_execution_allowed": "yes", "repair_guard_status": "PASS_AFTER_REPAIR"})
    assert validate_formal_execution_gate(root)["formal_execution_allowed"] == "no"


def test_cli_draft_rejected_and_cards_exported(tmp_path):
    from clothbenchagent.cli import main
    package = package_fixture()
    package["definition_status"] = "draft"
    path = tmp_path / "package.json"
    path.write_text(json.dumps(package))
    assert main(["scene-package", "validate", str(path)]) == 2
    assert main(["scene-package", "cards", "--output", str(tmp_path / "cards.json")]) == 0
    assert "motion.displacement" in json.loads((tmp_path / "cards.json").read_text())


def test_json_shape_errors_reported_not_unhandled(tmp_path):
    for field, value in (("roles", []), ("checks", "wrong"), ("parameters", 5), ("requirements", [None])):
        package = package_fixture()
        package[field] = value
        assert not validate_scene_package(package)["execution_ready"]
    malformed = tmp_path / "array.json"
    malformed.write_text("[1, 2, 3]")
    assert not validate_scene_package(malformed)["execution_ready"]


def test_legacy_numeric_axis_and_zero_json_contact_regressions():
    from clothbenchagent.scene_verifier.verify import _numeric_displacement, _explicit_contact_proxy_status, _status
    assert _explicit_contact_proxy_status('{"contact_count": 0}') is False
    assert _explicit_contact_proxy_status('{"contact_count": "0.0"}') is False
    assert _explicit_contact_proxy_status('{"contact_count": "bad"}') is None
    assert _numeric_displacement([{"z": "1"}, {"z": "0"}], ["y"]) is None


def test_failure_evidence_reused_without_second_process(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    assert session.run()["status"] == "FAIL"
    session.evaluate_stage("loaded")
    assert session.solver_executions == 1


def test_preapproved_extension_is_budgeted_and_not_a_repair(tmp_path):
    session = session_fixture(tmp_path)
    # A short observation command emits only t=0 for the probe. The explicitly
    # registered extension uses the same simulation config and complete clock.
    stage = session.plan["stages"]["probe"]
    extension = dict(copy.deepcopy(stage), restart_mode="from_start")
    executable, script = stage["argv"]
    stage["argv"] = [executable, "-c", "import os,runpy; os.environ['CBA_STAGE']='loaded'; runpy.run_path({!r})".format(script)]
    stage["extensions"] = [extension]
    result = session.run()
    assert result["status"] == "ACCEPTED" and result["solver_executions"] == 4
    assert result["repair_attempts"] == 0


def test_complete_absent_event_never_uses_extension(tmp_path):
    session = session_fixture(tmp_path, late_contact=0)
    session.plan["stages"]["formal"]["extensions"] = [dict(copy.deepcopy(session.plan["stages"]["formal"]), restart_mode="from_start")]
    result = session.run()
    assert result["status"] == "FAIL" and result["solver_executions"] == 3


def test_native_z_up_is_normalized_without_changing_y_up_task(tmp_path):
    from clothbenchagent.scene_verifier.observations import extract_observations
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    source_bundle = observations_fixture(instance, mapping, axis="z", unit="cm")
    rows = []
    for row in source_bundle["observations"]:
        if row["source_stage"] == "probe":
            row = dict(row, time_unit="s")
            rows.append(row)
    path = tmp_path / "native.json"
    path.write_text(json.dumps({"observations": rows}))
    execution = {"run_id": "conversion-fixture", "stage": "probe", "instance_digest": instance["instance_digest"], "candidate_digest": mapping["candidate_digest"],
                 "combo_id": mapping["combo_id"], "mapping_digest": digest(mapping), "artifacts": {"native.json": {"sha256": file_digest(path)}}}
    source = {"path": "native.json", "origin": "runtime_export", "adapter_id": "runtime-json-v1",
              "coordinate_transform": {"basis": [[1, 0, 0], [0, 0, 1], [0, 1, 0]], "translation": [0, 0, 0], "unit": "m", "source_ref": "fixture axis convention"}}
    bundle = extract_observations(instance, mapping, execution, tmp_path, [source])
    loaded = [row for row in observations_fixture(instance, mapping)["observations"] if row["source_stage"] == "loaded"]
    bundle["observations"].extend(loaded)
    report = evaluate_checks(instance, bundle, mapping, "probe")
    assert status(report, "motion") == "PASS"
    assert instance["checks"][2]["parameters"]["axis"] == "y"


def test_complete_runtime_inventory_absence_is_failure(tmp_path):
    from clothbenchagent.scene_verifier.observations import extract_observations
    instance, mapping = instance_fixture(), mapping_fixture(instance_fixture())
    path = tmp_path / "objects.json"
    path.write_text(json.dumps({"complete": True, "objects": [], "time": 0, "time_unit": "s"}))
    execution = {"run_id": "empty-inventory", "stage": "loaded", "instance_digest": instance["instance_digest"], "candidate_digest": mapping["candidate_digest"],
                 "combo_id": mapping["combo_id"], "mapping_digest": digest(mapping), "artifacts": {"objects.json": {"sha256": file_digest(path)}}}
    bundle = extract_observations(instance, mapping, execution, tmp_path,
        [{"path": "objects.json", "origin": "runtime_export", "adapter_id": "runtime-inventory-json-v1"}])
    assert status(evaluate_checks(instance, bundle, mapping, "loaded"), "objects") == "FAIL"


def test_nested_parent_replace_cannot_hide_protected_fields():
    from clothbenchagent.scene_verifier.skill_handoff import _changed_json_fields, _protected_path
    fields = _changed_json_fields({"material": {}}, {"material": {"friction_coefficient": None}})
    assert any(_protected_path(path, {}, "config") for path in fields)


def test_source_anchor_must_actually_exist(tmp_path):
    from clothbenchagent.capability_graph.adapter_check import validate_mapping_bindings
    session = session_fixture(tmp_path)
    session.capabilities["capabilities"][0]["source_refs"][0]["symbol"] = "invented_function"
    assert not validate_mapping_bindings(session.instance, session.mapping_definition, session.capabilities, session.repository_root)["valid"]


def test_parser_reaudit_of_all_stages_uses_no_new_process(tmp_path):
    from clothbenchagent.scene_verifier.session import reparse_execution
    session = session_fixture(tmp_path)
    session.run()
    sources = {stage: config["sources"] for stage, config in session.plan["stages"].items()}
    report = reparse_execution(session.instance, session.current_mapping, session.executions, sources, tmp_path / "reaudit")
    assert report["summary"]["final_accepted"]
    assert session.solver_executions == 3
    assert json.loads((tmp_path / "reaudit" / "reaudit_provenance.json").read_text())["new_solver_executions"] == 0


def test_primary_cli_prepares_without_execution_then_runs_fixture(tmp_path):
    from clothbenchagent.cli import main
    session = session_fixture(tmp_path)
    record = tmp_path / "registered.json"
    record.write_text(json.dumps(registered(package_fixture())))
    args = ["scene-package", "run", str(record), "--input-inventory", str(session.root / "input_inventory.json"),
            "--mapping", str(session.root / "mapping_plan.json"), "--capabilities", str(session.root / "capabilities.json"),
            "--plan", str(session.root / "execution_plan.json"), "--repository-root", str(session.repository_root), "--output", str(tmp_path / "cli_run")]
    assert main(args) == 0
    assert not (tmp_path / "cli_run").exists()
    assert (tmp_path / "cli_run.agent-context.json").exists()
    assert main(args + ["--execute"]) == 0
    assert json.loads((tmp_path / "cli_run" / "run_card.json").read_text())["status"] == "ACCEPTED"
    plan = dict(session.plan, agent_isolation_reviewed=True)
    (tmp_path / "reviewed_plan.json").write_text(json.dumps(plan))
    (tmp_path / "bad_command.json").write_text('{"not": "an argv list"}')
    args[args.index("--plan") + 1] = str(tmp_path / "reviewed_plan.json")
    args[args.index("--output") + 1] = str(tmp_path / "bad_provider_run")
    assert main(args + ["--execute", "--proposal-command", str(tmp_path / "bad_command.json")]) == 2
    card = json.loads((tmp_path / "bad_provider_run" / "run_card.json").read_text())
    assert card["status"] == "ERROR" and card["solver_executions"] == 0


def test_harness_record_and_raw_output_tampering_block_permits(tmp_path):
    session = session_fixture(tmp_path)
    session.run()
    execution = session.executions[1]
    raw = Path(execution["output_dir"]) / "raw.json"
    raw.write_text("{}")
    assert not session.has_permit("probe")
    (session.root / "events" / "0000.json").write_text("{}")
    with pytest.raises(ValueError, match="tampered"):
        session.has_permit("formal")


def test_visual_model_cannot_clear_its_own_conflict():
    instance, mapping = instance_fixture(), mapping_fixture(instance_fixture())
    finding = {"check_id": "alignment", "conflict": "identity", "evidence_refs": [{"path": "frame.png"}], "resolution": "model says cleared"}
    report = evaluate_checks(instance, observations_fixture(instance, mapping), mapping, "loaded", [finding])
    assert status(report, "alignment") == "UNAVAILABLE"


def test_timeout_archived_as_execution_error_not_mapping_failure(tmp_path):
    session = session_fixture(tmp_path)
    executable = session.plan["stages"]["loaded"]["argv"][0]
    session.plan["stages"]["loaded"]["argv"] = [executable, "-c", "import time; time.sleep(2)"]
    session.plan["stages"]["loaded"]["timeout_seconds"] = .05
    result = session.run()
    assert result["status"] == "ERROR" and result["solver_executions"] == 1
    assert session.executions[0]["timed_out"]
    assert all(c["status"] != "FAIL" for c in session.reports[0]["checks"])


def test_strict_finalize_failure_still_builds_archive(tmp_path):
    from clothbenchagent.run_case import create_run_case
    repository = tmp_path / "repo"
    repository.mkdir()
    (repository / "README.md").write_text("Synthetic framework smoke fixture, no solver.\n")
    manifest = create_run_case(str(repository), "SyntheticFixture", "creep_test", mode="execute",
        agent_backend="custom", run_root=str(tmp_path / "runs"), run_label="failure_archive_fixture",
        execute_agent=True, auto_finalize=True, agent_command="{} -c 'import sys; sys.stdin.read()'".format(sys.executable))
    assert manifest["auto_finalize_returncode"] != 0
    root = Path(manifest["run_dir"])
    archive = json.loads((root / "finalization_archive.json").read_text())
    assert archive["finalization_returncode"] != 0
    assert (root / "artifact_pack" / "artifact_manifest.csv").is_file()


def test_finalize_timeout_reason_and_legacy_card_inventory_preserved(tmp_path, monkeypatch):
    import clothbenchagent.run_case as run_case
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("fixture-finalize", .1)
    monkeypatch.setattr(run_case, "_run_subprocess", timeout)
    cards = tmp_path / "run_cards"
    cards.mkdir()
    (cards / "run_card_summary.csv").write_text("run_card_id\nfixture\n")
    manifest = {"run_dir": str(tmp_path), "finalize_after_agent": str(tmp_path / "not_launched")}
    result = run_case._auto_finalize(manifest, timeout=.1)
    archive = json.loads((tmp_path / "finalization_archive.json").read_text())
    assert result.returncode == 124 and "timeout" in archive["error"]
    assert archive["report_presence"]["run_card"]
    assert "scene_checks" in archive["missing_reports"]
    assert any(row["path"] == "run_case_status.json" for row in archive["artifact_inventory"])


def test_changed_checker_cannot_reuse_cached_pass(tmp_path, monkeypatch):
    import clothbenchagent.scene_verifier.versioning as versioning
    session = session_fixture(tmp_path)
    session.run()
    monkeypatch.setattr(versioning, "checker_code_digest", lambda: "different-checker")
    with pytest.raises(ValueError, match="checker/adapter/controller changed"):
        session.evaluate_stage("formal")


def test_pending_author_semantics_not_cleared_by_definition_status():
    package = package_fixture()
    package["roles"]["ball"]["confirmation_needed"] = "free dynamics versus prescribed not confirmed"
    report = validate_scene_package(package)
    assert not report["execution_ready"]
    assert any(i["category"] == "author_confirmation" for i in report["issues"])


def test_new_legacy_prompt_policy_cannot_delegate_solver_permission():
    from clothbenchagent.agent_run import _execution_policy
    assert "no agent-owned execution" in _execution_policy("execute", "frozen-scene-v1")["allow_solver_execution"]
    assert _execution_policy("plan", "frozen-scene-v1")["allow_solver_execution"] == "no"


def test_unrecorded_measured_environment_blocks_before_process(tmp_path):
    session = session_fixture(tmp_path)
    session.plan["evidence_basis"] = "measured_solver_run"
    result = session.run()
    assert result["status"] == "ERROR" and result["solver_executions"] == 0
    assert "cohort/hardware/runtime settings" in result["reason"]


def test_procedure_requires_its_observation_kind():
    from clothbenchagent.scene_verifier.skill_handoff import select_procedures
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    feedback = build_diagnostic_feedback(evaluate_checks(instance, observations_fixture(instance, mapping, offset=1), mapping, "loaded"))
    assert select_procedures(feedback, mapping)[0]["eligible"]
    feedback["issues"][0]["observed_evidence_kinds"] = ["metric"]
    assert not select_procedures(feedback, mapping)[0]["eligible"]


def test_removed_input_during_fixture_execution_still_records_process(tmp_path):
    session = session_fixture(tmp_path)
    executable = session.plan["stages"]["loaded"]["argv"][0]
    session.plan["stages"]["loaded"]["argv"] = [executable, "-c", "from pathlib import Path; Path('config.json').unlink()"]
    result = session.run()
    assert result["status"] == "ERROR" and result["solver_executions"] == 1
    assert len(session.executions) == 1 and not session.executions[0]["inputs_unchanged"]
    assert "cannot revalidate execution inputs" in session.executions[0]["error"]
