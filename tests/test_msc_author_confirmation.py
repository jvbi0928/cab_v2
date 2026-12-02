"""MSC author confirmation scope; numerical examples are synthetic, not physics validation."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, resolve_parameters, validate_scene_package
from clothbenchagent.scene_verifier.checks import evaluate_checks
from .test_scene_package_pipeline import instance_fixture, refreeze, status


def msc_draft(historical=False):
    path = (Path(__file__).resolve().parent / "fixtures" / "msc_0_1_2.draft.json" if historical else
            Path(__file__).resolve().parents[1] / "clothbenchagent" / "canonical_scenes" / "packages" / "multilayer_sphere_compression.draft.json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_confirmation_resolves_layout_not_numeric_protocol_or_budget():
    # Preserve the original 2026-09-14/16 confirmation-scope regression.
    package = msc_draft(historical=True)
    assert package["definition_status"] == "draft"
    assert not validate_scene_package(package)["execution_ready"]
    assert package["parameters"]["layer_count"]["default"] == 5
    assert package["roles"]["loading_body"]["mode"] == "free_dynamics"
    assert package["roles"]["base_support"]["mode"] == "static"
    assert package["sources"]["author_msc_layout_20260914"]["response"] == "是的"
    for key in ("alignment_tolerance", "alignment_center_definition", "alignment_up_axis", "probe_end_seconds", "formal_end_seconds"):
        assert "default" not in package["parameters"][key]
    assert package["budgets"]["max_solver_seconds"] is None
    check = next(c for c in package["checks"] if c["check_id"] == "loaded_stack_center_alignment")
    assert check["mandatory"] is True
    assert set(check["subjects"]) == set(package["roles"])
    with pytest.raises(ValueError, match="unresolved parameter"):
        resolve_parameters(check, {"alignment_tolerance": .1})


def centered_fixture(shifted=None):
    package = msc_draft()
    instance = instance_fixture()
    # These values exercise the existing predicate. They are deliberately NOT
    # written to the author package or submitted as a registration confirmation.
    synthetic_parameters = {"layer_count": 5, "alignment_tolerance": .1,
                            "alignment_up_axis": "y", "alignment_center_definition": "centroid"}
    instance["roles"] = resolve_parameters(copy.deepcopy(package["roles"]), synthetic_parameters)
    checks = [c for c in package["checks"] if c["check_id"] in ("loaded_objects_and_modes", "loaded_stack_center_alignment")]
    instance["checks"] = resolve_parameters(copy.deepcopy(checks), synthetic_parameters)
    instance["requirements"] = [r for r in package["requirements"] if r["requirement_id"] in ("objects_and_modes", "initial_loading_region")]
    instance["sources"].update(package["sources"])
    refreeze(instance)
    mapping = {"instance_digest": instance["instance_digest"], "candidate_digest": "synthetic-center-test", "combo_id": "synthetic", "roles": {}}
    rows = []
    for role, definition in instance["roles"].items():
        ids = [role + "-" + str(i) for i in range(definition["count"])]
        mapping["roles"][role] = {"object_ids": ids}
        for oid in ids:
            common = {"subjects": [oid], "time": 0, "source_stage": "loaded", "raw_refs": [{"path": "synthetic", "locator": oid}]}
            rows.append(dict(common, kind="object_state", unit="1", value={"present": True, "mode": definition["mode"],
                             "representation": definition["representations"][0]}))
            rows.append(dict(common, kind="position", unit="m", value=[1 if oid == shifted else 0, len(rows), 0], center_definition="centroid"))
    bundle = {"instance_digest": instance["instance_digest"], "candidate_digest": mapping["candidate_digest"],
              "combo_id": mapping["combo_id"], "mapping_digest": digest(mapping), "observations": rows, "errors": []}
    return instance, mapping, bundle


@pytest.mark.parametrize("shifted", [None, "base_support-0", "free_layers-2", "loading_body-0"])
def test_mandatory_centering_covers_base_every_layer_and_ball(shifted):
    instance, mapping, bundle = centered_fixture(shifted)
    report = evaluate_checks(instance, bundle, mapping, "loaded")
    assert status(report, "loaded_objects_and_modes") == "PASS"
    assert status(report, "loaded_stack_center_alignment") == ("FAIL" if shifted else "PASS")


def test_center_of_mass_is_not_silently_vertex_centroid():
    instance, mapping, bundle = centered_fixture()
    for row in bundle["observations"]:
        if row["kind"] == "position" and row["subjects"] == ["loading_body-0"]:
            row["center_definition"] = "center_of_mass"
    report = evaluate_checks(instance, bundle, mapping, "loaded")
    assert status(report, "loaded_stack_center_alignment") == "UNAVAILABLE"
