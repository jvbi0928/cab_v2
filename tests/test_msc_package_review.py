"""MSC-focused authoring contracts; synthetic routing, no physical/model runs."""
import copy
import json
from pathlib import Path

import pytest

from .test_scene_package_pipeline import tmp_path, package_fixture
from .test_msc_author_confirmation import msc_draft, centered_fixture
from clothbenchagent.contracts.scene_package import digest, validate_scene_package
from clothbenchagent.contracts.package_review import inspect_draft_fields, review_scene_package, review_markdown
from clothbenchagent.scene_verifier.checks import evaluate_checks, build_diagnostic_feedback
from clothbenchagent.scene_verifier.skill_handoff import select_procedures
from tools.prepare_msc_author_review import inspect_config_reads, inspect_asset


def test_focus_confirmation_is_not_numeric_or_execution_authorization():
    package = msc_draft(historical=True)
    assert package["package_version"] == "0.1.2"
    assert package["definition_status"] == "draft"
    assert package["parameters"]["layer_count"]["default"] == 5
    assert package["roles"]["loading_body"]["mode"] == "free_dynamics"
    base = package["roles"]["base_support"]
    assert base["representations"] == ["cloth"] and base["mode"] == "static"
    assert package["sources"]["author_msc_focus_20260916"]["not_confirmed"]
    assert "confirmation_needed" in package["parameters"]["layer_spacing"]
    assert "default" not in package["parameters"]["alignment_tolerance"]
    assert package["budgets"]["max_solver_seconds"] is None


@pytest.mark.parametrize("shifted", ["base_support-0", "free_layers-2", "loading_body-0"])
def test_msc_fixed_base_no_longer_blocks_applicable_spatial_investigation(shifted):
    instance, mapping, bundle = centered_fixture(shifted)
    for role, binding in mapping["roles"].items():
        binding.update(representation=instance["roles"][role]["representations"][0],
                       verified_features=["world_transform"])
    bundle["mapping_digest"] = digest(mapping)
    report = evaluate_checks(instance, bundle, mapping, "loaded")
    selections = select_procedures(build_diagnostic_feedback(report), mapping)
    alignment = next(s for s in selections if s["check_id"] == "loaded_stack_center_alignment")
    assert [p["procedure_id"] for p in alignment["eligible"]] == ["mapping.world_transform"]
    # A compatible procedure is still only an investigation, never automatic PASS.
    assert alignment["route"] == "investigate_before_patch"
    assert not report["summary"]["stage_pass"]


def test_draft_shape_errors_do_not_hide_other_known_gaps():
    report = validate_scene_package(msc_draft(historical=True))
    assert not report["definition_valid"] and not report["execution_ready"]
    assert report["semantic_audit_complete"] is False
    fields = report["draft_findings"]
    assert len([r for r in fields["parameters"] if r["required"] and not r["has_default"]]) == 7
    assert len([r for r in fields["requirements"] if r["status"] == "declared_gap"]) == 5
    assert len([r for r in fields["budgets"] if r["state"] == "missing"]) == 4
    assert len(fields["pending_metrics"]) == 3
    assert fields["asset_gaps"]
    assert {r["field"] for r in fields["pending_confirmations"]}.issuperset({
        "package.parameters.alignment_center_definition", "package.roles.loading_body", "package.parameters.layer_spacing"})


def test_review_is_read_only_and_preserves_every_requirement():
    package = msc_draft(historical=True)
    before = copy.deepcopy(package)
    review = review_scene_package(package)
    assert package == before
    assert review["package_digest"] == digest(package)
    assert {r["requirement_id"] for r in review["review"]["requirements"]} == {
        r["requirement_id"] for r in package["requirements"]}
    assert len(review["summary"]["unresolved_requirements"]) == 5
    assert len(review["summary"]["missing_required_values"]) == 7
    assert len(review["summary"]["missing_budgets"]) == 4
    assert not review["validation"]["execution_ready"]
    assert next(r for r in review["review"]["parameters"] if r["parameter"] == "layer_count")["state"] == "recorded_value_confirmation"
    markdown = review_markdown(review)
    assert "逐条要求去向" in markdown and "已记录的作者确认" in markdown
    assert "initial_loading_region" in markdown and "target_pair_interaction" in markdown


