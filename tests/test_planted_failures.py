import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.scene_verifier.planted_failures import run_planted_failure_benchmark
from clothbenchagent.utils import read_csv


REPO_ROOT = Path(__file__).resolve().parents[1]


class PlantedFailureBenchmarkTest(unittest.TestCase):
    def test_planted_failure_detection_rate_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_planted_failure_benchmark(Path(tmp), case="sharp_edge_drag")
            metrics = read_csv(result["root"] / "planted_failure_metrics.csv")
            all_row = [row for row in metrics if row["case_slug"] == "all"][0]
            self.assertGreater(float(all_row["detection_rate"]), 0.0)

    def test_planted_failure_benchmark_cli_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "clothbenchagent",
                    "planted-failure-benchmark",
                    "--output",
                    str(Path(tmp) / "out"),
                    "--case",
                    "multilayer_sphere_contact",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(
                (Path(tmp) / "out" / "scene_verification" / "planted_failures" / "planted_failure_metrics.csv").exists()
            )


if __name__ == "__main__":
    unittest.main()
