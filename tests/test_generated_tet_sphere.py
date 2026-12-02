"""No reused volume asset: parametric mesh, real production and native evidence."""
import copy
import json
import math
import os
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_production import authoring_fixture
from clothbenchagent.asset_formats import inspect_mesh, read_mesh
from clothbenchagent.scene_production import SceneProduction, validate_proposal
from clothbenchagent.tet_sphere import generate_tet_sphere, audit_tet_sphere, PROFILE
from tools.prepare_msc_closed_loop import reference_generated_sphere, prepare


@pytest.mark.parametrize("n", [2,4,10])
def test_generated_ball_geometry_and_separate_template_reference(n):
    mesh = generate_tet_sphere(.15,n)
    reference = reference_generated_sphere(.15,n)
    audit = audit_tet_sphere(mesh,.15,n)
    assert mesh == generate_tet_sphere(.15,n)
    assert mesh["tets"] == reference["tets"]
    assert max(abs(a-b) for p,q in zip(mesh["vertices"],reference["vertices"]) for a,b in zip(p,q)) < 1e-15
    assert audit["vertex_count"] == (n+1)**3 and audit["tet_count"] == 6*n**3
    assert audit["interior_vertices"] == (n-1)**3 and audit["boundary_triangles"] == 12*n*n
    assert audit["minimum_signed_tet_volume_m3"] > 0 and audit["minimum_mean_ratio_quality"] > 0
    assert audit["maximum_boundary_radius_error_m"] < 1e-15
    assert not audit["mesh_inputs"] and audit["motion_sequence"] is False
    if n == 10:
        assert audit["relative_volume_deficit"] < .011


@pytest.mark.parametrize("radius,n", [(0,10),(-1,10),(float('nan'),10),(float('inf'),10),(True,10),
    (1e-7,10),(1e4,10),(.15,0),(.15,3),(.15,26),(.15,10.),(.15,True)])
def test_invalid_or_unbounded_generation_parameters_rejected(radius,n):
    with pytest.raises(ValueError): generate_tet_sphere(radius,n)


@pytest.mark.parametrize("mutation", ["inverted","duplicate","missing","outside","radius","unreferenced"])
def test_generated_mesh_audit_rejects_actual_corruption(mutation):
    mesh = generate_tet_sphere(.15,4)
    if mutation == "inverted": mesh["tets"][0][1:3] = reversed(mesh["tets"][0][1:3])
    if mutation == "duplicate": mesh["tets"].append(mesh["tets"][0][:])
    if mutation == "missing": mesh["tets"].pop()
    if mutation == "outside": mesh["vertices"][0] = [-.3,-.3,-.3]
    if mutation == "radius": mesh["vertices"] = [[v*1.01 for v in p] for p in mesh["vertices"]]
    if mutation == "unreferenced": mesh["vertices"].append([0,0,0])
    with pytest.raises(ValueError): audit_tet_sphere(mesh,.15,4)


def generated_fixture():
    request, proposal, audit, policy = authoring_fixture()
    ball = proposal["recipe"][1]; ball["tool_version"] = "1.2"
    ball["parameters"].pop("segments"); ball["parameters"].pop("rings")
    ball["parameters"].update(representation="tet",subdivisions=4,mesh_profile=PROFILE)
    proposal["scene_package"]["roles"]["ball"]["representations"] = ["deformable"]
    audit["asset_assertions"] = [{"object_id":"ball","field":"tet_count","value":384,"tolerance":0},
        {"object_id":"ball","field":"bounds","value":{"min":[-.1,.9,-.1],"max":[.1,1.1,.1]},"tolerance":1e-6}]
    return request,proposal,audit,policy


@pytest.mark.parametrize("mutation", ["none","wrong_profile","asset","surface","old_version"])
def test_generated_tool_has_explicit_version_and_geometry_profile(mutation):
    request,proposal,_,_ = generated_fixture()
    op = proposal["recipe"][1]
    if mutation == "wrong_profile": op["parameters"]["mesh_profile"] = "unregistered"
    if mutation == "asset": op["parameters"]["asset_ref"] = "hidden_reuse"
    if mutation == "surface": op["parameters"]["representation"] = "rigid_surface"
    if mutation == "old_version": op["tool_version"] = "1.0"
    if mutation == "none": assert validate_proposal(request,proposal)["objects"]
    else:
        with pytest.raises(ValueError): validate_proposal(request,proposal)


