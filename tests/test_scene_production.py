"""Explicit synthetic authoring protocol; real Blender tests opt in by environment."""
import copy
import os
from pathlib import Path
import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.scene_production import SceneProduction, validate_proposal, audit_intent, SEMANTIC_FIELDS
from tests.test_scene_package_pipeline import tmp_path, package_fixture


def authoring_fixture():
    request = {"schema_version": "production-request-v1", "request_id": "synthetic-authoring-test",
               "original_text": "A free ball above a cloth. Preserve objects, alignment, motion and contacts as defined by this synthetic protocol.",
               "units": "m-s-kg", "up_axis": "y", "handedness": "right", "source_refs": ["synthetic_test_author"]}
    package = package_fixture()
    package["roles"]["ball"]["representations"] = ["rigid_surface"]
    package["roles"]["cloth"]["representations"] = ["shell"]
    reqs = []
    for c in package["checks"]:
        reqs.append({"requirement_id": c["check_id"], "source_span": [0, len(request["original_text"])],
                     "kind": "object", "subjects": c["subjects"], "value": {"protocol_check": c["check_id"]}, "unit": "1",
                     "frame": "world", "phase": c["stage"], "mandatory": c["mandatory"], "allowed_deviation": "frozen_check_parameters",
                     "override_allowed": False, "source_refs": ["synthetic_test_author"],
                     "implementation_refs": ["export"], "verification_refs": [c["check_id"]]})
    ids = [r["requirement_id"] for r in reqs]
    def op(oid, tool, params, parents):
        return {"operation_id": oid, "tool_id": tool, "tool_version": "1.0", "requirement_refs": ids,
                "depends_on": parents, "parameters": params}
    common = {"motion_mode": "free_dynamics", "regions": {"all": {"kind": "all"}}}
    recipe = [op("cloth", "create_cloth_patch", dict(common, object_id="cloth", task_role="cloth", mechanical_role="cloth", representation="shell",
                      shape="rectangle", size=[1, 1], segments=[4, 4]), []),
              op("ball", "create_contact_body", dict(common, object_id="ball", task_role="ball", mechanical_role="contact_body", representation="rigid_surface",
                      shape="sphere", radius=.1, segments=12, rings=8), []),
              op("place", "compose_scene", {"objects": [{"object_id": "ball", "matrix": [[1,0,0,0],[0,1,0,1],[0,0,1,0],[0,0,0,1]]}]}, ["ball", "cloth"]),
              op("export", "validate_and_export", {"object_ids": ["cloth", "ball"], "profile": "canonical-mesh-v1"}, ["place"])]
    proposal = {"schema_version": "production-proposal-v1", "request_digest": digest(request), "requirements": reqs, "recipe": recipe, "scene_package": package}
    audit = {"request_digest": digest(request), "reviewer": "independent synthetic fixture author", "approval": "confirmed",
             "requirements": [{k:r[k] for k in SEMANTIC_FIELDS} for r in reqs], "checks": copy.deepcopy(package["checks"]),
             "asset_assertions": [{"object_id": "cloth", "field": "vertex_count", "value": 25, "tolerance": 0},
                                  {"object_id": "cloth", "field": "bounds", "value": {"min": [-.5,0,-.5], "max": [.5,0,.5]}, "tolerance": 1e-7},
                                  {"object_id": "ball", "field": "representation", "value": "rigid_surface", "tolerance": 0}]}
    policy = {"blender": "/usr/local/bin/blender", "blender_version": "Blender 4.5.4 LTS", "preview_fps": 24, "allowed_asset_ids": [],
              "budgets": {"max_tool_calls": 10, "max_wall_seconds": 30, "max_memory_bytes": 8*1024**3, "max_disk_bytes": 64*1024**2,
                          "max_outputs": 40, "max_asset_repairs": 0, "max_retries": 0, "max_agent_calls": 0, "max_agent_tokens": 0}}
    return request, proposal, audit, policy


def test_dual_outlets_cycles_and_free_playback_rejected():
    request, proposal, audit, policy = authoring_fixture()
    assert validate_proposal(request, proposal)["registered_requirement_coverage"] == 1
    bad = copy.deepcopy(proposal)
    bad["requirements"][0]["verification_refs"] = []
    with pytest.raises(ValueError, match="outlet"):
        validate_proposal(request, bad)
    bad = copy.deepcopy(proposal)
    bad["recipe"][0]["depends_on"] = ["export"]
    with pytest.raises(ValueError, match="cyclic"):
        validate_proposal(request, bad)
    bad = copy.deepcopy(proposal)
    bad["recipe"][1]["parameters"]["representation"] = "tet"
    with pytest.raises(ValueError, match="actual approved volume"):
        validate_proposal(request, bad)


def test_independent_original_intent_detects_omissions_weakening_and_overstrict():
    request, proposal, audit, policy = authoring_fixture()
    # No exporter runs in this negative intent test. No physical claim is made.
    audit["asset_assertions"] = []
    assert audit_intent(request, proposal, {}, None)["status"] == "UNRESOLVED"
    assert audit_intent(request, proposal, {}, audit)["status"] == "PASS"
    bad = copy.deepcopy(proposal)
    bad["requirements"].pop()
    assert audit_intent(request, bad, {}, audit)["status"] == "FAIL"
    for new_value in (.001, 10):
        bad = copy.deepcopy(proposal)
        bad["scene_package"]["checks"][1]["parameters"]["tolerance"] = new_value
        assert audit_intent(request, bad, {}, audit)["status"] == "FAIL"


