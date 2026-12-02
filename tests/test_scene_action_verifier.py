import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.contracts import build_task_contract, load_contract, write_contract_bundle
from clothbenchagent.scene_verifier.planted_failures import create_planted_failure_fixture
from clothbenchagent.scene_verifier.report import write_scene_action_reports
from clothbenchagent.utils import read_csv, write_csv, write_json, write_text, write_yaml


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_run(tmp_path, case_slug="creep_test", evidence_text=""):
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    case_dir = workspace / "cases" / case_slug
    agent_dir = workspace / "agent_runs" / "agent_{}".format(case_slug)
    solver_repo = tmp_path / "solver_repo"
    case_dir.mkdir(parents=True)
    agent_dir.mkdir(parents=True)
    solver_repo.mkdir(parents=True)
    (run_dir / "canonical_scene_spec.yaml").write_text("scene_spec_version: scene-spec-v0.4\n", encoding="utf-8")
    write_json(
        case_dir / "case.json",
        {
            "case_name": case_slug,
            "solver": "TestSolver",
            "scene_spec_version": "scene-spec-v0.4",
            "experiment_plan": [
                {
                    "combo_id": "case_primary",
                    "role": "primary",
                    "resolution": "medium",
                    "dt_seconds": "0.016",
                    "friction": "0.36",
                }
            ],
        },
    )
    write_json(
        run_dir / "run_case_manifest.json",
        {
            "solver_name": "TestSolver",
            "solver_repo": str(solver_repo),
            "case": case_slug,
            "mode": "execute",
            "workspace": str(workspace),
            "agent_run_dir": str(agent_dir),
            "canonical_scene_spec": str(run_dir / "canonical_scene_spec.yaml"),
            "effective_frame_count": 16,
            "formal_solver_timeout_policy": {"formal_combo_timeout_seconds": 60},
        },
    )
    contract = build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=str(solver_repo),
        solver_name="TestSolver",
        case_slug=case_slug,
        canonical_scene=run_dir / "canonical_scene_spec.yaml",
        mode="execute",
        case_cfg={
            "display": case_slug,
            "experiment_plan": [
                {
                    "combo_id": "case_primary",
                    "role": "primary",
                    "resolution": "medium",
                    "dt_seconds": "0.016",
                    "friction": "0.36",
                }
            ],
        },
        case_meta={"scene_spec_version": "scene-spec-v0.4", "case_name": case_slug},
        frame_count=16,
        solver_timeout_policy={"formal_combo_timeout_seconds": 60},
    )
    write_contract_bundle(run_dir, contract)
    if evidence_text:
        write_json(agent_dir / "baseline_scene_adapter.json", {"evidence": evidence_text})
        write_csv(
            agent_dir / "position_relation_report.csv",
            ["combo_id", "check", "status", "notes"],
            [{"combo_id": "case_primary", "check": "scene_action", "status": "recorded", "notes": evidence_text}],
        )
        write_csv(
            agent_dir / "scene_integrity_attempt_0.csv",
            ["combo_id", "check", "status", "notes"],
            [{"combo_id": "case_primary", "check": "scene_action", "status": "recorded", "notes": evidence_text}],
        )
        write_csv(
            agent_dir / "execution_limited_summary.csv",
            [
                "combo_id",
                "execution_limited_status",
                "reason",
                "formal_execution_allowed",
                "normalized_telemetry_row_written",
                "paper_use_level",
                "recommended_final_status",
                "notes",
            ],
            [
                {
                    "combo_id": "case_primary",
                    "execution_limited_status": "not_limited",
                    "reason": "completed synthetic fixture",
                    "formal_execution_allowed": "yes",
                    "normalized_telemetry_row_written": "yes",
                    "paper_use_level": "main_text_candidate",
                    "recommended_final_status": "requires final author confirmation",
                    "notes": evidence_text,
                }
            ],
        )
    return run_dir


