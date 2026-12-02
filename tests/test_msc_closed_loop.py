"""New asset-to-native bridge: unit fixtures and explicitly opt-in real evidence."""
import copy
import json
import os
from pathlib import Path
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_production import authoring_fixture
from clothbenchagent.scene_production import SceneProduction, validate_proposal, verified_production_binding
from clothbenchagent.production_blender import write_vtk
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.scene_verifier.geometry_checks import evaluate_reference_shape
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from tools.prepare_msc_closed_loop import reference_cloth


def test_mechanical_category_does_not_erase_geometric_representation():
    request, proposal, _, _ = authoring_fixture()
    proposal["scene_package"]["roles"]["cloth"]["representations"] = ["cloth"]
    assert validate_proposal(request, proposal)["objects"]
    proposal["scene_package"]["roles"]["ball"]["representations"] = ["deformable"]
    with pytest.raises(ValueError, match="representation"):
        validate_proposal(request, proposal)  # rigid UV surface is not a tet body


@pytest.mark.parametrize("bad",[0,-1,True,float("inf")])
def test_rest_scale_requires_explicit_new_tool_version_and_positive_value(bad):
    request, proposal, _, _ = authoring_fixture()
    body = proposal["recipe"][1]
    body["tool_version"] = "1.1"
    p = body["parameters"]
    for key in ("radius","segments","rings"): p.pop(key)
    p.update(shape="asset",asset_ref="tet",representation="tet",uniform_rest_scale=bad)
    proposal["scene_package"]["roles"]["ball"]["representations"]=["deformable"]
    with pytest.raises(ValueError): validate_proposal(request,proposal)


def shape_fixture():
    mesh=reference_cloth(2,0,0)
    p={"references":[dict(mesh,selector={"role":"cloth","index":0})],"tolerance":1e-6,"unit":"m"}
    row={"kind":"vertex_positions","time":0.,"unit":"m","component_complete":True,
         "vertex_identity":"stable_material_vertex_ids","identity_source_ref":"synthetic-known-ids",
         "value":{str(i):v[:] for i,v in enumerate(mesh["vertices"])}}
    topology={"kind":"mesh_topology","time":0.,"value":{"complete":True,"faces":mesh["faces"],"tets":[]}}
    return p,row,topology


@pytest.mark.parametrize("mutation",["none","interior","missing_vertex","connectivity","missing_identity","incomplete","wrong_window","duplicate_reference"])
def test_reference_shape_checks_full_geometry_not_only_bbox(mutation):
    p,row,topo=shape_fixture()
    if mutation=="interior": row["value"]["4"][1]=.01  # unchanged outer corners
    if mutation=="missing_vertex": row["value"].pop("4")
    if mutation=="connectivity": topo["value"]["faces"]=topo["value"]["faces"][:-1]
    if mutation=="missing_identity": row.pop("identity_source_ref")
    if mutation=="incomplete": topo["value"]["complete"]=False
    if mutation=="duplicate_reference": p["references"]*=2
    def evaluate():
        return evaluate_reference_shape(p,[["cloth:0"]],{"cloth":{"object_ids":["cloth:0"]}},
            lambda kind,ids:[row if kind=="vertex_positions" else topo],{"start":0,"end":1 if mutation=="wrong_window" else 0})
    if mutation in ("missing_identity","incomplete"):
        with pytest.raises(EvidenceUnavailable): evaluate()
    elif mutation in ("wrong_window","duplicate_reference"):
        with pytest.raises(ValueError): evaluate()
    else:
        status,_=evaluate()
        assert status == ("PASS" if mutation=="none" else "FAIL")


@pytest.mark.skipif(os.environ.get("CBA_RUN_BLENDER_TESTS")!="1",reason="actual Blender integration explicitly opted in")
def test_real_scaled_tet_rest_and_world_exports(tmp_path):
    request,proposal,audit,policy=authoring_fixture()
    asset=tmp_path/"tet.vtk"
    write_vtk(asset,[[0,0,0],[1,0,0],[0,1,0],[0,0,1]],[[0,1,2,3]])
    body=proposal["recipe"][1]; body["tool_version"]="1.1"
    p=body["parameters"]
    for key in ("radius","segments","rings"): p.pop(key)
    p.update(shape="asset",asset_ref="tet",representation="tet",uniform_rest_scale=.3)
    proposal["scene_package"]["roles"]["ball"]["representations"]=["deformable"]
    audit["asset_assertions"]=[{"object_id":"ball","field":"tet_count","value":1,"tolerance":0},
        {"object_id":"ball","field":"bounds","value":{"min":[0,1,0],"max":[.3,1.3,.3]},"tolerance":1e-6}]
    policy["allowed_asset_ids"]=["tet"]
    registry={"tet":{"path":"tet.vtk","sha256":file_digest(asset),"profile":"vtk-legacy-ascii-tet4-v1","initialized":True,
        "license":{"identifier":"test-generated","source":"mathematical synthetic fixture","use_permitted":True}}}
    owner=SceneProduction(tmp_path/"production",request,policy,registry,tmp_path)
    result=owner.run(proposal,audit)
    assert result["status"]=="PRODUCED",result
    rest=read_mesh(owner.root/"artifacts/ball.rest.vtk","vtk-legacy-ascii-tet4-v1")
    world=read_mesh(owner.root/"artifacts/ball.vtk","vtk-legacy-ascii-tet4-v1")
    assert rest["vertices"][1]==[.3,0,0] and world["vertices"][0]==[0,1,0]
    assert rest["tets"]==world["tets"]==[[0,1,2,3]]