def test_missing_production_budget_blocks_before_any_tool(tmp_path):
    request, proposal, audit, policy = authoring_fixture()
    del policy["budgets"]["max_memory_bytes"]
    with pytest.raises(ValueError):
        SceneProduction(tmp_path/"production", request, policy)


@pytest.mark.skipif(os.environ.get("CBA_RUN_BLENDER_TESTS") != "1", reason="real Blender tests require explicit opt-in")
def test_real_blender_cloth_body_reread_and_replay(tmp_path):
    request, proposal, audit, policy = authoring_fixture()
    first = SceneProduction(tmp_path/"first", request, policy).run(proposal, audit)
    assert first["status"] == "PRODUCED", first
    second = SceneProduction(tmp_path/"second", request, policy).run(proposal, audit)
    assert second["status"] == "PRODUCED", second
    assert first["assets"]["cloth"]["sha256"] == second["assets"]["cloth"]["sha256"]
    assert first["assets"]["ball"]["sha256"] == second["assets"]["ball"]["sha256"]
    assert first["assets"]["cloth"]["regions"]["all"]["indices"] == list(range(25))
    assert (tmp_path/"first/artifacts/scene.blend").stat().st_size > 0
    assert first["downstream_repair_attempts"] == 0
    # An owner-supplied confirmation is still needed; the generator cannot self-register.
    from clothbenchagent.scene_production import register_production
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.contracts.scene_package import instantiate_task
    package = load(tmp_path/"first/scene_package.draft.json")
    package["definition_status"] = "confirmed"
    confirmation = {"author": "synthetic test author", "confirmed_at": "2026-09-24", "package_digest": digest(package)}
    record = register_production(tmp_path/"first", tmp_path/"registry", confirmation)
    instance = instantiate_task(record, asset_root=tmp_path/"first")
    assert len(instance["assets"]) == 2
    assert {a["sha256"] for a in instance["assets"]} == {a["sha256"] for a in first["assets"].values()}


@pytest.mark.skipif(os.environ.get("CBA_RUN_BLENDER_TESTS") != "1", reason="real Blender tests require explicit opt-in")
def test_real_initialized_garment_preserves_seams_and_material_coordinates(tmp_path):
    from clothbenchagent.asset_formats import read_mesh
    request, proposal, audit, policy = authoring_fixture()
    repository = Path("/home/gts/benchmark/projects/arcsim-0.3.1")
    if not (repository/"meshes/tshirt.obj").exists():
        pytest.skip("local research garment not installed; not counted as pass")
    op = proposal["recipe"][0]
    op["tool_id"] = "instantiate_garment"
    op["parameters"] = {"object_id": "cloth", "task_role": "cloth", "mechanical_role": "garment", "representation": "shell",
                        "motion_mode": "free_dynamics", "regions": {"all": {"kind": "all"}}, "asset_ref": "arcsim-tshirt", "initialized": True}
    policy["allowed_asset_ids"] = ["arcsim-tshirt"]
    registry = {"arcsim-tshirt": {"path": "meshes/tshirt.obj", "sha256": file_digest(repository/"meshes/tshirt.obj"),
                "profile": "obj-tri-v1", "initialized": True,
                "license": {"identifier": "LicenseRef-ARCSim-Research", "source": "LICENSE + README Simulation mesh format",
                            "source_sha256": file_digest(repository/"LICENSE"), "use_permitted": True,
                            "scope": "local research test, not a public asset release; preserve original notice and citation obligations"}}}
    audit["asset_assertions"] = [{"object_id": "cloth", "field": "vertex_count", "value": 330, "tolerance": 0}]
    result = SceneProduction(tmp_path/"garment", request, policy, registry, repository).run(proposal, audit)
    assert result["status"] == "PRODUCED", result
    original = read_mesh(repository/"meshes/tshirt.obj", "obj-tri-v1")
    exported = read_mesh(tmp_path/"garment/artifacts/cloth.obj", "obj-tri-v1")
    assert exported["texcoords"] == original["texcoords"] and exported["face_uv"] == original["face_uv"]
    assert result["assets"]["cloth"]["material_coordinate_digest"]


@pytest.mark.skipif(os.environ.get("CBA_RUN_BLENDER_TESTS") != "1", reason="real Blender tests require explicit opt-in")
def test_real_blender_annulus_and_multiturn_motion(tmp_path):
    request, proposal, audit, policy = authoring_fixture()
    p = proposal["recipe"][0]["parameters"]
    p.update(shape="annulus", radii=[.1, .5], segments=[16, 3])
    del p["size"]
    proposal["recipe"][1]["parameters"]["motion_mode"] = "prescribed"
    proposal["scene_package"]["roles"]["ball"]["mode"] = "prescribed"
    motion = {"operation_id": "motion", "tool_id": "create_prescribed_motion", "tool_version": "1.0",
              "requirement_refs": ["motion"], "depends_on": ["place"],
              "parameters": {"object_id": "ball", "time": [0, 1, 2], "translation": [[0,1,0],[1,1,0],[0,1,0]],
                             "rotation_axis": [0,1,0], "angle": [0,6.283185307179586,12.566370614359172],
                             "interpolation": "linear_unwrapped_axis_angle", "frame": "world", "pivot": [0,0,0]}}
    proposal["recipe"].insert(-1, motion)
    proposal["recipe"][-1]["depends_on"] = ["motion"]
    audit["asset_assertions"] = []
    result = SceneProduction(tmp_path/"motion", request, policy).run(proposal, audit)
    assert result["status"] == "PRODUCED", result
    assert result["assets"]["cloth"]["geometry"]["boundary_edges"] == 32
    assert result["assets"]["ball"]["motion"]["frames"] == 3
