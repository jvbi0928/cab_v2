"""Compare source/tests against a preserved pre-edit tar, without extracting it."""
import argparse
import difflib
import hashlib
from pathlib import Path
import tarfile

from clothbenchagent.utils import write_json, write_text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    root, output = Path(args.repository).resolve(), Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    with tarfile.open(args.baseline, "r:gz") as archive:
        before = {m.name: archive.extractfile(m).read() for m in archive.getmembers()
                  if m.isfile() and "__pycache__" not in Path(m.name).parts and Path(m.name).suffix != ".pyc"}
    current = set(before)
    for folder in ("clothbenchagent", "tests", "tools", "docs"):
        current.update(p.relative_to(root).as_posix() for p in (root / folder).rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts and "assets" not in p.parts)
    rows, diffs = [], []
    for name in sorted(current):
        path = root / name
        old, new = before.get(name), path.read_bytes() if path.is_file() else None
        if old == new:
            continue
        rows.append({"path": name, "change": "added" if old is None else "deleted" if new is None else "modified",
                     "before_sha256": hashlib.sha256(old).hexdigest() if old is not None else None,
                     "after_sha256": hashlib.sha256(new).hexdigest() if new is not None else None})
        try:
            diffs.extend(difflib.unified_diff((old or b"").decode("utf-8").splitlines(True),
                                            (new or b"").decode("utf-8").splitlines(True),
                                            fromfile="before/" + name, tofile="after/" + name))
        except UnicodeDecodeError:
            diffs.append("Binary data differs: " + name + "\n")
    write_json(output / "changes.json", {"baseline": args.baseline, "repository": str(root), "changes": rows,
               "scope": "pre-edit source/tests/tools/docs/setup snapshot, excluding bytecode; not a diff against dirty Git HEAD"})
    write_text(output / "source.diff", "".join(diffs))
    print("Compared {} snapshot/source/test paths: {} differences; no baseline files modified".format(len(current), len(rows)))


if __name__ == "__main__":
    main()
