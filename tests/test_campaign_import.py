import csv
import json
import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation.campaign_import import (
    discover_campaign_runs,
    import_campaign,
)


class CampaignImportTest(unittest.TestCase):
    def _make_run(self, campaign, with_log=True):
        run = (
            campaign
            / "runs"
            / "A_interface"
            / "ad_hoc_agent"
            / "A2_argus_sharp_edge"
            / "measured_rep_01"
        )
        run.mkdir(parents=True)
        solver = (
            campaign
            / "workspaces"
            / "A_interface"
            / "ad_hoc_agent"
            / "A2_argus_sharp_edge"
            / "measured_rep_01"
            / "solver_repo"
        )
        solver.mkdir(parents=True)
        (solver / "README.md").write_text("solver", encoding="utf-8")
        (run / "baseline_run_manifest.json").write_text(
            json.dumps(
                {
                    "solver_display_name": "Argus",
                    "case_slug": "sharp_edge_drag",
                    "measured_runtime_budget_seconds": 60,
                    "target_frames": 10,
                    "solver_repository": str(solver),
                }
            ),
            encoding="utf-8",
        )
        (run / "agent_prompt_rendered.md").write_text("prompt", encoding="utf-8")
        if with_log:
            (run / "execution_log.txt").write_text("completed", encoding="utf-8")
        output = run / "runs" / "measured"
        output.mkdir(parents=True)
        (output / "000001_00.obj").write_text("v 0 0 0\n", encoding="utf-8")
        return run

    def test_duplicate_detection_uses_protocol_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "framework_campaign_a"
            second = root / "framework_campaign_b"
            self._make_run(first)
            self._make_run(second)
            rows = discover_campaign_runs([first, second], None, None)
            self.assertEqual(len(rows), 2)
            self.assertEqual(sum(row["eligible"] == "yes" for row in rows), 1)
            duplicate = next(row for row in rows if row["duplicate_of"])
            self.assertEqual(duplicate["exclusion_reason"], "duplicate_copy")

    def test_missing_log_is_explicit_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            campaign = Path(tmp) / "framework_campaign"
            self._make_run(campaign, with_log=False)
            rows = discover_campaign_runs([campaign], None, None)
            self.assertEqual(rows[0]["eligible"], "no")
            self.assertIn("missing_raw_log", rows[0]["exclusion_reason"])

    def test_import_writes_protocol_before_inventory_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            campaign = root / "framework_campaign"
            self._make_run(campaign)
            output = root / "evaluation_v2"
            result = import_campaign([campaign], output)
            self.assertEqual(result["summary"]["discovered"], 1)
            self.assertTrue((output / "config" / "eligibility_rules.yaml").exists())
            self.assertTrue((output / "config" / "environment_snapshot.json").exists())
            inventory = output / "inventory" / "complete_run_inventory.csv"
            self.assertTrue(inventory.exists())
            with inventory.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["method_id"], "ad_hoc")
            self.assertEqual(rows[0]["task_id"], "argus_sharp")


if __name__ == "__main__":
    unittest.main()
