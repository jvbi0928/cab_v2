import hashlib
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.evaluation import export_paper_assets
from clothbenchagent.utils import read_csv, write_csv, write_json


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PaperExportTest(unittest.TestCase):
    def _fixture(self, root):
        evaluation = root / "evaluation_v2"
        paper = root / "paper"
        paper.mkdir(parents=True)
        (paper / "cab_kbs_experiments_restructured_draft.tex").write_text(
            "Eligible: TBD-E2-N. Unknown: TBD-EXACT-UNKNOWN.\n",
            encoding="utf-8",
        )
        inventory_fields = [
            "run_uid",
            "method_id",
            "task_id",
            "solver",
            "eligible",
            "exclusion_reason",
            "source_hash",
        ]
        eligible = [
            {
                "run_uid": "run_01",
                "method_id": "ad_hoc",
                "task_id": "cipc_msc",
                "solver": "C-IPC",
                "eligible": "yes",
                "exclusion_reason": "",
                "source_hash": "a" * 64,
            }
        ]
        excluded = [
            {
                "run_uid": "run_02",
                "method_id": "ad_hoc",
                "task_id": "cipc_msc",
                "solver": "C-IPC",
                "eligible": "no",
                "exclusion_reason": "missing_raw_log",
                "source_hash": "b" * 64,
            }
        ]
        write_csv(
            evaluation / "inventory" / "complete_run_inventory.csv",
            inventory_fields,
            eligible + excluded,
        )
        write_csv(
            evaluation / "inventory" / "eligible_run_inventory.csv",
            inventory_fields,
            eligible,
        )
        write_csv(
            evaluation / "inventory" / "excluded_run_inventory.csv",
            inventory_fields,
            excluded,
        )
        endpoint_fields = [
            "method_id",
            "native_scene_condition",
            "eligible_n",
            "exec_x",
            "exec_rate",
            "valid_x",
            "valid_rate",
            "evidence_complete_x",
            "evidence_complete_rate",
            "accepted_x",
            "accepted_rate",
            "false_pass_x",
            "false_pass_rate",
        ]
        endpoint = {
            "method_id": "ad_hoc",
            "native_scene_condition": "all",
            "eligible_n": "1",
            "exec_x": "1",
            "exec_rate": "1.000000",
            "valid_x": "1",
            "valid_rate": "1.000000",
            "evidence_complete_x": "1",
            "evidence_complete_rate": "1.000000",
            "accepted_x": "1",
            "accepted_rate": "1.000000",
            "false_pass_x": "0",
            "false_pass_rate": "0.000000",
        }
        write_csv(
            evaluation / "common_audit" / "endpoint_summary.csv",
            endpoint_fields,
            [endpoint],
        )
        write_csv(
            evaluation / "common_audit" / "audit_rows.csv",
            [
                "run_uid",
                "method_id",
                "task_id",
                "exec",
                "scene_action_valid",
                "accepted",
                "executable_false_pass",
            ],
            [
                {
                    "run_uid": "run_01",
                    "method_id": "ad_hoc",
                    "task_id": "cipc_msc",
                    "exec": "1",
                    "scene_action_valid": "1",
                    "accepted": "1",
                    "executable_false_pass": "0",
                }
            ],
        )
        process_fields = [
            "task_id",
            "native_scene_condition",
            "method_id",
            "n",
            "exec_x",
            "valid_x",
            "accepted_x",
            "attempts_to_first_valid_median_iqr",
            "agent_steps_median_iqr",
            "files_touched_median_iqr",
            "repairs_median_iqr",
            "invalid_intermediates_median_iqr",
        ]
        process = {
            "task_id": "cipc_msc",
            "native_scene_condition": "masked",
            "method_id": "ad_hoc",
            "n": "1",
            "exec_x": "1",
            "valid_x": "1",
            "accepted_x": "1",
            "attempts_to_first_valid_median_iqr": "1 [case-level n=1]",
            "agent_steps_median_iqr": "2 [case-level n=1]",
            "files_touched_median_iqr": "1 [case-level n=1]",
            "repairs_median_iqr": "0 [case-level n=1]",
            "invalid_intermediates_median_iqr": "0 [case-level n=1]",
        }
        write_csv(
            evaluation / "process_metrics" / "masked_exposed_summary.csv",
            process_fields,
            [process],
        )
        write_csv(
            evaluation / "process_metrics" / "stage_funnel.csv",
            [
                "run_uid",
                "method_id",
                "task_id",
                "native_scene_condition",
                "reached_stage",
                "stage_label",
                "construction_progress_score",
                "evidence_path",
            ],
            [
                {
                    "run_uid": "run_01",
                    "method_id": "ad_hoc",
                    "task_id": "cipc_msc",
                    "native_scene_condition": "masked",
                    "reached_stage": "6",
                    "stage_label": "S6 Evidence-complete package accepted",
                    "construction_progress_score": "1.000",
                    "evidence_path": "evidence/run_01.md",
                }
            ],
        )
        write_csv(
            evaluation / "coverage_artifacts.csv",
            ["artifact_id", "solver", "task_id", "status", "source_hash"],
            [
                {
                    "artifact_id": "coverage_01",
                    "solver": "C-IPC",
                    "task_id": "cipc_msc",
                    "status": "verified",
                    "source_hash": "c" * 64,
                }
            ],
        )
        write_csv(
            evaluation / "paper_figures" / "figure_panel_manifest.csv",
            [
                "panel_id",
                "figure_id",
                "designated_run_uid",
                "source_run_uid",
                "source_hash",
                "frame_mesh_hash",
                "status",
            ],
            [
                {
                    "panel_id": "panel_01",
                    "figure_id": "Fig4",
                    "designated_run_uid": "",
                    "source_run_uid": "coverage_01",
                    "source_hash": "d" * 64,
                    "frame_mesh_hash": "e" * 64,
                    "status": "verified",
                }
            ],
        )
        write_csv(
            evaluation / "failure_taxonomy.csv",
            [
                "failure_category",
                "primary_failure_code",
                "artifact_count",
                "source_table",
                "representative_artifact_ids",
                "secondary_failure_codes",
                "paper_safe_interpretation",
            ],
            [
                {
                    "failure_category": "missing evidence",
                    "primary_failure_code": "MISSING_EVIDENCE",
                    "artifact_count": "0",
                    "source_table": "common_audit/audit_rows.csv",
                    "representative_artifact_ids": "",
                    "secondary_failure_codes": "",
                    "paper_safe_interpretation": "taxonomy retained",
                }
            ],
        )
        write_csv(
            evaluation / "verifier_holdout" / "metrics.csv",
            ["metric", "audit_axis", "numerator", "denominator", "value", "notes"],
            [
                {
                    "metric": "failure_detection_recall",
                    "audit_axis": "ALL",
                    "numerator": "1",
                    "denominator": "1",
                    "value": "1.000000",
                    "notes": "fixture",
                }
            ],
        )
        write_csv(
            evaluation / "repair_guard" / "metrics.csv",
            ["metric", "numerator", "denominator", "value", "notes"],
            [
                {
                    "metric": "repair_admission_rate",
                    "numerator": "1",
                    "denominator": "1",
                    "value": "1.000000",
                    "notes": "fixture",
                }
            ],
        )
        write_csv(
            evaluation / "claim_corpus" / "variant_metrics.csv",
            [
                "variant",
                "metric",
                "claim_type",
                "numerator",
                "denominator",
                "value",
                "notes",
            ],
            [
                {
                    "variant": "typed_full",
                    "metric": "macro_f1",
                    "claim_type": "ALL",
                    "numerator": "1",
                    "denominator": "1",
                    "value": "1.000000",
                    "notes": "machine prelabel",
                }
            ],
        )
        write_csv(
            evaluation / "claim_corpus" / "claims_gold_private.csv",
            [
                "claim_id",
                "claim_type",
                "run_uid",
                "evidence_ids",
                "source_path",
                "gold_decision",
                "adjudicated_decision",
            ],
            [
                {
                    "claim_id": "claim_01",
                    "claim_type": "execution",
                    "run_uid": "run_01",
                    "evidence_ids": "evidence_01",
                    "source_path": "paper.tex",
                    "gold_decision": "SUPPORT",
                    "adjudicated_decision": "",
                }
            ],
        )
        write_json(
            evaluation / "claim_corpus" / "corpus_benchmark_summary.json",
            {"metric_status": "provisional_against_machine_prelabels"},
        )
        write_csv(
            evaluation / "human_audit" / "human_agreement_metrics.csv",
            ["metric", "numerator", "denominator", "value", "status", "notes"],
            [
                {
                    "metric": "artifact_raw_agreement",
                    "numerator": "0",
                    "denominator": "0",
                    "value": "NA",
                    "status": "pending",
                    "notes": "human labels pending",
                }
            ],
        )
        write_json(
            evaluation / "human_audit" / "human_audit_summary.json",
            {"status": "pending_human_labels"},
        )
        return evaluation, paper

    def test_deterministic_export_and_checksum_stability(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evaluation, paper = self._fixture(root)
            output = evaluation / "paper_tables"
            first = export_paper_assets(
                evaluation, paper, output, refresh_provenance=False
            )
            expected = [
                output / "table_E1_coverage.csv",
                output / "table_E2_end_to_end.csv",
                output / "table_E3_process_effort.csv",
                output / "table_E4_verifier_repair.csv",
                output / "table_E5_claim_gate.csv",
                output / "table_E6_failure_taxonomy.csv",
                evaluation / "paper_figures" / "fig_process_funnel.svg",
                evaluation / "paper_figures" / "fig_process_funnel.pdf",
            ]
            before = {str(path): _hash(path) for path in expected}
            second = export_paper_assets(
                evaluation, paper, output, refresh_provenance=False
            )
            after = {str(path): _hash(path) for path in expected}
            self.assertEqual(before, after)
            self.assertEqual(first["output"], second["output"])
            mapping = {
                row["tbd_id"]: row
                for row in read_csv(output / "tbd_value_map.csv")
            }
            self.assertEqual(mapping["TBD-E2-N"]["value"], "1")
            self.assertEqual(
                mapping["TBD-EXACT-UNKNOWN"]["status"],
                "unresolved_no_exact_mapping",
            )
            self.assertEqual(
                read_csv(output / "table_E5_claim_gate.csv")[0]["metric_status"],
                "provisional_against_machine_prelabels",
            )


if __name__ == "__main__":
    unittest.main()
