import tempfile
import unittest
from pathlib import Path

from clothbenchagent.dashboard.report import write_dashboard
from clothbenchagent.evaluation.report import write_evaluation_report
from clothbenchagent.evaluation_truth import write_evaluation_truth_package
from clothbenchagent.quality import run_quality_check
from clothbenchagent.utils import read_csv, write_csv, write_text
from tests.test_run_cards import _minimal_run_dir


class Phase7QualityTest(unittest.TestCase):
    def test_quality_reports_phase7_truth_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _minimal_run_dir(tmp)
            write_evaluation_truth_package(run_dir=pack)
            write_evaluation_report(run_dir=pack)
            write_dashboard(pack)
            _, _, findings = run_quality_check(pack)
            checks = {row["check"]: row["status"] for row in findings}
            self.assertIn("EVALUATION_TRUTH_MISSING", checks)
            self.assertIn("PHYSICS_METRICS_MISSING", checks)
            self.assertIn("REFERENCE_REPLAY_STATUS_MISSING", checks)
            self.assertIn("TRAJECTORY_COMPARISON_MISSING", checks)
            self.assertIn("EVALUATION_REPORT_MISSING", checks)
            self.assertIn("FRAMEWORK_COMPARISON_MISSING", checks)
            self.assertIn("ABLATION_STUDY_MISSING", checks)

    def test_quality_catches_evaluation_local_path_leakage(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _minimal_run_dir(tmp)
            write_evaluation_truth_package(run_dir=pack)
            write_text(pack / "evaluation_truth" / "leak.md", "/home/gts/private/path\n")
            _, _, findings = run_quality_check(pack)
            leak = [row for row in findings if row["check"] == "EVALUATION_LOCAL_PATH_LEAKAGE"]
            self.assertTrue(leak)
            self.assertEqual(leak[0]["status"], "FAIL")

    def test_dashboard_includes_evaluation_matrices(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _minimal_run_dir(tmp)
            write_evaluation_truth_package(run_dir=pack)
            write_evaluation_report(run_dir=pack)
            result = write_dashboard(pack)
            dashboard = result["dashboard_dir"]
            self.assertTrue((dashboard / "physics_metric_matrix.csv").exists())
            self.assertTrue((dashboard / "reference_replay_matrix.csv").exists())
            self.assertTrue((dashboard / "ablation_summary_matrix.csv").exists())
            self.assertTrue((dashboard / "framework_comparison_matrix.csv").exists())
            self.assertTrue(read_csv(dashboard / "physics_metric_matrix.csv"))
            html = (dashboard / "index.html").read_text(encoding="utf-8")
            self.assertIn("Evaluation Truth", html)
            self.assertIn("Reference Replay", html)
            self.assertIn("Physics Metric Coverage", html)
            self.assertIn("Counterfactual ablation", html)

    def test_quality_warns_when_ablation_boundary_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _minimal_run_dir(tmp)
            write_evaluation_truth_package(run_dir=pack)
            write_evaluation_report(run_dir=pack)
            rows = read_csv(pack / "evaluation" / "ablation_results.csv")
            rows[0]["interpretation_boundary"] = ""
            write_csv(pack / "evaluation" / "ablation_results.csv", list(rows[0].keys()), rows)
            _, _, findings = run_quality_check(pack)
            boundary = [row for row in findings if row["check"] == "EVALUATION_ABLATION_BOUNDARY"]
            self.assertTrue(boundary)
            self.assertIn(boundary[0]["status"], {"WARN", "FAIL"})

    def test_quality_fails_counterfactual_marked_as_measured_reexecution(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _minimal_run_dir(tmp)
            write_evaluation_truth_package(run_dir=pack)
            write_evaluation_report(run_dir=pack)
            rows = read_csv(pack / "evaluation" / "ablation_results.csv")
            rows[0]["ablation_mode"] = "counterfactual_scoring"
            rows[0]["measured_reexecution"] = "yes"
            write_csv(pack / "evaluation" / "ablation_results.csv", list(rows[0].keys()), rows)
            _, _, findings = run_quality_check(pack)
            boundary = [row for row in findings if row["check"] == "EVALUATION_ABLATION_BOUNDARY"]
            self.assertTrue(boundary)
            self.assertEqual(boundary[0]["status"], "FAIL")

if __name__ == "__main__":
    unittest.main()
