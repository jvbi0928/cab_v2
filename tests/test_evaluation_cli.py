import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.utils import read_csv
from tests.test_evaluation_harness import _complete_run


REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_cli(*args):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT)
    return subprocess.run(
        [sys.executable, "-m", "clothbenchagent"] + list(args),
        cwd=str(REPO_ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


class EvaluationCliTest(unittest.TestCase):
    def test_evaluation_cli_init_add_score_baselines_aggregate_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evaluation"
            result = _run_cli("evaluation", "init-suite", "--output", str(root))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root / "construction_task_suite.csv").exists())
            run_dir = _complete_run(tmp)
            result = _run_cli(
                "evaluation",
                "add-run",
                "--evaluation-root",
                str(root),
                "--method-id",
                "cab_full",
                "--task-id",
                "argus_creep_test",
                "--run-dir",
                str(run_dir),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            rows = read_csv(root / "construction_run_registry.csv")
            self.assertEqual(len(rows), 1)
            result = _run_cli("evaluation", "score", "--evaluation-root", str(root))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root / "construction_quality_score.csv").exists())
            result = _run_cli("evaluation", "baselines", "--evaluation-root", str(root))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root / "baselines" / "baseline_protocols.csv").exists())
            result = _run_cli("evaluation", "aggregate", "--evaluation-root", str(root))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root / "paper_tables" / "table_framework_level_comparison.csv").exists())
            result = _run_cli("evaluation", "report", "--evaluation-root", str(root))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((root / "evaluation_report.md").exists())


if __name__ == "__main__":
    unittest.main()
