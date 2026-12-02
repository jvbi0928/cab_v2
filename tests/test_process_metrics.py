import json
import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation.fields import (
    COMMON_AUDIT_FIELDS,
    RUN_INVENTORY_FIELDS,
)
from clothbenchagent.evaluation.process_metrics import extract_process_metrics
from clothbenchagent.utils import write_csv


class ProcessMetricsTest(unittest.TestCase):
    def test_extracts_only_source_grounded_values_and_writes_funnel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "run"
            run.mkdir()
            solver = root / "solver"
            solver.mkdir()
            (run / "baseline_run_manifest.json").write_text("{}", encoding="utf-8")
            configs = run / "configs"
            configs.mkdir()
            (configs / "scene.json").write_text("{}", encoding="utf-8")
            measured = run / "runs" / "measured"
            measured.mkdir(parents=True)
            (measured / "command_log.txt").write_text("solver", encoding="utf-8")
            (measured / "000001.obj").write_text("v 0 0 0\n", encoding="utf-8")
            (run / "agent_stderr.txt").write_text("exec\nexec\n", encoding="utf-8")
            (run / "generated_files_inventory.csv").write_text(
                "relative_path,category\na.txt,output\nb.txt,output\n",
                encoding="utf-8",
            )
            (run / "run_summary.json").write_text(
                json.dumps({"wall_clock_seconds_reported_by_solver": 4}),
                encoding="utf-8",
            )
            (run / "run_progress.csv").write_text(
                "timestamp,stage\n"
                "2026-01-01T00:00:00,agent_execution\n"
                "2026-01-01T00:00:10,agent_execution\n",
                encoding="utf-8",
            )
            (run / "human_correction_log.csv").write_text(
                "action,notes\nnone,none\n", encoding="utf-8"
            )
            inventory_row = {key: "" for key in RUN_INVENTORY_FIELDS}
            inventory_row.update(
                {
                    "run_uid": "run_1",
                    "source_root": str(run),
                    "method_id": "ad_hoc",
                    "task_id": "cipc_msc",
                    "native_scene_condition": "masked",
                    "solver_repo_path": str(solver),
                    "raw_log_path": str(measured / "command_log.txt"),
                    "output_path": str(measured),
                    "eligible": "yes",
                }
            )
            audit_row = {key: "" for key in COMMON_AUDIT_FIELDS}
            audit_row.update(
                {
                    "run_uid": "run_1",
                    "method_id": "ad_hoc",
                    "task_id": "cipc_msc",
                    "native_scene_condition": "masked",
                    "exec": "1",
                    "scene_action_valid": "1",
                    "accepted": "1",
                }
            )
            inventory = root / "inventory.csv"
            audit = root / "audit.csv"
            write_csv(inventory, RUN_INVENTORY_FIELDS, [inventory_row])
            write_csv(audit, COMMON_AUDIT_FIELDS, [audit_row])
            result = extract_process_metrics(inventory, audit, root / "process")
            row = result["process_rows"][0]
            self.assertEqual(row["attempts_to_first_exec"], "1")
            self.assertEqual(row["agent_steps"], "2")
            self.assertEqual(row["files_touched"], "2")
            self.assertEqual(row["solver_wall_time_s"], "4")
            self.assertEqual(row["agent_wall_time_s"], "6")
            self.assertTrue((root / "process" / "stage_funnel.csv").exists())

    def test_missing_metrics_remain_na(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "run"
            run.mkdir()
            inventory_row = {key: "" for key in RUN_INVENTORY_FIELDS}
            inventory_row.update(
                {
                    "run_uid": "run_missing",
                    "source_root": str(run),
                    "method_id": "structured_prompt",
                    "task_id": "stiffgipc_dbc",
                    "native_scene_condition": "exposed",
                    "eligible": "yes",
                }
            )
            audit_row = {key: "" for key in COMMON_AUDIT_FIELDS}
            audit_row.update({"run_uid": "run_missing", "exec": "0", "accepted": "0"})
            inventory = root / "inventory.csv"
            audit = root / "audit.csv"
            write_csv(inventory, RUN_INVENTORY_FIELDS, [inventory_row])
            write_csv(audit, COMMON_AUDIT_FIELDS, [audit_row])
            result = extract_process_metrics(inventory, audit, root / "process")
            self.assertEqual(result["process_rows"][0]["agent_steps"], "NA")
            self.assertEqual(result["process_rows"][0]["agent_wall_time_s"], "NA")


if __name__ == "__main__":
    unittest.main()
