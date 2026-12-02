"""Offline evaluation-side comparison of separately locked geometry sequences."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.evaluation_truth.geometry_sequence import compare_geometry_sequences


def compare_files(system, reference, reference_sha256, plan, output):
    if Path(output).exists():
        raise ValueError("new output file required")
    paths = {"system": Path(system), "reference": Path(reference), "plan": Path(plan)}
    before = {k: file_digest(p) for k,p in paths.items()}
    if before["reference"] != reference_sha256:
        raise ValueError("reference hash does not match evaluation owner's lock")
    data = {k: load(p) for k,p in paths.items()}
    result = compare_geometry_sequences(data["system"],data["reference"],data["plan"])
    if {k: file_digest(p) for k,p in paths.items()} != before:
        raise ValueError("comparison inputs changed while reading")
    result["input_files"] = {k: {"path":str(p.resolve()),"sha256":before[k]} for k,p in paths.items()}
    package_root = Path(__file__).resolve().parents[1]/"clothbenchagent"
    result["implementation_sha256"] = {name:file_digest(package_root/name) for name in
        ("evaluation_truth/geometry_sequence.py", "scene_verifier/cloth_quality.py")}
    immutable_json(output,result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("system", "reference", "reference-sha256", "plan", "output"):
        parser.add_argument("--"+name,required=True)
    args = parser.parse_args()
    result = compare_files(args.system,args.reference,args.reference_sha256,args.plan,args.output)
    print(result["status"])
    return 0 if result["status"] == "MEASURED" else 2


if __name__ == "__main__":
    sys.exit(main())
