"""Intervention plumbing with synthetic processes; no models/physics experiments."""
import copy
import json
from pathlib import Path
import shutil
import sys

import pytest

from .test_scene_package_pipeline import (tmp_path, instance_fixture, package_fixture, registered,
                                         session_fixture, proposal_fixture)
from clothbenchagent import skill_runtime as runtime
from clothbenchagent.agent_run import build_scene_agent_context, SceneProposalCommand, create_agent_run_bundle
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.skill_handoff import select_procedures
from clothbenchagent.scene_verifier.versioning import checker_code_digest


REPOSITORY = Path(__file__).resolve().parents[1]


def baseline_proposal(session, context, value=0):
    proposal = proposal_fixture(session, context, value)
    proposal.pop("procedure_id")
    proposal.pop("procedure_version")
    return proposal


def forbid_skill_reads(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("off arm attempted to load or route through Skill")
    for name in ("load_skill_bundle", "load_procedures", "build_skill_context", "export_skill"):
        monkeypatch.setattr(runtime, name, forbidden)
    from clothbenchagent.scene_verifier import session as module
    monkeypatch.setattr(module, "select_procedures", forbidden)


@pytest.mark.parametrize("mode", [None, False, 1, "OFF", "auto"])
def test_invalid_modes_do_not_silently_enable_or_disable(mode):
    with pytest.raises(ValueError, match="skill_mode"):
        runtime.skill_treatment(mode)
    with pytest.raises(ValueError, match="skill_mode"):
        build_scene_agent_context(instance_fixture(), skill_mode=mode)


def test_common_context_protocol_and_frozen_task_are_identical(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    feedback = build_diagnostic_feedback(session.evaluate_stage("loaded"))
    selections = select_procedures(feedback, session.current_mapping)
    on = build_scene_agent_context(session.instance, session.current_mapping, feedback, selections,
                                   repair_policy=session.plan["repair_policy"])
    off = build_scene_agent_context(session.instance, session.current_mapping, feedback, skill_mode="off",
                                    repair_policy=session.plan["repair_policy"])
    assert on["skill"] and off["skill"] is None and off["procedures"] == []
    for field in ("skill", "skill_mode", "procedures"):
        on.pop(field)
        off.pop(field)
    assert on == off
    assert off["repair_policy"] == session.plan["repair_policy"]
    assert "proposal_contract" in off
    with pytest.raises(ValueError, match="procedure selections"):
        build_scene_agent_context(session.instance, feedback=feedback, procedures=selections, skill_mode="off")


def test_off_never_reads_bundle_and_can_complete_a_repair(tmp_path, monkeypatch):
    forbid_skill_reads(monkeypatch)
    session = session_fixture(tmp_path, offset=1, skill_mode="off")
    received = []
    def provider(context):
        received.append(copy.deepcopy(context))
        assert context["skill"] is None and context["procedures"] == []
        return baseline_proposal(session, context)
    result = session.run(provider)
    assert result["status"] == "ACCEPTED", result
    assert result["skill_mode"] == "off" and result["scene_mapping_skill"] is None
    assert result["agent_calls"] == result["agent_context_calls"] == result["repair_attempts"] == 1
    assert result["skill_context_calls"] == 0 and result["solver_executions"] == 4
    assert json.loads((session.root / "agent_contexts/call_1.json").read_text()) == received[0]
    assert not any(event["event"] in ("skill_routing", "skill_context_supplied") for event in session.events)
    patch = json.loads((session.root / "repairs/attempt_1.json").read_text())
    assert patch["procedure_id"] is None and patch["skill_mode"] == "off"


def test_off_first_pass_and_on_first_pass_keep_distinct_identity(tmp_path):
    on = session_fixture(tmp_path)
    off = SceneSession(tmp_path / "off", on.instance, on.files, on.mapping_definition,
                       on.capabilities, on.plan, on.repository_root, skill_mode="off")
    on_result, off_result = on.run(), off.run()
    assert on_result["status"] == off_result["status"] == "ACCEPTED"
    assert on_result["checker_code_digest"] == off_result["checker_code_digest"]
    assert on_result["instance_digest"] == off_result["instance_digest"]
    assert on_result["budgets"] == off_result["budgets"]
    assert on_result["candidate_digest"] != off_result["candidate_digest"]
    assert on_result["treatment_digest"] != off_result["treatment_digest"]
    assert on_result["skill_context_calls"] == off_result["skill_context_calls"] == 0
    for stage in ("loaded", "probe", "formal"):
        assert on.permits[stage]["treatment_digest"] != off.permits[stage]["treatment_digest"]
    off.evaluate_stage("formal")
    assert off.solver_executions == 3


@pytest.mark.parametrize("failure", ["no_op", "outside_allowlist", "protected_physics", "missing_cause", "stale_diagnosis", "claims_skill"])
def test_off_preserves_patch_guards_and_three_shared_attempts(tmp_path, failure):
    session = session_fixture(tmp_path, offset=1, skill_mode="off")
    if failure == "protected_physics":
        path = Path(session.files["config"]["path"])
        config = json.loads(path.read_text())
        config["density"] = 1000
        path.write_text(json.dumps(config))
        session.plan["repair_policy"]["allowed_json_fields"]["config"].append("/density")
    initial = Path(session.files["config"]["path"]).read_bytes()
    def provider(context):
        proposal = baseline_proposal(session, context, 1 if failure == "no_op" else 0)
        if failure == "outside_allowlist":
            proposal["operations"][0]["pointer"] = "/late_contact"
        elif failure == "protected_physics":
            proposal["operations"][0].update(pointer="/density", before=1000, after=1)
        elif failure == "missing_cause":
            proposal["cause_evidence"] = []
        elif failure == "stale_diagnosis":
            proposal["check_report_digest"] = "old"
        elif failure == "claims_skill":
            proposal["procedure_id"] = "mapping.world_transform"
        return proposal
    result = session.run(provider)
    assert result["status"] == "BUDGET_EXHAUSTED", result
    assert result["repair_attempts"] == result["agent_calls"] == 3
    assert result["solver_executions"] == 1 and result["skill_context_calls"] == 0
    assert Path(session.files["config"]["path"]).read_bytes() == initial


def test_off_does_not_turn_missing_observations_into_mapping_repairs(tmp_path):
    session = session_fixture(tmp_path, skill_mode="off")
    session.plan["stages"]["loaded"]["sources"][0]["path"] = "missing.json"
    def provider(context):
        pytest.fail("missing observations must not be routed as a mapping failure")
    result = session.run(provider)
    assert result["status"] != "ACCEPTED" and result["agent_calls"] == 0


@pytest.mark.parametrize("target", ["record", "attribute", "context"])
def test_off_treatment_and_context_cannot_change_under_old_permits(tmp_path, target):
    session = session_fixture(tmp_path, offset=1, skill_mode="off")
    assert session.run(lambda ctx: baseline_proposal(session, ctx))["status"] == "ACCEPTED"
    if target == "attribute":
        with pytest.raises(AttributeError):
            session.skill_mode = "on"
        session._skill_mode = "on"  # deliberate bypass still caught by authority
    else:
        path = session.root / ("skill_treatment.json" if target == "record" else "agent_contexts/call_1.json")
        data = json.loads(path.read_text())
        data["skill_mode"] = "on"
        path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        session.evaluate_stage("formal")
    assert session.solver_executions == 4


def test_skill_change_does_not_change_common_checker_or_off_permit(tmp_path, monkeypatch):
    snapshot = tmp_path / "skill"
    runtime.export_skill(snapshot)
    monkeypatch.setattr(runtime, "SKILL_ROOT", snapshot)
    session = session_fixture(tmp_path, skill_mode="off")
    session.run()
    before = checker_code_digest()
    (snapshot / "SKILL.md").write_text("malformed Skill must not affect off")
    assert checker_code_digest() == before
    assert session.has_permit("formal")


@pytest.mark.parametrize("tamper", [False, True])
def test_external_off_has_no_export_or_inherited_skill_path(tmp_path, monkeypatch, tamper):
    forbid_skill_reads(monkeypatch)
    monkeypatch.setenv("CBA_SKILL_DIR", "/stale/on/arm/skill")
    session = session_fixture(tmp_path, offset=1, skill_mode="off")
    feedback = build_diagnostic_feedback(session.evaluate_stage("loaded"))
    proposal = baseline_proposal(session, {"feedback": feedback})
    script = '''import json, os, pathlib, sys
context_path = pathlib.Path(os.environ["CBA_CONTEXT_PATH"])
context = json.loads(context_path.read_text())
assert os.environ["CBA_SKILL_MODE"] == "off"
assert "CBA_SKILL_DIR" not in os.environ
assert context["skill"] is None and context["procedures"] == []
assert not (context_path.parent / "skill").exists()
pathlib.Path(os.environ["CBA_PROPOSAL_PATH"]).write_text(sys.argv[1])
if sys.argv[2] == "tamper":
    context_path.write_text("{}")
'''
    command = tmp_path / "command.json"
    command.write_text(json.dumps([sys.executable, "-c", script, json.dumps(proposal), "tamper" if tamper else "ok"]))
    provider = SceneProposalCommand(command, session.root / "external", session.repository_root, 20)
    result = session.run(provider)
    assert result["status"] == ("ERROR" if tamper else "ACCEPTED"), result
    assert not (session.root / "external/call_1/skill").exists()
    assert result["skill_context_calls"] == 0


def test_cli_off_preparation_execution_and_mode_mismatch(tmp_path, monkeypatch):
    from clothbenchagent.cli import main
    forbid_skill_reads(monkeypatch)
    session = session_fixture(tmp_path, skill_mode="off")
    record = tmp_path / "registered.json"
    record.write_text(json.dumps(registered(package_fixture())))
    output = tmp_path / "cli-off"
    args = ["scene-package", "run", str(record), "--input-inventory", str(session.root / "input_inventory.json"),
            "--mapping", str(session.root / "mapping_plan.json"), "--capabilities", str(session.root / "capabilities.json"),
            "--plan", str(session.root / "execution_plan.json"), "--repository-root", str(session.repository_root),
            "--output", str(output), "--skill", "off"]
    assert main(args) == 0
    context = json.loads(Path(str(output) + ".agent-context.json").read_text())
    assert context["skill"] is None and not Path(str(output) + ".skill").exists()
    assert not output.exists()
    assert main(args + ["--execute"]) == 0
    assert json.loads((output / "run_card.json").read_text())["skill_mode"] == "off"
    # A stale prepared identity is rejected before starting another session.
    path = Path(str(output) + ".prepared.json")
    data = json.loads(path.read_text())
    data["skill_treatment"]["skill_mode"] = "on"
    path.write_text(json.dumps(data))
    assert main(args + ["--execute"]) == 2


def test_legacy_off_omits_added_skill_and_rejects_mode_reuse(tmp_path, monkeypatch):
    forbid_skill_reads(monkeypatch)
    workspace = tmp_path / "workspace"
    shutil.copytree(str(REPOSITORY / "examples/minimal_workspace"), str(workspace))
    run = create_agent_run_bundle(workspace, "demo_drag_case", str(tmp_path), mode="plan", run_label="off", skill_mode="off")
    task = json.loads((run / "command_manifest.json").read_text())
    assert task["skill_mode"] == "off" and task["scene_mapping_skill"] is None
    assert "$scene-mapping" not in (run / "agent_prompt.md").read_text()
    assert not (run / "skills").exists() and not (run / "scene_mapping_skill_context.json").exists()
    with pytest.raises(ValueError, match="new run label"):
        create_agent_run_bundle(workspace, "demo_drag_case", str(tmp_path), mode="plan", run_label="off", skill_mode="on")


def test_summary_separates_on_off_and_unrecorded_runs(tmp_path):
    from clothbenchagent.evaluation.scene_packages import summarize_scene_runs
    roots = []
    for mode, name in (("on", "on"), ("off", "off"), ("on", "old")):
        directory = tmp_path / name
        directory.mkdir()
        session = session_fixture(directory, skill_mode=mode)
        session.run()
        roots.append(session.root)
        if name == "old":
            path = session.root / "run_card.json"
            card = json.loads(path.read_text())
            card.pop("skill_mode")
            card.pop("treatment_digest")
            path.write_text(json.dumps(card))
    summary = summarize_scene_runs(roots)
    groups = summary["cohorts"]["synthetic_fixture"]["skill_treatments"]
    assert len(groups) == 3
    assert {g["skill_mode"] for g in groups.values()} == {"on", "off", "unrecorded"}
    assert all(g["runs"] == 1 and g["accepted"] == 1 for g in groups.values())
    path = roots[0] / "run_card.json"
    card = json.loads(path.read_text())
    card["skill_mode"] = "off"
    path.write_text(json.dumps(card))
    with pytest.raises(ValueError, match="inconsistent Skill treatment"):
        summarize_scene_runs(roots)


@pytest.mark.parametrize("entry", ["agent-run", "run-case"])
@pytest.mark.parametrize("mode", ["on", "off"])
def test_legacy_cli_forwards_explicit_switch(tmp_path, monkeypatch, entry, mode):
    from clothbenchagent import cli
    received = []
    def bundle(**kwargs):
        received.append(kwargs)
        return tmp_path
    def run_case(**kwargs):
        received.append(kwargs)
        return {key: str(tmp_path) for key in ("run_dir", "workspace", "canonical_scene_spec", "agent_prompt", "finalize_after_agent")}
    if entry == "agent-run":
        monkeypatch.setattr(cli, "create_agent_run_bundle", bundle)
        args = [entry, str(tmp_path), "--case", "demo_drag_case"]
    else:
        monkeypatch.setattr(cli, "create_run_case", run_case)
        args = [entry, "--case", "creep_test", "--solver-name", "SyntheticFixture"]
    assert cli.main(args + ["--solver-repo", str(tmp_path), "--mode", "plan", "--skill", mode]) == 0
    assert received[0]["skill_mode"] == mode


def test_prepared_on_cannot_be_executed_as_off(tmp_path):
    from clothbenchagent.run_case import run_scene_package
    session = session_fixture(tmp_path)
    record = tmp_path / "record.json"
    record.write_text(json.dumps(registered(package_fixture())))
    output = tmp_path / "prepared-on"
    args = [record, None, None, session.root / "input_inventory.json", session.root / "mapping_plan.json",
            session.root / "capabilities.json", session.root / "execution_plan.json", session.repository_root, output]
    prepared = run_scene_package(*args)
    assert prepared["skill_mode"] == "on"
    with pytest.raises(ValueError, match="different Skill treatment"):
        run_scene_package(*args, execute=True, skill_mode="off")
    assert not output.exists()
