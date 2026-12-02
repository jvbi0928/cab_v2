from tools.build_handoff_evidence import build_report, junit_cases
from tests.test_scene_package_pipeline import tmp_path


def test_curated_evidence_never_promotes_missing_failed_skipped_or_partial_to_pass(tmp_path):
    path = tmp_path/"tests.xml"
    path.write_text('<testsuite><testcase file="tests/sample.py" name="fine[a]"/>'
                    '<testcase file="tests/sample.py" name="fine[b]"/>'
                    '<testcase file="tests/sample.py" name="failed"><failure/></testcase>'
                    '<testcase file="tests/sample.py" name="skipped"><skipped/></testcase></testsuite>')
    suite = junit_cases(path)
    registry = [{"id": str(i), "family": "fixture"} for i in range(7)]
    def bind(names, closure=True):
        return {"test_file": "tests/sample.py", "tests": names, "scope": "unit_fixture", "closure": closure, "note": "fixture"}
    bindings = {"0": bind(["fine"]), "1": bind(["fine"], False), "2": bind(["failed"]),
                "3": bind(["skipped"]), "4": bind(["unknown"]), "5": bind(["fine", "unknown"])}
    result = build_report(registry, bindings, {"unit": suite}, {"base_commit": "fixture", "digest": "fixture", "files": {}})
    assert [row["status"] for row in result["rows"]] == ["PASS", "PARTIAL", "FAIL", "NOT_RUN", "NOT_RUN", "PARTIAL", "NOT_RUN"]
    assert len(result["rows"][0]["evidence"]) == 2
