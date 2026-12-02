import tempfile
from pathlib import Path
import os
import subprocess
import sys
import unittest

from clothbenchagent.builder import build_public_release
from clothbenchagent.dashboard.report import write_dashboard
from clothbenchagent.quality import run_quality_check
from clothbenchagent.run_cards.fields import RUN_CARD_FIELDS
from clothbenchagent.utils import read_csv, read_json, write_csv, write_json, write_text


REPO_ROOT = Path(__file__).resolve().parents[1]


def _card():
    row = {
        "run_card_id": "run_card_testsolver_creep_test_creep_primary",
        "solver": "TestSolver",
        "case_slug": "creep_test",
        "combo_id": "creep_primary",
        "run_dir_label": "test_run",
        "task_contract_status": "PASS",
        "capability_graph_status": "PASS",
        "capability_graph_created_by": "agent_authored",
        "scene_action_status": "PASS_SCENE_ACTION",
        "formal_execution_allowed": "yes",
        "execution_status": "completed",
        "execution_limited_status": "not_limited",
        "telemetry_status": "PASS",
        "typed_claim_gate_status": "PASS",
        "blocked_main_claim_count": "0",
        "pending_main_claim_count": "0",
        "insufficient_main_claim_count": "0",
        "human_review_status": "accepted",
        "paper_use_decision": "main_text_candidate",
        "evidence_completeness_score": "1.000",
        "primary_limitation": "none",
        "recommended_action": "keep evidence chain synchronized",
        "public_safe": "yes",
    }
    return {field: row.get(field, "") for field in RUN_CARD_FIELDS}


def _pack(tmp_path):
    root = Path(tmp_path) / "artifact_pack"
    root.mkdir(parents=True)
    card = _card()
    write_json(root / "run_cards" / (card["run_card_id"] + ".json"), card)
    write_text(root / "run_cards" / (card["run_card_id"] + ".html"), "<html><body>run card</body></html>\n")
    write_csv(root / "run_cards" / "run_card_summary.csv", RUN_CARD_FIELDS, [card])
    write_text(root / "public_release" / "README_reproducibility.md", "# Reproducibility\n")
    return root


class DashboardTest(unittest.TestCase):
    def test_dashboard_build_writes_offline_matrices_and_public_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack(tmp)
            result = write_dashboard(pack)
            dashboard = result["dashboard_dir"]
            self.assertTrue((dashboard / "index.html").exists())
            self.assertTrue((dashboard / "solver_case_matrix.csv").exists())
            self.assertTrue((dashboard / "evidence_coverage_matrix.csv").exists())
            self.assertTrue((dashboard / "claim_risk_summary.csv").exists())
            self.assertTrue((dashboard / "paper_use_decision_matrix.csv").exists())
            self.assertTrue((dashboard / "physics_metric_matrix.csv").exists())
            self.assertTrue((dashboard / "reference_replay_matrix.csv").exists())
            self.assertTrue((dashboard / "ablation_summary_matrix.csv").exists())
            self.assertTrue((dashboard / "framework_comparison_matrix.csv").exists())
            self.assertTrue((pack / "public_release" / "dashboard" / "index.html").exists())
            summary = read_json(dashboard / "dashboard_summary.json")
            self.assertEqual(summary["total_runs"], 1)
            html = (dashboard / "index.html").read_text(encoding="utf-8")
            self.assertIn("Static offline HTML", html)
            self.assertIn("Evaluation Truth", html)
            self.assertIn("Reference Replay", html)
            self.assertIn("Physics Metric Coverage", html)
            self.assertIn("Counterfactual ablation", html)
            self.assertNotIn("/home/gts", html)
            matrix_rows = read_csv(dashboard / "solver_case_matrix.csv")
            self.assertEqual(matrix_rows[0]["paper_use_decision"], "main_text_candidate")

    def test_quality_check_reports_missing_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack(tmp)
            write_text(pack / "contracts" / "task_contract.yaml", "execution_policy:\n  mode: execute\n")
            failed, warned, findings = run_quality_check(pack)
            dashboard_findings = [row for row in findings if row["check"] == "DASHBOARD_MISSING"]
            self.assertTrue(dashboard_findings)
            self.assertEqual(dashboard_findings[0]["status"], "FAIL")
            self.assertGreaterEqual(failed + warned, 1)

    def test_dashboard_summary_uses_main_text_blocked_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack(tmp)
            card = _card()
            card["run_card_id"] = "run_card_non_main_blocked"
            card["blocked_main_claim_count"] = "0"
            write_json(pack / "run_cards" / "run_card_non_main_blocked.json", card)
            main_card = _card()
            main_card["run_card_id"] = "run_card_main_blocked"
            main_card["blocked_main_claim_count"] = "1"
            write_json(pack / "run_cards" / "run_card_main_blocked.json", main_card)
            result = write_dashboard(pack)
            self.assertEqual(result["data"]["summary"]["blocked_main_claims"], 1)

    def test_dashboard_cli_respects_output_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack(tmp)
            custom = Path(tmp) / "custom_dashboard"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clothbenchagent",
                    "dashboard",
                    "build",
                    "--artifact-pack",
                    str(pack),
                    "--output",
                    str(custom),
                ],
                cwd=str(REPO_ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((custom / "index.html").exists())

    def test_public_release_copies_run_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = _pack(tmp)
            build_public_release(pack, {}, [])
            self.assertTrue((pack / "public_release" / "run_cards" / "run_card_summary.csv").exists())
            html_files = list((pack / "public_release" / "run_cards").glob("*.html"))
            self.assertTrue(html_files)


if __name__ == "__main__":
    unittest.main()