class SceneActionVerifierTest(unittest.TestCase):
    def test_unknown_case_with_zero_rules_is_insufficient_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(Path(tmp), case_slug="custom_unregistered_case", evidence_text="anything")

            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
            self.assertEqual(result["summary_rows"][0]["formal_execution_allowed"], "requires_author_decision")
            self.assertEqual(result["summary_rows"][0]["score_max"], "0.0")

            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            command = subprocess.run(
                [sys.executable, "-m", "clothbenchagent", "scene-action-verify", "--run-dir", str(run_dir), "--strict"],
                cwd=str(REPO_ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertNotEqual(command.returncode, 0)

    def test_multi_combo_evidence_does_not_leak_between_combinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                evidence_text=(
                    "cloth_patch inclined_support plane ramp friction mu=0.36 "
                    "small positive clearance above support projected center contact_proxy_count=12 contact evidence"
                ),
            )
            contract_path = run_dir / "contracts" / "task_contract.yaml"
            contract = load_contract(contract_path)
            contract["experiment_plan"]["combinations"].append(
                {
                    "combo_id": "case_without_evidence",
                    "role": "secondary",
                    "resolution": "high",
                    "dt_seconds": "0.016",
                    "friction": "0.36",
                }
            )
            write_yaml(contract_path, contract)

            result = write_scene_action_reports(run_dir)
            summaries = {row["combo_id"]: row for row in result["summary_rows"]}

            self.assertNotEqual(summaries["case_primary"]["scene_action_status"], "FAIL_SCENE_ACTION")
            self.assertEqual(summaries["case_without_evidence"]["scene_action_status"], "INSUFFICIENT_EVIDENCE")
            other_scores = [row for row in result["score_rows"] if row["combo_id"] == "case_without_evidence"]
            action_checks = {
                "CREEP-OBJ-CLOTH",
                "CREEP-OBJ-SUPPORT",
                "CREEP-INIT-PLACEMENT",
                "CREEP-CONTACT-WINDOW",
                "CREEP-NO-FREEFALL",
            }
            self.assertFalse(any(row["status"] == "PASS" and row["check_id"] in action_checks for row in other_scores))

    def test_formal_integrity_report_supplies_combo_scoped_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="sharp_edge_drag",
                evidence_text=(
                    "cloth_patch clean_wedge wedge_tip_up hold phase "
                    "wedge_motion_trace drag contact window"
                ),
            )
            contract_path = run_dir / "contracts" / "task_contract.yaml"
            contract = load_contract(contract_path)
            contract["experiment_plan"]["combinations"].append(
                {
                    "combo_id": "case_secondary",
                    "role": "secondary",
                    "resolution": "high",
                    "dt_seconds": "0.016",
                    "friction": "0.36",
                }
            )
            write_yaml(contract_path, contract)
            agent_dir = run_dir / "workspace" / "agent_runs" / "agent_sharp_edge_drag"
            write_csv(
                agent_dir / "scene_integrity_check_report.csv",
                ["combo_id", "check_id", "status", "evidence", "notes"],
                [
                    {
                        "combo_id": "case_secondary",
                        "check_id": "SED_WEDGE_ORIENTATION",
                        "status": "PASS",
                        "evidence": "asset_orientation_report.csv",
                        "notes": "functional wedge_tip_up evidence",
                    },
                    {
                        "combo_id": "case_secondary",
                        "check_id": "SED_CONTACT_WINDOW",
                        "status": "PASS",
                        "evidence": "outputs/formal/case_secondary/contact_by_frame.csv",
                        "notes": "solver-native diagnostic proxy; max_contact=17; first_contact_frame=2",
                    },
                ],
            )

            result = write_scene_action_reports(run_dir)
            secondary_scores = {
                row["check_id"]: row["status"]
                for row in result["score_rows"]
                if row["combo_id"] == "case_secondary"
            }

            self.assertEqual(secondary_scores["SHARP-WEDGE-ORIENTATION"], "PASS")
            self.assertEqual(secondary_scores["SHARP-CONTACT-WINDOW"], "PASS")

    def test_valid_creep_fixture_passes_or_warns_without_blocking_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                evidence_text=(
                    "cloth_patch inclined_support plane ramp friction mu=0.36 obs_friction "
                    "small positive clearance above support projected center contact_proxy_count=12 contact evidence"
                ),
            )

            result = write_scene_action_reports(run_dir)

            self.assertNotEqual(result["status"], "FAIL_SCENE_ACTION")
            self.assertTrue((run_dir / "scene_verification" / "scene_action_summary.csv").exists())
            rows = read_csv(run_dir / "scene_verification" / "scene_action_summary.csv")
            self.assertNotEqual(rows[0]["formal_execution_allowed"], "no")

    def test_sharp_wedge_static_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_planted_failure_fixture(Path(tmp), "sharp_wedge_static")
            result = write_scene_action_reports(run_dir)
            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")

    def test_multilayer_one_layer_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_planted_failure_fixture(Path(tmp), "multi_only_one_layer")
            result = write_scene_action_reports(run_dir)
            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")

    def test_static_sphere_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_planted_failure_fixture(Path(tmp), "multi_sphere_static")
            result = write_scene_action_reports(run_dir)
            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")

    def test_forbidden_repair_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_planted_failure_fixture(Path(tmp), "repair_changed_friction_law")
            result = write_scene_action_reports(run_dir)
            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            self.assertTrue(any(row.get("status") == "FAIL" for row in result["repair_rows"]))

    def test_insufficient_evidence_not_main_text_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(Path(tmp), evidence_text="")
            result = write_scene_action_reports(run_dir)
            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
            self.assertEqual(result["summary_rows"][0]["paper_use_level"], "not used in main text")

    def test_no_freefall_rule_requires_positive_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(Path(tmp), evidence_text="")
            result = write_scene_action_reports(run_dir)
            no_freefall = [
                row for row in result["score_rows"]
                if row.get("check_id") == "CREEP-NO-FREEFALL"
            ][0]
            self.assertNotEqual(no_freefall["status"], "PASS")

    def test_multilayer_single_rotation_token_does_not_pass_rotation_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five layer_count=5 "
                    "rotation 15 overhang sphere loading body sphere_pose_per_frame moves downward contact_proxy_count=4"
                ),
            )
            result = write_scene_action_reports(run_dir)
            rotation = [
                row for row in result["score_rows"]
                if row.get("check_id") == "MULTI-LAYER-ROTATIONS"
            ][0]
            self.assertNotEqual(rotation["status"], "PASS")

    def test_numeric_static_sphere_trace_fails_motion_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five layer_count=5 "
                    "layer_rotation rotations 0 15 30 45 60 overhang sphere loading body sphere_pose_per_frame contact_proxy_count=4"
                ),
            )
            agent_dir = run_dir / "workspace" / "agent_runs" / "agent_multilayer_sphere_contact"
            (agent_dir / "sphere_pose_per_frame.csv").write_text(
                "frame,y\n0,1.0\n1,1.0\n",
                encoding="utf-8",
            )
            result = write_scene_action_reports(run_dir)
            sphere_motion = [
                row for row in result["score_rows"]
                if row.get("check_id") == "MULTI-SPHERE-DOWNWARD-MOTION"
            ][0]
            self.assertEqual(sphere_motion["status"], "FAIL")

    def test_multilayer_height_and_sphere_height_evidence_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five layer_count=5 "
                    "support_axis=Y base_translate_y=0 layer_spacing=0.1 "
                    "free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5] "
                    "layer_rotation rotations 15 30 45 60 75 overhang protrude "
                    "sphere loading body sphere_translate_y=1.75 sphere_scale=[0.3,0.3,0.3] "
                    "sphere_bottom_to_top_layer_clearance=0.95 sphere_pose_per_frame pose trace moves downward "
                    "contact_proxy_count=4 sphere-stack cloth-cloth contact evidence"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "PASS_SCENE_ACTION")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["MULTI-LAYER-HEIGHTS"], "PASS")
            self.assertEqual(check_ids["MULTI-SPHERE-INITIAL-HEIGHT"], "PASS")

    def test_multilayer_contact_trace_is_loaded_as_contact_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five layer_count=5 "
                    "support_axis=Y base_translate_y=0 layer_spacing=0.1 "
                    "free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5] "
                    "layer_rotation rotations 15 30 45 60 75 overhang protrude "
                    "sphere loading body sphere_translate_y=1.75 sphere_scale=[0.3,0.3,0.3] "
                    "sphere_bottom_to_top_layer_clearance=0.95 sphere_pose_per_frame pose trace moves downward"
                ),
            )
            agent_dir = run_dir / "workspace" / "agent_runs" / "agent_multilayer_sphere_contact"
            (agent_dir / "contact_proxy_trace.csv").write_text(
                "combo_id,frame,contact_proxy_count\ncase_primary,0,0\ncase_primary,12,23\n",
                encoding="utf-8",
            )

            result = write_scene_action_reports(run_dir)

            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["MULTI-CONTACT-WINDOW"], "PASS")
            self.assertEqual(result["status"], "PASS_SCENE_ACTION")

    def test_verifier_output_does_not_poison_the_next_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five layer_count=5 "
                    "support_axis=Y base_translate_y=0 layer_spacing=0.1 "
                    "free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5] "
                    "layer_rotation rotations 15 30 45 60 75 overhang protrude "
                    "sphere loading body sphere_translate_y=1.75 sphere_scale=[0.3,0.3,0.3] "
                    "bottom_to_top_clearance=0.95 sphere_pose_per_frame pose trace moves downward "
                    "contact_proxy_count=4 sphere-stack cloth-cloth contact evidence"
                ),
            )

            first = write_scene_action_reports(run_dir)
            second = write_scene_action_reports(run_dir)

            self.assertEqual(first["status"], "PASS_SCENE_ACTION")
            self.assertEqual(second["status"], "PASS_SCENE_ACTION")
            support = [
                row for row in second["score_rows"]
                if row.get("check_id") == "MULTI-SUPPORT-CENTERED"
            ][0]
            self.assertEqual(support["status"], "PASS")

    def test_multilayer_ten_layer_height_schedule_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five "
                    "layer_count=10 support_axis=Y base_translate_y=0 layer_spacing=0.1 "
                    "free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,1.0] "
                    "layer_rotation rotations 15 30 45 60 75 overhang "
                    "sphere loading body sphere_translate_y=1.75 sphere_scale=[0.3,0.3,0.3] "
                    "sphere_bottom_to_top_layer_clearance=0.95 sphere_pose_per_frame pose trace moves downward "
                    "contact_proxy_count=4 sphere-stack cloth-cloth contact evidence"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["MULTI-FIVE-LAYERS"], "FAIL")
            self.assertEqual(check_ids["MULTI-LAYER-HEIGHTS"], "FAIL")

    def test_multilayer_wrong_sphere_center_height_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="multilayer_sphere_contact",
                evidence_text=(
                    "fixed central support support centered shared center projected center five layer_count=5 "
                    "support_axis=Y base_translate_y=0 layer_spacing=0.1 "
                    "free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5] "
                    "layer_rotation rotations 15 30 45 60 75 overhang "
                    "sphere loading body sphere_translate_y=1.15 sphere_scale=[0.3,0.3,0.3] "
                    "sphere_bottom_to_top_layer_clearance=0.35 sphere_pose_per_frame pose trace moves downward "
                    "contact_proxy_count=4 sphere-stack cloth-cloth contact evidence"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            sphere_height = [
                row for row in result["score_rows"]
                if row.get("check_id") == "MULTI-SPHERE-INITIAL-HEIGHT"
            ][0]
            self.assertEqual(sphere_height["status"], "FAIL")

    def test_gpu_trackc_dense_scene_text_contact_is_insufficient(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "set_case6 Track C dense cloth-cube pile dense cube stack "
                    "dense_cube_body_count=1920 dense stack dimensions 8x8x15 two-stack "
                    "scale=0.18 spacing=[0.09,0.18,0.09] interleaved_stack_offset_y=0.09 "
                    "effective_vertical_spacing=0.09 native-like dense spacing "
                    "clothYoungModulus=5e4 bendYoungModulus=1e8 clothThickness=1e-3 "
                    "clothDensity=2e2 IPC_dt=1e-2 strainRate=1e6 cloth_import_young_modulus=1e4 "
                    "square57 cube.msh gpu_square57_canonical solver_native_dense_cube_stack "
                    "projected centers both at (0,0) projected center alignment "
                    "cloth projected footprint 1.5x1.5 cube stack projected footprint 1.17x1.17 "
                    "cloth_y=0.35 dense_stack_max_y=4.4 dense body bbox extends above cloth plane "
                    "normal gap 0.555 fixed boundary vertex selection nonzero side boundary "
                    "formal contact_proxy_count > 0 pcg iteration step_time execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            # A textual inequality is not a measured contact value. Preserve
            # other legacy checks while correcting this former false pass.
            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["GPU-TRACKC-CONTACT-WINDOW"], "UNAVAILABLE")
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-SCENE-SELECTED"], "PASS")
            self.assertEqual(check_ids["GPU-TRACKC-PLACEMENT-COVERAGE"], "PASS")
            self.assertEqual(check_ids["GPU-TRACKC-FIXED-BOUNDARY"], "PASS")

    def test_gpu_trackc_source_support_does_not_prove_runtime_contact(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "source-code-supported synthesized Track C adapter construction_mode=source_supported "
                    "dense_cube_body_count=1920 dense stack dimensions 8x8x15 two-stack "
                    "scale=0.18 spacing=[0.09,0.18,0.09] interleaved_stack_offset_y=0.09 "
                    "effective_vertical_spacing=0.09 native-like dense spacing "
                    "clothYoungModulus=5e4 bendYoungModulus=1e8 clothThickness=1e-3 "
                    "clothDensity=2e2 IPC_dt=1e-2 strainRate=1e6 cloth_import_young_modulus=1e4 "
                    "dense cloth-cube pile dense cube stack square57 cube_sorted.16.msh "
                    "gpu_square57_canonical projected centers both at (0,0) projected center alignment "
                    "cloth projected footprint 1.5x1.5 cube stack projected footprint 1.17x1.17 "
                    "cloth_y=0.35 dense_stack_max_y=4.4 dense body bbox extends above cloth plane "
                    "normal gap 0.02 fixed boundary vertex selection nonzero side boundary "
                    "formal contact_proxy_count > 0 pcg iteration step_time execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["GPU-TRACKC-CONTACT-WINDOW"], "UNAVAILABLE")
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-SCENE-SELECTED"], "PASS")

    def test_gpu_trackc_small_below_cloth_support_grid_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "source-code-supported synthesized Track C adapter dense cloth-cube pile "
                    "square57 cube.msh projected centers both at (0,0) projected center alignment "
                    "cloth projected footprint 1.0x1.0 cube stack projected footprint 0.88x0.88 "
                    "dense_cube_grid=5 cube_body_count=25 fixed support grid below cloth "
                    "scale=0.1 spacing=[0.11,0.05,0.11] sparse cube lattice "
                    "cloth_y=0.03 dense_cube_top_y=0.0 all cubes below cloth "
                    "fixed boundary vertex selection formal contact_proxy_count > 0 pcg iteration "
                    "execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-BODY-COUNT"], "FAIL")
            self.assertEqual(check_ids["GPU-TRACKC-PLACEMENT-COVERAGE"], "FAIL")

    def test_gpu_trackc_native_count_sparse_spacing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "source-code-supported synthesized Track C adapter dense cloth-cube pile "
                    "square57 cube.msh projected centers both at (0,0) projected center alignment "
                    "cloth projected footprint 1.0x1.0 cube stack projected footprint 0.81x0.81 "
                    "dense_cube_body_count=960 dense stack dimensions 8x8x15 "
                    "scale=0.1 spacing=[0.11,0.05,0.11] visible in-plane gaps "
                    "cloth_y=0.0 dense_stack_max_y=0.745 dense body bbox extends above cloth plane "
                    "fixed boundary vertex selection formal contact_proxy_count > 0 pcg iteration "
                    "execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-BODY-COUNT"], "PASS")
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-SPACING"], "FAIL")
            spacing = [
                row for row in result["score_rows"]
                if row.get("check_id") == "GPU-TRACKC-DENSE-SPACING"
            ][0]
            self.assertIn("in-plane ratios", spacing["evidence_summary"])

    def test_gpu_trackc_single_stack_large_layer_height_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "source-code-supported synthesized Track C adapter dense cloth-cube pile "
                    "square57 cube.msh projected centers both at (0,0) projected center alignment "
                    "cloth projected footprint 1.5x1.5 cube stack projected footprint 1.4x1.4 "
                    "dense_cube_body_count=960 dense stack dimensions 8x8x15 single stack "
                    "scale=0.4 spacing=[0.2,0.4,0.2] layer height difference too large "
                    "clothYoungModulus=5e4 bendYoungModulus=1e8 clothThickness=1e-3 "
                    "clothDensity=2e2 IPC_dt=1e-2 strainRate=1e6 cloth_import_young_modulus=1e4 "
                    "cloth_y=0.0 dense_stack_max_y=5.6 dense body bbox extends above cloth plane "
                    "fixed boundary vertex selection formal contact_proxy_count > 0 pcg iteration "
                    "execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-BODY-COUNT"], "PASS")
            self.assertEqual(check_ids["GPU-TRACKC-DENSE-SPACING"], "FAIL")
            spacing = [
                row for row in result["score_rows"]
                if row.get("check_id") == "GPU-TRACKC-DENSE-SPACING"
            ][0]
            self.assertIn("effective vertical layer ratio", spacing["evidence_summary"])

    def test_gpu_trackc_missing_cloth_parameters_blocks_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "source-code-supported synthesized Track C adapter construction_mode=source_supported "
                    "dense_cube_body_count=1920 dense stack dimensions 8x8x15 two-stack "
                    "scale=0.18 spacing=[0.09,0.18,0.09] interleaved_stack_offset_y=0.09 "
                    "effective_vertical_spacing=0.09 native-like dense spacing "
                    "dense cloth-cube pile dense cube stack square57 cube_sorted.16.msh "
                    "gpu_square57_canonical projected centers both at (0,0) projected center alignment "
                    "cloth projected footprint 1.5x1.5 cube stack projected footprint 1.17x1.17 "
                    "cloth_y=0.35 dense_stack_max_y=4.4 dense body bbox extends above cloth plane "
                    "normal gap 0.02 fixed boundary vertex selection nonzero side boundary "
                    "formal contact_proxy_count > 0 pcg iteration step_time execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")
            check_ids = {row["check_id"]: row["status"] for row in result["score_rows"]}
            self.assertEqual(check_ids["GPU-TRACKC-CLOTH-PARAMS"], "UNAVAILABLE")

    def test_gpu_wrong_native_scene_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                case_slug="gpu_contact_scalability",
                evidence_text=(
                    "selected_scene=scene1 square57 cube.msh projected centers both at (0,0) "
                    "cloth projected footprint 1.5x1.5 cube stack projected footprint 1.17x1.17 "
                    "fixed boundary vertex selection formal contact_proxy_count > 0 pcg iteration "
                    "execution_log run_manifest"
                ),
            )
            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            trackc = [
                row for row in result["score_rows"]
                if row.get("check_id") == "GPU-TRACKC-DENSE-SCENE-SELECTED"
            ][0]
            self.assertEqual(trackc["status"], "FAIL")

    def test_scene_action_verify_cli_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _make_run(
                Path(tmp),
                evidence_text="cloth_patch inclined_support plane ramp friction mu=0.36 above support contact_proxy_count=2",
            )
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            result = subprocess.run(
                [sys.executable, "-m", "clothbenchagent", "scene-action-verify", "--run-dir", str(run_dir)],
                cwd=str(REPO_ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((run_dir / "scene_verification" / "scene_action_verification_report.md").exists())

    def test_returncode_only_false_pass_is_caught_by_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = create_planted_failure_fixture(Path(tmp), "sharp_wedge_static")
            agent_dir = run_dir / "workspace" / "agent_runs" / "agent_sharp_edge_drag"
            write_text(agent_dir / "execution_log.txt", "returncode 0\n")

            result = write_scene_action_reports(run_dir)

            self.assertEqual(result["status"], "FAIL_SCENE_ACTION")
            self.assertIn("static", result["summary_rows"][0]["primary_failure_reason"])


if __name__ == "__main__":
    unittest.main()
