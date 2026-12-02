"""Export a focused author-only review; never execute archived scripts/solvers."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import tarfile

from clothbenchagent.contracts.scene_package import immutable_json
from clothbenchagent.skill_runtime import SKILL_ROOT, load_skill_bundle, skill_identity


def _hash(value):
    return hashlib.sha256(value).hexdigest() if value is not None else None


def _write_new(path, text):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--old-skill-root", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--include-path", action="append", default=[], help="additional new repository-relative files to compare against the snapshot")
    parser.add_argument("--exclude-path", action="append", default=[], help="explicit preexisting paths outside this snapshot/task scope")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    with tarfile.open(args.baseline, "r:gz") as archive:
        before = {entry.name: archive.extractfile(entry).read() for entry in archive.getmembers() if entry.isfile()}
    # Compare the actual pre-turn snapshot, not the unrelated dirty Git HEAD.
    current = set(before)
    current.update(path.relative_to(root).as_posix() for path in SKILL_ROOT.rglob("*") if path.is_file())
    current.update(["clothbenchagent/skill_runtime.py", "tests/test_scene_mapping_skill.py",
                    "docs/scene_mapping_skill.md", "tools/review_scene_mapping_integration.py",
                    ".agents/skills/scene-mapping"])
    for name in args.include_path:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("additional comparison path must stay inside the repository")
        current.add(path.as_posix())
    for name in args.exclude_path:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("excluded comparison path must stay inside the repository")
        current.discard(path.as_posix())
    changes, diff = [], []
    for name in sorted(current):
        path = root / name
        old = before.get(name)
        new = os.readlink(str(path)).encode("utf-8") if path.is_symlink() else path.read_bytes() if path.is_file() else None
        if old == new:
            continue
        changes.append({"path": name, "change": "added" if old is None else "deleted" if new is None else "modified",
                        "before_sha256": _hash(old), "after_sha256": _hash(new), "symlink": path.is_symlink()})
        diff.extend(difflib.unified_diff((old or b"").decode("utf-8").splitlines(True),
                                        (new or b"").decode("utf-8").splitlines(True),
                                        fromfile="before/" + name, tofile="after/" + name))
    immutable_json(output / "framework_changes.json", {"baseline": str(Path(args.baseline).resolve()),
                   "scope": "snapshot members plus explicit additional files; excludes unrelated assets and declared out-of-scope paths",
                   "excluded_paths": args.exclude_path,
                   "changes": changes})
    _write_new(output / "framework_changes.diff", "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in diff))
    old_root = Path(args.old_skill_root).resolve()
    old_paths = {p.relative_to(old_root).as_posix(): p for p in old_root.rglob("*") if p.is_file()}
    new_paths = {p.relative_to(SKILL_ROOT).as_posix(): p for p in SKILL_ROOT.rglob("*") if p.is_file()}
    skill_diff = []
    for name in sorted(set(old_paths) | set(new_paths)):
        old = old_paths[name].read_text(encoding="utf-8") if name in old_paths else ""
        new = new_paths[name].read_text(encoding="utf-8") if name in new_paths else ""
        skill_diff.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                             fromfile="runtime-0.3/" + name, tofile="runtime-0.4/" + name))
    _write_new(output / "skill_changes.diff", "".join(skill_diff))
    immutable_json(output / "skill_identity.json", skill_identity())
    immutable_json(output / "review_scope.json", {
        "old_skill_preserved_at": str(old_root), "old_runtime_files": len(old_paths),
        "current_runtime_files": len(new_paths), "framework_changes": len(changes),
        "not_in_default_runtime": sorted(set(old_paths) - set(new_paths)),
        "interpretation": "Excluded repository cards/source index remain in the original and author archive; not destroyed.",
        "validation_level": "source_and_contract_checks_only; no model or physical solver experiment"})
    print(json.dumps({"output": str(output), "framework_changes": len(changes),
                      "skill": skill_identity(load_skill_bundle())}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