def test_preparation_does_not_read_any_mesh_when_generation_requested(tmp_path,monkeypatch):
    import tools.prepare_msc_closed_loop as preparation
    def forbidden(*args,**kwargs): raise AssertionError("mesh input is forbidden for all-generated preparation")
    monkeypatch.setattr(preparation,"read_mesh",forbidden)
    root = tmp_path/"new"
    prepare(root,tmp_path/"nonexistent_repository",tmp_path/"nonexistent_build","generated",.15,4)
    read = lambda name: json.loads((root/name).read_text())
    assert read("asset_registry.json") == {}
    assert read("production_policy.json")["allowed_asset_ids"] == []
    proposal = read("production_proposal.json")
    assert all("asset_ref" not in op["parameters"] for op in proposal["recipe"])
    assert len(validate_proposal(read("request.json"),proposal)["objects"]) == 7
    assert read("asset_generation_plan.json")["external_mesh_inputs"] == []


def test_native_frame_player_keeps_actual_times_and_does_not_interpolate():
    from tools.render_msc_closed_loop import preview_html
    frames = [{"frame":i,"time_seconds":t,"path":"frame_{:04d}.png".format(i)}
              for i,t in enumerate([0.,.013,.031,.049,.07])]
    page = preview_html(frames)
    assert '"time_seconds": 0.013' in page and '"time_seconds": 0.07' in page
    assert 'max="4"' in page and '0.25×' in page
    assert 'picture.src=frames[i].path' in page
    assert 'requestAnimationFrame' in page and '无补帧' in page
    assert 'id="player"' not in preview_html(frames[:4])


@pytest.mark.skipif(os.environ.get("CBA_RUN_BLENDER_TESTS")!="1",reason="real Blender explicitly opted in")
def test_real_ball_production_without_asset_access_and_deterministic_repeat(tmp_path):
    request,proposal,audit,policy = generated_fixture()
    outputs = []
    for name in ("first","second"):
        owner = SceneProduction(tmp_path/name,request,policy,{},tmp_path/"nonexistent_assets")
        result = owner.run(proposal,audit)
        assert result["status"] == "PRODUCED",result
        ball = result["assets"]["ball"]
        assert ball["source"]["kind"] == "generated_by_registered_tool" and ball["source"]["mesh_inputs"] == []
        assert ball["generation_audit"]["interior_vertices"] == 27
        assert not list((owner.root/"artifacts").glob("*.npz"))
        rest = read_mesh(owner.root/"artifacts/ball.rest.vtk","vtk-legacy-ascii-tet4-v1")
        world = read_mesh(owner.root/"artifacts/ball.vtk","vtk-legacy-ascii-tet4-v1")
        assert rest["tets"] == world["tets"] and len(rest["tets"]) == 384
        assert max(abs(w[k]-v[k]-(1 if k==1 else 0)) for v,w in zip(rest["vertices"],world["vertices"]) for k in range(3)) < 1e-6
        outputs.append(ball)
    assert outputs[0]["sha256"] == outputs[1]["sha256"] and outputs[0]["rest_sha256"] == outputs[1]["rest_sha256"]


@pytest.mark.skipif(not os.environ.get("CBA_ALL_GENERATED_ROOT"),reason="complete new all-generated native run required")
def test_real_all_generated_msc_run_uses_no_external_meshes():
    from tools.report_msc_closed_loop import audit
    root = Path(os.environ["CBA_ALL_GENERATED_ROOT"])
    report = audit(root)
    assert report["engineering_closed_loop_success"]
    assert report["production"]["all_meshes_generated_without_asset_inputs"] is True
    assert report["production"]["sphere_generation_audit"]["tet_count"] == 6000
    assert report["production"]["sphere_generation_audit"]["vertex_count"] == 1331
    assert report["production"]["input_motion_sequences"] == []
    assert report["selected_checks"]["formal_ball_top_contact"]["status"] == "PASS"
