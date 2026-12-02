from datetime import datetime
from pathlib import Path

try:
    import yaml
except Exception:  # pragma: no cover - fallback covered by validation logic
    yaml = None

from .fields import (
    CONTRACT_VERSION,
    DEFAULT_ALLOWED_REPAIR_FILE_PATTERNS,
    DEFAULT_REPAIR_OPERATION_FILE_PATTERNS,
    DEFAULT_REPAIR_SNAPSHOT_EXCLUDES,
    DEFAULT_REPAIR_SNAPSHOT_PATTERNS,
    FINAL_STATUS_VALUES,
    REPAIR_GUARD_POLICY_VERSION,
    REQUIRED_ALLOWED_AGENT_ACTIONS,
    REQUIRED_ALLOWED_REPAIR_OPERATIONS,
    REQUIRED_EVIDENCE_ARTIFACTS,
    REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS,
    REQUIRED_PROTECTED_REPAIR_FIELDS,
    REQUIRED_TELEMETRY_FIELDS,
    OPTIONAL_TELEMETRY_FIELDS,
)
from ..utils import read_json


CASE_DISPLAY_NAMES = {
    "creep_test": "Creep Test",
    "sharp_edge_drag": "Sharp-Edge Drag",
    "multilayer_sphere_contact": "Multilayer Sphere Contact",
    "gpu_contact_scalability": "GPU Contact Scalability",
}


def _read_yaml(path):
    path = Path(path)
    if not path.exists() or yaml is None:
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def _case_display(case_slug, case_cfg=None, case_meta=None):
    if case_cfg and case_cfg.get("display"):
        return case_cfg["display"]
    if case_meta and case_meta.get("case_name"):
        return case_meta["case_name"]
    return CASE_DISPLAY_NAMES.get(case_slug, case_slug)


def _target_use(case_slug):
    if case_slug == "gpu_contact_scalability":
        return "scalability"
    return "completed_run"


def _solver_role(case_slug):
    if case_slug == "gpu_contact_scalability":
        return "scalability"
    return "controlled_diagnostic"


def _expected_execution_mode(mode):
    if mode == "plan":
        return ["dry_run"]
    if mode == "dry-run":
        return ["native_driver", "wrapper_script", "dry_run"]
    return ["native_driver", "wrapper_script"]


def _required_objects(case_slug):
    if case_slug == "creep_test":
        return [
            {
                "object_id": "cloth_patch",
                "semantic_role": "cloth",
                "required": True,
                "acceptable_solver_equivalent": "cloth mesh patch with exported or logged state",
            },
            {
                "object_id": "inclined_support",
                "semantic_role": "frictional_support",
                "required": True,
                "acceptable_solver_equivalent": "inclined plane or solver-equivalent support with contact and friction",
            },
        ]
    if case_slug == "sharp_edge_drag":
        return [
            {
                "object_id": "cloth_patch",
                "semantic_role": "cloth",
                "required": True,
                "acceptable_solver_equivalent": "cloth mesh patch with exported or logged state",
            },
            {
                "object_id": "clean_wedge",
                "semantic_role": "sharp_edge_obstacle",
                "required": True,
                "acceptable_solver_equivalent": "sharp-edge body with hold and drag motion trace",
            },
        ]
    if case_slug == "multilayer_sphere_contact":
        return [
            {
                "object_id": "fixed_central_support",
                "semantic_role": "support",
                "required": True,
                "acceptable_solver_equivalent": "fixed support centered under the free-layer stack",
            },
            {
                "object_id": "five_free_cloth_layers",
                "semantic_role": "cloth_stack",
                "required": True,
                "acceptable_solver_equivalent": "five distinguishable free layers with preserved spacing and rotations",
            },
            {
                "object_id": "sphere_loading_body",
                "semantic_role": "loading_body",
                "required": True,
                "acceptable_solver_equivalent": "dynamic or kinematic sphere/loading body with motion trace",
            },
        ]
    if case_slug == "gpu_contact_scalability":
        return [
            {
                "object_id": "trackC_dense_contact_scene",
                "semantic_role": "gpu_dense_contact_scene",
                "required": True,
                "acceptable_solver_equivalent": "Track C solver-native or source-code-supported synthesized dense cloth-cube pile contact scene with native-scale dense body count, stack bbox extending above the cloth plane, and equivalence boundary",
            }
        ]
    return []