def binding_fixture(tmp_path):
    package={"definition_status":"draft","assets":[]}
    immutable_json(tmp_path/"scene_package.draft.json",package)
    immutable_json(tmp_path/"independent_intent.json",{"reviewer":"synthetic fixture, not a real reviewer"})
    result={"status":"PRODUCED","intent_audit":{"status":"PASS"},"produced_package_digest":digest(package),
            "artifacts":{name:{"sha256":file_digest(tmp_path/name)} for name in ("scene_package.draft.json","independent_intent.json")}}
    package["definition_status"]="confirmed"
    instance={"package_digest":digest(package),"assets":[]}
    immutable_json(tmp_path/"production_result.json",result)
    immutable_json(tmp_path/"registration_receipt.json",{"package_digest":instance["package_digest"]})
    binding={"root":str(tmp_path),"result_sha256":file_digest(tmp_path/"production_result.json"),"receipt_sha256":file_digest(tmp_path/"registration_receipt.json")}
    return binding,instance


@pytest.mark.parametrize("mutation",["none","package","assets","intent","receipt"])
def test_production_lineage_cannot_be_attached_to_unrelated_task(tmp_path,mutation):
    binding,instance=binding_fixture(tmp_path)
    if mutation=="package": instance["package_digest"]="0"*64
    if mutation=="assets": instance["assets"]=[{"unrelated":True}]
    if mutation=="intent": (tmp_path/"independent_intent.json").write_text('{}')
    if mutation=="receipt": binding["receipt_sha256"]="0"*64
    if mutation=="none": assert verified_production_binding(binding,instance)["status"]=="PASS"
    else:
        with pytest.raises(ValueError): verified_production_binding(binding,instance)


def test_typed_record_put_and_get_have_same_finite_size_profile(tmp_path,monkeypatch):
    from clothbenchagent.contracts.records import RecordStore, seal, artifact_reference
    store=RecordStore(tmp_path/'records')
    record=seal('S','size-fixture',{'package_ref':artifact_reference('0'*64,'application/test'),
        'production_ref':None,'intent_audit_ref':None},'synthetic',['fixture'])
    assert RecordStore._limit('O')==512*1024**2 and RecordStore._limit('S')==16*1024**2
    monkeypatch.setattr(RecordStore,'_limit',staticmethod(lambda kind:8))
    with pytest.raises(ValueError,match='size limit'): store.put(record)
    monkeypatch.setattr(RecordStore,'_limit',staticmethod(lambda kind:4096))
    ref=store.put(record)
    assert store.get(ref)==record
    monkeypatch.setattr(RecordStore,'_limit',staticmethod(lambda kind:8))
    with pytest.raises(ValueError,match='oversized'): store.get(ref)


def test_graph_validation_memo_is_scoped_to_one_traversal(tmp_path,monkeypatch):
    from clothbenchagent.contracts.records import RecordStore, seal, artifact_reference
    store=RecordStore(tmp_path/'records')
    record=seal('S','memo-fixture',{'package_ref':artifact_reference('0'*64,'application/test'),
        'production_ref':None,'intent_audit_ref':None},'synthetic',['fixture'])
    ref=store.put(record); original=store.get; calls=[]
    def traced(value):
        calls.append(value)
        return original(value)
    monkeypatch.setattr(store,'get',traced)
    assert store.verify_graph([ref,ref])['verified_records']==1 and len(calls)==1
    assert store.verify_graph([ref])['verified_records']==1 and len(calls)==2
    path=store.root/'S'/(ref['content_digest']+'.json')
    path.write_text('{}')
    with pytest.raises(ValueError): store.verify_graph([ref])


@pytest.mark.skipif(not os.environ.get("CBA_CLOSED_LOOP_ROOT"),reason="actual complete MSC workflow evidence required")
def test_real_production_construction_native_session_lineage():
    root=Path(os.environ["CBA_CLOSED_LOOP_ROOT"])
    production=json.loads((root/"production/production_result.json").read_text())
    build=json.loads((root/"construction/build_summary.json").read_text())
    assert production["status"]=="PRODUCED" and len(production["assets"])==7
    assert build["status"]=="ACCEPTED" and build["solver_executions"]==3
    assert build["repair_attempts"]==0 and build["skill_mode"]=="on"
    instance=json.loads((root/"frozen_instance.json").read_text())
    plan=json.loads((root/"construction/scene_run/execution_plan.json").read_text())
    assert verified_production_binding(plan["production_binding"],instance)["status"]=="PASS"
    records=sorted((root/"construction/scene_run/execution_records").glob('*.json'))
    assert len(records)==3
    for path in records:
        record=json.loads(path.read_text()); output=Path(record["output_dir"])
        assert record["returncode"]==0 and record["inputs_unchanged"] and not record["timed_out"]
        for relative,entry in record["artifacts"].items(): assert file_digest(output/relative)==entry["sha256"]
        loaded=json.loads((output/"loaded_components.json").read_text())
        assert {c["sha256"] for c in loaded}=={a["sha256"] for a in instance["assets"]}
