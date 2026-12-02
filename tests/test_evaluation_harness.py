import shutil
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.dashboard.report import write_dashboard
from clothbenchagent.builder import build_public_release
from clothbenchagent.evaluation import (
    add_registry_run,
    aggregate_evaluation,
    init_evaluation_suite,
    score_registry,
    write_baseline_protocols,
    write_evaluation_report,
)
from clothbenchagent.evaluation.collect import collect_run_evidence
from clothbenchagent.run_cards.report import write_run_card
from clothbenchagent.utils import read_csv, read_json, write_csv, write_text
from tests.test_run_cards import _minimal_run_dir


def _complete_run(tmp):
    run_dir = _minimal_run_dir(tmp)
    agent_dir = run_dir / "workspace" / "agent_runs" / "agent_creep_test"
    write_text(agent_dir / "selected_reference_driver.md", "# Selected Driver\nrunner evidence\n")
    write_text(run_dir / "execution_provenance" / "execution_provenance.json", '{"physical_logic_modified": "no"}\n')
    write_run_card(run_dir)
    write_dashboard(run_dir)
    return run_dir


def _suite_with_run(tmp, evidence_basis="measured_run"):
    root = Path(tmp) / "evaluation"
    init_evaluation_suite(root)
    run_dir = _complete_run(tmp)
    row = add_registry_run(root, "cab_full", "argus_creep_test", run_dir=run_dir, evidence_basis=evidence_basis)
    return root, run_dir, row


class EvaluationHarnessTest(unittest.TestCase):
    def test_init_suite_writes_defaults_and_empty_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "eval"
            init_evaluation_suite(root)
            self.assertTrue((root / "construction_task_suite.csv").exists())
            self.assertTrue((root / "construction_method_protocols.csv").exists())
            self.assertTrue((root / "construction_run_registry.csv").exists())
            self.assertEqual(read_csv(root / "construction_run_registry.csv"), [])

    def test_add_run_appends_measured_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp)
            rows = read_csv(root / "construction_run_registry.csv")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["eval_run_id"], row["eval_run_id"])
            self.assertEqual(rows[0]["evidence_basis"], "measured_run")
            self.assertEqual(rows[0]["case_slug"], "creep_test")

    def test_score_minimal_cab_run_with_cards_and_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp)
            result = score_registry(root / "construction_run_registry.csv", root)
            self.assertEqual(len(result["score_rows"]), 1)
            score = result["score_rows"][0]
            self.assertEqual(score["run_card_status"], "PASS")
            self.assertEqual(score["dashboard_status"], "PASS")
            self.assertNotEqual(score["overall_construction_score"], "unavailable")
            self.assertTrue((root / "construction_error_taxonomy.csv").exists())

    def test_missing_contract_lowers_score_and_emits_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp)
            shutil.rmtree(str(run_dir / "contracts"))
            result = score_registry(root / "construction_run_registry.csv", root)
            self.assertEqual(result["score_rows"][0]["contract_status"], "MISSING")
            self.assertTrue(any(err["error_type"] == "missing_task_contract" for err in result["error_rows"]))

    def test_forbidden_physical_modification_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp)
            write_text(run_dir / "paper_tables" / "physical_patch.csv", "physical_logic_modified=yes\n")
            result = score_registry(root / "construction_run_registry.csv", root)
            score = result["score_rows"][0]
            self.assertEqual(score["forbidden_physical_modification_status"], "FAIL")
            self.assertTrue(any(err["error_type"] == "forbidden_repair_detected" for err in result["error_rows"]))

    def test_synthetic_fixture_is_not_main_text_real_solver_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp, evidence_basis="synthetic_fixture")
            result = score_registry(root / "construction_run_registry.csv", root)
            self.assertEqual(result["score_rows"][0]["paper_use_decision"], "method_validation_only")

    def test_baseline_prompts_are_protocols_not_measured_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evaluation"
            init_evaluation_suite(root)
            result = write_baseline_protocols(root)
            self.assertTrue((result["baseline_dir"] / "ad_hoc_agent_prompt.md").exists())
            rows = read_csv(result["baseline_dir"] / "baseline_protocols.csv")
            self.assertTrue(rows)
            self.assertTrue(all(row["external_agent_invoked"] == "no" for row in rows))
            self.assertTrue(all(row["evidence_basis"] == "not_run" for row in rows))

    def test_aggregate_and_report_write_paper_tables_and_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, run_dir, row = _suite_with_run(tmp)
            score_registry(root / "construction_run_registry.csv", root)
            aggregate_evaluation(root)
            write_evaluation_report(root)
            self.assertTrue((root / "paper_tables" / "table_framework_level_comparison.csv").exists())
            self.assertTrue((root / "paper_tables" / "table_construction_error_taxonomy.csv").exists())
            report = (root / "evaluation_report.md").read_text(encoding="utf-8")
            self.assertIn("does not certify physical correctness", report)

    def test_public_release_copies_sanitized_evaluation_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "artifact_pack"
            eval_root = pack / "evaluation"
            init_evaluation_suite(eval_root)
            run_dir = _complete_run(tmp)
            add_registry_run(eval_root, "cab_full", "argus_creep_test", run_dir=run_dir)
            score_registry(eval_root / "construction_run_registry.csv", eval_root)
            aggregate_evaluation(eval_root)
            write_text(pack / "evaluation_truth" / "reference_registry_validation_report.md", "/home/gts/private/reference\n")
            write_csv(pack / "evaluation_truth" / "physics_metrics.csv", ["metric_name", "metric_status"], [{"metric_name": "trajectory_frame_count", "metric_status": "measured"}])
            build_public_release(pack, {}, [])
            self.assertTrue((pack / "public_release" / "evaluation" / "construction_task_suite.csv").exists())
            self.assertTrue((pack / "public_release" / "evaluation" / "paper_tables" / "table_framework_level_comparison.csv").exists())
            self.assertFalse((pack / "public_release" / "evaluation" / "construction_run_registry.csv").exists())
            self.assertTrue((pack / "public_release" / "evaluation_truth" / "reference_registry_validation_report.md").exists())
            public_text = (pack / "public_release" / "evaluation_truth" / "reference_registry_validation_report.md").read_text(encoding="utf-8")
            self.assertNotIn("/home/gts", public_text)

    def test_collect_run_evidence_records_missing_as_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "empty_run"
            run_dir.mkdir()
            evidence = collect_run_evidence(run_dir=run_dir)
            self.assertEqual(evidence["contract_status"], "missing")
            self.assertEqual(evidence["scene_action_status"], "missing")


if __name__ == "__main__":
    unittest.main()
