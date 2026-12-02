"""Re-extract and check actual native probe artifacts, with explicit scope.

This is a development-port acceptance tool, NOT the MSC scientific protocol.
Expected node counts, roles and fixture distinctions are fixed here rather
than accepted from a driver's self-reported PASS field.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.predicates import evaluate_predicate


def read_execution(path):
    record = load(path/"execution.json")
    if record["returncode"] != 0 or record["timed_out"]:
        raise ValueError("native execution did not complete: "+str(path))
    for relative, expected in record["artifacts"].items():
        if file_digest(path/relative) != expected:
            raise ValueError("raw output changed: "+relative)
    return record


def extract(path, layer_count):
    execution = read_execution(path)
    config = load(path/"config.json")
    instance = {"instance_digest": digest({"development_config": config})}
    mapping = {"candidate_digest": digest({"driver": execution["driver_sha256"], "config": config,
                "binary": load(path/"child_result.json")["binary_sha256"]}), "combo_id": "development_probe",
               "roles": {"base": {"object_ids": ["shell:0"]},
                         "layers": {"object_ids": ["shell:"+str(i+1) for i in range(layer_count)]},
                         "body": {"object_ids": ["volume:0"]}}}
    manifest = dict(instance, candidate_digest=mapping["candidate_digest"], combo_id=mapping["combo_id"],
                    mapping_digest=digest(mapping), run_id=path.name, stage="probe",
                    artifacts={k:{"sha256":v} for k,v in execution["artifacts"].items()})
    bundle = extract_observations(instance, mapping, manifest, path,
                                 [{"path":"observations/observations.jsonl", "origin":"runtime_export", "adapter_id":"cipc-native-jsonl-v1"}])
    if bundle["errors"]:
        raise ValueError("native extraction failed: "+str(bundle["errors"]))
    return bundle, mapping


def check(bundle, mapping, predicate, subjects, params, start=0, end=0, version="1.0"):
    roles = {"base": {"count":1,"mode":"static","representations":["cloth"]},
             "layers": {"count":len(mapping["roles"]["layers"]["object_ids"]),"mode":"free_dynamics","representations":["cloth"]},
             "body": {"count":1,"mode":"free_dynamics","representations":["deformable"]}}
    status, observed, used = evaluate_predicate({"check_id": "development_port_check", "predicate_id": predicate,
          "predicate_version": version, "subjects": subjects, "parameters": params}, bundle["observations"], mapping["roles"], roles,
          {"start":start,"end":end,"time_tolerance":0,"max_sample_gap":.02})
    return {"status":status,"observed":observed,"used_observation_ids":[r["observation_id"] for r in used]}


def audit(root):
    root = Path(root).resolve()
    on, off = root/"msc_observe_on", root/"msc_observe_off"
    a, mapping = extract(on, 5)
    read_execution(off)
    final_a, final_b = load(on/"final_snapshot.json"), load(off/"final_snapshot.json")
    if load(on/"config.json") != load(off/"config.json"):
        raise ValueError("observation comparison configurations differ")
    pair_children = [load(path/"child_result.json") for path in (on, off)]
    if len({child["binary_sha256"] for child in pair_children}) != 1:
        raise ValueError("off/on comparison binaries differ")
    result = {"scope":"native observation-port development checks; not complete/formal MSC acceptance",
              "simulation_window_seconds":[0,.04], "checks":{},
              "raw_executions":{name:file_digest(root/name/"execution.json") for name in
                  ("msc_observe_on","msc_observe_off","msc_wrong_dbc","msc_missing_dbc","contact_observe_on")}}
    checks = result["checks"]
    equality = {key:final_a[key] == final_b[key] for key in final_a if key != "step"}
    checks["observe_on_off_state_equality"] = {"status":"PASS" if all(equality.values()) else "FAIL", "fields":equality,
                  "interpretation":"identical stored doubles/integers for this binary, initial condition and short CPU run only"}
    geometry = {p.name:file_digest(p) == file_digest(off/"native"/p.name) for p in sorted((on/"native").glob("*")) if p.suffix in (".obj", ".vtk")}
    checks["observe_on_off_native_geometry"] = {"status":"PASS" if geometry and all(geometry.values()) else "FAIL", "files":geometry}
    checks["actual_inventory"] = check(a,mapping,"object.inventory",["base","layers","body"],{},end=.04)
    counts = {"nodes":final_a["node_count"],"shell_triangles":len(final_a["triangles"]),"tetrahedra":len(final_a["tetrahedra"]),"dirichlet_vertices":len(final_a["constraints"])}
    checks["actual_counts"] = {"status":"PASS" if counts == {"nodes":6406,"shell_triangles":8640,"tetrahedra":6851,"dirichlet_vertices":441} else "FAIL", "observed":counts}
    checks["base_constraints"] = check(a,mapping,"boundary.component_selection",["base"],{"selection":"all","constraint_type":"dirichlet"},end=.04)
    checks["free_components_unpinned"] = check(a,mapping,"boundary.component_selection",["layers","body"],{"selection":"none","constraint_type":"dirichlet"},end=.04)
    checks["base_exactly_stationary_in_probe"] = check(a,mapping,"boundary.component_stationary",["base"],{"tolerance":0,"unit":"m"},end=.04)
    checks["actual_volume_topology"] = check(a,mapping,"geometry.mesh_validity",["body"],{"representation":"tet","unit":"m"})
    # Native effective-DOF set is measured, not inferred from membership.
    dofs = [r for r in a["observations"] if r["kind"] == "constraint_dofs" and r["time"] == 0]
    identities = {(r["subjects"][0], d["vertex_id"], d["axis"], d["kind"]) for r in dofs for d in r["value"]["dofs"]}
    expected = {("shell:0", vertex, axis, "position") for vertex in range(441) for axis in "xyz"}
    checks["effective_dof_identity"] = {"status":"PASS" if identities == expected else "FAIL", "effective_dofs":len(identities)}
    for name, pid, subjects, params in (("msc_wrong_dbc","boundary.component_selection",["layers","body"],{"selection":"none","constraint_type":"dirichlet"}),
                                      ("msc_missing_dbc","boundary.component_selection",["base"],{"selection":"all","constraint_type":"dirichlet"})):
        bundle, binding = extract(root/name,5)
        measured = check(bundle,binding,pid,subjects,params)
        checks[name+"_rejected"] = {"status":"PASS" if measured["status"] == "FAIL" else "FAIL", "actual_check":measured,
                                    "intervention":"explicit development injection, not a naturally occurring repair"}
    # This independent low-cost positive-contact scene is explicitly NOT MSC.
    contact, binding = extract(root/"contact_observe_on",1)
    pair = [[{"role":"base","index":0},{"role":"body","index":0}]]
    occurrence = {"pairs":pair,"metric":"ipc_final_constraint_count","threshold":0,"scope":"sampled"}
    checks["native_contact_positive_fixture"] = check(contact,binding,"interaction.contact_occurrence",["base","body"],occurrence,.02,.04,"1.1")
    wrong = dict(occurrence,pairs=[[{"role":"layers","index":0},{"role":"body","index":0}]])
    absent = check(contact,binding,"interaction.contact_occurrence",["layers","body"],wrong,.02,.04,"1.1")
    checks["remote_pair_not_global_positive"] = {"status":"PASS" if absent["status"] == "FAIL" else "FAIL", "actual_check":absent}
    missing = dict(contact, observations=[r for r in contact["observations"] if r["kind"] != "contact" or r["subjects"] != ["shell:1","volume:0"]])
    gap = check(missing,binding,"evidence.pair_coverage",["layers","body"],{"pairs":wrong["pairs"],"metric":wrong["metric"]},.02,.04)
    checks["removed_pair_not_zero"] = {"status":"PASS" if gap["status"] == "UNAVAILABLE" else "FAIL", "actual_check":gap,
                                      "intervention":"replay-only removed observations; no extra native run"}
    result["performance_observations"] = {"on":pair_children[0], "off":pair_children[1],
        "interpretation":"single on/off pair, including IO; not a reliable overhead estimate or solver performance comparison"}
    result["status"] = "PASS" if all(c["status"] == "PASS" for c in checks.values()) else "FAIL"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = audit(args.root)
    immutable_json(args.output,result)
    print(json.dumps({"status":result["status"],"checks":{k:v["status"] for k,v in result["checks"].items()}},ensure_ascii=False))
    return 0 if result["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
