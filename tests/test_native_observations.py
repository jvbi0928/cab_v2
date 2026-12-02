"""Synthetic native-ABI/geometry fixtures, NOT physical solver validation."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from .test_scene_package_pipeline import tmp_path, instance_fixture, mapping_fixture
from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.native_cipc import snapshot_rows, stencil_vertices, CIPCRecorder
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable, validate_check


def native_fixture():
    positions = [[0,0,0],[1,0,0],[0,0,1], [0,1,0],[1,1,0],[0,1,1],
                 [0,2,0],[1,2,0],[0,2,1],[0,3,0]]
    snapshot = {"node_count": 10, "node_attribute_count": 10,
        "nodes": [{"id": i, "position": p, "velocity": [0,0,0], "mass": 1., "body_force": [0,-9.81,0]} for i,p in enumerate(positions)],
        "constraints": [[i,i]+positions[i] for i in range(3)], "constraint_motions": [[0,3,0,0,0,0]],
        "triangles": [[0,0,1,2],[1,3,4,5]], "tetrahedra": [[0,6,7,8,9]],
        "shell_material": [[0,1,20,10],[1,1,20,10]], "volume_material": [[0,1,30,15]],
        "step": {"available": False, "sequence": 0}}
    components = [{"object_id": oid,"range": bounds,"representation": rep}
        for oid,bounds,rep in (("shell:0",[0,0,3,1],"cloth"),("shell:1",[3,1,6,2],"cloth"),("volume:0",[6,0,10,1],"deformable"))]
    settings = {"dt": .1,"frame_dt": .1,"frame_count": 2,"collision_enabled": True,"mu": .2,"mu_components": []}
    return snapshot,components,settings


def with_step(snapshot, sequence=1):
    snapshot["step"] = {"available": True,"sequence": sequence,"h": .1,"residual": .001,"tolerance": .01,
        "iterations": 3,"converged": True,"collision_enabled": True,"mu": .2,"thickness": .001,"dhat2": .0001,
        "stencils": [[-7,3,4,5]]}
    return snapshot


def test_native_snapshot_has_real_membership_modes_and_units():
    raw,components,settings = native_fixture()
    rows = snapshot_rows(raw,components,0,settings,"centroid")
    modes = {r["subjects"][0]: r["value"]["mode"] for r in rows if r["kind"] == "object_state"}
    assert modes == {"shell:0":"static","shell:1":"free_dynamics","volume:0":"free_dynamics"}
    vertices = next(r for r in rows if r["kind"] == "vertex_positions" and r["subjects"] == ["volume:0"])
    assert set(vertices["value"]) == {"0","1","2","3"} and vertices["component_complete"]
    assert not any(r["kind"] == "contact" for r in rows)  # no fabricated initial contact zeros
    gravity = [r for r in rows if r.get("metric") == "body_force_per_mass_y"]
    assert all(r["value"] == -9.81 and r["unit"] == "m/s2" for r in gravity)


@pytest.mark.parametrize("corruption", ["missing_node","overlap","extra_node","topology","duplicate_dbc","motion_range"])
def test_incomplete_native_state_cannot_become_inventory_evidence(corruption):
    raw,components,settings = native_fixture()
    if corruption == "missing_node": raw["nodes"].pop()
    elif corruption == "overlap": components[1]["range"][0] = 2
    elif corruption == "extra_node": components.pop()
    elif corruption == "topology": raw["triangles"][0][-1] = 8
    elif corruption == "duplicate_dbc": raw["constraints"].append(raw["constraints"][0])
    else: raw["constraint_motions"][0][1] = 100
    with pytest.raises(ValueError): snapshot_rows(raw,components,0,settings,"centroid")


def test_zero_mass_has_no_invented_center_and_partial_pin_is_not_free():
    raw,components,settings = native_fixture()
    for node in raw["nodes"][6:]: node["mass"] = 0
    raw["constraints"].append([3,3,0,1,0])
    rows = snapshot_rows(raw,components,0,settings,"center_of_mass")
    assert not any(r["kind"] == "position" and r["subjects"] == ["volume:0"] for r in rows)
    state = next(r for r in rows if r["kind"] == "object_state" and r["subjects"] == ["shell:1"])
    assert state["value"]["mode"] == "dynamic_constraint"


@pytest.mark.parametrize("encoded,expected", [([-7,3,-1,-9],[6,3]),([-7,3,4,-2],[6,3,4]),
    ([-7,3,4,5],[6,3,4,5]),([3,6,-5,-8],[3,6,4,7]),([3,4,-7,7],[3,4,6,7]),([3,4,6,7],[3,4,6,7])])
def test_ipc_negative_multiplicity_is_not_mistaken_for_vertex(encoded,expected):
    assert stencil_vertices(encoded) == expected


@pytest.mark.parametrize("converged,enabled", [(True,True),(False,True),(True,False)])
def test_pair_contact_requires_complete_completed_step(converged,enabled):
    raw,components,settings = native_fixture()
    with_step(raw)
    raw["step"].update(converged=converged, collision_enabled=enabled)
    rows = snapshot_rows(raw,components,.1,settings,"centroid")
    contacts = [r for r in rows if r["kind"] == "contact"]
    if converged and enabled:
        assert len(contacts) == 3
        assert next(r for r in contacts if r["subjects"] == ["shell:1","volume:0"])["value"] == 1
    else: assert contacts == []


def test_native_parser_rederives_values_and_rejects_old_run(tmp_path):
    raw,components,settings = native_fixture()
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    mapping["roles"]["ball"]["object_ids"] = ["volume:0"]
    mapping["roles"]["cloth"]["object_ids"] = ["missing-runtime-object"]
    record = {"schema_version":"cipc-native-v1","run_id":"native-fixture","time":0,"native_snapshot":raw,
        "components":components,"settings":settings,"center_definition":"centroid","coordinate_space":"world","length_unit":"m",
        "observations":[{"status":"PASS","value":"fake"}]}
    path = tmp_path / "native.jsonl"
    path.write_text(json.dumps(record)+"\n")
    execution = {"run_id":"native-fixture","stage":"loaded","instance_digest":instance["instance_digest"],
        "candidate_digest":mapping["candidate_digest"],"combo_id":mapping["combo_id"],"mapping_digest":digest(mapping),
        "artifacts":{"native.jsonl":{"sha256":file_digest(path)}}}
    sources = [{"path":"native.jsonl","origin":"runtime_export","adapter_id":"cipc-native-jsonl-v1"}]
    bundle = extract_observations(instance,mapping,execution,tmp_path,sources)
    assert not bundle["errors"] and all("status" not in r for r in bundle["observations"])
    missing = next(r for r in bundle["observations"] if r["subjects"] == ["missing-runtime-object"])
    assert missing["value"]["present"] is False
    execution["run_id"] = "another-run"
    assert extract_observations(instance,mapping,execution,tmp_path,sources)["errors"]


def test_missing_native_abi_fails_before_output_is_created(tmp_path):
    with pytest.raises(RuntimeError, match="rebuild"):
        CIPCRecorder(tmp_path / "native", SimpleNamespace(), "centroid", "m")
    assert not (tmp_path / "native").exists()


def test_recorder_uses_backend_snapshot_and_monotonic_substeps(tmp_path,monkeypatch):
    monkeypatch.setenv("CBA_RUN_ID","fixture")
    raw,components,settings = native_fixture()
    backend = SimpleNamespace(CBA_Reset_Observation=lambda:None,CBA_Runtime_Snapshot=lambda *args:copy.deepcopy(raw))
    recorder = CIPCRecorder(tmp_path / "native",backend,"centroid","m")
    asset = tmp_path / "mesh"
    asset.write_text("synthetic asset")
    for component in components:
        recorder.register(component["object_id"],component["range"],asset,component["representation"])
    attrs = {key:None for key in ("X","nodeAttr","DBC","DBCMotion","Elem","tet","elasticity","tetElasticity","bodyForce")}
    attrs.update(dim=3,precision="double",staticSolve=False,split=False,flow=False,seqDBC=-1,lv_fn=-1,zeroVel=False,
        normalFlowMag=0,MDBC_tmax2=-1,MDBC_tmin2=0,DBCPopBackAmt=0,scaleXMultStep=1,scaleYMultStep=1,scaleZMultStep=1,
        t=0,dt=.1,frame_dt=.1,frame_num=2,withCollision=True,mu=.2,muComp=[])
    sim = SimpleNamespace(**attrs)
    recorder.capture(sim)
    with_step(raw)
    sim.t = .1
    recorder.capture(sim)
    records = [json.loads(line) for line in (recorder.output / "observations.jsonl").read_text().splitlines()]
    assert len(records) == 2 and records[1]["native_snapshot"]["step"]["sequence"] == 1
    with pytest.raises(ValueError): recorder.capture(sim)


def row(kind, oid, value, t=0, **extra):
    return dict(kind=kind,subjects=[oid],time=t,unit="m" if kind in ("bounds","vertex_positions") else "1",value=value,**extra)


def evaluate(pid,params,observations,bindings=None,end=0,subjects=None):
    bindings = bindings or {"layers":{"object_ids":["a","b","c"]}}
    check = {"check_id":"fixture","predicate_id":pid,"predicate_version":"1.0","parameters":params,"subjects":subjects or list(bindings)}
    return evaluate_predicate(check,observations,bindings,{},dict(start=0,end=end,time_tolerance=0,max_sample_gap=1))[0]


def test_ordered_stack_keeps_semantic_order_and_signed_gap():
    params = {"axis":"y","sign":1,"minimum":.9,"maximum":1.1,"unit":"m",
              "order":[{"role":"layers","index":i} for i in range(3)]}
    rows = [row("bounds",oid,{"min":[0,i,0],"max":[1,i,1]}) for i,oid in enumerate("abc")]
    assert evaluate("spatial.ordered_stack",params,rows) == "PASS"
    rows[1]["value"],rows[2]["value"] = rows[2]["value"],rows[1]["value"]
    assert evaluate("spatial.ordered_stack",params,rows) == "FAIL"


@pytest.mark.parametrize("selection,ids,expected", [("all",[0,1],"PASS"),("all",[0],"FAIL"),("none",[],"PASS"),("none",[1],"FAIL")])
def test_component_selection_checks_entire_actual_component(selection,ids,expected):
    observations = [row("vertex_positions","a",{"0":[0,0,0],"1":[1,0,0]},component_complete=True),
                    row("constraint","a",{"vertex_ids":ids,"constraint_type":"dirichlet","complete":True})]
    assert evaluate("boundary.component_selection",{"selection":selection,"constraint_type":"dirichlet"},observations,
                    {"base":{"object_ids":["a"]}}) == expected
    observations[0]["component_complete"] = False
    with pytest.raises(EvidenceUnavailable):
        evaluate("boundary.component_selection",{"selection":selection,"constraint_type":"dirichlet"},observations,{"base":{"object_ids":["a"]}})


def test_component_stationary_tracks_every_vertex_not_only_center():
    observations = [row("vertex_positions","a",{"0":[0,0,0],"1":[1,0,0]},component_complete=True),
                    row("vertex_positions","a",{"0":[-.2,0,0],"1":[1.2,0,0]},t=1,component_complete=True)]
    assert evaluate("boundary.component_stationary",{"tolerance":.1,"unit":"m"},observations,{"base":{"object_ids":["a"]}},end=1) == "FAIL"


def test_landmark_orientation_and_size_are_not_bbox_guesses():
    params = {"edges":[[0,1],[0,2]],"directions":[[1,0,0],[0,0,1]],"length_minima":[.99,.99],"length_maxima":[1.01,1.01],
              "angle_tolerance_deg":.1,"unit":"m"}
    observations = [row("vertex_positions","a",{"0":[0,0,0],"1":[1,0,0],"2":[0,0,1]},component_complete=True)]
    binding = {"base":{"object_ids":["a"]}}
    assert evaluate("spatial.landmark_frame",params,observations,binding) == "PASS"
    observations[0]["value"]["1"] = [-1,0,0]
    assert evaluate("spatial.landmark_frame",params,observations,binding) == "FAIL"


def test_effective_parameter_not_config_and_explicit_pair_not_crossproduct():
    binding = {"ball":{"object_ids":["ball"]},"layers":{"object_ids":["l0","l1","l2","l3","l4"]}}
    params = {"metric":"ipc_final_constraint_count","threshold":0,"scope":"sampled",
              "pairs":[[{"role":"ball","index":0},{"role":"layers","index":4}]]}
    contact = {"kind":"contact","subjects":["ball","l4"],"time":0,"unit":"1","value":1,
               "metric":"ipc_final_constraint_count","basis":"native_pair_metric"}
    assert evaluate("interaction.contact_occurrence",params,[contact],binding) == "PASS"
    param = row("effective_parameter","ball",.02,metric="integrator_dt",basis="runtime_effective")
    param["unit"] = "s"
    bounds = {"parameter":"integrator_dt","minimum":.02,"maximum":.02,"unit":"s"}
    assert evaluate("physics.parameter_range",bounds,[param],{"ball":binding["ball"]}) == "PASS"
    param["basis"] = "config"
    with pytest.raises(EvidenceUnavailable): evaluate("physics.parameter_range",bounds,[param],{"ball":binding["ball"]})


@pytest.mark.parametrize("bad", ["missing_initial", "initial_time", "sequence", "step_time", "negative_h", "duplicate_time"])
def test_native_clock_rejects_missing_or_retimed_steps(bad):
    from clothbenchagent.native_cipc import validate_snapshot_clock
    raw,_,_ = native_fixture()
    with_step(raw)
    step,clock,previous,sequence = raw["step"],.1,0,0
    if bad == "missing_initial": previous = None
    elif bad == "initial_time": step = {"available":False,"sequence":0}; previous = None
    elif bad == "sequence": step["sequence"] = 2
    elif bad == "step_time": clock = .2
    elif bad == "negative_h": step["h"] = -.1
    else: clock = 0
    with pytest.raises(ValueError): validate_snapshot_clock(step,clock,previous,sequence)


def test_force_average_cannot_hide_nonuniform_nodal_forces():
    raw,components,settings = native_fixture()
    raw["nodes"][3]["body_force"][1] -= 1
    raw["nodes"][4]["body_force"][1] += 1
    values = {r["metric"]:r["value"] for r in snapshot_rows(raw,components,0,settings,"centroid")
              if r["kind"] == "effective_parameter" and r["subjects"] == ["shell:1"]}
    assert values["body_force_per_mass_y"] == -9.81
    assert values["body_force_per_mass_y_min"] == -10.81 and values["body_force_per_mass_y_max"] == -8.81


def test_native_plan_owns_output_directory_and_observer_environment(tmp_path,monkeypatch):
    from .test_scene_package_pipeline import session_fixture
    from clothbenchagent.scene_verifier import session as module
    prior = session_fixture(tmp_path)
    plan = copy.deepcopy(prior.plan)
    plan["native_observer"] = {"adapter":"cipc-native-v1","length_unit":"m","center_definition":"centroid"}
    monkeypatch.setenv("CIPC_OUTPUT_FOLDER","/not-this-execution")
    owner = module.SceneSession(tmp_path/"native-env",prior.instance,prior.files,prior.mapping_definition,prior.capabilities,
                                plan,prior.repository_root,skill_mode="off")
    seen = []
    def fake(argv,cwd,env,timeout,output):
        seen.append(env)
        return {"returncode":0,"timed_out":False,"wall_seconds":0.}
    monkeypatch.setattr(module,"_run_process",fake)
    owner._validate_plan()
    owner._execute("loaded")
    assert seen[0]["CIPC_OUTPUT_FOLDER"] == seen[0]["CBA_OUTPUT_DIR"]
    assert seen[0]["CBA_NATIVE_OBSERVATIONS"] == "1" and seen[0]["CBA_RUN_ID"].startswith("loaded-")


def test_landmark_failure_can_select_source_verified_transform_procedure():
    from clothbenchagent.scene_verifier.skill_handoff import select_procedures
    issue = {"check_id":"rotation","family":"spatial","stage":"loaded","route":"investigate_mapping",
        "binding_refs":[{"representation":"cloth","verified_features":["world_transform"]}],
        "evidence_refs":["actual-landmarks"],"observed_evidence_kinds":["vertex_positions"]}
    selected = select_procedures({"issues":[issue]}, {})[0]["eligible"]
    assert any(p["procedure_id"] == "mapping.world_transform" and p["version"] == "1.2" for p in selected)
    issue["binding_refs"][0]["verified_features"] = []
    assert not select_procedures({"issues":[issue]}, {})[0]["eligible"]
