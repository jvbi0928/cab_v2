import csv
import json
import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation.common_audit import audit_common
from clothbenchagent.evaluation.fields import RUN_INVENTORY_FIELDS
from clothbenchagent.utils import write_csv


class CommonAuditTest(unittest.TestCase):
    def _fixture(self, root, weak_action=False):
        run = root / "run"
        run.mkdir()
        solver = root / "solver"
        solver.mkdir()
        output = run / "runs" / "measured"
        output.mkdir(parents=True)
        for index in range(3):
            (output / "{:06d}_00.obj".format(index)).write_text("v 0 0 0\n", encoding="utf-8")
        action = "drag motion with displacement" if not weak_action else "drag interaction weak or absent"
        (run / "run_summary.json").write_text(
            json.dumps(
                {
                    "target_frames": 2,
                    "frames_completed": 2,
                    "status": "completed",
                    "mesh_finiteness_checks": {"final_nan_vertices": False},
                }
            ),
            encoding="utf-8",
        )
        (run / "baseline_run_manifest.json").write_text(
            json.dumps({"command": "solver --scene config.json"}),
            encoding="utf-8",
        )
        configs = run / "configs"
        configs.mkdir()
        (configs / "scene.json").write_text(
            "cloth wedge obstacle resolution vertices fixed boundary placement clearance "
            + action
            + " contact_count contact window",
            encoding="utf-8",
        )
        (run / "execution_log.txt").write_text("completed success contact_count", encoding="utf-8")
        (run / "available_telemetry.csv").write_text("telemetry,value\ncontact_count,4\n", encoding="utf-8")
        (run / "preflight_report.md").write_text("audit evidence", encoding="utf-8")
        (run / "physical_modification_report.md").write_text(
            "No solver source code or physical model was changed.", encoding="utf-8"
        )
        (run / "claim_boundary_notes.md").write_text(
            "Execution evidence only; does not certify physical correctness.", encoding="utf-8"
        )
        row = {
            key: ""
            for key in RUN_INVENTORY_FIELDS
        }
        row.update(
            {
                "run_uid": "run_weak" if weak_action else "run_valid",
                "source_root": str(run),
                "method_id": "ad_hoc",
                "task_id": "argus_sharp",
                "solver": "Argus",
                "case_slug": "sharp_edge_drag",
                "native_scene_condition": "unavailable",
                "run_label": "rep_01",
                "agent_backend": "codex",
                "prompt_path": str(run / "baseline_run_manifest.json"),
                "budget_s": "60",
                "stop_rule": "target_frames=2; timeout_s=60",
                "raw_log_path": str(run / "execution_log.txt"),
                "output_path": str(output),
                "manifest_path": str(run / "baseline_run_manifest.json"),
                "solver_repo_path": str(solver),
                "eligible": "yes",
                "source_hash": "fixture",
            }
        )
        return row

    def _run_audit(self, rows, root):
        inventory = root / "eligible.csv"
        write_csv(inventory, RUN_INVENTORY_FIELDS, rows)
        config = root / "common_audit_v1.yaml"
        config.write_text("version: common-audit-v1\n", encoding="utf-8")
        return audit_common(inventory, config, root / "audit")

    def test_valid_common_evidence_can_be_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self._run_audit([self._fixture(root)], root)
            row = result["audit_rows"][0]
            self.assertEqual(row["exec"], "1")
            self.assertEqual(row["scene_action_valid"], "1")
            self.assertEqual(row["core_evidence_complete"], "1")
            self.assertEqual(row["accepted"], "1")
            self.assertEqual(row["executable_false_pass"], "0")

    def test_weak_action_is_executable_false_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self._run_audit([self._fixture(root, weak_action=True)], root)
            row = result["audit_rows"][0]
            self.assertEqual(row["exec"], "1")
            self.assertEqual(row["v5_action"], "FAIL")
            self.assertEqual(row["accepted"], "0")
            self.assertEqual(row["executable_false_pass"], "1")
            self.assertEqual(row["primary_failure_code"], "V5_ACTION")

    def test_nonfinite_primary_mesh_overrides_success_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = self._fixture(root)
            output = Path(fixture["output_path"])
            (output / "000002_00.obj").write_text(
                "v nan 0 0\n",
                encoding="utf-8",
            )

            result = self._run_audit([fixture], root)

            row = result["audit_rows"][0]
            self.assertEqual(row["exec"], "1")
            self.assertEqual(row["v7_integrity"], "FAIL")
            self.assertEqual(row["accepted"], "0")
            self.assertEqual(row["primary_failure_code"], "V7_INTEGRITY")

    def test_audit_version_is_read_from_frozen_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory = root / "eligible.csv"
            write_csv(inventory, RUN_INVENTORY_FIELDS, [self._fixture(root)])
            config = root / "common_audit_v2.yaml"
            config.write_text('version: "common-audit-v2"\n', encoding="utf-8")

            result = audit_common(inventory, config, root / "audit")

            self.assertEqual(
                result["audit_rows"][0]["audit_rule_version"],
                "common-audit-v2",
            )
            summary = json.loads(
                (root / "audit" / "audit_summary.json").read_text(encoding="utf-8")
            )
            self.assertEqual(summary["audit_rule_version"], "common-audit-v2")


if __name__ == "__main__":
    unittest.main()
