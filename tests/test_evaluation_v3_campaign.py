import csv
import json
from pathlib import Path
import tempfile
import unittest

from clothbenchagent.evaluation.v3_campaign import (
    _all_schedule_rows,
    _copy_ignore,
    _infrastructure_failure,
    _infrastructure_reason,
    _source_repository_id,
)


class EvaluationV3CampaignTests(unittest.TestCase):
    def test_copy_ignore_removes_cross_run_state_but_keeps_build(self):
        ignored = _copy_ignore(
            "root",
            [".git", ".codex", "__pycache__", "build", "src", "output"],
        )
        self.assertIn(".git", ignored)
        self.assertIn(".codex", ignored)
        self.assertIn("__pycache__", ignored)
        self.assertIn("output", ignored)
        self.assertNotIn("build", ignored)
        self.assertNotIn("src", ignored)

    def test_prompt_sandbox_root_is_under_hidden_home(self):
        source = Path(
            "clothbenchagent/evaluation/v3_campaign.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn('"/work/out"', source)
        self.assertIn('"/home/gts/work/out"', source)

    def test_repository_mapping_respects_condition(self):
        self.assertEqual(
            _source_repository_id(
                {
                    "task_id": "cipc_msc",
                    "native_scene_condition": "masked",
                }
            ),
            "cipc_masked",
        )
        self.assertEqual(
            _source_repository_id(
                {
                    "task_id": "cipc_msc",
                    "native_scene_condition": "exposed",
                }
            ),
            "cipc_exposed",
        )

    def test_completed_turn_is_not_reclassified_as_infrastructure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "instrumented_process_manifest.json").write_text(
                json.dumps({"turn_completed_observed": True}),
                encoding="utf-8",
            )
            (root / "codex_stderr.txt").write_text(
                "stream disconnected before completion",
                encoding="utf-8",
            )
            self.assertFalse(_infrastructure_failure(root))

    def test_infrastructure_reason_reports_network_sandbox_denial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "codex_stderr.txt").write_text(
                "failed to connect to websocket: "
                "Operation not permitted (os error 1)",
                encoding="utf-8",
            )
            self.assertIn(
                "network transport was denied",
                _infrastructure_reason(root),
            )


if __name__ == "__main__":
    unittest.main()
