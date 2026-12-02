import unittest
from pathlib import Path
import sys
import tempfile

from clothbenchagent.evaluation.v3_common_events import (
    append_external_event,
    execute_instrumented_command,
    isolated_codex_environment,
    _registered_native_process,
    _redact_command,
    normalize_codex_events,
    summarize_common_events,
)


class CommonEventTests(unittest.TestCase):
    def fixture(self):
        return [
            {
                "type": "item.completed",
                "elapsed_s": 1,
                "item": {
                    "type": "command_execution",
                    "command": "rg scene README.md",
                    "exit_code": 0,
                },
            },
            {
                "type": "item.completed",
                "elapsed_s": 2,
                "item": {
                    "type": "command_execution",
                    "command": "./build/bin/argus-cloth conf/drag_cloth.json",
                    "exit_code": 0,
                },
            },
            {
                "type": "turn.completed",
                "elapsed_s": 3,
                "usage": {
                    "input_tokens": 100,
                    "cached_input_tokens": 25,
                    "output_tokens": 30,
                },
            },
        ]

    def test_method_label_does_not_change_metrics(self):
        summaries = []
        for method_id in ("ad_hoc", "structured_prompt", "clothbenchagent"):
            rows = normalize_codex_events(
                self.fixture(),
                run_uid="test-{}".format(method_id),
                method_id=method_id,
                task_id="argus_sharp",
            )
            summaries.append(summarize_common_events(rows))
        ignored = {"run_uid", "method_id"}
        first = {key: value for key, value in summaries[0].items() if key not in ignored}
        for summary in summaries[1:]:
            observed = {
                key: value for key, value in summary.items() if key not in ignored
            }
            self.assertEqual(first, observed)

    def test_agent_steps_and_native_launches(self):
        rows = normalize_codex_events(
            self.fixture(),
            run_uid="run",
            method_id="ad_hoc",
            task_id="argus_sharp",
        )
        summary = summarize_common_events(rows)
        self.assertEqual(summary["agent_steps"], 2)
        self.assertEqual(summary["native_launches"], 1)
        self.assertEqual(summary["completed_candidates"], 1)
        self.assertEqual(summary["agent_input_tokens"], 100)

    def test_posthoc_invalid_candidate_is_separate_event(self):
        rows = normalize_codex_events(
            self.fixture(),
            run_uid="run",
            method_id="ad_hoc",
            task_id="argus_sharp",
        )
        append_external_event(
            rows,
            run_uid="run",
            method_id="ad_hoc",
            task_id="argus_sharp",
            event_type="candidate_evaluation",
            status="FAIL",
            invalid_candidate=True,
        )
        summary = summarize_common_events(rows)
        self.assertEqual(summary["invalid_candidates"], 1)
        self.assertEqual(summary["agent_steps"], 2)

    def test_instrumented_process_records_timestamped_jsonl(self):
        program = (
            "import json,sys;"
            "sys.stdin.read();"
            "print(json.dumps({'type':'item.completed','item':"
            "{'type':'command_execution','command':'rg README','exit_code':0}}));"
            "print(json.dumps({'type':'turn.completed','usage':"
            "{'input_tokens':10,'cached_input_tokens':2,'output_tokens':3}}))"
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = execute_instrumented_command(
                [sys.executable, "-c", program],
                prompt="test prompt",
                output=Path(tmp),
                run_uid="TEST-RUN",
                method_id="ad_hoc",
                task_id="argus_sharp",
                timeout_s=10,
            )
            self.assertEqual(result["return_code"], 0)
            self.assertEqual(result["summary"]["agent_steps"], 1)
            self.assertEqual(result["summary"]["agent_input_tokens"], 10)
            self.assertTrue((Path(tmp) / "common_events.jsonl").exists())
            self.assertFalse(result["manifest"]["common_feedback_returned_to_agent"])

    def test_isolated_codex_home_contains_auth_only_and_is_removed(self):
        with tempfile.TemporaryDirectory() as source:
            source_path = Path(source)
            (source_path / "auth.json").write_text("{}", encoding="utf-8")
            with isolated_codex_environment(
                source_codex_home=source_path,
                base_environment={"PATH": "/usr/bin"},
            ) as environment:
                isolated = Path(environment["CODEX_HOME"])
                self.assertEqual(
                    sorted(path.name for path in isolated.iterdir()),
                    ["auth.json"],
                )
                self.assertNotEqual(isolated, source_path)
            self.assertFalse(isolated.exists())

    def test_proxy_values_are_redacted_from_process_manifest_command(self):
        redacted = _redact_command(
            ["env", "HTTPS_PROXY=http://secret.example:1234", "PATH=/usr/bin"]
        )
        self.assertEqual(redacted[1], "HTTPS_PROXY=<redacted-set>")
        self.assertEqual(redacted[2], "PATH=/usr/bin")

    def test_registered_native_process_detection_is_task_specific(self):
        self.assertTrue(
            _registered_native_process(
                "argus_sharp",
                ["/tmp/build/bin/argus-cloth", "conf/scene.json"],
            )
        )
        self.assertTrue(
            _registered_native_process(
                "cipc_msc",
                [
                    "/home/gts/anaconda3/envs/IPC/bin/python",
                    "/home/gts/cipc/Projects/FEM/demo.py",
                ],
            )
        )
        self.assertTrue(
            _registered_native_process(
                "stiffgipc_dbc",
                ["/tmp/build/GIPC", "5"],
            )
        )
        self.assertFalse(
            _registered_native_process(
                "cipc_msc",
                ["/usr/bin/python3", "-m", "pytest"],
            )
        )

    def test_process_monitor_counts_actual_cipc_child(self):
        child = (
            "import subprocess,sys,json;"
            "sys.stdin.read();"
            "subprocess.run([sys.executable,'-c',"
            "'import time;time.sleep(0.4)',"
            "'/tmp/Projects/FEM/probe_demo.py']);"
            "print(json.dumps({'type':'turn.completed','usage':"
            "{'input_tokens':1,'cached_input_tokens':0,'output_tokens':1}}))"
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = execute_instrumented_command(
                [sys.executable, "-c", child],
                prompt="test",
                output=Path(tmp),
                run_uid="TEST-CIPC",
                method_id="ad_hoc",
                task_id="cipc_msc",
                timeout_s=5,
                probe_budget_s=2,
                solver_budget_s=2,
                max_total_solver_time_s=3,
                max_native_concurrency=1,
            )
        self.assertEqual(result["return_code"], 0)
        self.assertEqual(result["manifest"]["observed_native_launches"], 1)
        self.assertEqual(
            result["manifest"]["maximum_native_concurrency_observed"],
            1,
        )
        self.assertEqual(
            result["manifest"]["native_process_records"][0]["kind"],
            "probe",
        )
        self.assertFalse(result["protocol_deviation"])


if __name__ == "__main__":
    unittest.main()
