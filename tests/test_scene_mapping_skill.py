"""Skill delivery/identity contracts. No language model or physics solver runs."""
import copy
import fnmatch
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
import yaml

from .test_scene_package_pipeline import (tmp_path, instance_fixture, mapping_fixture, session_fixture, proposal_fixture)
from clothbenchagent.agent_run import build_scene_agent_context, SceneProposalCommand, create_agent_run_bundle
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback
from clothbenchagent.scene_verifier.skill_handoff import select_procedures
from clothbenchagent import skill_runtime as runtime


REPOSITORY = Path(__file__).resolve().parents[1]


def _feedback():
    return {"issues": [{"check_id": "placement", "family": "spatial", "stage": "loaded", "route": "investigate_mapping",
                        "binding_refs": [{"representation": "cloth", "verified_features": ["world_transform"]}],
                        "evidence_refs": [{"path": "actual-output.json"}], "observed_evidence_kinds": ["position"]}]}


def test_skill_is_real_self_contained_entrypoint_and_links():
    bundle = runtime.load_skill_bundle()
    assert bundle["name"] == "scene-mapping" and bundle["version"] == "0.8.0"
    assert len(bundle["procedures"]) == 4
    assert bundle["bundle_digest"] == digest(bundle["file_hashes"])
    for name, content in bundle["resource_texts"].items():
        assert "/home/gts/" not in content  # no historic machine/target paths
        if not name.endswith(".md"):
            continue
        for link in re.findall(r"\]\(([^)]+)\)", content):
            assert not link.startswith(("http:", "https:", "file:"))
            target = (runtime.SKILL_ROOT / name).parent / link.split("#")[0]
            assert target.resolve().is_file(), (name, link)
            assert runtime.SKILL_ROOT.resolve() in target.resolve().parents
    interface = yaml.safe_load(bundle["resource_texts"]["agents/openai.yaml"])["interface"]
    assert 25 <= len(interface["short_description"]) <= 64
    assert "$scene-mapping" in interface["default_prompt"]


def test_initial_context_injects_entrypoint_and_task_references():
    instance = instance_fixture()
    context = build_scene_agent_context(instance)
    bundle = runtime.load_skill_bundle()
    assert context["skill"]["resources"]["SKILL.md"] == bundle["resource_texts"]["SKILL.md"]
    assert "references/repository-discovery.md" in context["skill"]["resources"]
    assert "references/material-selection.md" in context["skill"]["resources"]
    assert "references/framework-handoff.md" in context["skill"]["resources"]
    assert not any("/procedures/" in name for name in context["skill"]["resources"])
    assert context["frozen_instance_digest"] == instance["instance_digest"]
    assert context["skill"]["delivery_status"] == "context_supplied_not_proof_of_model_use"


def test_repair_context_loads_only_eligible_procedure_details():
    feedback = _feedback()
    selections = select_procedures(feedback, {})
    context = build_scene_agent_context(instance_fixture(), feedback=feedback, procedures=selections)
    paths = context["skill"]["loaded_resource_paths"]
    assert "references/diagnosis.md" in paths
    assert "references/procedures/world-transform.md" in paths
    assert "references/procedures/motion-binding.md" not in paths
    assert "references/repository-discovery.md" not in paths
    assert selections[0]["eligible"][0] == next(p for p in runtime.load_procedures() if p['procedure_id'] == 'mapping.world_transform')


def test_unknown_repository_does_not_disable_generic_procedures():
    first = select_procedures(_feedback(), {"repository": "a-completely-new-solver"})
    second = select_procedures(_feedback(), {"repository": "another-unseen-solver"})
    assert first == second and first[0]["eligible"]


@pytest.mark.parametrize("missing", ["verified_features", "evidence_refs", "observed_evidence_kinds"])
def test_missing_applicability_evidence_never_loads_a_repair_recipe(missing):
    feedback = _feedback()
    if missing == "verified_features":
        feedback["issues"][0]["binding_refs"][0][missing] = []
    else:
        feedback["issues"][0][missing] = []
    selections = select_procedures(feedback, {})
    assert not selections[0]["eligible"]
    context = runtime.build_skill_context("diagnostic_scene_repair", selections)
    assert not any("/procedures/" in name for name in context["resources"])


def test_registry_is_single_source_and_changes_are_not_cached(tmp_path, monkeypatch):
    snapshot = tmp_path / "skill"
    runtime.export_skill(snapshot)
    monkeypatch.setattr(runtime, "SKILL_ROOT", snapshot)
    before = runtime.skill_identity()["bundle_digest"]
    path = snapshot / "procedures.json"
    registry = json.loads(path.read_text())
    next(p for p in registry['procedures'] if p['procedure_id'] == 'mapping.world_transform')['required_capabilities'] = ['another_verified_capability']
    path.write_text(json.dumps(registry))
    assert runtime.skill_identity()["bundle_digest"] != before
    assert not select_procedures(_feedback(), {})[0]["eligible"]


