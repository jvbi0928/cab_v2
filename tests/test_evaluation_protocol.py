import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation.protocols import write_controlled_protocol
from clothbenchagent.utils import read_csv


class EvaluationProtocolTest(unittest.TestCase):
    def test_controlled_protocol_seeds_are_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a"
            b = Path(tmp) / "b"
            write_controlled_protocol(a, solvers=["Argus"], cases=["creep_test"], repetitions=3)
            write_controlled_protocol(b, solvers=["Argus"], cases=["creep_test"], repetitions=3)
            rows_a = read_csv(a / "controlled_protocol.csv")
            rows_b = read_csv(b / "controlled_protocol.csv")
            self.assertEqual([row["seed"] for row in rows_a], [row["seed"] for row in rows_b])
            self.assertEqual(len(rows_a), 3)


if __name__ == "__main__":
    unittest.main()
