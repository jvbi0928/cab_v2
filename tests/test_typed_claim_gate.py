import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.contracts import build_task_contract, write_contract_bundle
from clothbenchagent.scene_verifier.planted_failures import run_planted_failure_benchmark
from clothbenchagent.scene_verifier.report import write_scene_action_reports
from clothbenchagent.typed_claim_gate.benchmark import run_typed_claim_benchmark
from clothbenchagent.typed_claim_gate.claim_rules import evaluate_claim, filter_evidence_for_claim
from clothbenchagent.typed_claim_gate.classify_claim import classify_claim_text
from clothbenchagent.typed_claim_gate.evidence import collect_typed_evidence
from clothbenchagent.typed_claim_gate.report import write_typed_claim_gate_reports
from clothbenchagent.typed_claim_gate.validate_claims import validate_typed_claim_gate, write_typed_claim_validation_reports
from clothbenchagent.typed_claim_gate.fields import CLAIM_REWRITE_FIELDS, TYPED_CLAIM_FIELDS, TYPED_CLAIM_REPORT_FIELDS
from clothbenchagent.utils import read_csv, write_csv, write_json


REPO_ROOT = Path(__file__).resolve().parents[1]


def _evidence(evidence_type, status="PASS", human="unavailable"):
    return [
        {
            "evidence_id": "ev_" + evidence_type.lower(),
            "evidence_type": evidence_type,
            "source_artifact": "test",
            "case_slug": "test",
            "solver": "TestSolver",
            "combo_id": "case_level",
            "status": status,
            "scope": "test",
            "supports": "test support",
            "limitations": "not physical correctness",
            "human_review_status": human,
            "notes": "test evidence",
        }
    ]


def _claim(text, paper="supplementary_candidate", human="no"):
    return {
        "claim_id": "claim_test",
        "claim_text": text,
        "claim_type": classify_claim_text(text),
        "case_slug": "test",
        "solver": "TestSolver",
        "combo_id": "case_level",
        "paper_use_level": paper,
        "human_review_required": human,
    }


def _run_fixture(tmp_path, friction="0.36", evidence_text=None):
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    case_dir = workspace / "cases" / "creep_test"
    agent_dir = workspace / "agent_runs" / "agent_creep_test"
    solver_repo = tmp_path / "solver_repo"
    case_dir.mkdir(parents=True)
    agent_dir.mkdir(parents=True)
    solver_repo.mkdir(parents=True)
    (run_dir / "canonical_scene_spec.yaml").write_text("scene_spec_version: scene-spec-v0.4\n", encoding="utf-8")
    plan = [
        {
            "combo_id": "creep_primary",
            "role": "primary",
            "resolution": "medium",
            "dt_seconds": "0.016",
            "friction": friction,
        }
    ]
    write_json(case_dir / "case.json", {"case_name": "Creep Test", "solver": "TestSolver", "scene_spec_version": "scene-spec-v0.4", "experiment_plan": plan})
    write_json(
        run_dir / "run_case_manifest.json",
        {
            "solver_name": "TestSolver",
            "solver_repo": str(solver_repo),
            "case": "creep_test",
            "mode": "execute",
            "workspace": str(workspace),
            "agent_run_dir": str(agent_dir),
            "canonical_scene_spec": str(run_dir / "canonical_scene_spec.yaml"),
            "effective_frame_count": 16,
            "formal_solver_timeout_policy": {"formal_combo_timeout_seconds": 60},
        },
    )
    contract = build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=str(solver_repo),
        solver_name="TestSolver",
        case_slug="creep_test",
        canonical_scene=run_dir / "canonical_scene_spec.yaml",
        mode="execute",
        case_cfg={"display": "Creep Test", "experiment_plan": plan},
        case_meta={"scene_spec_version": "scene-spec-v0.4", "case_name": "Creep Test"},
        frame_count=16,
        solver_timeout_policy={"formal_combo_timeout_seconds": 60},
    )
    write_contract_bundle(run_dir, contract)
    if evidence_text:
        write_json(agent_dir / "baseline_scene_adapter.json", {"evidence": evidence_text})
        write_csv(agent_dir / "position_relation_report.csv", ["combo_id", "check", "status", "notes"], [{"combo_id": "creep_primary", "check": "scene", "status": "recorded", "notes": evidence_text}])
        write_csv(agent_dir / "scene_integrity_attempt_0.csv", ["combo_id", "check", "status", "notes"], [{"combo_id": "creep_primary", "check": "scene", "status": "recorded", "notes": evidence_text}])
    return run_dir


