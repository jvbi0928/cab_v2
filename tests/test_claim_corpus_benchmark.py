import tempfile
from collections import Counter
from pathlib import Path
import unittest

from clothbenchagent.typed_claim_gate import (
    build_claim_corpus,
    run_claim_corpus_benchmark,
)
from clothbenchagent.utils import read_csv, read_json, write_csv


class ClaimCorpusBenchmarkTest(unittest.TestCase):
    def _inputs(self, root):
        paper = root / "results.md"
        paper.write_text("# Results\n\nArtifact-grounded result source.\n", encoding="utf-8")
        inventory = root / "evaluation_v2" / "inventory" / "eligible_run_inventory.csv"
        inventory.parent.mkdir(parents=True)
        fields = [
            "run_uid",
            "method_id",
            "task_id",
            "solver",
            "artifact_pack_path",
            "raw_log_path",
            "eligible",
            "source_hash",
        ]
        rows = []
        audit = []
        for index in range(12):
            uid = "run_{:02d}".format(index)
            rows.append(
                {
                    "run_uid": uid,
                    "method_id": ["ad_hoc", "structured_prompt", "clothbenchagent"][index % 3],
                    "task_id": ["argus_sharp", "cipc_msc", "stiffgipc_dbc"][index % 3],
                    "solver": ["Argus", "C-IPC", "stiffGIPC"][index % 3],
                    "artifact_pack_path": str(root / "packs" / uid),
                    "raw_log_path": str(root / "logs" / (uid + ".txt")),
                    "eligible": "yes",
                    "source_hash": "{:064d}".format(index),
                }
            )
            audit.append(
                {
                    "run_uid": uid,
                    "scene_action_valid": "1" if index % 2 == 0 else "0",
                    "core_evidence_complete": "1",
                    "accepted": "1" if index % 2 == 0 else "0",
                }
            )
        write_csv(inventory, fields, rows)
        audit_path = root / "evaluation_v2" / "common_audit" / "audit_rows.csv"
        write_csv(
            audit_path,
            ["run_uid", "scene_action_valid", "core_evidence_complete", "accepted"],
            audit,
        )
        return paper, inventory

    def test_balanced_corpus_variants_and_perturbations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper, inventory = self._inputs(root)
            output = root / "evaluation_v2" / "claim_corpus" / "claims_raw.csv"
            built = build_claim_corpus(paper, inventory, output)
            self.assertEqual(len(built["claims"]), 70)
            self.assertEqual(
                Counter(row["claim_type"] for row in built["claims"]),
                {
                    "execution": 10,
                    "scene_action_validity": 10,
                    "artifact_availability": 10,
                    "efficiency": 10,
                    "physical_correctness": 10,
                    "generalization": 10,
                    "solver_ranking": 10,
                },
            )
            self.assertTrue(all(not row["annotator_a"] for row in built["gold"]))
            self.assertTrue(all(not row["adjudicated_decision"] for row in built["gold"]))

            result = run_claim_corpus_benchmark(
                output.parent / "claims_public.csv",
                output.parent / "claims_gold_private.csv",
                ["execution_only", "untyped_presence", "typed_full"],
                output.parent,
                strict=True,
            )
            self.assertFalse(result["failures"])
            typed = [row for row in result["predictions"] if row["variant"] == "typed_full"]
            self.assertTrue(all(row["correct"] == "yes" for row in typed))
            baseline_false_allows = [
                row
                for row in result["predictions"]
                if row["variant"] != "typed_full" and row["false_allow"] == "yes"
            ]
            self.assertTrue(baseline_false_allows)
            self.assertTrue(all(row["monotonic"] == "yes" for row in result["perturbations"]))
            self.assertTrue(
                all(row["provenance_consistent"] == "yes" for row in result["perturbations"])
            )
            summary = read_json(output.parent / "corpus_benchmark_summary.json")
            self.assertEqual(summary["metric_status"], "provisional_against_machine_prelabels")

    def test_corpus_ids_are_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paper, inventory = self._inputs(root)
            first = build_claim_corpus(
                paper,
                inventory,
                root / "evaluation_v2" / "claim_corpus_a" / "claims_raw.csv",
            )
            second = build_claim_corpus(
                paper,
                inventory,
                root / "evaluation_v2" / "claim_corpus_b" / "claims_raw.csv",
            )
            self.assertEqual(
                [row["claim_id"] for row in first["claims"]],
                [row["claim_id"] for row in second["claims"]],
            )
            private = read_csv(
                root / "evaluation_v2" / "claim_corpus_a" / "claims_gold_private.csv"
            )
            self.assertEqual(len(private), 70)


if __name__ == "__main__":
    unittest.main()
