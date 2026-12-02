import tempfile
from pathlib import Path
import unittest

from clothbenchagent.run_cards.report import write_run_card
from clothbenchagent.utils import read_csv, read_json, write_csv, write_json, write_text
from clothbenchagent.typed_claim_gate.fields import TYPED_CLAIM_FIELDS, TYPED_CLAIM_REPORT_FIELDS, TYPED_CLAIM_VALIDATION_FIELDS


def _minimal_run_dir(tmp_path):
    run_dir = Path(tmp_path) / "run"
    workspace = run_dir / "workspace"
    agent_dir = workspace / "agent_runs" / "agent_creep_test"
    agent_dir.mkdir(parents=True)
    write_json(
        run_dir / "run_case_manifest.json",
        {
            "solver_name": "TestSolver",
            "case": "creep_test",
            "workspace": str(workspace),
            "agent_run_dir": str(agent_dir),
            "agent_execution_returncode": 0,
            "agent_execution_has_run": "yes",
        },
    )
    write_json(run_dir / "contracts" / "contract_validation_report.json", {"status": "PASS"})
    write_json(agent_dir / "capability_graph_validation_report.json", {"status": "PASS"})
    write_json(agent_dir / "solver_capability_graph.json", {"created_by": "agent_authored"})
    write_text(agent_dir / "capability_graph_report.md", "# Capability Graph\n")
    write_csv(
        run_dir / "scene_verification" / "scene_action_summary.csv",
        ["solver", "case_slug", "combo_id", "scene_action_status", "formal_execution_allowed"],
        [
            {
                "solver": "TestSolver",
                "case_slug": "creep_test",
                "combo_id": "creep_primary",
                "scene_action_status": "PASS_SCENE_ACTION",
                "formal_execution_allowed": "yes",
            }
        ],
    )
    write_text(run_dir / "scene_verification" / "scene_action_verification_report.md", "# Scene Action\n")
    write_csv(
        agent_dir / "execution_limited_summary.csv",
        ["combo_id", "execution_limited_status"],
        [{"combo_id": "creep_primary", "execution_limited_status": "not_limited"}],
    )
    write_csv(
        agent_dir / "normalized_telemetry_creep_test.csv",
        ["frame", "time", "contact_proxy_count"],
        [{"frame": "0", "time": "0.0", "contact_proxy_count": "1"}],
    )
    write_csv(
        run_dir / "claim_gate" / "typed_claim_gate_report.csv",
        TYPED_CLAIM_REPORT_FIELDS,
        [
            {
                "claim_id": "claim_execution",
                "claim_text": "The run completed under the prescribed execution protocol.",
                "claim_type": "C_EXECUTION_COMPLETION",
                "evidence_ids": "ev_execution",
                "evidence_types": "E_EXECUTION",
                "evidence_scope_match": "exact_combo",
                "rule_status": "ALLOW_WITH_LIMITED_WORDING",
                "paper_use_decision": "execution_evidence_only",
                "safe_wording": "completed under the execution protocol",
                "blocked_wording": "physical correctness",
                "reason": "execution evidence supports completion status only",
                "human_review_required": "no",
                "human_review_status": "accepted",
                "source_artifacts": "agent_runs/agent_creep_test/run_manifest.json",
            }
        ],
    )
    write_csv(
        run_dir / "claim_gate" / "typed_claim_inventory.csv",
        TYPED_CLAIM_FIELDS,
        [
            {
                "claim_id": "claim_execution",
                "claim_text": "The run completed under the prescribed execution protocol.",
                "claim_type": "C_EXECUTION_COMPLETION",
                "case_slug": "creep_test",
                "solver": "TestSolver",
                "combo_id": "creep_primary",
                "paper_use_level": "execution_evidence_only",
                "source": "test",
                "human_review_required": "no",
                "notes": "test",
            }
        ],
    )
    write_json(run_dir / "claim_gate" / "typed_claim_gate_validation_report.json", {"status": "PASS"})
    write_csv(run_dir / "claim_gate" / "typed_claim_gate_validation_findings.csv", TYPED_CLAIM_VALIDATION_FIELDS, [])
    write_text(run_dir / "claim_gate" / "typed_claim_gate_report.md", "# Typed Claim Gate\n")
    write_text(run_dir / "claim_gate" / "typed_claim_gate_validation_report.md", "# Typed Claim Validation\n")
    write_csv(
        workspace / "paper_tables" / "table_human_review_final_status.csv",
        ["review_item", "case_name", "agent_recommendation", "evidence_artifact", "author_decision", "final_status", "manuscript_action", "notes"],
        [
            {
                "review_item": "scene/action evidence",
                "case_name": "creep_test",
                "agent_recommendation": "accept as execution evidence",
                "evidence_artifact": "scene_verification/scene_action_summary.csv",
                "author_decision": "accepted",
                "final_status": "accepted",
                "manuscript_action": "use conservative wording",
                "notes": "test",
            }
        ],
    )
    write_text(workspace / "human_review" / "HUMAN_REVIEW_SUMMARY.md", "# Human Review\n")
    return run_dir