def _write_minimal_typed_gate(root, claim_row, report_row, rewrite_rows=None):
    write_csv(root / "claim_gate" / "typed_claim_inventory.csv", TYPED_CLAIM_FIELDS, [{field: claim_row.get(field, "") for field in TYPED_CLAIM_FIELDS}])
    write_csv(root / "claim_gate" / "typed_claim_gate_report.csv", TYPED_CLAIM_REPORT_FIELDS, [{field: report_row.get(field, "") for field in TYPED_CLAIM_REPORT_FIELDS}])
    write_csv(root / "claim_gate" / "claim_rewrite_suggestions.csv", CLAIM_REWRITE_FIELDS, rewrite_rows or [])


class TypedClaimGateTest(unittest.TestCase):
    def test_execution_evidence_rejects_every_nonzero_returncode(self):
        for returncode, expected in [(0, "PASS"), (2, "FAIL"), (-9, "FAIL")]:
            with self.subTest(returncode=returncode), tempfile.TemporaryDirectory() as tmp:
                run_dir = _run_fixture(Path(tmp))
                agent_dir = run_dir / "workspace" / "agent_runs" / "agent_creep_test"
                write_json(agent_dir / "run_manifest.json", {"runs": [{"returncode": returncode}]})

                evidence = collect_typed_evidence(run_dir)
                execution = [row for row in evidence if row["evidence_type"] == "E_EXECUTION"][0]

                self.assertEqual(execution["status"], expected)
                if returncode != 0:
                    claim = _claim("The run completed under the prescribed execution protocol.")
                    claim["case_slug"] = "creep_test"
                    self.assertEqual(evaluate_claim(claim, evidence)["rule_status"], "BLOCK")

    def test_claim_rule_v2_requires_all_and_any_evidence(self):
        claim = _claim("Agent actions were bounded by contract and repair policy.")
        claim["claim_type"] = "C_AGENT_ACTION_BOUNDARY"
        evidence = _evidence("E_CONTRACT") + _evidence("E_REPAIR_BOUNDARY") + _evidence("E_SEMANTIC_AUDIT")

        result = evaluate_claim(claim, evidence)

        self.assertEqual(result["rule_status"], "ALLOW_WITH_LIMITED_WORDING")
        self.assertEqual(result["claim_rule_version"], "2.0")
        self.assertIn("SUPPORT/QUALIFY", result["decision_trace"])

    def test_claim_rule_v2_blocks_contradictory_evidence(self):
        claim = _claim("Agent actions were bounded by contract and repair policy.")
        claim["claim_type"] = "C_AGENT_ACTION_BOUNDARY"
        evidence = _evidence("E_CONTRACT") + _evidence("E_REPAIR_BOUNDARY", status="FAIL") + _evidence("E_SEMANTIC_AUDIT")

        result = evaluate_claim(claim, evidence)

        self.assertEqual(result["rule_status"], "BLOCK")
        self.assertIn("contradiction", result["decision_trace"])
        self.assertIn("E_REPAIR_BOUNDARY", result["evidence_types"])

    def test_claim_rule_v2_missing_mandatory_evidence_is_insufficient(self):
        claim = _claim("Agent actions were bounded by contract and repair policy.")
        claim["claim_type"] = "C_AGENT_ACTION_BOUNDARY"
        evidence = _evidence("E_CONTRACT") + _evidence("E_SEMANTIC_AUDIT")

        result = evaluate_claim(claim, evidence)

        self.assertEqual(result["rule_status"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("E_REPAIR_BOUNDARY", result["reason"])

    def test_claim_rule_v2_warning_only_mandatory_evidence_routes_to_review(self):
        claim = _claim("Scene/action evidence was recorded by the verifier.")

        result = evaluate_claim(claim, _evidence("E_SCENE_ACTION", status="WARN"))

        self.assertEqual(result["rule_status"], "REVIEW")
        self.assertEqual(result["paper_use_decision"], "requires_author_decision")

    def test_execution_completed_claim_limited_wording(self):
        result = evaluate_claim(_claim("The run completed under the prescribed execution protocol."), _evidence("E_EXECUTION"))
        self.assertEqual(result["rule_status"], "ALLOW_WITH_LIMITED_WORDING")

    def test_execution_cannot_support_physical_correctness(self):
        result = evaluate_claim(_claim("returncode 0 proves physical correctness"), _evidence("E_EXECUTION"))
        self.assertEqual(result["rule_status"], "BLOCK")

    def test_scene_action_cannot_support_strict_nonpenetration(self):
        result = evaluate_claim(_claim("Scene/action evidence proves strict non-penetration."), _evidence("E_SCENE_ACTION"))
        self.assertEqual(result["rule_status"], "BLOCK")

    def test_proxy_cannot_support_strict_penetration(self):
        result = evaluate_claim(_claim("contact_proxy_count proves strict penetration-free contact"), _evidence("E_PROXY"))
        self.assertEqual(result["rule_status"], "BLOCK")

    def test_timeout_boundary_and_method_failure(self):
        limited = evaluate_claim(_claim("Timeout was recorded as a capability-boundary artifact."), _evidence("E_EXECUTION_LIMITED"))
        self.assertEqual(limited["rule_status"], "ALLOW_WITH_LIMITED_WORDING")
        risky = evaluate_claim(_claim("Argus timeout means Argus method fails"), _evidence("E_EXECUTION_LIMITED"))
        self.assertEqual(risky["rule_status"], "BLOCK")

    def test_main_text_pending_human_review_requires_author_decision(self):
        evidence = _evidence("E_EXECUTION") + _evidence("E_HUMAN_REVIEW", status="WARN", human="requires final author confirmation")
        result = evaluate_claim(_claim("The run completed under the prescribed execution protocol.", paper="main_text_candidate", human="yes"), evidence)
        self.assertEqual(result["rule_status"], "REQUIRES_AUTHOR_DECISION")

    def test_accepted_human_review_allows_compatible_main_text(self):
        evidence = _evidence("E_SCENE_ACTION") + _evidence("E_HUMAN_REVIEW", human="accepted")
        result = evaluate_claim(_claim("Scene/action evidence was recorded by the verifier.", paper="main_text_candidate", human="yes"), evidence)
        self.assertEqual(result["rule_status"], "ALLOW_WITH_LIMITED_WORDING")

    def test_rejected_human_review_overrides_accepted_record(self):
        evidence = (
            _evidence("E_SCENE_ACTION")
            + _evidence("E_HUMAN_REVIEW", human="accepted")
            + _evidence("E_HUMAN_REVIEW", human="rejected")
        )

        result = evaluate_claim(
            _claim("Scene/action evidence was recorded by the verifier.", paper="main_text_candidate", human="yes"),
            evidence,
        )

        self.assertEqual(result["human_review_status"], "rejected")
        self.assertEqual(result["rule_status"], "BLOCK")
        self.assertEqual(result["paper_use_decision"], "blocked")

    def test_pending_human_review_overrides_accepted_record(self):
        evidence = (
            _evidence("E_SCENE_ACTION")
            + _evidence("E_HUMAN_REVIEW", human="accepted")
            + _evidence("E_HUMAN_REVIEW", status="WARN", human="requires final author confirmation")
        )

        result = evaluate_claim(
            _claim("Scene/action evidence was recorded by the verifier.", paper="main_text_candidate", human="yes"),
            evidence,
        )

        self.assertEqual(result["human_review_status"], "requires final author confirmation")
        self.assertEqual(result["rule_status"], "REQUIRES_AUTHOR_DECISION")

    def test_exact_combo_and_case_level_evidence_are_aggregated(self):
        claim = _claim("The run completed under the prescribed execution protocol.")
        claim["combo_id"] = "creep_primary"
        exact_scene = _evidence("E_SCENE_ACTION")
        exact_scene[0]["combo_id"] = "creep_primary"
        case_execution = _evidence("E_EXECUTION")

        scoped, scope = filter_evidence_for_claim(claim, exact_scene + case_execution)
        result = evaluate_claim(claim, exact_scene + case_execution)

        self.assertEqual(scope, "exact_combo")
        self.assertEqual({row["evidence_type"] for row in scoped}, {"E_SCENE_ACTION", "E_EXECUTION"})
        self.assertEqual(result["rule_status"], "ALLOW_WITH_LIMITED_WORDING")

    def test_scope_mismatch_does_not_support_execution_claim(self):
        claim = _claim("The run completed under the prescribed execution protocol.")
        claim["combo_id"] = "creep_primary"
        evidence = _evidence("E_EXECUTION")
        evidence[0]["combo_id"] = "sharp_primary"
        scoped, scope = filter_evidence_for_claim(claim, evidence)
        result = evaluate_claim(claim, evidence)
        self.assertEqual(scope, "no_match")
        self.assertEqual(scoped, [])
        self.assertEqual(result["rule_status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["evidence_scope_match"], "no_match")

    def test_cross_case_framework_evidence_only_supports_framework_claims(self):
        evidence = _evidence("E_CONTRACT")
        evidence[0]["case_slug"] = "other_case"
        evidence[0]["solver"] = "OtherSolver"
        execution_claim = _claim("The run completed under the prescribed execution protocol.")
        execution_result = evaluate_claim(execution_claim, evidence)
        self.assertEqual(execution_result["rule_status"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(execution_result["evidence_scope_match"], "no_match")

        framework_claim = _claim("Human-defined task boundary is recorded by the task contract.")
        framework_claim["claim_type"] = "C_TASK_BOUNDARY"
        framework_result = evaluate_claim(framework_claim, evidence)
        self.assertEqual(framework_result["rule_status"], "ALLOW")
        self.assertEqual(framework_result["evidence_scope_match"], "cross_case_framework_evidence")

    def test_blocked_not_used_claim_is_not_validation_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claim = {
                "claim_id": "blocked_supplementary",
                "claim_text": "returncode 0 proves physical correctness",
                "claim_type": "C_PHYSICAL_CORRECTNESS",
                "case_slug": "test",
                "solver": "TestSolver",
                "combo_id": "case_level",
                "paper_use_level": "not_used",
                "source": "test",
                "human_review_required": "yes",
                "notes": "unsafe candidate",
            }
            report = {
                "claim_id": "blocked_supplementary",
                "claim_text": claim["claim_text"],
                "claim_type": "C_PHYSICAL_CORRECTNESS",
                "evidence_ids": "unavailable",
                "evidence_types": "E_EXECUTION",
                "evidence_scope_match": "exact_case",
                "rule_status": "BLOCK",
                "paper_use_decision": "blocked",
                "safe_wording": "completed under the execution protocol",
                "blocked_wording": "physical correctness",
                "reason": "execution return code cannot support physical correctness",
                "human_review_required": "yes",
                "human_review_status": "unavailable",
                "source_artifacts": "test",
            }
            _write_minimal_typed_gate(
                root,
                claim,
                report,
                [
                    {
                        "claim_id": "blocked_supplementary",
                        "unsafe_or_original_wording": claim["claim_text"],
                        "risk_type": "C_PHYSICAL_CORRECTNESS",
                        "recommended_safe_wording": "completed under the execution protocol",
                        "required_evidence_type": "compatible typed evidence",
                        "available_evidence_type": "E_EXECUTION",
                        "human_review_required": "yes",
                    }
                ],
            )
            validation = write_typed_claim_validation_reports(run_dir=root)
            severities = {row["severity"] for row in validation["findings"]}
            self.assertNotIn("FAIL", severities)
            self.assertIn(validation["status"], {"PASS", "WARN"})

    def test_blocked_main_text_claim_is_validation_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            claim = {
                "claim_id": "blocked_main",
                "claim_text": "returncode 0 proves physical correctness",
                "claim_type": "C_PHYSICAL_CORRECTNESS",
                "case_slug": "test",
                "solver": "TestSolver",
                "combo_id": "case_level",
                "paper_use_level": "main_text_candidate",
                "source": "test",
                "human_review_required": "yes",
                "notes": "unsafe main candidate",
            }
            report = {
                "claim_id": "blocked_main",
                "claim_text": claim["claim_text"],
                "claim_type": "C_PHYSICAL_CORRECTNESS",
                "evidence_ids": "unavailable",
                "evidence_types": "E_EXECUTION",
                "evidence_scope_match": "exact_case",
                "rule_status": "BLOCK",
                "paper_use_decision": "blocked",
                "safe_wording": "completed under the execution protocol",
                "blocked_wording": "physical correctness",
                "reason": "execution return code cannot support physical correctness",
                "human_review_required": "yes",
                "human_review_status": "unavailable",
                "source_artifacts": "test",
            }
            _write_minimal_typed_gate(root, claim, report)
            validation = validate_typed_claim_gate(run_dir=root)
            self.assertEqual(validation["status"], "FAIL")
            self.assertTrue(any(row["claim_id"] == "blocked_main" and row["severity"] == "FAIL" for row in validation["findings"]))

    def test_autonomous_physical_validation_blocked(self):
        result = evaluate_claim(_claim("Agent autonomously validates physical correctness."), _evidence("E_CONTRACT"))
        self.assertEqual(result["rule_status"], "BLOCK")

    def test_typed_claim_report_writes_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _run_fixture(Path(tmp), evidence_text="cloth_patch inclined_support plane friction mu=0.36 above support contact_proxy_count=2")
            write_scene_action_reports(run_dir)
            result = write_typed_claim_gate_reports(run_dir=run_dir)
            self.assertTrue((run_dir / "claim_gate" / "typed_claim_gate_report.csv").exists())
            self.assertTrue((run_dir / "claim_gate" / "typed_claim_gate_report.json").exists())
            self.assertTrue((run_dir / "claim_gate" / "typed_claim_gate_report.md").exists())
            self.assertTrue((run_dir / "claim_gate" / "claim_rules_v2.csv").exists())
            self.assertTrue((run_dir / "claim_gate" / "claim_rules_v2.json").exists())
            self.assertGreaterEqual(len(result["claim_rows"]), 5)

    def test_typed_claim_gate_cli_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _run_fixture(Path(tmp), evidence_text="cloth_patch inclined_support plane friction mu=0.36 above support contact_proxy_count=2")
            write_scene_action_reports(run_dir)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            for command in ["build", "validate", "report"]:
                result = subprocess.run(
                    [sys.executable, "-m", "clothbenchagent", "typed-claim-gate", command, "--run-dir", str(run_dir)],
                    cwd=str(REPO_ROOT),
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_typed_claim_benchmark_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_typed_claim_benchmark(Path(tmp))
            self.assertGreaterEqual(len(result["cases"]), 50)
            self.assertTrue((Path(tmp) / "typed_claim_benchmark_metrics.csv").exists())

    def test_friction_zero_declared_does_not_fail_scene_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _run_fixture(
                Path(tmp),
                friction="0",
                evidence_text="cloth_patch inclined_support plane friction=0 above support small positive clearance contact_proxy_count=2 contact evidence",
            )
            result = write_scene_action_reports(run_dir)
            self.assertNotEqual(result["status"], "FAIL_SCENE_ACTION")

    def test_valid_planted_controls_are_not_fail_scene_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_planted_failure_benchmark(Path(tmp))
            controls = [row for row in result["result_rows"] if row.get("fixture_kind") == "valid_control"]
            self.assertEqual(len(controls), 4)
            self.assertFalse(any(row.get("actual_scene_action_status") == "FAIL_SCENE_ACTION" for row in controls))
            metrics = read_csv(result["root"] / "planted_failure_metrics.csv")
            self.assertIn("false_positive", metrics[0])
            self.assertIn("specificity", metrics[0])


if __name__ == "__main__":
    unittest.main()
