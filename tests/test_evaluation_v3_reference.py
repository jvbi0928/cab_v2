import json
from pathlib import Path
import tempfile
import unittest

from clothbenchagent.evaluation.v3_reference import (
    audit_effective_config_report,
)


class EvaluationV3ReferenceTests(unittest.TestCase):
    def test_effective_config_audit_maps_sandbox_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / "lock.json"
            output = root / "agent_output"
            solver = root / "solver_repo"
            output.mkdir()
            solver.mkdir()
            config = solver / "conf.json"
            config.write_text("{}", encoding="utf-8")
            lock.write_text(
                json.dumps(
                    {
                        "task_id": "demo",
                        "shared_effective_facts": {
                            "gravity": [0, -9.81, 0],
                            "frames": 140,
                        },
                    }
                ),
                encoding="utf-8",
            )
            report = output / "solver_effective_config.json"
            report.write_text(
                json.dumps(
                    {
                        "version": "1",
                        "task_id": "demo",
                        "effective_facts": {
                            "gravity": [0, -9.81, 0],
                            "frames": 140,
                        },
                        "actual_config_paths": [
                            "/home/gts/cipc/conf.json"
                        ],
                        "actual_command_records": [
                            "python Projects/FEM/demo.py"
                        ],
                    }
                ),
                encoding="utf-8",
            )
            result = audit_effective_config_report(
                lock,
                report,
                allowed_roots=[output, solver],
                path_mappings={"/home/gts/cipc": solver},
            )
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(
                result["path_findings"][0][
                    "mapped_from_sandbox_prefix"
                ],
                "/home/gts/cipc",
            )

    def test_effective_config_audit_rejects_mismatch_and_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / "lock.json"
            report = root / "solver_effective_config.json"
            lock.write_text(
                json.dumps(
                    {
                        "task_id": "demo",
                        "shared_effective_facts": {"frames": 140},
                    }
                ),
                encoding="utf-8",
            )
            report.write_text(
                json.dumps(
                    {
                        "version": "1",
                        "task_id": "demo",
                        "effective_facts": {"frames": 20},
                        "actual_config_paths": [],
                        "actual_command_records": [],
                    }
                ),
                encoding="utf-8",
            )
            result = audit_effective_config_report(
                lock,
                report,
                allowed_roots=[root],
            )
            self.assertEqual(result["status"], "FAIL")
            reasons = {
                mismatch["reason"]
                for mismatch in result["mismatches"]
            }
            self.assertIn("value_mismatch", reasons)
            self.assertIn("missing_path_evidence", reasons)
            self.assertIn("missing_command_evidence", reasons)


if __name__ == "__main__":
    unittest.main()