def test_stale_or_modified_selected_card_not_injected():
    selections = select_procedures(_feedback(), {})
    selections[0]["eligible"][0]["version"] = "old-version"
    with pytest.raises(ValueError, match="differs from the packaged"):
        runtime.build_skill_context("diagnostic_scene_repair", selections)


@pytest.mark.parametrize("corruption", ["traversal", "duplicate", "symlink", "unlisted", "version", "missing", "operation"])
def test_invalid_bundle_fails_closed(tmp_path, corruption):
    snapshot = tmp_path / "skill"
    runtime.export_skill(snapshot)
    manifest_path = snapshot / "skill.json"
    manifest = json.loads(manifest_path.read_text())
    if corruption == "traversal":
        manifest["resources"].append("../outside.md")
    elif corruption == "duplicate":
        manifest["resources"].append("SKILL.md")
    elif corruption == "version":
        manifest["version"] = "inconsistent"
    elif corruption == "symlink":
        outside = tmp_path / "outside.md"
        outside.write_text("not a packaged file")
        (snapshot / "redirect.md").symlink_to(outside)
        manifest["resources"].append("redirect.md")
    elif corruption == "unlisted":
        (snapshot / "private-answer.md").write_text("not allowed")
    elif corruption == "missing":
        manifest["resources"].append("nonexistent.md")
    else:
        path = snapshot / "procedures.json"
        registry = json.loads(path.read_text())
        registry["procedures"][0]["allowed_operations"] = ["arbitrary_source_patch"]
        path.write_text(json.dumps(registry))
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        runtime.load_skill_bundle(snapshot)


def test_export_is_portable_idempotent_and_never_overwrites(tmp_path):
    snapshot = tmp_path / "skill"
    first = runtime.export_skill(snapshot)
    assert runtime.export_skill(snapshot) == first
    assert runtime.skill_identity(runtime.load_skill_bundle(snapshot)) == runtime.skill_identity()
    resource = snapshot / "references/common-checks.md"
    resource.write_text("user revision")
    with pytest.raises(ValueError, match="different content"):
        runtime.export_skill(snapshot)
    assert resource.read_text() == "user revision"
    with pytest.raises(ValueError, match="changed since context"):
        runtime.export_skill(tmp_path / "new", expected_digest="stale")
    assert not (tmp_path / "new").exists()


def test_export_rejects_redirected_destination(tmp_path):
    destination = tmp_path / "destination"
    destination.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(destination, target_is_directory=True)
    with pytest.raises(ValueError, match="destination symlink"):
        runtime.export_skill(alias / "skill")
    assert not list(destination.iterdir())


def test_callable_provider_gets_skill_and_harness_records_actual_context(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    received = []
    def provider(context):
        received.append(copy.deepcopy(context))
        assert context["skill"]["version"] == "0.8.0"
        return proposal_fixture(session, context, 0)
    result = session.run(provider)
    assert result["status"] == "ACCEPTED" and result["evidence_basis"] == "synthetic_fixture"
    assert result["skill_context_calls"] == result["agent_calls"] == 1
    assert result["repair_attempts"] == 1
    saved = json.loads((session.root / "agent_contexts/call_1.json").read_text())
    assert saved == received[0]
    assert saved["skill"]["bundle_digest"] == result["scene_mapping_skill"]["bundle_digest"]


def test_first_pass_does_not_claim_skill_was_used_by_an_agent(tmp_path):
    session = session_fixture(tmp_path)
    result = session.run()
    assert result["status"] == "ACCEPTED"
    assert result["agent_calls"] == result["skill_context_calls"] == 0
    assert not (session.root / "agent_contexts").exists()


def test_skill_change_invalidates_cached_stage_permit(tmp_path, monkeypatch):
    snapshot = tmp_path / "skill"
    runtime.export_skill(snapshot)
    monkeypatch.setattr(runtime, "SKILL_ROOT", snapshot)
    session = session_fixture(tmp_path)
    session.run()
    path = snapshot / "references/common-checks.md"
    path.write_text(path.read_text() + "\nChanged rule text.\n")
    with pytest.raises(ValueError, match="including bundled Skill"):
        session.evaluate_stage("formal")
    assert session.solver_executions == 3


@pytest.mark.parametrize("record", ["skill_bundle.json", "agent_contexts/call_1.json"])
def test_skill_audit_record_tampering_is_detected(tmp_path, record):
    session = session_fixture(tmp_path, offset=1)
    session.run(lambda context: proposal_fixture(session, context, 0))
    path = session.root / record
    data = json.loads(path.read_text())
    data["tampered"] = True
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="tampered"):
        session.evaluate_stage("formal")


