import csv
import json
import tempfile
import unittest
from pathlib import Path

from clothbenchagent.evaluation.fields import SOURCE_PACKAGE_FIELDS
from clothbenchagent.scene_verifier.artifact_holdout_benchmark import (
    run_artifact_holdout_benchmark,
)
from clothbenchagent.utils import write_csv


class ArtifactHoldoutBenchmarkTest(unittest.TestCase):
    def _source(self, root, index):
        package = root / "source_{}".format(index)
        files = {
            "scene_verification/scene_action_score.csv": "check_category,status\nobject_presence,PASS\ncontact_window,PASS\n",
            "scene_verification/scene_action_summary.csv": "scene_action_status\nPASS_SCENE_ACTION\n",
            "paper_tables/table_scene_action_verification.csv": "scene_action_status\nPASS_SCENE_ACTION\n",
            "paper_tables/table_scene_integrity_check.csv": "status\nPASS\n",
            "agent_understanding/case/position_relation_report.csv": "position_relation_status\nPASS\n",
            "agent_understanding/case/wedge_motion_trace.csv": "frame,x\n0,0\n1,1\n",
            "execution_limited/execution_limited_summary.csv": "formal_execution_status,frames_completed,target_frames\ncompleted,2,2\n",
            "normalized_telemetry/telemetry_index.csv": "metric,status\ncontact,PASS\n",
            "artifact_manifest.csv": "relative_path,paper_safe\nscene,true\n",
            "run_cards/run_card_case.json": json.dumps(
                {"combo_id": "primary_medium", "execution_status": "completed"}
            ),
        }
        for relative, content in files.items():
            path = package / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return package

    def _registry(self, root):
        rows = []
        for index in range(3):
            package = self._source(root, index)
            rows.append(
                {
                    "source_run_uid": "run_{}".format(index),
                    "task_id": ["argus_sharp", "cipc_msc", "stiffgipc_dbc"][index],
                    "solver": ["Argus", "C-IPC", "stiffGIPC"][index],
                    "source_package_path": str(package),
                    "source_hash": "hash_{}".format(index),
                    "common_audit_decision": "accepted",
                    "audit_report_path": "audit.md",
                    "selection_basis": "fixture",
                }
            )
        registry = root / "source_packages.csv"
        write_csv(registry, SOURCE_PACKAGE_FIELDS, rows)
        return registry

    def test_24_case_holdout_detects_mutations_and_preserves_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = run_artifact_holdout_benchmark(
                self._registry(root),
                root / "holdout",
                seed=20260727,
                invalid_per_axis=2,
                valid_controls=6,
                strict=True,
            )
            self.assertEqual(len(result["predictions"]), 24)
            self.assertFalse(result["failures"])
            metrics = {(row["metric"], row["audit_axis"]): row for row in result["metrics"]}
            self.assertEqual(metrics[("failure_detection_recall", "ALL")]["value"], "1.000000")
            self.assertEqual(metrics[("valid_control_specificity", "CONTROL")]["value"], "1.000000")
            public = (root / "holdout" / "mutation_manifest_public.csv").read_text(encoding="utf-8")
            self.assertNotIn("expected_label", public)
            self.assertNotIn("mutation_family", public)
            for case in (root / "holdout" / "cases").iterdir():
                self.assertNotIn("fail", case.name.lower())
                self.assertNotIn("valid", case.name.lower())

    def test_seed_makes_case_ids_and_diff_hashes_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = self._registry(root)
            first = run_artifact_holdout_benchmark(registry, root / "first", strict=True)
            second = run_artifact_holdout_benchmark(registry, root / "second", strict=True)
            first_keys = [
                (row["case_id"], row["diff_hash"], row["expected_label"])
                for row in first["predictions"]
            ]
            second_keys = [
                (row["case_id"], row["diff_hash"], row["expected_label"])
                for row in second["predictions"]
            ]
            self.assertEqual(first_keys, second_keys)


if __name__ == "__main__":
    unittest.main()