def _required_actions(case_slug):
    if case_slug == "creep_test":
        return [
            {
                "action_id": "cloth_starts_above_inclined_support",
                "evidence_required": ["baseline_placement_report", "position_relation_report"],
                "blocking_if_missing": True,
            },
            {
                "action_id": "cloth_settles_then_slides_or_sticks",
                "evidence_required": ["pose_trace", "contact_proxy", "per_frame_mesh"],
                "blocking_if_missing": True,
            },
        ]
    if case_slug == "sharp_edge_drag":
        return [
            {
                "action_id": "cloth_starts_above_wedge",
                "evidence_required": ["baseline_placement_report", "position_relation_report"],
                "blocking_if_missing": True,
            },
            {
                "action_id": "hold_then_wedge_drag",
                "evidence_required": ["obstacle_motion_trace", "contact_proxy", "per_frame_mesh"],
                "blocking_if_missing": True,
            },
        ]
    if case_slug == "multilayer_sphere_contact":
        return [
            {
                "action_id": "five_layers_share_center_with_distinct_rotations",
                "evidence_required": ["scene_adapter", "baseline_placement_report", "position_relation_report"],
                "blocking_if_missing": True,
            },
            {
                "action_id": "sphere_moves_downward",
                "evidence_required": ["pose_trace", "per_frame_mesh", "solver_motion_log"],
                "blocking_if_missing": True,
            },
            {
                "action_id": "loading_contact_window_has_contact_evidence",
                "evidence_required": ["contact_proxy", "mesh_frame", "scene_integrity_report"],
                "blocking_if_missing": True,
            },
        ]
    if case_slug == "gpu_contact_scalability":
        return [
            {
                "action_id": "trackC_dense_cloth_cube_pile_scene_runs_or_reports_unavailable",
                "evidence_required": ["selected_reference_driver", "execution_log", "execution_limited_summary"],
                "blocking_if_missing": True,
            }
        ]
    return []


def _declared_variables(plan_rows):
    variables = []
    ignored = {"combo_id", "role", "tier", "required", "notes", "expected_paper_use"}
    for row in plan_rows:
        for key in row:
            if key in ignored:
                continue
            if key not in variables:
                variables.append(key)
    for key in ["frame_count"]:
        if key not in variables:
            variables.append(key)
    return variables


def _paper_use_for_role(role):
    role = str(role or "").strip().lower()
    if role == "primary":
        return "main_text_candidate"
    if role in ("enhanced", "boundary"):
        return "supplementary_candidate"
    return "execution_evidence_only"


def _experiment_plan(case_cfg=None, case_meta=None, frame_count=None):
    source_rows = []
    if case_cfg:
        source_rows = case_cfg.get("experiment_plan", []) or []
    if not source_rows and case_meta:
        source_rows = case_meta.get("experiment_plan", []) or []
    combos = []
    for row in source_rows:
        declared_values = {}
        for key, value in row.items():
            if key in ("combo_id", "role", "required", "notes"):
                continue
            declared_values[key] = value
        if frame_count is not None:
            declared_values["frame_count"] = frame_count
        combos.append(
            {
                "combo_id": row.get("combo_id", ""),
                "tier": row.get("role", row.get("tier", "unavailable")),
                "declared_values": declared_values,
                "expected_paper_use": row.get("expected_paper_use", _paper_use_for_role(row.get("role"))),
                "required": row.get("required", "unavailable"),
                "notes": row.get("notes", ""),
            }
        )
    return {
        "frame_count": frame_count if frame_count is not None else "unavailable",
        "declared_variables": _declared_variables(source_rows),
        "combinations": combos,
    }


