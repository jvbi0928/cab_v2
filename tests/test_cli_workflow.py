import os
import csv
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


def read_header(path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return next(csv.reader(f))


class CliWorkflowTest(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT)
        result = subprocess.run(
            [sys.executable, "-m", "clothbenchagent"] + list(args),
            cwd=str(cwd or REPO_ROOT),
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(
            result.returncode,
            0,
            "command failed: {}\nstdout:\n{}\nstderr:\n{}".format(" ".join(args), result.stdout, result.stderr),
        )
        return result

    def test_minimal_workspace_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            artifact_pack = tmp_path / "artifact_pack"
            shutil.copytree(REPO_ROOT / "examples" / "minimal_workspace", workspace)

            self.run_cli("validate", str(workspace), "--schema")
            self.run_cli("instrument", str(workspace), "--case", "demo_drag_case")
            self.run_cli("review-status", str(workspace))
            self.run_cli("figure-index", str(workspace))
            self.run_cli("audit", str(workspace))
            self.run_cli("build", str(workspace), str(artifact_pack))
            quality = self.run_cli("quality-check", str(artifact_pack))

            self.assertIn("FAIL: 0", quality.stdout)
            self.assertTrue((artifact_pack / "artifact_manifest.csv").exists())
            self.assertTrue((artifact_pack / "artifact_manifest_v6.csv").exists())
            self.assertTrue((artifact_pack / "paper_tables" / "table_quality_check_findings.csv").exists())
            self.assertTrue((artifact_pack / "paper_tables" / "table_visual_evidence_index.csv").exists())
            self.assertTrue((artifact_pack / "paper_tables" / "table_author_review_matrix.csv").exists())
            self.assertTrue((artifact_pack / "capability_discovery" / "solver_capability_matrix.csv").exists())
            self.assertTrue((artifact_pack / "scene_mapping" / "scene_mapping_confidence.csv").exists())
            self.assertTrue((artifact_pack / "preflight" / "preflight_check_report.md").exists())
            self.assertTrue((artifact_pack / "execution_provenance" / "run_manifest.csv").exists())
            self.assertTrue((artifact_pack / "claim_gate" / "claim_gate_report.md").exists())
            self.assertTrue((artifact_pack / "paper_tables" / "table_claim_gate_summary.csv").exists())
            self.assertTrue((artifact_pack / "public_release" / "README_reproducibility.md").exists())
            self.assertTrue((artifact_pack / "public_release" / "manifest_public.csv").exists())
            self.assertTrue((artifact_pack / "public_release" / "scene_mapping" / "scene_mapping_confidence.csv").exists())
            self.assertTrue((artifact_pack / "public_release" / "claim_gate" / "claim_gate_summary.csv").exists())
            self.assertTrue(
                (artifact_pack / "public_release" / "normalized_telemetry" / "demo_drag_case_normalized_sample.csv").exists()
            )
            self.assertTrue((workspace / "audit_reports" / "semantic_audit_report.md").exists())
            self.assertTrue((workspace / "paper_tables" / "table_schema_validation_results.csv").exists())
            self.assertTrue((workspace / "paper_tables" / "table_semantic_audit_findings.csv").exists())
            self.assertTrue((workspace / "paper_tables" / "table_author_review_matrix.csv").exists())
            self.assertTrue((workspace / "human_review" / "author_review_matrix_template.csv").exists())
            self.assertTrue((workspace / "human_review" / "author_confirmation_template.md").exists())
            self.assertEqual(
                read_header(workspace / "paper_tables" / "table_semantic_audit_findings.csv"),
                [
                    "finding_id",
                    "severity",
                    "location",
                    "risk_type",
                    "detected_text_or_condition",
                    "recommended_action",
                    "blocks_submission",
                ],
            )
            self.assertTrue((workspace / "paper_tables" / "table_instrumentation_patch_summary.csv").exists())
            self.assertTrue((workspace / "cases" / "demo_drag_case" / "instrumentation_plan.md").exists())
            self.assertTrue((workspace / "cases" / "demo_drag_case" / "telemetry_gap_report.csv").exists())
            self.assertTrue(
                (workspace / "cases" / "demo_drag_case" / "instrumentation" / "telemetry_gap_report.csv").exists()
            )
            self.assertEqual(
                read_header(artifact_pack / "paper_tables" / "table_construction_mode_comparison.csv"),
                [
                    "construction_setting",
                    "repository_inspection",
                    "telemetry_instrumentation",
                    "schema_enforcement",
                    "metric_safety_audit",
                    "claim_boundary_audit",
                    "traceable_artifact_store",
                    "human_review_package",
                    "main_limitation",
                ],
            )

    def test_scaffolded_workspace_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "new_workspace"

            self.run_cli("init-workspace", str(workspace), "--project-name", "Regression Workspace")
            self.run_cli(
                "add-case",
                str(workspace),
                "new drag case",
                "--display",
                "New Drag Case",
                "--solver",
                "Example Solver",
            )
            result = self.run_cli("validate", str(workspace), "--schema")

            self.assertIn("Workspace is valid.", result.stdout)
            self.assertTrue((workspace / "paper_tables").is_dir())
            self.assertTrue((workspace / "human_review").is_dir())
            self.assertTrue((workspace / "figures_source").is_dir())
            self.assertTrue((workspace / "normalized_telemetry").is_dir())

    def test_agent_run_bundle_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            solver_repo = tmp_path / "solver_repo"
            scene = tmp_path / "canonical_scene.yaml"
            solver_repo.mkdir()
            (solver_repo / "README.md").write_text("Build and run instructions.\n", encoding="utf-8")
            scene.write_text("case_name: demo_drag_case\n", encoding="utf-8")
            shutil.copytree(REPO_ROOT / "examples" / "minimal_workspace", workspace)

            result = self.run_cli(
                "agent-run",
                str(workspace),
                "--case",
                "demo_drag_case",
                "--solver-repo",
                str(solver_repo),
                "--canonical-scene",
                str(scene),
                "--mode",
                "execute",
                "--agent-backend",
                "codex",
                "--run-label",
                "ci_agent_run",
            )

            run_dir = workspace / "agent_runs" / "ci_agent_run"
            self.assertIn("Agent run task bundle created", result.stdout)
            self.assertTrue((run_dir / "agent_task_spec.yaml").exists())
            self.assertTrue((run_dir / "agent_prompt.md").exists())
            self.assertTrue((run_dir / "command_manifest.json").exists())
            self.assertTrue((run_dir / "expected_artifacts.csv").exists())
            self.assertTrue((run_dir / "run_status.json").exists())
            self.assertTrue((workspace / "cases" / "demo_drag_case" / "agent_run_request.json").exists())
            self.assertIn(
                "The Agent orchestrates solver execution",
                (run_dir / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "agent_progress.csv",
                (run_dir / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertEqual(
                read_header(run_dir / "expected_artifacts.csv"),
                [
                    "phase",
                    "artifact",
                    "required",
                    "expected_location",
                    "notes",
                ],
            )

    def test_run_case_prepares_builtin_case_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            solver_repo = tmp_path / "new_solver"
            run_root = tmp_path / "cab_runs"
            solver_repo.mkdir()
            (solver_repo / "README.md").write_text("Use the project runner.\n", encoding="utf-8")

            result = self.run_cli(
                "run-case",
                "--solver-repo",
                str(solver_repo),
                "--solver-name",
                "C-IPC",
                "--case",
                "sharp_edge_drag",
                "--mode",
                "plan",
                "--agent-backend",
                "codex",
                "--run-root",
                str(run_root),
                "--run-label",
                "sharp_edge_smoke",
                "--frames",
                "300",
            )

            run_dir = run_root / "sharp_edge_smoke"
            workspace = run_dir / "workspace"
            agent_run = workspace / "agent_runs" / "agent_sharp_edge_drag"
            self.assertIn("Prepared ClothBenchAgent run-case directory", result.stdout)
            self.assertTrue((run_dir / "canonical_scene_spec.yaml").exists())
            self.assertTrue((run_dir / "contracts" / "task_contract.yaml").exists())
            self.assertTrue((run_dir / "contracts" / "contract_validation_report.json").exists())
            self.assertTrue((run_dir / "contracts" / "contract_validation_report.md").exists())
            self.assertTrue((run_dir / "run_case_manifest.json").exists())
            self.assertTrue((run_dir / "asset_manifest.yaml").exists())
            self.assertTrue((run_dir / "canonical_asset_inventory.csv").exists())
            self.assertTrue((run_dir / "asset_format_candidates.csv").exists())
            self.assertTrue((run_dir / "asset_selection_policy.md").exists())
            self.assertTrue((run_dir / "asset_orientation_policy.md").exists())
            self.assertTrue((run_dir / "asset_orientation_report_template.csv").exists())
            self.assertTrue((run_dir / "asset_conversion_provenance_template.csv").exists())
            self.assertTrue((run_dir / "scripts" / "asset_orientation_tools.py").exists())
            self.assertTrue((run_dir / "asset_binding_summary.csv").exists())
            self.assertTrue((run_dir / "experiment_plan_summary.csv").exists())
            self.assertTrue((run_dir / "run_progress.csv").exists())
            self.assertTrue((run_dir / "finalize_after_agent.sh").exists())
            self.assertIn(
                "capability-graph build",
                (run_dir / "finalize_after_agent.sh").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "capability-graph check-adapter",
                (run_dir / "finalize_after_agent.sh").read_text(encoding="utf-8"),
            )
            self.assertTrue((workspace / "project.json").exists())
            self.assertTrue((workspace / "cases" / "sharp_edge_drag" / "case.json").exists())
            self.assertTrue((workspace / "asset_library" / "asset_manifest.yaml").exists())
            self.assertTrue((workspace / "canonical_asset_inventory.csv").exists())
            self.assertTrue((workspace / "asset_format_candidates.csv").exists())
            self.assertTrue((workspace / "asset_selection_policy.md").exists())
            self.assertTrue((workspace / "asset_orientation_policy.md").exists())
            self.assertTrue((workspace / "scripts" / "asset_orientation_tools.py").exists())
            self.assertTrue((workspace / "asset_binding_summary.csv").exists())
            self.assertTrue((workspace / "experiment_plan_summary.csv").exists())
            self.assertTrue((agent_run / "agent_prompt.md").exists())
            self.assertTrue((agent_run / "task_contract.yaml").exists())
            self.assertTrue((agent_run / "contract_validation_report.json").exists())
            self.assertTrue((agent_run / "command_manifest.json").exists())
            self.assertIn(
                "sharp_edge_drag",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "frame_count: 300",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Solver repository",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Machine-Verifiable Task Contract",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "contract_conflict_report.md",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Asset binding summary",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Asset format candidates",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Asset orientation policy",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "face winding",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "asset_orientation_report.csv",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Canonical asset inventory",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "prefer available canonical shared assets",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "official same-format asset",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "agent_progress.csv",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Execute every row in the experiment plan",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "frame=<current_frame> total_frames=<target_frames>",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "baseline_scene_adapter.json",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "only modify declared variables",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "initial normal gap",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "projected center",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "scene_adapter_invariant_policy",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "controlled_parameter_diff_report.csv",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "position_relation_contract",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "cloth_settles_on_moving_clean_wedge",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "no contact evidence in the expected contact window is a blocking scene failure",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "position_relation_report.csv",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "Object existence alone is not a pass",
                (agent_run / "agent_prompt.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "sphere_proxy",
                (run_dir / "asset_format_candidates.csv").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "official asset",
                (run_dir / "asset_selection_policy.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "flipping OBJ face winding",
                (run_dir / "asset_selection_policy.md").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "square_cloth_medium",
                (run_dir / "asset_binding_summary.csv").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "sharp_primary_medium",
                (run_dir / "experiment_plan_summary.csv").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "yes for formal run",
                (run_dir / "experiment_plan_summary.csv").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "agent_execution,pending",
                (run_dir / "run_progress.csv").read_text(encoding="utf-8"),
            )
            case_meta = json.loads((workspace / "cases" / "sharp_edge_drag" / "case.json").read_text(encoding="utf-8"))
            manifest = json.loads((run_dir / "run_case_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["contract_validation_status"], "PASS")
            self.assertEqual(manifest["capability_graph_expected"], "yes")
            self.assertEqual(manifest["capability_graph_status"], "pending_agent_execution")
            self.assertTrue(case_meta.get("human_review_matrix"))
            self.assertEqual(case_meta["contract_validation_status"], "PASS")
            self.assertEqual(case_meta["human_review_matrix"][0]["final_status"], "requires final author confirmation")
            self.assertIn("metric_interpretation", case_meta["human_review_matrix"][0])
            self.assertEqual(
                case_meta["canonical_scene_spec"]["scene_adapter_invariant_policy"][
                    "controlled_parameter_policy"
                ]["only_declared_variables_may_change_between_combos"],
                "yes",
            )
            self.assertEqual(
                case_meta["canonical_scene_spec"]["position_relation_contract"]["anchor_pairs"][0]["pair_id"],
                "cloth_settles_on_moving_clean_wedge",
            )

    def test_run_case_prepares_generic_gpu_contact_group_for_stiffgipc(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            solver_repo = tmp_path / "stiffgipc"
            run_root = tmp_path / "cab_runs"
            solver_repo.mkdir()
            (solver_repo / "README.md").write_text("Use the GPU benchmark runner.\n", encoding="utf-8")

            self.run_cli(
                "run-case",
                "--solver-repo",
                str(solver_repo),
                "--solver-name",
                "stiffGIPC",
                "--case",
                "gpu_contact_scalability",
                "--mode",
                "plan",
                "--agent-backend",
                "codex",
                "--run-root",
                str(run_root),
                "--run-label",
                "stiff_gpu_smoke",
            )

            run_dir = run_root / "stiff_gpu_smoke"
            workspace = run_dir / "workspace"
            manifest = json.loads((run_dir / "run_case_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["default_frame_count"], 140)
            self.assertEqual(manifest["effective_frame_count"], 140)
            self.assertIn("scene-spec-v0.5", (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"))
            self.assertIn("cloth_cube_pile_dense_contact", (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"))
            self.assertIn("gpu_trackC_square41", (run_dir / "experiment_plan_summary.csv").read_text(encoding="utf-8"))
            self.assertIn("gpu_trackC_square57", (run_dir / "experiment_plan_summary.csv").read_text(encoding="utf-8"))
            self.assertIn("gpu_trackC_square81", (run_dir / "experiment_plan_summary.csv").read_text(encoding="utf-8"))
            self.assertIn("square57_v3249", (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"))
            case_meta = json.loads(
                (workspace / "cases" / "gpu_contact_scalability" / "case.json").read_text(encoding="utf-8")
            )
            self.assertEqual(case_meta["scene_spec_version"], "scene-spec-v0.5")
            self.assertIn("summary_p95_step_time_ms", case_meta["required_telemetry"])
            self.assertIn("source-supported synthesized Track C adapter", case_meta["notes"])

    def test_run_case_prepares_multilayer_three_5layer_combos_with_sphere_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            solver_repo = tmp_path / "cipc_like_solver"
            shell_input = solver_repo / "Projects" / "FEMShell" / "input"
            fem_input = solver_repo / "Projects" / "FEM" / "input"
            run_root = tmp_path / "cab_runs"
            shell_input.mkdir(parents=True)
            fem_input.mkdir(parents=True)
            for name in ["square21.obj", "square29.obj", "square41.obj", "clean_wedge.obj", "sphere1K_0.3.obj"]:
                (shell_input / name).write_text("# {}\n".format(name), encoding="utf-8")
            (fem_input / "sphere1K.vtk").write_text("# vtk sphere\n", encoding="utf-8")
            (solver_repo / "README.md").write_text("Use the project runner.\n", encoding="utf-8")

            self.run_cli(
                "run-case",
                "--solver-repo",
                str(solver_repo),
                "--solver-name",
                "C-IPC",
                "--case",
                "multilayer_sphere_contact",
                "--mode",
                "plan",
                "--agent-backend",
                "codex",
                "--run-root",
                str(run_root),
                "--run-label",
                "multilayer_asset_smoke",
            )

            run_dir = run_root / "multilayer_asset_smoke"
            plan_text = (run_dir / "experiment_plan_summary.csv").read_text(encoding="utf-8")
            self.assertIn("multilayer_quick_mild", plan_text)
            self.assertIn("multilayer_primary_5layers", plan_text)
            self.assertIn("multilayer_enhanced_hard", plan_text)
            self.assertNotIn("multilayer_boundary_10layers", plan_text)
            self.assertTrue((run_dir / "canonical_assets" / "sphere1K.vtk").exists())
            self.assertTrue((run_dir / "canonical_assets" / "sphere1K_0.3.obj").exists())
            inventory = (run_dir / "canonical_asset_inventory.csv").read_text(encoding="utf-8")
            self.assertIn("sphere_proxy", inventory)
            self.assertIn("sphere1K.vtk", inventory)
            self.assertIn("sphere1K_0.3.obj", inventory)
            scene_text = (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8")
            self.assertIn("formal_combo_timeout_seconds: 7200", scene_text)
            manifest = json.loads((run_dir / "run_case_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["formal_combo_timeout_seconds"], 7200)
            prompt_text = (
                run_dir
                / "workspace"
                / "agent_runs"
                / "agent_multilayer_sphere_contact"
                / "agent_prompt.md"
            ).read_text(encoding="utf-8")
            self.assertIn("formal_combo_timeout_seconds: 7200", prompt_text)

    def test_run_case_allows_human_solver_timeout_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            solver_repo = tmp_path / "cipc_like_solver"
            run_root = tmp_path / "cab_runs"
            solver_repo.mkdir()
            (solver_repo / "README.md").write_text("Use the project runner.\n", encoding="utf-8")

            self.run_cli(
                "run-case",
                "--solver-repo",
                str(solver_repo),
                "--solver-name",
                "C-IPC",
                "--case",
                "multilayer_sphere_contact",
                "--mode",
                "plan",
                "--agent-backend",
                "codex",
                "--run-root",
                str(run_root),
                "--run-label",
                "timeout_override_smoke",
                "--solver-timeout",
                "10800",
            )

            run_dir = run_root / "timeout_override_smoke"
            scene_text = (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8")
            self.assertIn("formal_combo_timeout_seconds: 10800", scene_text)
            self.assertIn("timeout_source: human_cli_parameter", scene_text)
            manifest = json.loads((run_dir / "run_case_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["formal_combo_timeout_seconds"], 10800)
            self.assertEqual(manifest["solver_timeout_source"], "human_cli_parameter")

    def test_run_case_uses_bundled_assets_without_external_asset_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            solver_repo = tmp_path / "empty_solver"
            run_root = tmp_path / "cab_runs"
            solver_repo.mkdir()
            (solver_repo / "README.md").write_text("No assets here.\n", encoding="utf-8")

            self.run_cli(
                "run-case",
                "--solver-repo",
                str(solver_repo),
                "--solver-name",
                "NewSolver",
                "--case",
                "multilayer_sphere_contact",
                "--mode",
                "plan",
                "--agent-backend",
                "codex",
                "--run-root",
                str(run_root),
                "--run-label",
                "bundled_asset_smoke",
            )

            run_dir = run_root / "bundled_asset_smoke"
            for name in ["square21.obj", "square29.obj", "square41.obj", "clean_wedge.obj", "sphere1K.vtk", "sphere1K_0.3.obj"]:
                self.assertTrue((run_dir / "canonical_assets" / name).exists(), name)
            inventory = (run_dir / "canonical_asset_inventory.csv").read_text(encoding="utf-8")
            self.assertIn("canonical_assets/sphere1K.vtk", inventory)
            self.assertIn("available", inventory)

    def test_asset_orientation_tool_repairs_opposite_obj_face_winding(self):
        from clothbenchagent.asset_orientation import build_report_row, orientation_relation

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reference = tmp_path / "reference.obj"
            candidate = tmp_path / "candidate_opposite.obj"
            fixed = tmp_path / "candidate_fixed.obj"
            reference.write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                encoding="utf-8",
            )
            candidate.write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 3 2\n",
                encoding="utf-8",
            )

            before = orientation_relation(reference, candidate)
            self.assertEqual(before["orientation_status"], "opposite")

            row = build_report_row(
                "square_cloth_low",
                "cloth",
                reference,
                candidate,
                fixed_asset=fixed,
            )

            after = orientation_relation(reference, fixed)
            self.assertEqual(row["face_winding_flipped"], "yes")
            self.assertEqual(row["physical_logic_modified"], "no")
            self.assertEqual(after["orientation_status"], "aligned")

    def test_asset_orientation_tool_checks_wedge_tip_up_semantics(self):
        from clothbenchagent.asset_orientation import build_report_row, functional_orientation_status

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wedge_tip_up = tmp_path / "clean_wedge_tip_up.obj"
            wedge_tip_down = tmp_path / "clean_wedge_tip_down.obj"
            wedge_tip_up.write_text(
                "v -0.5 1 -0.4\n"
                "v 0.5 1 -0.4\n"
                "v 0 1 0\n"
                "v -0.5 -1 -0.4\n"
                "v 0.5 -1 -0.4\n"
                "v 0 -1 0\n"
                "f 1 3 2\n"
                "f 4 5 6\n"
                "f 1 2 5\n"
                "f 1 5 4\n"
                "f 2 3 6\n"
                "f 2 6 5\n"
                "f 1 4 6\n"
                "f 1 6 3\n",
                encoding="utf-8",
            )
            wedge_tip_down.write_text(
                wedge_tip_up.read_text(encoding="utf-8").replace(" -0.4", " 0.4").replace(" 0\n", " 0\n"),
                encoding="utf-8",
            )

            up_status = functional_orientation_status(wedge_tip_up, role="clean_wedge sharp_edge_obstacle")
            self.assertEqual(up_status["status"], "wedge_tip_up")

            down_status = functional_orientation_status(wedge_tip_down, role="clean_wedge sharp_edge_obstacle")
            self.assertEqual(down_status["status"], "wedge_tip_down")

            row = build_report_row(
                "clean_wedge",
                "sharp_edge_obstacle",
                wedge_tip_down,
                wedge_tip_down,
            )
            self.assertEqual(row["contact_surface_status_before"], "wedge_tip_down")
            self.assertEqual(row["requires_author_verification"], "yes")

    def test_agent_progress_monitor_groups_combo_sections_with_inline_updates(self):
        from clothbenchagent.run_case import _monitor_agent_progress

        with tempfile.TemporaryDirectory() as tmp:
            progress = Path(tmp) / "agent_progress.csv"
            progress.write_text(
                "timestamp,solver,case,combo,stage,status,message\n"
                "2026-06-16T10:00:00,Argus,sharp_edge_drag,sharp_quick_low,execution,running,frame=0 total_frames=300\n"
                "2026-06-16T10:00:01,Argus,sharp_edge_drag,sharp_quick_low,execution,running,frame=30 total_frames=300\n"
                "2026-06-16T10:00:02,Argus,sharp_edge_drag,sharp_quick_low,execution,timeout,frame=31 total_frames=300 timeout\n"
                "2026-06-16T10:00:03,Argus,sharp_edge_drag,sharp_primary_medium,execution,running,frame=0 total_frames=300\n"
                "2026-06-16T10:00:04,Argus,sharp_edge_drag,sharp_primary_medium,execution,timeout,frame=16 total_frames=300 timeout\n",
                encoding="utf-8",
            )
            stop_event = threading.Event()
            stop_event.set()
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                _monitor_agent_progress(progress, 300, stop_event)

            text = stdout.getvalue()
            self.assertIn("Experiment combo: Argus:sharp_edge_drag:sharp_quick_low", text)
            self.assertIn("Experiment combo: Argus:sharp_edge_drag:sharp_primary_medium", text)
            self.assertIn("timeout", text)
            self.assertIn("\r  progress execution - running", text)

    def test_scene_integrity_discovers_nested_combo_output_dirs(self):
        from clothbenchagent.scene_integrity import _output_dirs

        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = Path(tmp) / "agent_case"
            combo_dir = agent_dir / "outputs" / "formal" / "creep_primary_medium_mu0.36"
            combo_dir.mkdir(parents=True)
            (combo_dir / "conf.json").write_text('{"frame_time": 0.016}\n', encoding="utf-8")
            (combo_dir / "000000_00.obj").write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                encoding="utf-8",
            )

            dirs = _output_dirs(agent_dir)
            self.assertIn(combo_dir, dirs)
            self.assertNotIn(agent_dir / "outputs" / "formal", dirs)

    def test_scene_integrity_discovers_stiffgipc_formal_surface_layout(self):
        from clothbenchagent.scene_integrity import _frame_files, _output_dirs

        with tempfile.TemporaryDirectory() as tmp:
            agent_dir = Path(tmp) / "agent_gpu_contact_scalability"
            surface_dir = agent_dir / "formal" / "gpu_trackC_square57" / "saveSurface"
            surface_dir.mkdir(parents=True)
            (surface_dir / "surface_initial_00000.obj").write_text("v 0 0 0\n", encoding="utf-8")
            (surface_dir / "surface_00001.obj").write_text("v 0 0 0\n", encoding="utf-8")
            (surface_dir / "surface_00140.obj").write_text("v 0 -1 0\n", encoding="utf-8")

            dirs = _output_dirs(agent_dir)
            frames = _frame_files(surface_dir)

            self.assertEqual(dirs, [surface_dir])
            self.assertEqual([index for index, _ in frames], [1, 140])

    def test_scene_integrity_supports_cipc_native_output_layout(self):
        from clothbenchagent.scene_integrity import build_scene_integrity_report

        def shell_frame():
            base = [
                "v -0.5 0 -0.5", "v 0.5 0 -0.5",
                "v 0.5 0 0.5", "v -0.5 0 0.5",
            ]
            stack = []
            for y in [0.1, 0.2, 0.3, 0.4, 0.5]:
                stack.extend([
                    "v -0.7 {} -0.7".format(y), "v 0.7 {} -0.7".format(y),
                    "v 0.7 {} 0.7".format(y), "v -0.7 {} 0.7".format(y),
                ])
            return "\n".join(base + stack) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            case_dir = workspace / "cases" / "multilayer_sphere_contact"
            agent_dir = workspace / "agent_runs" / "agent_multilayer_sphere_contact"
            out_dir = agent_dir / "output" / "multilayer_runner" / "multilayer_primary_5layers_formal_140_1.75"
            case_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
            (case_dir / "case.json").write_text(
                json.dumps({"case_name": "Multilayer Sphere Contact", "solver": "C-IPC"}) + "\n",
                encoding="utf-8",
            )
            config = {
                "combo_id": "multilayer_primary_5layers",
                "phase": "formal",
                "frame_count": 140,
                "dt": 0.02,
                "friction": 0.1,
                "withCollision": True,
                "free_layer_heights_y": [0.1, 0.2, 0.3, 0.4, 0.5],
                "layer_rotation_schedule": [15, 30, 45, 60, 75],
                "base_component_vertex_range": [0, 4],
                "base_constrained_vertex_count": 4,
            }
            (out_dir / "run_configuration.json").write_text(json.dumps(config) + "\n", encoding="utf-8")
            (out_dir / "shell0.obj").write_text(shell_frame(), encoding="utf-8")
            (out_dir / "shell140.obj").write_text(shell_frame(), encoding="utf-8")
            (out_dir / "sphere_pose_per_frame.csv").write_text(
                "combo_id,frame,sphere_center_x,sphere_center_y,sphere_center_z\n"
                "multilayer_primary_5layers,0,0,1.75,0\n"
                "multilayer_primary_5layers,140,0,0.4,0\n",
                encoding="utf-8",
            )
            (out_dir / "contact_proxy_trace.csv").write_text(
                "combo_id,frame,contact_proxy_count\n"
                "multilayer_primary_5layers,0,0\n"
                "multilayer_primary_5layers,140,12\n",
                encoding="utf-8",
            )

            rows = build_scene_integrity_report(workspace)

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["combo_id"], "multilayer_primary_5layers")
            self.assertEqual(rows[0]["scene_integrity_status"], "PASS_WITH_AUTHOR_REVIEW")
            self.assertEqual(rows[0]["execution_completed"], "yes")
            self.assertEqual(rows[0]["max_contact_proxy"], "12")

    def test_scene_integrity_marks_sharp_timeout_as_execution_limited_not_action_failure(self):
        from clothbenchagent.scene_integrity import build_scene_integrity_report

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            case_dir = workspace / "cases" / "sharp_edge_drag"
            agent_dir = workspace / "agent_runs" / "agent_sharp_edge_drag"
            out_dir = agent_dir / "outputs" / "sharp_quick_low" / "formal"
            case_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
            (workspace / "paper_tables").mkdir(parents=True)
            (case_dir / "case.json").write_text(
                json.dumps({"case_name": "Sharp-Edge Drag", "solver": "Argus"}) + "\n",
                encoding="utf-8",
            )
            (out_dir / "000000_00.obj").write_text(
                "v 0 0 1\nv 1 0 1\nv 0 1 1\nf 1 2 3\n",
                encoding="utf-8",
            )
            (out_dir / "000008_00.obj").write_text(
                "v 0 0 0.9\nv 1 0 0.9\nv 0 1 0.9\nf 1 2 3\n",
                encoding="utf-8",
            )
            (out_dir / "obs_00.obj").write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                encoding="utf-8",
            )
            (out_dir / "conf.json").write_text(
                json.dumps(
                    {
                        "frame_time": 0.03,
                        "end_frame": 300,
                        "friction": 0.4,
                        "obs_friction": 0.4,
                        "obstacles": [{"mesh": "clean_wedge.obj"}],
                        "magic": {"collision_stiffness": 1000000, "friction_coeff": 0.4},
                        "motions": [
                            [
                                {"time": 0.0, "transform": {"translate": [0, 0, 0]}},
                                {"time": 6.2, "transform": {"translate": [0.6, 0, 0]}},
                            ]
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            (agent_dir / "execution_limited_summary.csv").write_text(
                "combo_id,execution_limited_status,reason,probe_status,repair_attempt_count,formal_execution_allowed,formal_execution_status,timeout_seconds_or_unavailable,frames_completed,target_frames,normalized_telemetry_row_written,paper_use_level,recommended_final_status,human_review_required,notes\n"
                "sharp_quick_low,timeout,solver timeout,PASS,0,yes,timeout,120,8,300,yes,execution-limited evidence only,not used in main text,yes,timeout before drag phase\n",
                encoding="utf-8",
            )

            rows = build_scene_integrity_report(workspace)

            self.assertEqual(rows[0]["combo_id"], "sharp_quick_low")
            self.assertEqual(rows[0]["scene_integrity_status"], "EXECUTION_LIMITED_TIMEOUT")
            self.assertEqual(rows[0]["scene_action_status"], "ACTION_EVIDENCE_LIMITED_BY_TIMEOUT")

    def test_scene_integrity_requires_multilayer_rotation_and_visible_sphere_motion(self):
        from clothbenchagent.scene_integrity import build_scene_integrity_report

        def stack_vertices(half_extent=0.7):
            lines = []
            for z in [0.1, 0.2, 0.3, 0.4, 0.5]:
                for x in [-half_extent, 0.0, half_extent]:
                    for y in [-half_extent, 0.0, half_extent]:
                        lines.append("v {} {} {}".format(x, y, z))
            return "\n".join(lines) + "\n"

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            case_dir = workspace / "cases" / "multilayer_sphere_contact"
            agent_dir = workspace / "agent_runs" / "agent_multilayer_sphere_contact"
            out_dir = agent_dir / "outputs" / "multilayer_primary_5layers" / "formal"
            case_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
            (workspace / "paper_tables").mkdir(parents=True)
            (case_dir / "case.json").write_text(
                json.dumps({"case_name": "Multilayer Sphere Contact", "solver": "Argus"}) + "\n",
                encoding="utf-8",
            )
            (out_dir / "000000_00.obj").write_text(stack_vertices(), encoding="utf-8")
            (out_dir / "000030_00.obj").write_text(stack_vertices(), encoding="utf-8")
            (out_dir / "obs_00.obj").write_text(
                "v -0.5 -0.5 0\nv 0.5 -0.5 0\nv 0.5 0.5 0\nv -0.5 0.5 0\nf 1 2 3 4\n",
                encoding="utf-8",
            )
            (out_dir / "log.txt").write_text("0 0 10 20 30 40\n", encoding="utf-8")
            base_config = {
                "frame_time": 0.02,
                "end_frame": 30,
                "layer_count": 5,
                "friction": 0.1,
                "obs_friction": 0.1,
                "obstacles": [{"mesh": "support.obj"}, {"mesh": "sphere.obj", "motion": 0}],
                "magic": {"collision_stiffness": 1000000, "self_contact": True, "friction_coeff": 0.1},
                "motions": [
                    [
                        {"time": 0.0, "transform": {"translate": [0, 0, 1.5]}},
                        {"time": 0.5, "transform": {"translate": [0, 0, 0.5]}},
                    ]
                ],
            }
            (out_dir / "conf.json").write_text(json.dumps(base_config) + "\n", encoding="utf-8")

            rows = build_scene_integrity_report(workspace)

            self.assertEqual(rows[0]["scene_integrity_status"], "FAIL_SCENE_INTEGRITY")
            self.assertIn("layer-rotation", rows[0]["notes"])
            self.assertIn("sphere", rows[0]["notes"])

            base_config["layer_rotation_degrees"] = [15, 30, 45, 60, 75]
            (out_dir / "conf.json").write_text(json.dumps(base_config) + "\n", encoding="utf-8")
            (out_dir / "sphere_pose_per_frame.csv").write_text(
                "frame,x,y,z\n0,0,0,1.5\n30,0,0,0.5\n",
                encoding="utf-8",
            )

            rows = build_scene_integrity_report(workspace)

            self.assertEqual(rows[0]["scene_integrity_status"], "PASS_WITH_AUTHOR_REVIEW")
            self.assertIn("configured_layer_rotations", rows[0]["layer_count_evidence"])
            self.assertIn("sphere_pose_per_frame.csv", rows[0]["sphere_motion_evidence"])

            (out_dir / "obs_00.obj").write_text(
                "v -0.2 -0.2 0\nv 0.2 -0.2 0\nv 0.2 0.2 0\nv -0.2 0.2 0\nf 1 2 3 4\n",
                encoding="utf-8",
            )

            rows = build_scene_integrity_report(workspace)

            self.assertEqual(rows[0]["scene_integrity_status"], "FAIL_SCENE_INTEGRITY")
            self.assertIn("size_ratio", rows[0]["support_or_obstacle_configured"])

    def test_run_case_executes_custom_agent_and_finalizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            solver_repo = tmp_path / "new_solver"
            run_root = tmp_path / "cab_runs"
            solver_repo.mkdir()
            (solver_repo / "README.md").write_text("Use the project runner.\n", encoding="utf-8")
            agent_command = "{} -c 'import sys; sys.stdin.read(); print(\"agent ok\")'".format(sys.executable)

            result = self.run_cli(
                "run-case",
                "--solver-repo",
                str(solver_repo),
                "--solver-name",
                "MySolver",
                "--case",
                "creep_test",
                "--mode",
                "plan",
                "--agent-backend",
                "custom",
                "--run-root",
                str(run_root),
                "--run-label",
                "creep_exec_smoke",
                "--execute-agent",
                "--auto-finalize",
                "--agent-command",
                agent_command,
            )

            run_dir = run_root / "creep_exec_smoke"
            workspace = run_dir / "workspace"
            artifact_pack = run_dir / "artifact_pack"
            self.assertIn("Agent execution returncode: 0", result.stdout)
            self.assertIn("Finalize returncode: 0", result.stdout)
            self.assertNotIn("agent ok", result.stdout)
            self.assertTrue((run_dir / "agent_execution_summary.json").exists())
            self.assertIn(
                "agent ok",
                (run_dir / "agent_execution_stdout.txt").read_text(encoding="utf-8"),
            )
            self.assertTrue((run_dir / "finalize_summary.json").exists())
            self.assertTrue((artifact_pack / "artifact_manifest.csv").exists())
            self.assertTrue((artifact_pack / "QUALITY_CHECK_REPORT.md").exists())
            self.assertTrue((run_dir / "run_synthesis_package" / "synthesis_manifest.csv").exists())
            self.assertTrue((run_dir / "run_synthesis_package" / "summary_tables" / "execution_summary.csv").exists())
            self.assertTrue((run_dir / "run_synthesis_package" / "agent_synthesis" / "agent_synthesis_prompt.md").exists())
            manifest = json.loads((run_dir / "run_case_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["default_frame_count"], 300)
            self.assertEqual(manifest["effective_frame_count"], 300)
            self.assertEqual(manifest["frame_count_source"], "built_in_scene_default")
            self.assertIn(
                "frame_count_source: built_in_scene_default",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "small positive clearance above the inclined support",
                (run_dir / "canonical_scene_spec.yaml").read_text(encoding="utf-8"),
            )
            self.assertIn(
                "settling onto the plane",
                (workspace / "agent_runs" / "agent_creep_test" / "agent_prompt.md").read_text(encoding="utf-8"),
            )

    def test_review_assist_recommends_timeout_as_not_used_in_main_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            shutil.copytree(REPO_ROOT / "examples" / "minimal_workspace", workspace)
            case_path = workspace / "cases" / "demo_drag_case" / "case.json"
            case_meta = json.loads(case_path.read_text(encoding="utf-8"))
            case_meta["canonical_scene_spec"] = {"run_case_execution": {"effective_frame_count": 300}}
            case_path.write_text(json.dumps(case_meta, indent=2) + "\n", encoding="utf-8")

            agent_run = workspace / "agent_runs" / "agent_demo_drag_case"
            agent_run.mkdir(parents=True)
            (agent_run / "normalized_telemetry_demo_drag_case.csv").write_text(
                "case_slug,solver,combo_id,frame,status_flag\n"
                "demo_drag_case,DemoSolver,timeout_combo,0,timeout\n"
                "demo_drag_case,DemoSolver,timeout_combo,2,timeout\n",
                encoding="utf-8",
            )
            (agent_run / "execution_limited_summary.csv").write_text(
                "combo_id,execution_limited_status,reason,probe_status,repair_attempt_count,formal_execution_allowed,formal_execution_status,timeout_seconds_or_unavailable,frames_completed,target_frames,normalized_telemetry_row_written,paper_use_level,recommended_final_status,human_review_required,notes\n"
                "timeout_combo,timeout,solver timeout,passed,0,no,timeout,60,2,300,yes,execution-limited evidence only,not used in main text,yes,timeout placeholder telemetry is present\n",
                encoding="utf-8",
            )
            (agent_run / "execution_provenance.json").write_text(
                json.dumps({"physical_logic_modified": "no"}, indent=2) + "\n",
                encoding="utf-8",
            )

            self.run_cli("review-assist", str(workspace))

            with (workspace / "human_review" / "agent_review_assist" / "author_decision_template.csv").open(
                newline="", encoding="utf-8"
            ) as f:
                rows = list(csv.DictReader(f))
            execution_rows = [row for row in rows if row["review_item"] == "execution evidence"]
            self.assertEqual(len(execution_rows), 1)
            self.assertEqual(execution_rows[0]["agent_recommendation"], "not used in main text")
            self.assertEqual(execution_rows[0]["recommended_final_status"], "not used in main text")
            self.assertEqual(execution_rows[0]["paper_use_level"], "execution-limited evidence only")
            self.assertIn("execution_limited=yes", execution_rows[0]["evidence_summary"])
            limited_rows = [row for row in rows if row["review_item"] == "execution-limited status"]
            self.assertEqual(len(limited_rows), 1)
            self.assertEqual(limited_rows[0]["agent_recommendation"], "not used in main text")
            self.assertIn("execution_limited_status=timeout", limited_rows[0]["evidence_summary"])

    def test_supervise_execution_creates_timeout_fallback_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            shutil.copytree(REPO_ROOT / "examples" / "minimal_workspace", workspace)
            case_path = workspace / "cases" / "demo_drag_case" / "case.json"
            case_meta = json.loads(case_path.read_text(encoding="utf-8"))
            case_meta["canonical_scene_spec"] = {"run_case_execution": {"effective_frame_count": 300}}
            case_meta["experiment_plan"] = [
                {"combo_id": "timeout_combo", "target_steps": "300", "role": "primary"},
            ]
            case_path.write_text(json.dumps(case_meta, indent=2) + "\n", encoding="utf-8")

            agent_run = workspace / "agent_runs" / "agent_demo_drag_case"
            agent_run.mkdir(parents=True)
            (agent_run / "run_manifest.json").write_text(
                json.dumps(
                    {
                        "case_slug": "demo_drag_case",
                        "solver": "DemoSolver",
                        "runs": [
                            {
                                "run_id": "timeout_combo",
                                "status": "timeout",
                                "returncode": "timeout",
                                "timeout_seconds": "60",
                            }
                        ],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            self.run_cli("supervise-execution", str(workspace), "--case", "demo_drag_case")

            telemetry_path = agent_run / "normalized_telemetry_demo_drag_case.csv"
            limited_path = agent_run / "execution_limited_summary.csv"
            repair_path = agent_run / "scene_repair_summary.csv"
            self.assertTrue(telemetry_path.exists())
            self.assertTrue(limited_path.exists())
            self.assertTrue(repair_path.exists())
            self.assertTrue((workspace / "execution_supervision" / "execution_supervisor_summary.csv").exists())
            with telemetry_path.open(newline="", encoding="utf-8") as f:
                telemetry_rows = list(csv.DictReader(f))
            with limited_path.open(newline="", encoding="utf-8") as f:
                limited_rows = list(csv.DictReader(f))
            with (workspace / "execution_supervision" / "execution_supervisor_summary.csv").open(
                newline="", encoding="utf-8"
            ) as f:
                supervisor_rows = list(csv.DictReader(f))
            self.assertEqual(telemetry_rows[0]["combo_id"], "timeout_combo")
            self.assertEqual(telemetry_rows[0]["status_flag"], "timeout")
            self.assertEqual(limited_rows[0]["execution_limited_status"], "timeout")
            self.assertEqual(limited_rows[0]["normalized_telemetry_row_written"], "yes")
            self.assertEqual(limited_rows[0]["recommended_final_status"], "not used in main text")
            self.assertEqual(supervisor_rows[0]["execution_limited_status"], "timeout")

    def test_review_assist_uses_combo_target_steps_before_case_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            shutil.copytree(REPO_ROOT / "examples" / "minimal_workspace", workspace)
            case_path = workspace / "cases" / "demo_drag_case" / "case.json"
            case_meta = json.loads(case_path.read_text(encoding="utf-8"))
            case_meta["canonical_scene_spec"] = {
                "run_case_execution": {
                    "effective_frame_count": 500,
                    "frame_count_source": "built_in_scene_default",
                }
            }
            case_meta["experiment_plan"] = [
                {"combo_id": "gpu_trackC_square41", "target_steps": "140"},
            ]
            case_path.write_text(json.dumps(case_meta, indent=2) + "\n", encoding="utf-8")

            agent_run = workspace / "agent_runs" / "agent_demo_drag_case"
            agent_run.mkdir(parents=True)
            (agent_run / "normalized_telemetry_demo_drag_case.csv").write_text(
                "case_slug,solver,combo_id,frame,status_flag\n"
                "demo_drag_case,DemoSolver,gpu_trackC_square41,0,solver_exit_0\n"
                "demo_drag_case,DemoSolver,gpu_trackC_square41,140,solver_exit_0\n",
                encoding="utf-8",
            )
            (agent_run / "execution_provenance.json").write_text(
                json.dumps({"physical_logic_modified": "no"}, indent=2) + "\n",
                encoding="utf-8",
            )

            self.run_cli("review-assist", str(workspace))

            with (workspace / "human_review" / "agent_review_assist" / "author_decision_template.csv").open(
                newline="", encoding="utf-8"
            ) as f:
                rows = list(csv.DictReader(f))
            execution_rows = [row for row in rows if row["review_item"] == "execution evidence"]
            self.assertEqual(execution_rows[0]["agent_recommendation"], "accepted with wording revision")
            self.assertIn("target_frames=140", execution_rows[0]["evidence_summary"])

    def test_build_enriches_agent_work_log_from_run_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workspace = tmp_path / "workspace"
            artifact_pack = tmp_path / "artifact_pack"
            shutil.copytree(REPO_ROOT / "examples" / "minimal_workspace", workspace)

            agent_run = workspace / "agent_runs" / "agent_demo_drag_case"
            agent_run.mkdir(parents=True)
            (agent_run / "source_inspection_log.md").write_text(
                "# Source Inspection Log\n\nREADME.md\nCMakeLists.txt\napps/demo.cpp\n",
                encoding="utf-8",
            )
            (agent_run / "generated_files_inventory.csv").write_text(
                "relative_path,category,size_bytes,sha256\n"
                "adapter/demo_case.json,scene_adapter,10,abc\n"
                "normalized_telemetry_demo_drag_case.csv,normalized_telemetry,20,def\n"
                "outputs/000000_00.obj,solver_mesh_output,30,ghi\n",
                encoding="utf-8",
            )
            (agent_run / "normalized_telemetry_demo_drag_case.csv").write_text(
                "frame,status_flag\n1,solver_exit_0\n2,solver_exit_0\n",
                encoding="utf-8",
            )
            (agent_run / "run_manifest.json").write_text(
                json.dumps(
                    {
                        "case_slug": "demo_drag_case",
                        "solver": "DemoSolver",
                        "mode": "execute",
                        "agent_backend": "codex",
                        "build": {
                            "build_attempted": True,
                            "build_status": "success",
                            "executable": str(tmp_path / "solver" / "build" / "demo-solver"),
                        },
                        "physical_logic_modified": "no_solver_source_edits_by_agent",
                        "physical_correctness_validated": "no",
                        "runs": [
                            {
                                "run_id": "primary",
                                "command": [
                                    str(tmp_path / "solver" / "build" / "demo-solver"),
                                    "simulate",
                                    "adapter/demo_case.json",
                                ],
                                "returncode": 0,
                                "status": "completed_returncode_0",
                            }
                        ],
                        "finalizer": {
                            "command": "bash finalize_after_agent.sh",
                            "status": "success",
                            "artifact_pack_quality_fail": 0,
                            "artifact_pack_quality_warn": 1,
                            "remaining_warning": "human review remains required",
                        },
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            self.run_cli("build", str(workspace), str(artifact_pack))

            work_log = json.loads(
                (artifact_pack / "agent_work_logs" / "demo_drag_case_agent_work_log.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(work_log["execution_summary"]["run_count"], 1)
            self.assertEqual(work_log["execution_summary"]["completed_run_count"], 1)
            self.assertEqual(work_log["execution_summary"]["telemetry_rows"], 2)
            self.assertIn("execution completed", work_log["final_status"])
            self.assertTrue(any("demo-solver simulate" in cmd for cmd in work_log["commands_executed"]))
            self.assertTrue(
                any("normalized_telemetry_demo_drag_case.csv" in path for path in work_log["files_created"])
            )

    def test_hierarchical_package_and_synthesis_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            run_dir = tmp_path / "argus_creep_run"
            agent_dir = run_dir / "workspace" / "agent_runs" / "agent_creep_test"
            paper_tables = run_dir / "artifact_pack" / "paper_tables"
            scene_dir = run_dir / "artifact_pack" / "scene_mapping"
            agent_dir.mkdir(parents=True)
            paper_tables.mkdir(parents=True)
            scene_dir.mkdir(parents=True)

            (run_dir / "run_case_manifest.json").write_text(
                json.dumps(
                    {
                        "solver_name": "Argus",
                        "case": "creep_test",
                        "agent_run_dir": str(agent_dir),
                        "workspace": str(run_dir / "workspace"),
                        "artifact_pack": str(run_dir / "artifact_pack"),
                        "agent_execution_returncode": 0,
                        "auto_finalize_returncode": 0,
                        "artifact_pack_status": "built",
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            (agent_dir / "normalized_telemetry_creep_test.csv").write_text(
                "case_slug,solver,combo_id,combo_run_id,frame,time,step_time_ms,status_flag\n"
                "creep_test,Argus,creep_quick_low,creep_quick_low_mu0p36,0,0,1,solver_exit_0\n"
                "creep_test,Argus,creep_quick_low,creep_quick_low_mu0p36,300,4.8,2,solver_exit_0\n",
                encoding="utf-8",
            )
            (agent_dir / "execution_provenance.json").write_text(
                json.dumps({"physical_logic_modified": "no"}, indent=2) + "\n",
                encoding="utf-8",
            )
            (agent_dir / "generated_files_inventory.csv").write_text(
                "relative_path,category,size_bytes,sha256\n"
                "solver_outputs/frame_000.obj,solver_output,10,abc\n",
                encoding="utf-8",
            )
            (run_dir / "artifact_pack" / "QUALITY_CHECK_REPORT.md").write_text(
                "# QUALITY_CHECK_REPORT\n\n- FAIL: 0\n- WARN: 0\n",
                encoding="utf-8",
            )
            (paper_tables / "table_human_review_final_status.csv").write_text(
                "case_name,review_item,agent_generated_recommendation,author_decision,final_status,manuscript_action,notes\n"
                "Creep Test,execution evidence,accepted with wording revision,accepted with wording revision,accepted with wording revision,use workflow evidence,closed\n",
                encoding="utf-8",
            )
            (paper_tables / "table_claim_gate_summary.csv").write_text(
                "case_name,paper_claim,supporting_artifact,gate_status,allowed_wording,blocked_wording,human_review_required,notes\n"
                "Creep Test,Agent orchestration,run manifest,allowed with human-review wording,execution orchestration,agent-certified physical correctness,yes,ok\n",
                encoding="utf-8",
            )
            (scene_dir / "scene_mapping_confidence.csv").write_text(
                "case_name,solver,canonical_field,canonical_value,solver_native_location,mapping_status,adapter_action,physical_parameter_changed,human_review_required,notes\n"
                "Creep Test,Argus,scene_id,creep_test,configs/*.json,adapter_conversion_logged,generated adapter,no,yes,ok\n",
                encoding="utf-8",
            )

            run_full = tmp_path / "argus_creep_full"
            run_synth = tmp_path / "argus_creep_synthesis"
            method_full = tmp_path / "argus_method_full"
            method_synth = tmp_path / "argus_method_synthesis"
            benchmark_full = tmp_path / "benchmark_full"
            benchmark_synth = tmp_path / "benchmark_synthesis"

            self.run_cli("package-run", "--run-dir", str(run_dir), "--output", str(run_full))
            self.run_cli("synthesize-run", "--run-dir", str(run_dir), "--output", str(run_synth))
            self.run_cli(
                "package-method",
                "--solver-name",
                "Argus",
                "--runs",
                str(run_dir),
                "--output",
                str(method_full),
            )
            self.run_cli(
                "synthesize-method",
                "--method-pack",
                str(method_full),
                "--run-synthesis-packs",
                str(run_synth),
                "--output",
                str(method_synth),
            )
            self.run_cli(
                "package-benchmark",
                "--method-packs",
                str(method_full),
                "--output",
                str(benchmark_full),
            )
            self.run_cli(
                "synthesize-benchmark",
                "--benchmark-pack",
                str(benchmark_full),
                "--method-synthesis-packs",
                str(method_synth),
                "--output",
                str(benchmark_synth),
            )

            self.assertTrue((run_full / "package_manifest.csv").exists())
            self.assertTrue((run_synth / "summary_tables" / "combo_telemetry_summary.csv").exists())
            self.assertTrue((run_synth / "agent_synthesis" / "agent_synthesis_summary.md").exists())
            self.assertTrue((method_full / "method_case_coverage.csv").exists())
            self.assertTrue((method_synth / "agent_synthesis" / "method_relationship_summary.csv").exists())
            self.assertTrue((benchmark_full / "benchmark_case_solver_matrix.csv").exists())
            self.assertTrue((benchmark_synth / "agent_synthesis" / "cross_method_relationship_summary.csv").exists())
            self.assertIn("FAIL: 0", (benchmark_synth / "SYNTHESIS_QUALITY_CHECK_REPORT.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
