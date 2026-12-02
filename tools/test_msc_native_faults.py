"""Owner-run, unblinded native fault tests on an existing approved development task.

The agent manually diagnoses actual feedback and submits a separate patch file.
No case label chooses a fix, grants PASS or bypasses the production controller.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json, digest, file_digest
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.agent_run import SceneProposalCommand
from clothbenchagent.scene_production import verified_production_binding


def prepare(root, baseline):
    original = load(baseline/"construction/construction_record.json")["candidate"]
    instance = load(baseline/"frozen_instance.json")
    if load(baseline/"construction/build_summary.json")["status"] != "ACCEPTED":
        raise ValueError("an actual accepted baseline is required")
    verified_production_binding(original["plan"]["production_binding"],instance)
    base_config = load(original["input_files"]["config"]["path"])
    good = {"base":base_config,"translations":{o["object_id"]:[0.,0.,0.] for o in base_config["objects"]},
            "fixed_object_ids":[o["object_id"] for o in base_config["objects"] if o["mode"]=="static"]}
    root.mkdir(parents=True,exist_ok=False)
    immutable_json(root/"baseline_reference.json", {"root":str(baseline), "instance_digest":instance["instance_digest"],
        "summary_sha256":file_digest(baseline/"construction/build_summary.json"),
        "correct_config_digest":digest(good), "scope":"owner-known development fault tests, not a blind model benchmark"})
    immutable_json(root/"correct_config.reference.json",good)
    refs = []
    for name,symbol in (("tools/msc_fault_driver.py","def run("),
                        ("clothbenchagent/native_cipc.py","def snapshot_rows(")):
        source = ROOT/name
        lines = source.read_text().splitlines()
        if not any(symbol in line for line in lines):
            raise ValueError("required native source anchor is absent: "+symbol)
        line = next(i for i,v in enumerate(lines,1) if symbol in v)
        refs.append({"path":name,"sha256":file_digest(source),"symbol":symbol,"line":line})
    for case, pointer, before, after in (("ball_offset","/translations/volume:0/0",0.,.2),
                                          ("wrong_support","/fixed_object_ids/0","shell:0","shell:1")):
        folder = root/case
        folder.mkdir()
        config = copy.deepcopy(good)
        if case == "ball_offset": config["translations"]["volume:0"][0] = after
        else: config["fixed_object_ids"][0] = after
        immutable_json(folder/"candidate/config.json",config)
        immutable_json(folder/"initial_config.json",config)
        files = copy.deepcopy(original["input_files"])
        files["config"] = {"category":"config","path":str(folder/"candidate/config.json")}
        files["driver"] = {"category":"source","path":str(ROOT/"tools/msc_fault_driver.py")}
        files["fault_harness"] = {"category":"source","path":str(Path(__file__).resolve())}
        mapping = copy.deepcopy(original["mapping"])
        capabilities = copy.deepcopy(original["capabilities"])
        mapping["combo_id"] = "cipc-native-fault-fixture"
        mapping["repository_version"] = capabilities["repository_version"] = digest(refs)
        for binding in mapping["roles"].values():
            binding["field_path"] = "base.objects"
            binding["verified_features"] = ["world_transform","constraint_selection","motion_driver",
                "native_component_identity","world_vertices","effective_constraints"]
        for node in capabilities["capabilities"]:
            node["field_path"] = "base.objects"
            node["features"] = ["world_transform","constraint_selection","motion_driver",
                "native_component_identity","world_vertices","effective_constraints"]
            node["source_refs"] = refs
        plan = copy.deepcopy(original["plan"])
        plan["repair_policy"] = {"allowed_json_fields":{"config":[pointer]}}
        plan["agent_isolation_reviewed"] = True
        plan["execution_environment"]["cohort"] = "unblinded_native_mapping_fault_test"
        for stage in plan["stages"].values():
            argv = stage["argv"]
            argv[1] = files["driver"]["path"]
            argv[argv.index("--config")+1] = files["config"]["path"]
            stage["cwd"] = str(folder/"candidate")
        for name,data in (("instance.json",instance),("input_inventory.json",files),("mapping.json",mapping),
                          ("capabilities.json",capabilities),("plan.json",plan)):
            immutable_json(folder/name,data)
        immutable_json(folder/"fault_manifest.json", {"case":case,"scope":"native loader/config fault, no fabricated observations",
            "pointer":pointer,"correct_value":before,"planted_value":after,"baseline_config_digest":digest(good),
            "initial_config_sha256":file_digest(folder/"initial_config.json"),
            "checks_and_thresholds_changed":False,"old_outputs_used_as_new_evidence":False,
            "expected_behavior":"detect actual violation; repair only if current routing and guard permit; otherwise report gap"})
        immutable_json(folder/"proposal_command.json",[str(Path(sys.executable).resolve()),str(ROOT/"tools/scene_proposal_mailbox.py"),
            "--mailbox",str(folder/"mailbox")])


def run(folder):
    instance = load(folder/"instance.json")
    owner = SceneSession(folder/"session",instance,load(folder/"input_inventory.json"),load(folder/"mapping.json"),
        load(folder/"capabilities.json"),load(folder/"plan.json"),ROOT,skill_mode="on")
    provider = SceneProposalCommand(folder/"proposal_command.json",folder/"session/agent_calls",ROOT,instance["budgets"]["max_agent_seconds"])
    result = owner.run(provider)
    print(json.dumps({k:result[k] for k in ("status","reason","solver_executions","repair_attempts","agent_calls")}))


def submit(folder,context_path,patch_path):
    context, patch = load(context_path), load(patch_path)
    if patch.get("candidate_digest") != context["feedback"]["candidate_digest"]:
        raise ValueError("patch does not address the actual supplied candidate")
    immutable_json(folder/"mailbox"/(digest(context)+".response.json"),{"context_digest":digest(context),"proposal":patch})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","run","submit"))
    p.add_argument("--root",required=True); p.add_argument("--baseline"); p.add_argument("--case",choices=("ball_offset","wrong_support"))
    p.add_argument("--context"); p.add_argument("--patch")
    a = p.parse_args(); root = Path(a.root).resolve()
    if a.action == "prepare": prepare(root,Path(a.baseline).resolve())
    elif a.action == "run": run(root/a.case)
    else: submit(root/a.case,a.context,a.patch)


if __name__ == "__main__": main()