def _evidence_artifacts(case_slug):
    base = "agent_runs/agent_{}/".format(case_slug)
    rows = []
    for name in REQUIRED_EVIDENCE_ARTIFACTS:
        missing_policy = "execution_limited"
        if name in ("source_inspection_log.md", "scene_mapping_report.csv", "claim_gate_report.md"):
            missing_policy = "fail_contract"
        if name == "execution_human_review.md":
            missing_policy = "human_review_required"
        rows.append(
            {
                "artifact": name if "<case>" not in name else name.replace("<case>", case_slug),
                "phase": _artifact_phase(name),
                "required": True,
                "expected_location": base + (name if "<case>" not in name else name.replace("<case>", case_slug)),
                "paper_role": _artifact_paper_role(name),
                "missing_policy": missing_policy,
            }
        )
    rows.append(
        {
            "artifact": "normalized_telemetry_{}.csv".format(case_slug),
            "phase": "telemetry",
            "required": True,
            "expected_location": base + "normalized_telemetry_{}.csv".format(case_slug),
            "paper_role": "telemetry_normalization",
            "missing_policy": "execution_limited",
        }
    )
    rows.append(
        {
            "artifact": "contract_conflict_report.md",
            "phase": "contract",
            "required": True,
            "expected_location": base + "contract_conflict_report.md",
            "paper_role": "contract_compliance",
            "missing_policy": "fail_contract",
        }
    )
    return rows


def _artifact_phase(name):
    if "inspection" in name or "driver" in name or "capability" in name or "inventory" in name:
        return "source_inspection"
    if "scene" in name or "placement" in name or "position" in name:
        return "scene_mapping"
    if "preflight" in name or "probe" in name or "repair" in name:
        return "preflight_probe_repair"
    if "execution" in name or "run_manifest" in name or "provenance" in name:
        return "execution"
    if "claim" in name:
        return "claim_gate"
    if "review" in name:
        return "human_review"
    return "artifact_collection"


def _artifact_paper_role(name):
    if "scene" in name or "placement" in name or "position" in name:
        return "scene_equivalence"
    if "telemetry" in name:
        return "telemetry"
    if "claim" in name:
        return "claim_boundary"
    if "review" in name:
        return "human_review"
    return "execution_evidence"


def _load_manifest(run_dir):
    path = Path(run_dir) / "run_case_manifest.json"
    return read_json(path) if path.exists() else {}


def _case_meta_from_workspace(workspace, case_slug):
    if not workspace or not case_slug:
        return {}
    path = Path(workspace) / "cases" / case_slug / "case.json"
    return read_json(path) if path.exists() else {}


