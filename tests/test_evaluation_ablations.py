import tempfile
from pathlib import Path
import unittest

from clothbenchagent.evaluation.ablations import run_ablation_suite
from clothbenchagent.evaluation.score import score_registry
from clothbenchagent.utils import read_csv
from tests.test_evaluation_harness import _suite_with_run


class EvaluationAblationTest(unittest.TestCase):
    def test_ablation_copy_does_not_mutate_original_and_scene_removal_degrades(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp)
            score_registry(root / "construction_run_registry.csv", root)
            out = Path(tmp) / "ablations"
            result = run_ablation_suite(root, row["eval_run_id"], out)
            self.assertTrue((run_dir / "scene_verification" / "scene_action_summary.csv").exists())
            rows = read_csv(out / "ablation_results.csv")
            self.assertTrue(rows)
            scene_row = next(row for row in rows if row["ablation_id"] == "without_scene_action_verifier")
            self.assertIn("scene_action_status", scene_row["expected_degradation"])
            self.assertIn("delta=", scene_row["actual_degradation"])
            self.assertEqual(scene_row["ablation_mode"], "artifact_removal")
            self.assertEqual(scene_row["measured_reexecution"], "no")
            self.assertEqual(scene_row["counterfactual_only"], "yes")
            self.assertIn("construction-quality", scene_row["interpretation_boundary"])
            self.assertTrue((out / "without_scene_action_verifier" / run_dir.name).exists())


if __name__ == "__main__":
    unittest.main()