class RunCardTest(unittest.TestCase):
    def test_run_card_build_writes_summary_links_and_static_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            result = write_run_card(run_dir)
            self.assertEqual(len(result["cards"]), 1)
            card = result["cards"][0]
            self.assertEqual(card["paper_use_decision"], "main_text_candidate")
            self.assertEqual(card["public_safe"], "yes")
            self.assertTrue((run_dir / "run_cards" / "run_card_summary.csv").exists())
            self.assertTrue((run_dir / "run_cards" / "run_card_artifact_links.csv").exists())
            self.assertTrue((run_dir / "run_cards" / (card["run_card_id"] + ".html")).exists())
            html = (run_dir / "run_cards" / (card["run_card_id"] + ".html")).read_text(encoding="utf-8")
            self.assertIn("Benchmark Run Card", html)
            self.assertIn("No external dependencies", html)
            rows = read_csv(run_dir / "run_cards" / "run_card_artifact_links.csv")
            self.assertTrue(any(row["artifact_type"] == "typed_claim_validation" for row in rows))

    def test_run_card_json_is_relative_path_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            result = write_run_card(run_dir)
            card_path = run_dir / "run_cards" / (result["cards"][0]["run_card_id"] + ".json")
            card = read_json(card_path)
            self.assertEqual(card["public_safe"], "yes")
            text = card_path.read_text(encoding="utf-8")
            self.assertNotIn("/home/gts", text)

    def test_blocked_non_main_claim_does_not_block_run_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            report_rows = read_csv(run_dir / "claim_gate" / "typed_claim_gate_report.csv")
            inventory_rows = read_csv(run_dir / "claim_gate" / "typed_claim_inventory.csv")
            report_rows.append(
                {
                    "claim_id": "blocked_non_main",
                    "claim_text": "returncode 0 proves physical correctness",
                    "claim_type": "C_PHYSICAL_CORRECTNESS",
                    "evidence_ids": "ev",
                    "evidence_types": "E_EXECUTION",
                    "evidence_scope_match": "exact_combo",
                    "rule_status": "BLOCK",
                    "paper_use_decision": "blocked",
                    "safe_wording": "completed under protocol",
                    "blocked_wording": "physical correctness",
                    "reason": "unsafe candidate",
                    "human_review_required": "yes",
                    "human_review_status": "unavailable",
                    "source_artifacts": "test",
                }
            )
            inventory_rows.append(
                {
                    "claim_id": "blocked_non_main",
                    "claim_text": "returncode 0 proves physical correctness",
                    "claim_type": "C_PHYSICAL_CORRECTNESS",
                    "case_slug": "creep_test",
                    "solver": "TestSolver",
                    "combo_id": "creep_primary",
                    "paper_use_level": "not_used",
                    "source": "test",
                    "human_review_required": "yes",
                    "notes": "unsafe candidate",
                }
            )
            write_csv(run_dir / "claim_gate" / "typed_claim_gate_report.csv", TYPED_CLAIM_REPORT_FIELDS, report_rows)
            write_csv(run_dir / "claim_gate" / "typed_claim_inventory.csv", TYPED_CLAIM_FIELDS, inventory_rows)
            card = write_run_card(run_dir)["cards"][0]
            self.assertEqual(card["blocked_main_claim_count"], "0")
            self.assertEqual(card["blocked_non_main_claim_count"], "1")
            self.assertEqual(card["paper_use_decision"], "main_text_candidate")

    def test_blocked_not_used_claim_does_not_block_run_card_main_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            report_rows = read_csv(run_dir / "claim_gate" / "typed_claim_gate_report.csv")
            inventory_rows = read_csv(run_dir / "claim_gate" / "typed_claim_inventory.csv")
            report_rows.append(
                {
                    "claim_id": "blocked_not_used",
                    "claim_text": "returncode 0 proves physical correctness",
                    "claim_type": "C_PHYSICAL_CORRECTNESS",
                    "evidence_ids": "ev",
                    "evidence_types": "E_EXECUTION",
                    "evidence_scope_match": "exact_combo",
                    "rule_status": "BLOCK",
                    "paper_use_decision": "blocked",
                    "safe_wording": "completed under protocol",
                    "blocked_wording": "physical correctness",
                    "reason": "unsafe non-main claim",
                    "human_review_required": "yes",
                    "human_review_status": "unavailable",
                    "source_artifacts": "test",
                }
            )
            inventory_rows.append(
                {
                    "claim_id": "blocked_not_used",
                    "claim_text": "returncode 0 proves physical correctness",
                    "claim_type": "C_PHYSICAL_CORRECTNESS",
                    "case_slug": "creep_test",
                    "solver": "TestSolver",
                    "combo_id": "creep_primary",
                    "paper_use_level": "not_used",
                    "source": "test",
                    "human_review_required": "yes",
                    "notes": "unsafe non-main claim",
                }
            )
            write_csv(run_dir / "claim_gate" / "typed_claim_gate_report.csv", TYPED_CLAIM_REPORT_FIELDS, report_rows)
            write_csv(run_dir / "claim_gate" / "typed_claim_inventory.csv", TYPED_CLAIM_FIELDS, inventory_rows)
            card = write_run_card(run_dir)["cards"][0]
            self.assertEqual(card["blocked_main_claim_count"], "0")
            self.assertEqual(card["blocked_non_main_claim_count"], "1")
            self.assertEqual(card["paper_use_decision"], "main_text_candidate")

    def test_blocked_main_claim_blocks_run_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            report_rows = read_csv(run_dir / "claim_gate" / "typed_claim_gate_report.csv")
            inventory_rows = read_csv(run_dir / "claim_gate" / "typed_claim_inventory.csv")
            report_rows.append(
                {
                    "claim_id": "blocked_main",
                    "claim_text": "returncode 0 proves physical correctness",
                    "claim_type": "C_PHYSICAL_CORRECTNESS",
                    "evidence_ids": "ev",
                    "evidence_types": "E_EXECUTION",
                    "evidence_scope_match": "exact_combo",
                    "rule_status": "BLOCK",
                    "paper_use_decision": "blocked",
                    "safe_wording": "completed under protocol",
                    "blocked_wording": "physical correctness",
                    "reason": "unsafe main candidate",
                    "human_review_required": "yes",
                    "human_review_status": "unavailable",
                    "source_artifacts": "test",
                }
            )
            inventory_rows.append(
                {
                    "claim_id": "blocked_main",
                    "claim_text": "returncode 0 proves physical correctness",
                    "claim_type": "C_PHYSICAL_CORRECTNESS",
                    "case_slug": "creep_test",
                    "solver": "TestSolver",
                    "combo_id": "creep_primary",
                    "paper_use_level": "main_text_candidate",
                    "source": "test",
                    "human_review_required": "yes",
                    "notes": "unsafe main candidate",
                }
            )
            write_csv(run_dir / "claim_gate" / "typed_claim_gate_report.csv", TYPED_CLAIM_REPORT_FIELDS, report_rows)
            write_csv(run_dir / "claim_gate" / "typed_claim_inventory.csv", TYPED_CLAIM_FIELDS, inventory_rows)
            card = write_run_card(run_dir)["cards"][0]
            self.assertEqual(card["blocked_main_claim_count"], "1")
            self.assertEqual(card["paper_use_decision"], "blocked_until_rewritten")


if __name__ == "__main__":
    unittest.main()