def build_task_contract(
    run_dir,
    workspace=None,
    solver_repo=None,
    solver_name=None,
    case_slug=None,
    canonical_scene=None,
    mode="execute",
    case_cfg=None,
    case_meta=None,
    frame_count=None,
    solver_timeout_policy=None,
):
    run_dir = Path(run_dir).resolve()
    workspace = Path(workspace).resolve() if workspace else run_dir / "workspace"
    if case_meta is None:
        case_meta = _case_meta_from_workspace(workspace, case_slug)
    scene_data = _read_yaml(canonical_scene) if canonical_scene else {}
    scene_meta = case_meta.get("canonical_scene_spec", {}) if isinstance(case_meta, dict) else {}
    if not isinstance(scene_meta, dict):
        scene_meta = {}
    effective_frame_count = frame_count
    if effective_frame_count is None:
        effective_frame_count = scene_data.get("frame_count") or case_meta.get("effective_frame_count")
    timeout_seconds = "unavailable"
    if solver_timeout_policy:
        timeout_seconds = solver_timeout_policy.get("formal_combo_timeout_seconds", "unavailable")
    elif scene_meta.get("formal_solver_timeout_policy"):
        timeout_seconds = scene_meta["formal_solver_timeout_policy"].get("formal_combo_timeout_seconds", "unavailable")

    contract_id = "{}:{}:{}".format(solver_name or "solver", case_slug or "case", run_dir.name)
    return {
        "contract_version": CONTRACT_VERSION,
        "contract_id": contract_id,
        "created_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "created_by": "ClothBenchAgent",
        "solver": {
            "name": solver_name or case_meta.get("solver", "unavailable"),
            "repository_path_label": "solver_repo",
            "repository_path_private": str(Path(solver_repo).resolve()) if solver_repo else "unavailable",
            "solver_role": _solver_role(case_slug),
            "expected_execution_mode": _expected_execution_mode(mode),
            "physical_logic_modified_allowed": False,
        },
        "case": {
            "case_slug": case_slug or "unavailable",
            "case_family": case_slug or "unavailable",
            "case_display_name": _case_display(case_slug, case_cfg, case_meta),
            "target_use": _target_use(case_slug),
            "built_in_case": case_slug in CASE_DISPLAY_NAMES,
        },
        "canonical_scene": {
            "source": "human_defined",
            "scene_spec_version": case_meta.get("scene_spec_version", scene_data.get("scene_spec_version", "scene-spec-v0.4")),
            "path": "canonical_scene_spec.yaml",
            "required_objects": _required_objects(case_slug),
            "required_actions": _required_actions(case_slug),
            "physical_parameters": {
                "frame_count": effective_frame_count if effective_frame_count is not None else "unavailable",
                "scene_summary": case_meta.get("scene", scene_data.get("scene_name", "unavailable")),
            },
            "boundary_conditions": scene_data.get("boundary_conditions", scene_meta.get("position_relation_contract", "recorded in canonical scene")),
            "contact_requirements": scene_data.get("contact_requirements", "record contact evidence in expected contact window"),
            "motion_requirements": scene_data.get("motion_requirements", "record required scene action traces or unavailable status"),
            "invalid_scene_conditions": scene_data.get("invalid_scene_conditions", _invalid_scene_conditions(case_slug)),
        },
        "experiment_plan": _experiment_plan(case_cfg=case_cfg, case_meta=case_meta, frame_count=effective_frame_count),
        "asset_policy": {
            "asset_manifest": "asset_manifest.yaml",
            "canonical_asset_inventory": "canonical_asset_inventory.csv",
            "solver_reference_asset_inventory": "solver_reference_asset_inventory.csv",
            "asset_format_candidates": "asset_format_candidates.csv",
            "selection_priority": [
                "official_same_format_solver_asset",
                "registered_same_format_candidate",
                "allowed_logged_conversion",
                "requires_author_decision",
            ],
            "silent_geometry_substitution_allowed": False,
            "orientation_check_required": True,
            "conversion_provenance_required": True,
        },
        "environment_policy": {
            "inspect_readme": True,
            "inspect_build_files": True,
            "detect_existing_build_artifact": True,
            "skip_build_if_existing_artifact_valid": True,
            "readme_guided_setup_allowed": True,
            "unbounded_environment_repair_allowed": False,
            "manual_setup_status_allowed": True,
            "required_outputs": ["environment_report.md", "build_artifact_inventory.csv"],
        },
        "execution_policy": {
            "mode": mode,
            "preflight_required": True,
            "short_probe_required": True,
            "formal_execution_requires_probe_pass": True if mode == "execute" else False,
            "max_repair_attempts": 3,
            "evidence_protocol": "frozen-scene-v1",
            "legacy_text_reports_grant_execution": False,
            "formal_combo_timeout_seconds": timeout_seconds,
            "timeout_status": "execution_limited",
            "returncode_zero_means_physical_validity": False,
            "required_outputs": [
                "preflight_check_report.md",
                "probe_execution_log_attempt_0.txt",
                "scene_integrity_attempt_0.csv",
                "execution_log.txt",
                "run_manifest.json",
                "execution_provenance.json",
                "execution_limited_summary.csv",
            ],
        },
        "allowed_agent_actions": list(REQUIRED_ALLOWED_AGENT_ACTIONS),
        "forbidden_physical_modifications": list(REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS),
        "allowed_repair_operations": list(REQUIRED_ALLOWED_REPAIR_OPERATIONS),
        "forbidden_repair_operations": list(REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS),
        "repair_guard_policy": {
            "enabled": True,
            "policy_version": REPAIR_GUARD_POLICY_VERSION,
            "snapshot_path_patterns": list(DEFAULT_REPAIR_SNAPSHOT_PATTERNS),
            "snapshot_exclude_patterns": list(DEFAULT_REPAIR_SNAPSHOT_EXCLUDES),
            "allowed_file_patterns": list(DEFAULT_ALLOWED_REPAIR_FILE_PATTERNS),
            "operation_file_patterns": {
                operation: list(patterns)
                for operation, patterns in DEFAULT_REPAIR_OPERATION_FILE_PATTERNS.items()
            },
            "protected_file_patterns": ["solver_repo:**/*"],
            "protected_fields": list(REQUIRED_PROTECTED_REPAIR_FIELDS),
            "max_snapshot_file_bytes": 2000000,
            "transform_bounds": {
                "translation_delta_max": [2.0, 2.0, 2.0],
                "rotation_delta_max_degrees": [90.0, 90.0, 90.0],
                "scale_ratio_min": 0.5,
                "scale_ratio_max": 2.0,
            },
            "require_structured_transform_manifest": True,
            "required_same_verifier_rules": True,
            "block_formal_execution_on_guard_failure": True,
            "legacy_missing_snapshot_policy": "LEGACY_UNVERIFIABLE",
        },
        "required_evidence_artifacts": _evidence_artifacts(case_slug or "case"),
        "telemetry_contract": {
            "normalized_telemetry_required": True,
            "missing_field_policy": "write_unavailable",
            "not_applicable_policy": "write_not_applicable",
            "required_fields": list(REQUIRED_TELEMETRY_FIELDS),
            "optional_fields": list(OPTIONAL_TELEMETRY_FIELDS),
        },
        "claim_boundary_policy": {
            "agent_validates_physical_correctness": False,
            "returncode_zero_is_execution_status_only": True,
            "diagnostic_proxy_not_strict_penetration": True,
            "timeout_not_method_failure": True,
            "scalability_not_production_scale_proof": True,
            "required_outputs": ["claim_gate_report.md", "claim_gate_summary.csv"],
        },
        "human_review_policy": {
            "required": True,
            "agent_recommendation_allowed": True,
            "agent_final_decision_allowed": False,
            "final_status_values": list(FINAL_STATUS_VALUES),
            "required_outputs": ["execution_human_review.md", "author_decision_template.csv"],
        },
        "paper_use_policy": {
            "completed_run": {"default": "main_text_candidate", "requires_human_review": True},
            "timeout": {"default": "capability_boundary_evidence", "exclude_from_runtime_ranking": True},
            "manual_setup_required": {"default": "environment_limitation"},
            "fail_after_repair": {"default": "mapping_failure_evidence_only"},
            "scene_integrity_failure": {"default": "not_used_as_physical_result"},
            "unsupported_solver_capability": {"default": "capability_boundary_evidence"},
        },
        "contract_validation": {
            "status": "not_validated",
            "report": "contracts/contract_validation_report.json",
        },
    }


