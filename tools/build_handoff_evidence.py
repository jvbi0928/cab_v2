"""Build a conservative, explicitly curated acceptance/evidence crosswalk.

No test-name-prefix inference. The original handoff registry is read-only.
PASS means the curated assertion scope closed, not that a whole work package
or the research claim passed. Real-tool evidence is selected independently
of skips in the ordinary unit suite.
"""
import argparse
from collections import Counter
import datetime
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET


def sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            result.update(block)
    return result.hexdigest()


def write_new(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(data)


def code_lock(repo):
    repo = Path(repo).resolve()
    files = []
    for directory in ("clothbenchagent", "tests", "tools"):
        files.extend(p for p in (repo/directory).rglob("*") if p.is_file()
                     and "__pycache__" not in p.parts and p.suffix in (".py", ".json", ".yaml", ".yml", ".md"))
    files += [repo/p for p in ("pyproject.toml", "setup.py", "pytest.ini") if (repo/p).is_file()]
    manifest = {p.relative_to(repo).as_posix(): sha(p) for p in sorted(set(files))}
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo)).decode().strip()
    return {"schema_version": "handoff-code-lock-v1", "base_commit": commit,
            "warning": "dirty worktree is identified by file hashes, not by base_commit alone",
            "files": manifest, "digest": hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest(),
            "environment": {"python": sys.version, "platform": platform.platform()},
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}


def junit_cases(path):
    path = Path(path)
    cases = []
    for node in ET.parse(str(path)).getroot().iter("testcase"):
        result = ("FAIL" if node.find("failure") is not None or node.find("error") is not None else
                  "SKIP" if node.find("skipped") is not None else "PASS")
        cases.append({"file": node.attrib.get("file", ""), "test": node.attrib["name"],
                      "class": node.attrib.get("classname", ""), "result": result,
                      "seconds": float(node.attrib.get("time", 0))})
    return {"path": str(path.resolve()), "sha256": sha(path), "cases": cases,
            "summary": dict(Counter(case["result"] for case in cases))}


def build_report(registry, bindings, suites, lock):
    ids = [row["id"] for row in registry]
    if len(set(ids)) != len(ids) or set(bindings)-set(ids):
        raise ValueError("duplicate registry ID or binding outside registry")
    rows = []
    for original in registry:
        row = dict(original, status="NOT_RUN", evidence=[], missing_tests=[])
        binding = bindings.get(row["id"])
        row["note"] = "未建立足以覆盖本条细则的执行证据；不由同名字段或测试数量推断通过。"
        if binding:
            if type(binding["closure"]) is not bool or not binding["tests"]:
                raise ValueError("explicit closure decision and exact tests required")
            suite_name = "blender" if binding["scope"] == "real_blender" else "unit"
            suite = suites[suite_name]
            row.update(scope=binding["scope"], note=binding["note"], closure_review=binding["closure"])
            for requested in binding["tests"]:
                matched = [case for case in suite["cases"] if case["file"] == binding["test_file"]
                           and case["test"].split("[", 1)[0] == requested]
                if not matched:
                    row["missing_tests"].append(requested)
                for case in matched:
                    row["evidence"].append(dict(case, junit_path=suite["path"], junit_sha256=suite["sha256"],
                                                source_sha256=lock["files"].get(case["file"])))
            outcomes = [case["result"] for case in row["evidence"]]
            if "FAIL" in outcomes:
                row["status"] = "FAIL"
            elif outcomes and all(value == "PASS" for value in outcomes) and not row["missing_tests"]:
                row["status"] = "PASS" if binding["closure"] else "PARTIAL"
            elif "PASS" in outcomes:
                row["status"] = "PARTIAL"
        row["code_revision"] = {"base_commit": lock["base_commit"], "file_lock_digest": lock["digest"]}
        row["test_path"] = sorted(set(case["file"] for case in row["evidence"]))
        row["evidence_path"] = sorted(set(case["junit_path"] for case in row["evidence"]))
        rows.append(row)
    return {"schema_version": "handoff-implementation-evidence-v1", "registry_items": len(rows),
            "counts": dict(Counter(row["status"] for row in rows)),
            "semantics": {"PASS": "该条登记的断言在标注的证据范围内已通过；不是整体框架或论文结论完成",
                          "PARTIAL": "有真实执行的相关测试，但尚不覆盖整条细则或所需原生/集成范围",
                          "NOT_RUN": "没有足够的对应执行证据；不等于代码一定不存在",
                          "FAIL": "最终选择的对应测试存在失败"},
            "families": {family: dict(Counter(r["status"] for r in rows if r["family"] == family))
                         for family in sorted(set(row["family"] for row in rows))},
            "suites": {key: {k:v for k,v in suite.items() if k != "cases"} for key,suite in suites.items()},
            "code_lock": lock, "rows": rows}


def markdown(report):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    lines = ["# 147 项逐条实施证据对账", "", "这是实现核对，不是交接包自校验或正式物理实验结果。",
             "同一测试可能覆盖多条细则，不能把行数当作独立实验次数。", "",
             "登记 {} 项；{}。".format(report["registry_items"], "；".join("{} {}".format(k,v) for k,v in sorted(report["counts"].items()))),
             "", "| ID | 状态 | 证据范围 | 尚需满足／证据说明 |", "|---|---|---|---|"]
    for row in report["rows"]:
        note = row["note"] + (" 缺少测试："+", ".join(row["missing_tests"]) if row["missing_tests"] else "")
        lines.append("| {} | {} | {} | {} |".format(row["id"], row["status"], row.get("scope", "未执行"), cell(note)))
    lines += ["", "每条测试节点、参数化样例、源码和 JUnit 哈希见同名 JSON；原始交接登记表未改写。", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    freeze = commands.add_parser("lock")
    freeze.add_argument("--repo", required=True)
    freeze.add_argument("--output", required=True)
    generate = commands.add_parser("report")
    for name in ("repo", "registry", "bindings", "unit-junit", "blender-junit", "code-lock", "output"):
        generate.add_argument("--"+name, required=True)
    args = parser.parse_args(argv)
    if args.command == "lock":
        result = code_lock(args.repo)
        write_new(args.output, json.dumps(result, ensure_ascii=False, indent=2)+"\n")
        print(json.dumps({"digest": result["digest"], "files": len(result["files"])}))
        return 0
    if args.command != "report":
        parser.error("choose lock or report")
    lock = json.loads(Path(args.code_lock).read_text())
    if code_lock(args.repo)["digest"] != lock["digest"]:
        raise ValueError("code changed after the declared test lock; rerun tests with a new lock")
    suites = {"unit": junit_cases(args.unit_junit), "blender": junit_cases(args.blender_junit)}
    result = build_report(json.loads(Path(args.registry).read_text()), json.loads(Path(args.bindings).read_text()), suites, lock)
    result.update(original_registry_sha256=sha(args.registry), curated_bindings_sha256=sha(args.bindings))
    output = Path(args.output)
    if output.with_suffix(".json").exists() or output.with_suffix(".md").exists():
        raise ValueError("evidence output exists; choose a new immutable report name")
    write_new(output.with_suffix(".json"), json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    write_new(output.with_suffix(".md"), markdown(result))
    print(json.dumps(result["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
