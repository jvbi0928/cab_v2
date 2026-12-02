import csv
from pathlib import Path
import tempfile
import unittest

from clothbenchagent.evaluation.v3_protocol import (
    TASKS,
    _canonical_brief,
    _e2_schedule,
    _e3_ablation_schedule,
    _e3_exposed_schedule,
    _ignored,
    _freeze_manifest,
    _schedule_errors,
)


class EvaluationV3ScheduleTests(unittest.TestCase):
    def test_all_canonical_briefs_render(self):
        for task in TASKS:
            brief = _canonical_brief(task)
            self.assertIn(task["task_id"], brief)
            self.assertIn(str(task["target_frames"]), brief)

    def test_balanced_schedule_is_deterministic_and_valid(self):
        first = _e2_schedule()
        second = _e2_schedule()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 90)
        self.assertEqual(_schedule_errors(first, _e3_exposed_schedule(), _e3_ablation_schedule()), [])

    def test_schedule_run_uids_are_unique(self):
        rows = _e2_schedule() + _e3_exposed_schedule() + _e3_ablation_schedule()
        run_uids = [row["run_uid"] for row in rows]
        self.assertEqual(len(run_uids), 140)
        self.assertEqual(len(set(run_uids)), 140)

    def test_cpu_tasks_precede_stiffgipc_in_e2(self):
        rows = _e2_schedule()
        first_stiff = next(
            index for index, row in enumerate(rows) if row["task_id"] == "stiffgipc_dbc"
        )
        self.assertTrue(
            all(row["task_id"] != "stiffgipc_dbc" for row in rows[:first_stiff])
        )
        self.assertEqual(first_stiff, 60)

    def test_framework_snapshot_excludes_v3_output(self):
        self.assertTrue(
            _ignored(Path("experiments/evaluation_v3/config/protocol.yaml"))
        )
        self.assertTrue(
            _ignored(
                Path(
                    "experiments/"
                    "evaluation_v3_calibration_invalid_20260728/"
                    "runs/E2-AS-CBA-R01/output.json"
                )
            )
        )

    def test_task_specific_budgets_are_frozen_into_every_schedule_row(self):
        expected = {
            task["task_id"]: {
                "agent_budget_s": task["agent_budget_s"],
                "probe_budget_s": task["probe_budget_s"],
                "solver_budget_s": task["solver_budget_s"],
                "max_total_solver_time_s": task[
                    "max_total_solver_time_s"
                ],
                "max_native_concurrency": 1,
            }
            for task in TASKS
        }
        for row in (
            _e2_schedule()
            + _e3_exposed_schedule()
            + _e3_ablation_schedule()
        ):
            for field, value in expected[row["task_id"]].items():
                self.assertEqual(row[field], value)

    def test_freeze_manifest_never_hashes_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "schedule").mkdir()
            (root / "config" / "freeze_manifest.json").write_text(
                "old", encoding="utf-8"
            )
            protocol = root / "protocol.md"
            protocol.write_text("protocol", encoding="utf-8")
            manifest = _freeze_manifest(root, protocol)
            paths = {entry["relative_path"] for entry in manifest["entries"]}
            self.assertNotIn("config/freeze_manifest.json", paths)

    def test_freeze_manifest_records_protocol_amendment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "schedule").mkdir()
            protocol = root / "protocol.md"
            amendment = root / "amendment.md"
            protocol.write_text("protocol", encoding="utf-8")
            amendment.write_text("amendment", encoding="utf-8")
            manifest = _freeze_manifest(
                root,
                protocol,
                protocol_amendment=amendment,
            )
            roles = {
                item["role"]
                for item in manifest["source_protocol_documents"]
            }
            self.assertEqual(
                roles,
                {"base_protocol", "protocol_amendment"},
            )


if __name__ == "__main__":
    unittest.main()
