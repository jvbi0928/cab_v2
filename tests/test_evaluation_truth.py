import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation_truth import write_evaluation_truth_package
from clothbenchagent.evaluation_truth.replay_registry import load_reference_registry
from clothbenchagent.evaluation_truth.validate_registry import validate_reference_registry
from clothbenchagent.utils import read_csv, read_json, read_text, write_csv, write_json, write_text
from tests.test_run_cards import _minimal_run_dir


class EvaluationTruthTest(unittest.TestCase):
    def test_truth_package_writes_metrics_replay_and_comparison_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _minimal_run_dir(tmp)
            write_csv(
                run_dir / "normalized_telemetry.csv",
                ["frame", "time", "x", "y", "z", "contact_proxy"],
                [
                    {"frame": "0", "time": "0", "x": "0", "y": "0", "z": "0", "contact_proxy": "1"},
                    {"frame": "1", "time": "1", "x": "1", "y": "0", "z": "0", "contact_proxy": "2"},
                ],
            )
            result = write_evaluation_truth_package(run_dir=run_dir)
            out = result["output"]
            self.assertTrue((out / "truth_source_inventory.csv").exists())
            self.assertTrue((out / "physics_metrics.csv").exists())
            self.assertTrue((out / "reference_replay_manifest.csv").exists())
            self.assertTrue((out / "trajectory_comparison.csv").exists())
            self.assertEqual(read_csv(out / "reference_replay_manifest.csv")[0]["execution_status"], "not_run")

    def test_reference_replay_dry_run_does_not_execute_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run"
            root.mkdir()
            write_json(root / "run_case_manifest.json", {"solver_name": "TestSolver", "case": "creep_test"})
            write_csv(root / "reference.csv", ["frame", "x"], [{"frame": "0", "x": "0"}])
            marker = root / "SHOULD_NOT_EXIST"
            write_text(
                root / "reference_registry.yaml",
                "references:\n"
                "  - reference_id: dry_ref\n"
                "    solver: TestSolver\n"
                "    case_slug: creep_test\n"
                "    combo_id: case_level\n"
                "    backend: shell\n"
                "    enabled: true\n"
                "    command: touch {}\n"
                "    expected_trajectory: reference.csv\n".format(marker),
            )
            result = write_evaluation_truth_package(run_dir=root, dry_run=True)
            self.assertFalse(marker.exists())
            self.assertEqual(result["reference_replay"]["execution_status"], "not_run")
            self.assertIn(result["comparison"]["comparison_status"], {"compared", "reference_unavailable", "unavailable"})

    def test_reference_registry_template_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            template = Path(__file__).resolve().parents[1] / "examples" / "reference_registry.template.yaml"
            write_text(root / "reference_registry.yaml", read_text(template))
            refs = load_reference_registry(root)
            self.assertEqual(len(refs), 1)
            self.assertEqual(refs[0]["reference_id"], "cipc_creep_reference")

    def test_reference_registry_validation_reports_missing_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_text(root / "reference_registry.yaml", "references:\n  - reference_id: broken\n    enabled: true\n")
            report = validate_reference_registry(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue((root / "evaluation_truth" / "reference_registry_validation_report.json").exists())
            self.assertTrue((root / "evaluation_truth" / "reference_registry_validation_report.md").exists())
            written = read_json(root / "evaluation_truth" / "reference_registry_validation_report.json")
            self.assertEqual(written["status"], "FAIL")

    def test_disabled_registry_with_missing_command_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(root / "reference.csv", ["frame", "x"], [{"frame": "0", "x": "0"}])
            write_text(
                root / "reference_registry.yaml",
                "references:\n"
                "  - reference_id: disabled_ref\n"
                "    solver: TestSolver\n"
                "    case_slug: creep_test\n"
                "    combo_id: case_level\n"
                "    backend: shell\n"
                "    enabled: false\n"
                "    expected_trajectory: reference.csv\n",
            )
            report = validate_reference_registry(root)
            codes = {row["code"] for row in report["findings"]}
            self.assertNotIn("ENABLED_REFERENCE_COMMAND_MISSING", codes)
            self.assertNotEqual(report["status"], "FAIL")

    def test_enabled_registry_with_missing_command_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(root / "reference.csv", ["frame", "x"], [{"frame": "0", "x": "0"}])
            write_text(
                root / "reference_registry.yaml",
                "references:\n"
                "  - reference_id: enabled_ref\n"
                "    solver: TestSolver\n"
                "    case_slug: creep_test\n"
                "    combo_id: case_level\n"
                "    backend: shell\n"
                "    enabled: true\n"
                "    expected_trajectory: reference.csv\n",
            )
            report = validate_reference_registry(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["code"] == "ENABLED_REFERENCE_COMMAND_MISSING" for row in report["findings"]))

    def test_dry_run_existing_reference_trajectory_is_compared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run"
            root.mkdir()
            write_json(root / "run_case_manifest.json", {"solver_name": "TestSolver", "case": "creep_test"})
            write_csv(root / "normalized_telemetry.csv", ["frame", "x"], [{"frame": "0", "x": "0"}, {"frame": "1", "x": "1"}])
            write_csv(root / "reference.csv", ["frame", "x"], [{"frame": "0", "x": "0"}, {"frame": "1", "x": "1"}])
            write_text(
                root / "reference_registry.yaml",
                "references:\n"
                "  - reference_id: dry_ref\n"
                "    solver: TestSolver\n"
                "    case_slug: creep_test\n"
                "    combo_id: case_level\n"
                "    backend: shell\n"
                "    enabled: false\n"
                "    expected_trajectory: reference.csv\n",
            )
            result = write_evaluation_truth_package(run_dir=root, dry_run=True)
            self.assertEqual(result["reference_replay"]["availability_status"], "available")
            self.assertEqual(result["reference_replay"]["reference_execution_attempted"], "no")
            self.assertEqual(result["reference_replay"]["comparison_eligible"], "yes")
            self.assertEqual(result["comparison"]["comparison_status"], "compared")

    def test_missing_registry_yields_unavailable_reference_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run"
            root.mkdir()
            write_json(root / "run_case_manifest.json", {"solver_name": "TestSolver", "case": "creep_test"})
            result = write_evaluation_truth_package(run_dir=root)
            self.assertEqual(result["reference_replay"]["availability_status"], "unavailable")
            self.assertEqual(result["reference_replay"]["comparison_eligible"], "no")

    def test_execute_reference_runs_enabled_command_that_creates_trajectory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run"
            root.mkdir()
            write_json(root / "run_case_manifest.json", {"solver_name": "TestSolver", "case": "creep_test"})
            write_csv(root / "normalized_telemetry.csv", ["frame", "x"], [{"frame": "0", "x": "0"}, {"frame": "1", "x": "1"}])
            write_text(
                root / "reference_registry.yaml",
                "references:\n"
                "  - reference_id: exec_ref\n"
                "    solver: TestSolver\n"
                "    case_slug: creep_test\n"
                "    combo_id: case_level\n"
                "    backend: shell\n"
                "    enabled: true\n"
                "    command: \"printf 'frame,x\\\\n0,0\\\\n1,1\\\\n' > ref_created.csv\"\n"
                "    cwd: .\n"
                "    expected_trajectory: ref_created.csv\n",
            )
            result = write_evaluation_truth_package(run_dir=root, dry_run=False, execute_reference=True)
            self.assertTrue((root / "ref_created.csv").exists())
            self.assertEqual(result["reference_replay"]["execution_status"], "completed")
            self.assertEqual(result["reference_replay"]["reference_execution_attempted"], "yes")
            self.assertEqual(result["reference_replay"]["comparison_eligible"], "yes")


if __name__ == "__main__":
    unittest.main()
