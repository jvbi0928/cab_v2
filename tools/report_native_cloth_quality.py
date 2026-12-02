"""Re-extract a bounded C-IPC development run and execute package diagnostic profiles.

No scientific threshold is filled in, no task is registered, no PASS is issued.
"""
import argparse
import copy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json, number
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.quality_reports import evaluate_quality_profiles
from clothbenchagent.scene_verifier.versioning import checker_code_digest
from tools.audit_cipc_observation_probe import extract


def report_quality(probe, package_path, end, gap, output):
    if Path(output).exists():
        raise ValueError("new report path required")
    if number(end) <= 0 or number(gap) <= 0:
        raise ValueError("positive explicit development window and sampling gap required")
    package = load(package_path)
    if package["package_id"] != "multilayer_sphere_compression":
        raise ValueError("this development wrapper maps only the audited MSC probe roles")
    if package["roles"]["free_layers"]["count"] != {"parameter_ref":"layer_count"}:
        raise ValueError("unexpected MSC layer-count binding")
    count = package["parameters"]["layer_count"]["default"]
    bundle,old_mapping = extract(Path(probe),count)
    role_names = {"base_support":"base","free_layers":"layers","loading_body":"body"}
    mapping = dict(old_mapping,roles={new:old_mapping["roles"][old] for new,old in role_names.items()})
    instance = {"scope":"development diagnostic replay only; not an instantiated/registered scientific task",
                "package_digest":digest(package),"sources":package["sources"],
                "roles":copy.deepcopy(package["roles"]),
                "metrics":[m for m in package["metrics"] if m.get("evaluator") == "cloth-quality-v1" and m["stage"] == "probe"],
                "phases":{"probe":{"stage":"probe","start":0.,"end":end,"time_tolerance":0.,"max_sample_gap":gap}}}
    instance["roles"]["free_layers"]["count"] = count
    instance["instance_digest"] = digest(instance)
    # Rebind the evaluation context only after audited extraction of all bytes;
    # carry the old context hash rather than claiming this was a formal run.
    original_digest = digest(bundle)
    bundle = dict(bundle,instance_digest=instance["instance_digest"],mapping_digest=digest(mapping))
    metrics = evaluate_quality_profiles(instance,bundle,mapping,"probe")
    result = {"scope":instance["scope"],"development_plan":instance,"metrics":metrics,
              "raw_execution_sha256":file_digest(Path(probe)/"execution.json"), "original_observation_bundle_digest":original_digest,
              "checker_code_digest":checker_code_digest(), "observations_digest":digest(bundle),
              "all_requested_diagnostics_measured":bool(metrics) and all(m["status"] == "MEASURED" for m in metrics),
              "formal_msc_accepted":False,"new_solver_execution_performed_by_this_report":False}
    immutable_json(output,result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe",required=True)
    parser.add_argument("--package",default=str(ROOT/"clothbenchagent/canonical_scenes/packages/multilayer_sphere_compression.draft.json"))
    parser.add_argument("--end-seconds",type=float,required=True)
    parser.add_argument("--max-sample-gap",type=float,required=True)
    parser.add_argument("--output",required=True)
    args = parser.parse_args()
    result = report_quality(args.probe,args.package,args.end_seconds,args.max_sample_gap,args.output)
    print("all_requested_diagnostics_measured="+str(result["all_requested_diagnostics_measured"]))
    return 0 if result["all_requested_diagnostics_measured"] else 2


if __name__ == "__main__":
    sys.exit(main())
