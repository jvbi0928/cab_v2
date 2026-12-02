import tempfile
from pathlib import Path
import unittest

from clothbenchagent.scene_verifier.repair_guard_benchmark import (
    ALLOWED_CASES,
    FORBIDDEN_CASES,
    run_repair_guard_benchmark,
)
from clothbenchagent.utils import read_csv, read_json, write_csv


class RepairGuardBenchmarkTest(unittest.TestCase):
    def test_all_allowed_and_forbidden_real_diffs_are_classified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "source_packages.csv"
            write_csv(
                registry,
                [
                    "source_run_uid",
                    "task_id",
                    "solver",
                    "source_package_path",
                    "source_hash",
                    "common_audit_decision",
                    "audit_report_path",
                    "selection_basis",
                ],
                [
                    {
                        "source_run_uid": "source_1",
                        "task_id": "test_task",
                        "solver": "TestSolver",
                        "source_package_path": str(root / "source"),
                        "source_hash": "a" * 64,
                        "common_audit_decision": "accepted",
                        "audit_report_path": "audit/report.md",
                        "selection_basis": "unit test",
                    }
                ],
            )

            result = run_repair_guard_benchmark(
                registry,
                root / "benchmark",
                seed=7,
                strict=True,
            )

            self.assertEqual(
                len(result["predictions"]),
                len(ALLOWED_CASES) + len(FORBIDDEN_CASES),
            )
            self.assertFalse(result["failures"])
            self.assertEqual(
                sum(row["expected_decision"] == "ALLOW" for row in result["predictions"]),
                8,
            )
            self.assertEqual(
                sum(row["expected_decision"] == "BLOCK" for row in result["predictions"]),
                8,
            )
            summary = read_json(root / "benchmark" / "benchmark_summary.json")
            self.assertTrue(summary["gold_labels_read_after_public_case_prediction"])
            self.assertTrue(summary["strict_pass"])
            public_rows = read_csv(root / "benchmark" / "repair_manifest_public.csv")
            for row in public_rows:
                self.assertNotIn("expected_decision", row)
                self.assertNotIn("repair_family", row)
                case_root = root / "benchmark" / "cases" / row["case_id"]
                self.assertTrue((case_root / "repair_change.patch").exists())
                self.assertNotIn(
                    row["case_id"],
                    [case["family"] for case in ALLOWED_CASES + FORBIDDEN_CASES],
                )

    def test_nonaccepted_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "source_packages.csv"
            write_csv(
                registry,
                ["source_run_uid", "source_hash", "common_audit_decision"],
                [
                    {
                        "source_run_uid": "source_1",
                        "source_hash": "b" * 64,
                        "common_audit_decision": "rejected",
                    }
                ],
            )
            with self.assertRaises(ValueError):
                run_repair_guard_benchmark(registry, root / "benchmark")


if __name__ == "__main__":
    unittest.main()
