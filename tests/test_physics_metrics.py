import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation_truth.fields import REQUIRED_PHYSICS_METRICS
from clothbenchagent.evaluation_truth.physics_metrics import compute_metrics_for_run
from clothbenchagent.utils import write_csv


class PhysicsMetricsTest(unittest.TestCase):
    def test_valid_telemetry_metrics_are_measured_when_fields_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(
                root / "normalized_telemetry.csv",
                ["frame", "time", "x", "y", "z", "contact_proxy", "penetration_proxy", "energy", "strain_violation_count", "slip_proxy"],
                [
                    {"frame": "0", "time": "0.0", "x": "0", "y": "0", "z": "0", "contact_proxy": "1", "penetration_proxy": "0", "energy": "10", "strain_violation_count": "0", "slip_proxy": "0.1"},
                    {"frame": "1", "time": "0.1", "x": "1", "y": "0", "z": "0", "contact_proxy": "2", "penetration_proxy": "0.01", "energy": "11", "strain_violation_count": "1", "slip_proxy": "0.2"},
                    {"frame": "2", "time": "0.2", "x": "2", "y": "0", "z": "0", "contact_proxy": "3", "penetration_proxy": "0.02", "energy": "12", "strain_violation_count": "0", "slip_proxy": "0.3"},
                    {"frame": "3", "time": "0.3", "x": "3", "y": "0", "z": "0", "contact_proxy": "4", "penetration_proxy": "0.03", "energy": "13", "strain_violation_count": "0", "slip_proxy": "0.4"},
                ],
            )
            rows = compute_metrics_for_run(root, "TestSolver", "creep_test", "case_level")
            by_name = {row["metric_name"]: row for row in rows}
            self.assertEqual(len(rows), len(REQUIRED_PHYSICS_METRICS))
            self.assertEqual(by_name["trajectory_frame_count"]["metric_value"], "4")
            self.assertEqual(by_name["max_contact_proxy"]["metric_status"], "measured")
            self.assertEqual(by_name["energy_drift_ratio"]["metric_status"], "measured")

    def test_missing_telemetry_writes_explicit_unavailable_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = compute_metrics_for_run(Path(tmp), "TestSolver", "creep_test", "case_level")
            self.assertEqual(len(rows), len(REQUIRED_PHYSICS_METRICS))
            self.assertTrue(all(row["metric_status"] == "unavailable" for row in rows))

    def test_evaluation_truth_outputs_are_not_reparsed_as_trajectories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(
                root / "normalized_telemetry.csv",
                ["frame", "x"],
                [{"frame": "0", "x": "0"}, {"frame": "1", "x": "1"}],
            )
            write_csv(
                root / "evaluation_truth" / "trajectory_comparison.csv",
                ["frame", "x"],
                [{"frame": "0", "x": "100"}, {"frame": "1", "x": "200"}, {"frame": "2", "x": "300"}],
            )
            rows = compute_metrics_for_run(root, "TestSolver", "creep_test", "case_level")
            by_name = {row["metric_name"]: row for row in rows}
            self.assertEqual(by_name["trajectory_frame_count"]["metric_value"], "2")
            self.assertEqual(by_name["trajectory_frame_count"]["evidence_artifact"], "normalized_telemetry.csv")

    def test_paper_table_trajectory_comparison_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(
                root / "paper_tables" / "table_trajectory_comparison_paper_safe.csv",
                ["frame", "x"],
                [{"frame": "0", "x": "100"}, {"frame": "1", "x": "200"}],
            )
            rows = compute_metrics_for_run(root, "TestSolver", "creep_test", "case_level")
            self.assertTrue(all(row["metric_status"] == "unavailable" for row in rows))

    def test_agent_run_normalized_telemetry_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_csv(
                root / "workspace" / "agent_runs" / "agent_case" / "normalized_telemetry_case.csv",
                ["frame", "time", "x"],
                [{"frame": "0", "time": "0", "x": "0"}, {"frame": "1", "time": "1", "x": "2"}],
            )
            rows = compute_metrics_for_run(root, "TestSolver", "creep_test", "case_level")
            by_name = {row["metric_name"]: row for row in rows}
            self.assertEqual(by_name["trajectory_frame_count"]["metric_status"], "measured")
            self.assertEqual(by_name["trajectory_frame_count"]["metric_value"], "2")


if __name__ == "__main__":
    unittest.main()