def _external_provider(session, tmp_path, tamper=None):
    # This is a deterministic process-contract fixture, not a model/solver.
    feedback = build_diagnostic_feedback(session.evaluate_stage("loaded"))
    template = proposal_fixture(session, {"feedback": feedback}, 0)
    script = '''import json, os, pathlib, sys
context_path = pathlib.Path(os.environ["CBA_CONTEXT_PATH"])
context = json.loads(context_path.read_text())
skill = pathlib.Path(os.environ["CBA_SKILL_DIR"])
assert skill.is_absolute()
assert (skill / "SKILL.md").read_text() == context["skill"]["resources"]["SKILL.md"]
assert (skill / "references/procedures/world-transform.md").is_file()
proposal = json.loads(sys.argv[1])
proposal["candidate_digest"] = context["feedback"]["candidate_digest"]
proposal["check_report_digest"] = context["feedback"]["check_report_digest"]
if sys.argv[2] == "skill":
    (skill / "references/common-checks.md").write_text("agent changed supplied instructions")
elif sys.argv[2] == "context":
    context_path.write_text("{}")
pathlib.Path(os.environ["CBA_PROPOSAL_PATH"]).write_text(json.dumps(proposal))
'''
    command = tmp_path / "proposal-command.json"
    command.write_text(json.dumps([sys.executable, "-c", script, json.dumps(template), tamper or "none"]))
    return SceneProposalCommand(command, session.root / "external_calls", session.repository_root, 20)


def test_external_command_receives_self_contained_snapshot_and_repairs_fixture(tmp_path):
    session = session_fixture(tmp_path, offset=1)
    provider = _external_provider(session, tmp_path)
    result = session.run(provider)
    assert result["status"] == "ACCEPTED" and result["repair_attempts"] == 1
    call = session.root / "external_calls/call_1"
    assert json.loads((call / "agent_execution.json").read_text())["returncode"] == 0
    assert runtime.skill_identity(runtime.load_skill_bundle(call / "skill/scene-mapping")) == session.skill_identity


@pytest.mark.parametrize("tamper", ["skill", "context"])
def test_external_command_cannot_silently_change_delivered_inputs(tmp_path, tamper):
    session = session_fixture(tmp_path, offset=1)
    result = session.run(_external_provider(session, tmp_path, tamper))
    assert result["status"] == "ERROR" and "modified its supplied Skill or context" in result["reason"]
    assert result["repair_attempts"] == 0


def test_legacy_prompt_really_includes_skill_without_claiming_new_execution_gate(tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(str(REPOSITORY / "examples/minimal_workspace"), str(workspace))
    repository = tmp_path / "solver"
    repository.mkdir()
    run = create_agent_run_bundle(workspace, "demo_drag_case", str(repository), mode="plan", run_label="skill-test")
    prompt = (run / "agent_prompt.md").read_text()
    assert runtime.load_skill_bundle()["resource_texts"]["SKILL.md"] in prompt
    assert "not the frozen-instance repair interface" in prompt
    context = json.loads((run / "scene_mapping_skill_context.json").read_text())
    assert "references/framework-handoff.md" not in context["resources"]
    assert runtime.skill_identity(runtime.load_skill_bundle(run / "skills/scene-mapping")) == runtime.skill_identity()
    assert json.loads((run / "run_status.json").read_text())["agent_has_executed"] == "no"


def test_cli_exports_actual_bundle_outside_repository_cwd(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(REPOSITORY))
    command = [sys.executable, "-m", "clothbenchagent", "scene-package"]
    info = subprocess.run(command + ["skill-info"], cwd=str(tmp_path), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert info.returncode == 0, info.stderr
    assert json.loads(info.stdout)["bundle_digest"] == runtime.skill_identity()["bundle_digest"]
    exported = subprocess.run(command + ["skill-export", "--output", str(tmp_path / "skill")], cwd=str(tmp_path), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert exported.returncode == 0, exported.stderr
    assert runtime.skill_identity(runtime.load_skill_bundle(tmp_path / "skill")) == runtime.skill_identity()


def test_distribution_lists_every_runtime_resource(monkeypatch):
    import runpy
    import setuptools
    metadata = {}
    monkeypatch.setattr(setuptools, "setup", lambda **kwargs: metadata.update(kwargs))
    runpy.run_path(str(REPOSITORY / "setup.py"))
    patterns = metadata["package_data"]["clothbenchagent"]
    for resource in runtime.skill_identity()["file_hashes"]:
        assert any(fnmatch.fnmatch("skills/scene-mapping/" + resource, p) for p in patterns), resource


def test_repository_skill_discovery_points_to_single_canonical_copy():
    alias = REPOSITORY / ".agents/skills/scene-mapping"
    assert alias.is_symlink()
    assert alias.resolve() == runtime.SKILL_ROOT.resolve()
    assert runtime.skill_identity(runtime.load_skill_bundle(alias)) == runtime.skill_identity()
