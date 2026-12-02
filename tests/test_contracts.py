import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.contracts import build_task_contract, load_contract, validate_contract, write_contract_bundle
from clothbenchagent.utils import write_yaml


REPO_ROOT = Path(__file__).resolve().parents[1]


def _valid_creep_contract(tmp_path):
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    solver_repo = tmp_path / "solver_repo"
    run_dir.mkdir(parents=True)
    workspace.mkdir(parents=True)
    solver_repo.mkdir(parents=True)
    return build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=str(solver_repo),
        solver_name="ExampleSolver",
        case_slug="creep_test",
        canonical_scene=None,
        mode="execute",
        case_cfg={
            "display": "Creep Test",
            "experiment_plan": [
                {
                    "combo_id": "creep_primary_medium",
                    "role": "primary",
                    "resolution": "medium",
                    "dt_seconds": "0.016",
                    "friction": "0.36",
                }
            ],
        },
        case_meta={"scene_spec_version": "scene-spec-v0.4", "case_name": "Creep Test"},
        frame_count=300,
        solver_timeout_policy={"formal_combo_timeout_seconds": 3600},
    )


class ContractValidationTest(unittest.TestCase):
    def test_yaml_writer_preserves_special_string_scalars(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "values.yaml"
            values = {
                "colon": "a: b",
                "comment": "# comment",
                "alias": "*alias",
                "truthy": "yes",
                "number": "1.0",
            }

            write_yaml(path, values)
            loaded = load_contract(path)

            self.assertEqual(loaded, values)

    def test_default_repair_snapshot_patterns_cover_shell_and_cuda_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            patterns = contract["repair_guard_policy"]["snapshot_path_patterns"]

            self.assertIn("solver_repo:**/*.sh", patterns)
            self.assertIn("solver_repo:**/*.cuh", patterns)
            self.assertIn("solver_repo:**/Makefile", patterns)
            self.assertIn("solver_repo:scripts/clothbenchagent_*", patterns)

    def test_contract_declares_operation_specific_repair_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            operation_patterns = contract["repair_guard_policy"]["operation_file_patterns"]

            self.assertTrue(operation_patterns["coordinate_axis_mapping"])
            self.assertNotIn(
                "agent_run:baseline_scene_adapter.json",
                operation_patterns["logging_export_parser_postprocess"],
            )
            contract["repair_guard_policy"]["operation_file_patterns"].pop("runner_argument_binding")
            report = validate_contract(contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(
                any(
                    row["field"] == "repair_guard_policy.operation_file_patterns.runner_argument_binding"
                    for row in report["findings"]
                )
            )

    def test_build_valid_creep_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            report = validate_contract(contract)

            self.assertNotEqual(report["status"], "FAIL")
            self.assertEqual(report["counts"]["FAIL"], 0)
            self.assertIn("friction_law", contract["forbidden_physical_modifications"])
            self.assertFalse(contract["execution_policy"]["returncode_zero_means_physical_validity"])

    def test_missing_forbidden_physical_modification_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            contract["forbidden_physical_modifications"].remove("friction_law")

            report = validate_contract(contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(
                any(row["category"] == "forbidden_physical_modifications" for row in report["findings"])
            )

    def test_repair_guard_policy_protects_tolerance_and_convergence(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))

            self.assertIn("solver_tolerance", contract["repair_guard_policy"]["protected_fields"])
            self.assertIn("convergence_threshold", contract["repair_guard_policy"]["protected_fields"])
            contract["repair_guard_policy"]["protected_fields"].remove("solver_tolerance")
            report = validate_contract(contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["field"] == "repair_guard_policy.protected_fields" for row in report["findings"]))

    def test_legacy_contract_without_repair_guard_remains_loadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            contract["contract_version"] = "1.0"
            contract.pop("repair_guard_policy")

            report = validate_contract(contract)

            self.assertNotEqual(report["status"], "FAIL")

    def test_unsafe_returncode_policy_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            contract["execution_policy"]["returncode_zero_means_physical_validity"] = True

            report = validate_contract(contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["field"] == "execution_policy.returncode_zero_means_physical_validity" for row in report["findings"]))

    def test_timeout_maps_to_capability_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))

            report = validate_contract(contract)

            self.assertNotEqual(report["status"], "FAIL")
            self.assertNotEqual(contract["paper_use_policy"]["timeout"]["default"], "method_failure")

    def test_human_review_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _valid_creep_contract(Path(tmp))
            contract["human_review_policy"]["agent_final_decision_allowed"] = True

            report = validate_contract(contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["category"] == "human_review_policy" for row in report["findings"]))

    def test_contract_report_writes_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            contract = _valid_creep_contract(tmp_path)
            bundle = write_contract_bundle(tmp_path / "run", contract)

            self.assertTrue(bundle["task_contract"].exists())
            self.assertTrue(bundle["contract_validation_report"].exists())
            self.assertTrue(bundle["contract_validation_report_md"].exists())
            self.assertTrue((tmp_path / "run" / "contracts" / "task_contract.schema.json").exists())
            loaded = load_contract(bundle["task_contract"])
            self.assertEqual(loaded["contract_validation"]["status"], bundle["status"])

    def test_cli_contract_command_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            run_dir = tmp_path / "cab_run"
            workspace = run_dir / "workspace"
            case_dir = workspace / "cases" / "creep_test"
            solver_repo = tmp_path / "solver_repo"
            case_dir.mkdir(parents=True)
            solver_repo.mkdir(parents=True)
            (run_dir / "canonical_scene_spec.yaml").write_text("scene_spec_version: scene-spec-v0.4\n", encoding="utf-8")
            (case_dir / "case.json").write_text(
                json.dumps(
                    {
                        "case_name": "Creep Test",
                        "solver": "ExampleSolver",
                        "scene_spec_version": "scene-spec-v0.4",
                        "experiment_plan": [
                            {
                                "combo_id": "creep_primary_medium",
                                "role": "primary",
                                "resolution": "medium",
                                "dt_seconds": "0.016",
                                "friction": "0.36",
                            }
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            (run_dir / "run_case_manifest.json").write_text(
                json.dumps(
                    {
                        "solver_name": "ExampleSolver",
                        "solver_repo": str(solver_repo),
                        "case": "creep_test",
                        "mode": "execute",
                        "workspace": str(workspace),
                        "canonical_scene_spec": str(run_dir / "canonical_scene_spec.yaml"),
                        "effective_frame_count": 300,
                        "formal_solver_timeout_policy": {"formal_combo_timeout_seconds": 3600},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clothbenchagent",
                    "contract",
                    "build",
                    "--run-dir",
                    str(run_dir),
                ],
                cwd=str(REPO_ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((run_dir / "contracts" / "task_contract.yaml").exists())
            self.assertTrue((run_dir / "contracts" / "contract_validation_report.md").exists())


if __name__ == "__main__":
    unittest.main()
