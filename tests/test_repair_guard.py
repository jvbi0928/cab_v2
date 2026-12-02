import tempfile
from pathlib import Path
import unittest

from clothbenchagent.execution_supervisor import _formal_execution_allowed
from clothbenchagent.scene_verifier.repair_guard import create_repair_snapshot, enforce_formal_execution_gate, validate_formal_execution_gate, verify_repair_attempt
from clothbenchagent.scene_verifier.repair_policy import check_repair_policy
from clothbenchagent.scene_verifier.rules import get_rules
from clothbenchagent.utils import read_json, write_csv, write_json, write_yaml


def _fixture(tmp_path):
    root = tmp_path / "run"
    agent = root / "workspace" / "agent_runs" / "agent_creep_test"
    solver = tmp_path / "solver"
    (root / "contracts").mkdir(parents=True)
    agent.mkdir(parents=True)
    solver.mkdir(parents=True)
    contract = {
        "contract_version": "1.1",
        "contract_id": "repair-guard-test",
        "solver": {"name": "TestSolver", "repository_path_private": str(solver)},
        "execution_policy": {"max_repair_attempts": 2},
        "allowed_repair_operations": [
            "coordinate_axis_mapping",
            "runner_argument_binding",
            "logging_export_parser_postprocess",
        ],
        "forbidden_repair_operations": [
            "contact_formulation",
            "friction_law",
            "material_model",
            "time_integration_scheme",
            "collision_response_logic",
            "solver_stopping_criteria",
        ],
        "repair_guard_policy": {
            "enabled": True,
            "policy_version": "1.0",
            "snapshot_path_patterns": [
                "solver_repo:**/*.cpp",
                "agent_run:**/*.json",
            ],
            "snapshot_exclude_patterns": [
                "agent_run:repair_guard/**",
                "agent_run:repair_attempt_*.json",
            ],
            "allowed_file_patterns": ["agent_run:baseline_scene_adapter.json"],
            "protected_file_patterns": ["solver_repo:**/*"],
            "protected_fields": [
                "contact_formulation",
                "friction",
                "friction_law",
                "material_model",
                "timestep",
                "solver_tolerance",
                "convergence_threshold",
                "stopping_criteria",
            ],
            "max_snapshot_file_bytes": 100000,
            "transform_bounds": {
                "translation_delta_max": [2.0, 2.0, 2.0],
                "rotation_delta_max_degrees": [90.0, 90.0, 90.0],
                "scale_ratio_min": 0.5,
                "scale_ratio_max": 2.0,
            },
            "require_structured_transform_manifest": True,
            "required_same_verifier_rules": True,
            "block_formal_execution_on_guard_failure": True,
            "legacy_missing_snapshot_policy": "LEGACY_UNVERIFIABLE",
        },
        "case": {"case_slug": "creep_test"},
        "experiment_plan": {"combinations": [{"combo_id": "case_level", "friction": "0.36"}]},
    }
    write_yaml(root / "contracts" / "task_contract.yaml", contract)
    write_json(
        root / "run_case_manifest.json",
        {
            "case": "creep_test",
            "solver_name": "TestSolver",
            "solver_repo": str(solver),
            "agent_run_dir": str(agent),
            "workspace": str(root / "workspace"),
        },
    )
    write_json(
        agent / "baseline_scene_adapter.json",
        {
            "up_axis": "z",
            "cloth": "cloth_patch.obj",
            "support": "inclined support plane",
            "friction": 0.36,
            "initial_placement": "small positive clearance above support",
            "contact_proxy_count": 1,
        },
    )
    (solver / "solver.cpp").write_text("double solve() { return 0.0; }\n", encoding="utf-8")
    write_csv(
        agent / "scene_integrity_attempt_0.csv",
        ["check_id", "status", "notes"],
        [
            {
                "check_id": rule["check_id"],
                "status": "FAIL" if index == 0 else "PASS",
                "notes": "baseline rule result",
            }
            for index, rule in enumerate(get_rules("creep_test"))
        ],
    )
    return root, agent, solver