def test_confirmed_value_cannot_be_carried_over_to_a_different_default():
    package = msc_draft()
    package["parameters"]["layer_count"]["default"] = 6
    row = next(r for r in inspect_draft_fields(package)["parameters"] if r["parameter"] == "layer_count")
    assert row["state"] == "value_declared_not_approval"
    assert row["value_confirmation_source"] is None


def test_msc_draft_asset_references_match_existing_files_without_registering():
    from clothbenchagent.contracts.scene_package import file_digest, approved_file
    root = Path(__file__).resolve().parents[1] / "clothbenchagent/assets"
    package = msc_draft()
    assert len(package["assets"]) == 3
    assert set(package["access"]["construction_asset_ids"]) == {a["asset_id"] for a in package["assets"]}
    for asset in package["assets"]:
        assert file_digest(approved_file(root, asset["path"])) == asset["sha256"]
        assert asset["kind"] == "input_mesh" and asset["role_ref"] in package["roles"]
    assert not validate_scene_package(package)["execution_ready"]


@pytest.mark.parametrize("malformed", [[], None, {"requirements": [None, 5]},
    {"parameters": [], "checks": "invalid", "budgets": "invalid", "sources": []},
    {"requirements": [{"requirement_id": [], "mandatory": True}], "checks": [{"requirement_refs": [None]}]}])
def test_tolerant_inventory_does_not_crash_on_malformed_fields(malformed):
    result = inspect_draft_fields(malformed)
    assert "scope" in result and "requirements" in result


def test_review_of_nonobject_json_stays_invalid(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("[1, 2]")
    result = review_scene_package(path)
    assert not result["validation"]["execution_ready"]
    assert result["review"]["unreadable_sections"]


def test_runtime_parameter_without_default_is_not_falsely_author_approved():
    package = package_fixture()
    del package["parameters"]["tolerance"]["default"]
    result = review_scene_package(package)
    assert result["validation"]["definition_valid"]
    assert result["summary"]["missing_required_values"] == ["tolerance"]
    assert result["review"]["parameters"][0]["state"] == "runtime_input_needed"


def test_partial_coverage_and_diagnostic_only_are_not_marked_complete():
    package = package_fixture()
    package["requirements"][0]["gap"] = "one of several required aspects still missing"
    package["checks"][1]["mandatory"] = False
    result = inspect_draft_fields(package)
    assert result["requirements"][0]["status"] == "declared_gap"
    assert result["requirements"][1]["status"] == "diagnostic_only"


def test_review_cli_generates_reports_without_registering_or_changing_draft(tmp_path):
    from clothbenchagent.cli import main
    path = tmp_path / "msc.json"
    path.write_text(json.dumps(msc_draft()))
    before = path.read_bytes()
    report, markdown = tmp_path / "review.json", tmp_path / "review.md"
    assert main(["scene-package", "review", str(path), "--output", str(report), "--markdown", str(markdown)]) == 0
    assert not json.loads(report.read_text())["validation"]["execution_ready"]
    assert path.read_bytes() == before
    assert {p.name for p in tmp_path.iterdir()} == {"msc.json", "review.json", "review.md"}


def test_static_driver_audit_never_imports_demo_and_keeps_dynamic_defaults_unknown(tmp_path):
    driver = tmp_path / "dangerous_demo.py"
    marker = tmp_path / "must-not-be-created"
    driver.write_text("from pathlib import Path\nPath({!r}).write_text('executed')\n"
                      "layers = int(config.get('layer_count', 10))\n"
                      "frame_dt = config.get('frame_dt', dt)\n"
                      "key = config.get(dynamic_name, 1)\n".format(str(marker)))
    report = inspect_config_reads(driver)
    assert not marker.exists()
    reads = {r["key"]: r for r in report["config_reads"]}
    assert reads["layer_count"]["value"] == 10
    assert reads["frame_dt"]["state"] == "nonliteral_default_not_evaluated"
    assert "value" not in reads["frame_dt"]
    assert set(reads) == {"layer_count", "frame_dt"}


def test_asset_inspection_does_not_claim_runtime_geometry(tmp_path):
    path = tmp_path / "square.obj"
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n")
    report = inspect_asset(path, "base_support")
    assert report["vertex_count"] == 3
    assert report["state"] == "candidate_asset_not_bound_to_frozen_instance"
    assert "not runtime" in report["geometry_basis"]
    assert inspect_asset(tmp_path / "missing.obj", "free_layers")["state"] == "missing_asset"