def _invalid_scene_conditions(case_slug):
    if case_slug == "creep_test":
        return ["unsupported freefall", "missing inclined support", "no contact evidence in expected contact window"]
    if case_slug == "sharp_edge_drag":
        return ["missing clean wedge or equivalent", "missing hold/drag motion", "no contact evidence during hold/drag window"]
    if case_slug == "multilayer_sphere_contact":
        return [
            "missing fixed central support",
            "missing five distinguishable free layers",
            "missing downward sphere/loading motion trace",
            "off-center support or loading body",
            "no contact evidence in loading window",
        ]
    if case_slug == "gpu_contact_scalability":
        return [
            "Track A low-contact scene substituted for Track C",
            "Track B sharp/wedge-contact scene substituted for Track C",
            "unrelated default GUI scene substituted for Track C",
            "dense contact body missing from Track C mapping",
        ]
    return []


def build_task_contract_from_run_dir(run_dir):
    run_dir = Path(run_dir).resolve()
    manifest = _load_manifest(run_dir)
    workspace = Path(manifest.get("workspace", run_dir / "workspace"))
    case_slug = manifest.get("case")
    case_meta = _case_meta_from_workspace(workspace, case_slug)
    return build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=manifest.get("solver_repo"),
        solver_name=manifest.get("solver_name"),
        case_slug=case_slug,
        canonical_scene=manifest.get("canonical_scene_spec", run_dir / "canonical_scene_spec.yaml"),
        mode=manifest.get("mode", "execute"),
        case_cfg=None,
        case_meta=case_meta,
        frame_count=manifest.get("effective_frame_count"),
        solver_timeout_policy=manifest.get("formal_solver_timeout_policy"),
    )