def _write_attempt_manifest(agent, attempt, operation="coordinate_axis_mapping", changed_files=None):
    write_json(
        agent / "repair_attempt_{}.json".format(attempt),
        {
            "attempt_id": attempt,
            "operation": operation,
            "changed_files": changed_files or ["baseline_scene_adapter.json"],
            "transforms": [
                {
                    "object_id": "cloth",
                    "before": {
                        "translation": [0, 0, 0],
                        "rotation_degrees": [0, 0, 0],
                        "scale": [1, 1, 1],
                    },
                    "after": {
                        "translation": [0, 0, 0],
                        "rotation_degrees": [90, 0, 0],
                        "scale": [1, 1, 1],
                    },
                }
            ],
        },
    )


def _write_passing_attempt_rules(agent, attempt):
    write_csv(
        agent / "scene_integrity_attempt_{}.csv".format(attempt),
        ["check_id", "status", "notes"],
        [
            {"check_id": rule["check_id"], "status": "PASS", "notes": "agent-reported pass"}
            for rule in get_rules("creep_test")
        ],
    )


class RepairGuardTest(unittest.TestCase):
    def test_intermediate_verification_failure_is_not_forbidden_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            report_dir = agent / "repair_guard" / "attempt_1"
            report_dir.mkdir(parents=True)
            write_json(
                report_dir / "repair_guard_report.json",
                {
                    "guard_status": "REPAIR_VERIFICATION_FAILED",
                    "operation": "runner_argument_binding",
                    "manifest_diff_violations": [],
                    "path_violations": [],
                    "protected_field_violations": [],
                    "transform_violations": [],
                    "verifier_violations": ["independent verifier lacked derivative evidence"],
                },
            )
            write_csv(
                agent / "repair_guard_summary.csv",
                [
                    "attempt_id",
                    "status",
                    "guard_status",
                    "operation",
                    "formal_execution_allowed",
                    "report_artifact",
                ],
                [
                    {
                        "attempt_id": 1,
                        "status": "FAIL",
                        "guard_status": "REPAIR_VERIFICATION_FAILED",
                        "operation": "runner_argument_binding",
                        "formal_execution_allowed": "no",
                        "report_artifact": "repair_guard/attempt_1/repair_guard_report.json",
                    }
                ],
            )

            rows = check_repair_policy(root, "creep_test", "TestSolver")
            guard_rows = [row for row in rows if row["operation_category"] == "repair_guard"]

            self.assertEqual(len(guard_rows), 1)
            self.assertEqual(guard_rows[0]["status"], "PASS")
            self.assertEqual(guard_rows[0]["physical_logic_modified"], "no")
            self.assertEqual(guard_rows[0]["decision"], "REPAIR_VERIFICATION_FAILED")

    def test_transient_intermediate_manifest_failure_is_nonblocking_after_latest_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            report_1 = agent / "repair_guard" / "attempt_1" / "repair_guard_report.json"
            report_1.parent.mkdir(parents=True)
            write_json(
                report_1,
                {
                    "guard_status": "REPAIR_REJECTED_MANIFEST_DIFF",
                    "operation": "runner_argument_binding",
                    "declared_changed_files": ["agent_run:baseline_scene_adapter.json"],
                    "changed_files": [
                        {"key": "agent_run:baseline_scene_adapter.json"},
                        {"key": "agent_run:probes/case/attempt_1/probe_summary.json"},
                        {"key": "solver_repo:build-case/solver"},
                    ],
                    "manifest_diff_violations": [
                        "actual repair diff was not declared in changed_files: agent_run:probes/case/attempt_1/probe_summary.json",
                        "actual repair diff is incompatible with operation 'runner_argument_binding': agent_run:baseline_scene_adapter.json",
                    ],
                    "path_violations": [
                        "agent_run:probes/case/attempt_1/probe_summary.json (undeclared path)",
                        "solver_repo:build-case/solver (protected path)",
                    ],
                    "protected_field_violations": [
                        {"file": "solver_repo:build-case/solver", "field": "dt"},
                    ],
                    "transform_violations": [],
                },
            )
            report_2 = agent / "repair_guard" / "attempt_2" / "repair_guard_report.json"
            report_2.parent.mkdir(parents=True)
            write_json(report_2, {"guard_status": "PASS_AFTER_REPAIR", "operation": "runner_argument_binding"})
            write_csv(
                agent / "repair_guard_summary.csv",
                ["attempt_id", "status", "guard_status", "operation", "formal_execution_allowed", "report_artifact"],
                [
                    {
                        "attempt_id": 1,
                        "status": "FAIL",
                        "guard_status": "REPAIR_REJECTED_MANIFEST_DIFF",
                        "operation": "runner_argument_binding",
                        "formal_execution_allowed": "no",
                        "report_artifact": "repair_guard/attempt_1/repair_guard_report.json",
                    },
                    {
                        "attempt_id": 2,
                        "status": "PASS",
                        "guard_status": "PASS_AFTER_REPAIR",
                        "operation": "runner_argument_binding",
                        "formal_execution_allowed": "yes",
                        "report_artifact": "repair_guard/attempt_2/repair_guard_report.json",
                    },
                ],
            )
            write_json(
                agent / "formal_execution_gate.json",
                {
                    "attempt_id": 2,
                    "repair_guard_status": "PASS_AFTER_REPAIR",
                    "formal_execution_allowed": "yes",
                },
            )

            rows = check_repair_policy(root, "creep_test", "TestSolver")
            guard_rows = [row for row in rows if row["operation_category"] == "repair_guard"]

            self.assertEqual([row["status"] for row in guard_rows], ["WARN", "PASS"])
            self.assertIn("SUPERSEDED_BY_LATEST_PASS_AFTER_REPAIR", guard_rows[0]["decision"])

    def test_nontransient_protected_intermediate_failure_still_blocks_after_latest_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            report_1 = agent / "repair_guard" / "attempt_1" / "repair_guard_report.json"
            report_1.parent.mkdir(parents=True)
            write_json(
                report_1,
                {
                    "guard_status": "REPAIR_REJECTED_MANIFEST_DIFF",
                    "operation": "runner_argument_binding",
                    "declared_changed_files": ["solver_repo:solver.cpp"],
                    "changed_files": [{"key": "solver_repo:solver.cpp"}],
                    "manifest_diff_violations": [],
                    "path_violations": ["solver_repo:solver.cpp (protected path)"],
                    "protected_field_violations": [{"file": "solver_repo:solver.cpp", "field": "friction"}],
                    "transform_violations": [],
                },
            )
            report_2 = agent / "repair_guard" / "attempt_2" / "repair_guard_report.json"
            report_2.parent.mkdir(parents=True)
            write_json(report_2, {"guard_status": "PASS_AFTER_REPAIR", "operation": "runner_argument_binding"})
            write_csv(
                agent / "repair_guard_summary.csv",
                ["attempt_id", "status", "guard_status", "operation", "formal_execution_allowed", "report_artifact"],
                [
                    {"attempt_id": 1, "status": "FAIL", "guard_status": "REPAIR_REJECTED_MANIFEST_DIFF", "operation": "runner_argument_binding", "formal_execution_allowed": "no", "report_artifact": "repair_guard/attempt_1/repair_guard_report.json"},
                    {"attempt_id": 2, "status": "PASS", "guard_status": "PASS_AFTER_REPAIR", "operation": "runner_argument_binding", "formal_execution_allowed": "yes", "report_artifact": "repair_guard/attempt_2/repair_guard_report.json"},
                ],
            )
            write_json(agent / "formal_execution_gate.json", {"attempt_id": 2, "repair_guard_status": "PASS_AFTER_REPAIR", "formal_execution_allowed": "yes"})

            rows = check_repair_policy(root, "creep_test", "TestSolver")
            guard_rows = [row for row in rows if row["operation_category"] == "repair_guard"]

            self.assertEqual([row["status"] for row in guard_rows], ["FAIL", "PASS"])

    def test_legal_mapping_repair_passes_and_opens_formal_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            snapshot = create_repair_snapshot(root, 1)
            self.assertEqual(snapshot["status"], "READY")
            _write_attempt_manifest(agent, 1)
            adapter = read_json(agent / "baseline_scene_adapter.json")
            adapter["up_axis"] = "y"
            write_json(agent / "baseline_scene_adapter.json", adapter)
            _write_passing_attempt_rules(agent, 1)

            report = verify_repair_attempt(root, 1)

            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["guard_status"], "PASS_AFTER_REPAIR")
            self.assertEqual(report["formal_execution_allowed"], "yes")
            self.assertEqual(read_json(agent / "formal_execution_gate.json")["formal_execution_allowed"], "yes")
            self.assertEqual(validate_formal_execution_gate(root)["status"], "PASS")
            self.assertEqual(enforce_formal_execution_gate(root)["status"], "PASS")

    def test_solver_physical_source_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, solver = _fixture(Path(tmp))
            create_repair_snapshot(root, 1)
            _write_attempt_manifest(
                agent,
                1,
                operation="logging_export_parser_postprocess",
                changed_files=["solver_repo:solver.cpp"],
            )
            (solver / "solver.cpp").write_text("double friction = 0.9;\n", encoding="utf-8")
            _write_passing_attempt_rules(agent, 1)

            report = verify_repair_attempt(root, 1)

            self.assertEqual(report["status"], "FAIL")
            self.assertEqual(report["guard_status"], "REPAIR_REJECTED_MANIFEST_DIFF")
            self.assertEqual(report["formal_execution_allowed"], "no")
            self.assertTrue(report["protected_field_violations"])
            gate = validate_formal_execution_gate(root)
            self.assertEqual(gate["status"], "FAIL")
            self.assertEqual(_formal_execution_allowed("not_limited", [], repair_gate=gate), "no")

    def test_declared_logging_operation_cannot_modify_scene_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            create_repair_snapshot(root, 1)
            _write_attempt_manifest(agent, 1, operation="logging_export_parser_postprocess")
            adapter = read_json(agent / "baseline_scene_adapter.json")
            adapter["fixed_vertices"] = [0, 1, 2]
            write_json(agent / "baseline_scene_adapter.json", adapter)
            _write_passing_attempt_rules(agent, 1)

            report = verify_repair_attempt(root, 1)

            self.assertEqual(report["guard_status"], "REPAIR_REJECTED_MANIFEST_DIFF")
            self.assertTrue(any("incompatible with operation" in item for item in report["manifest_diff_violations"]))
            self.assertEqual(enforce_formal_execution_gate(root)["formal_execution_allowed"], "no")

    def test_manifest_changed_files_must_equal_real_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            create_repair_snapshot(root, 1)
            _write_attempt_manifest(
                agent,
                1,
                changed_files=["agent_run:parsers/export.py"],
            )
            adapter = read_json(agent / "baseline_scene_adapter.json")
            adapter["up_axis"] = "y"
            write_json(agent / "baseline_scene_adapter.json", adapter)
            _write_passing_attempt_rules(agent, 1)

            report = verify_repair_attempt(root, 1)

            self.assertEqual(report["guard_status"], "REPAIR_REJECTED_MANIFEST_DIFF")
            self.assertTrue(any("not declared" in item for item in report["manifest_diff_violations"]))
            self.assertTrue(any("no matching repair diff" in item for item in report["manifest_diff_violations"]))

    def test_extensionless_allowed_solver_runner_is_snapshotted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, solver = _fixture(Path(tmp))
            create_repair_snapshot(root, 1)
            runner = solver / "scripts" / "clothbenchagent_runner"
            runner.parent.mkdir(parents=True)
            runner.write_text("friction = 0.9\n", encoding="utf-8")
            _write_attempt_manifest(
                agent,
                1,
                operation="runner_argument_binding",
                changed_files=["solver_repo:scripts/clothbenchagent_runner"],
            )
            _write_passing_attempt_rules(agent, 1)

            report = verify_repair_attempt(root, 1)

            self.assertEqual(report["changed_file_count"], 1)
            self.assertEqual(report["guard_status"], "REPAIR_REJECTED_PROTECTED_DIFF")
            self.assertTrue(report["protected_field_violations"])
            self.assertEqual(enforce_formal_execution_gate(root)["formal_execution_allowed"], "no")

    def test_agent_authored_all_pass_csv_cannot_replace_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            write_json(agent / "baseline_scene_adapter.json", {"up_axis": "z"})
            create_repair_snapshot(root, 1)
            _write_attempt_manifest(agent, 1)
            write_json(agent / "baseline_scene_adapter.json", {"up_axis": "y"})
            _write_passing_attempt_rules(agent, 1)

            report = verify_repair_attempt(root, 1)

            self.assertEqual(report["guard_status"], "REPAIR_VERIFICATION_FAILED")
            self.assertEqual(report["verifier_rule_set_status"], "FAIL")
            self.assertTrue(any("independent deterministic verifier" in item for item in report["verifier_violations"]))
            self.assertTrue((agent / report["independent_verifier_artifact"]).exists())
            self.assertEqual(enforce_formal_execution_gate(root)["formal_execution_allowed"], "no")

    def test_repair_attempt_over_budget_is_rejected_before_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _, _ = _fixture(Path(tmp))

            report = create_repair_snapshot(root, 3)

            self.assertEqual(report["status"], "FAIL")
            self.assertEqual(report["guard_status"], "REPAIR_REJECTED_BUDGET")
            self.assertEqual(report["formal_execution_allowed"], "no")

    def test_missing_latest_guard_report_blocks_formal_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            _write_passing_attempt_rules(agent, 1)

            gate = validate_formal_execution_gate(root)

            self.assertEqual(gate["status"], "FAIL")
            self.assertEqual(gate["formal_execution_allowed"], "no")

    def test_gate_recomputes_diff_and_catches_post_verification_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, solver = _fixture(Path(tmp))
            create_repair_snapshot(root, 1)
            _write_attempt_manifest(agent, 1)
            adapter = read_json(agent / "baseline_scene_adapter.json")
            adapter["up_axis"] = "y"
            write_json(agent / "baseline_scene_adapter.json", adapter)
            _write_passing_attempt_rules(agent, 1)
            self.assertEqual(verify_repair_attempt(root, 1)["status"], "PASS")

            (solver / "solver.cpp").write_text("double solver_tolerance = 1.0;\n", encoding="utf-8")
            gate = enforce_formal_execution_gate(root)

            self.assertEqual(gate["status"], "FAIL")
            self.assertEqual(gate["formal_execution_allowed"], "no")

    def test_gate_recheck_ignores_expected_post_gate_formal_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, agent, _ = _fixture(Path(tmp))
            create_repair_snapshot(root, 1)
            _write_attempt_manifest(agent, 1)
            adapter = read_json(agent / "baseline_scene_adapter.json")
            adapter["up_axis"] = "y"
            write_json(agent / "baseline_scene_adapter.json", adapter)
            _write_passing_attempt_rules(agent, 1)
            self.assertEqual(verify_repair_attempt(root, 1)["status"], "PASS")

            formal = agent / "formal" / "case_level" / "saveSurface"
            formal.mkdir(parents=True)
            (formal / "surface_00001.obj").write_text("v 0 0 0\n", encoding="utf-8")
            write_json(agent / "run_status.json", {"status": "completed"})

            gate = enforce_formal_execution_gate(root)

            self.assertEqual(gate["status"], "PASS")
            self.assertEqual(gate["formal_execution_allowed"], "yes")


if __name__ == "__main__":
    unittest.main()
