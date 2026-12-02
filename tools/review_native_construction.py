"""Review this increment against pre-edit snapshots, not the dirty Git HEAD."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import tarfile

from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.skill_runtime import skill_identity
from clothbenchagent.scene_verifier.versioning import checker_code_digest


def compare(root, snapshot, additions, output, label):
    with tarfile.open(snapshot, "r:gz") as archive:
        before = {m.name: archive.extractfile(m).read() for m in archive.getmembers() if m.isfile()}
    changes, diff = [], []
    for name in sorted(set(before) | set(additions)):
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("snapshot path escaped review root")
        path = root / relative
        if path.is_symlink():
            raise ValueError("review member may not redirect to another path")
        old, new = before.get(name), path.read_bytes() if path.is_file() else None
        if old == new:
            continue
        sha = lambda value: hashlib.sha256(value).hexdigest() if value is not None else None
        changes.append({"path": name, "before_sha256": sha(old), "after_sha256": sha(new),
                        "change": "added" if old is None else "deleted" if new is None else "modified"})
        diff.extend(difflib.unified_diff((old or b"").decode("utf-8").splitlines(True),
                                       (new or b"").decode("utf-8").splitlines(True),
                                       fromfile="before/"+name, tofile="after/"+name))
    immutable_json(output / (label+"_changes.json"), {"root": str(root), "snapshot": str(snapshot),
                   "snapshot_sha256": file_digest(snapshot), "scope": "snapshot members plus explicit new files", "changes": changes})
    with (output / (label+"_changes.diff")).open("x", encoding="utf-8") as stream:
        stream.write("".join(line if line.endswith("\n") else line+"\n\\ No newline at end of file\n" for line in diff))
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--framework-baseline", required=True)
    parser.add_argument("--native-baseline", required=True)
    parser.add_argument("--native-root", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    root, native = Path(__file__).resolve().parents[1], Path(args.native_root).resolve()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    additions = ["clothbenchagent/native_cipc.py", "clothbenchagent/scene_construction.py",
                 "clothbenchagent/scene_verifier/geometry_checks.py", "tests/test_native_observations.py",
                 "tests/test_scene_construction.py", "tools/check_cipc_observation_source.py",
                 "tools/review_native_construction.py", "docs/native_observation_and_initial_construction.md"]
    framework_changes = compare(root, Path(args.framework_baseline).resolve(), additions, output, "framework")
    native_changes = compare(native, Path(args.native_baseline).resolve(), ["Library/FEM/Shell/CBA_OBSERVATION.h"], output, "native")
    draft = "clothbenchagent/canonical_scenes/packages/multilayer_sphere_compression.draft.json"
    with tarfile.open(args.framework_baseline, "r:gz") as archive:
        before = archive.extractfile(draft).read()
    report = {"framework_file_changes": len(framework_changes), "native_file_changes": len(native_changes),
              "skill": skill_identity(), "checker_code_digest": checker_code_digest(),
              "msc_draft_sha256": file_digest(root/draft), "msc_draft_unchanged": (root/draft).read_bytes() == before,
              "validation_boundary": "see tests_final_2.xml and cpp_syntax_2/result.json; no native linked-module/model/physics execution",
              "native_binary_rebuilt": False, "physical_solver_runs": 0, "real_model_calls": 0,
              "other_repository_copies_modified": False}
    immutable_json(output / "summary.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
