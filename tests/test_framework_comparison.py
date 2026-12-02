import tempfile
import unittest

from clothbenchagent.evaluation.report import write_evaluation_report
from clothbenchagent.utils import read_csv
from tests.test_run_cards import _minimal_run_dir


class FrameworkComparisonTest(unittest.TestCase):
    def test_protocol_only_baselines_are_not_measured_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            result = write_evaluation_report(run_dir=run_dir)
            rows = read_csv(result["output"] / "paper_tables" / "table_framework_level_comparison.csv")
            baseline = next(row for row in rows if row["method_id"] == "ad_hoc_agent")
            self.assertEqual(baseline["num_tasks_measured"], "0")
            self.assertIn("protocol_only", baseline["evidence_basis_summary"])
            report = (result["output"] / "evaluation_report.md").read_text(encoding="utf-8")
            self.assertNotIn("outperforms", report.lower())

    def test_phase7_ablation_has_sixteen_factorial_conditions(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            result = write_evaluation_report(run_dir=run_dir)
            rows = read_csv(result["output"] / "ablation_results.csv")
            self.assertEqual(len(rows), 16)
            self.assertTrue(any(row["contract_enabled"] == "no" and row["typed_claim_gate_enabled"] == "yes" for row in rows))
            self.assertTrue(all(row["ablation_mode"] == "counterfactual_scoring" for row in rows))
            self.assertTrue(all(row["measured_reexecution"] == "no" for row in rows))
            self.assertTrue(all(row["counterfactual_only"] == "yes" for row in rows))
            self.assertTrue(all("construction-quality counterfactual" in row["interpretation_boundary"] for row in rows))


if __name__ == "__main__":
    unittest.main()
