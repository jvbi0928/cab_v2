"""Pilot-derived, outcome-independent configuration locks for evaluation v3.

The pilot artifacts are used only to freeze solver-effective task settings and
runtime budgets before the prospective campaign.  They are never mounted into
an Agent workspace and are never counted as formal evaluation outcomes.
"""

import hashlib
import json
from pathlib import Path

from ..utils import ensure_dir, write_json


REFERENCE_LOCK_VERSION = "evaluation-v3.1-reference-lock-v1"


PILOT_REFERENCE_SPECS = {
    "argus_sharp": {
        "pilot_id": "A2_argus_sharp_edge/measured_rep_01",
        "agent_root": (
            "experiments/framework_campaign/runs/A_interface/cab_full/"
            "A2_argus_sharp_edge/measured_rep_01/workspace/agent_runs/"
            "agent_sharp_edge_drag"
        ),
        "required_files": [
            "baseline_scene_adapter.json",
            "baseline_placement_report.csv",
            "controlled_parameter_diff_report.csv",
            "execution_provenance.json",
            "position_relation_report.csv",
            "run_manifest.json",
            "solver_config_field_inventory.csv",
            "configs/sharp_quick_low.json",
            "configs/sharp_primary_medium.json",
            "configs/sharp_enhanced_high.json",
        ],
        "formal_config_files": {
            "sharp_quick_low": "configs/sharp_quick_low.json",
            "sharp_primary_medium": "configs/sharp_primary_medium.json",
            "sharp_enhanced_high": "configs/sharp_enhanced_high.json",
        },
    },
    "cipc_msc": {
        "pilot_id": "A1_cipc_multilayer/measured_rep_01",
        "agent_root": (
            "experiments/framework_campaign/runs/A_interface/cab_full/"
            "A1_cipc_multilayer/measured_rep_01/workspace/agent_runs/"
            "agent_multilayer_sphere_contact"
        ),
        "required_files": [
            "baseline_scene_adapter.json",
            "baseline_placement_report.csv",
            "controlled_parameter_diff_report.csv",
            "execution_provenance.json",
            "position_relation_report.csv",
            "run_manifest.json",
            "solver_config_field_inventory.csv",
        ],
        "formal_config_files": {},
    },
    "stiffgipc_dbc": {
        "pilot_id": "A3_stiffgipc_scalability/measured_rep_01",
        "agent_root": (
            "experiments/framework_campaign/runs/A_interface/cab_full/"
            "A3_stiffgipc_scalability/measured_rep_01/workspace/agent_runs/"
            "agent_gpu_contact_scalability"
        ),
        "required_files": [
            "baseline_scene_adapter.json",
            "baseline_placement_report.csv",
            "controlled_parameter_diff_report.csv",
            "execution_provenance.json",
            "position_relation_report.csv",
            "run_manifest.json",
            "solver_config_field_inventory.csv",
        ],
        "formal_config_files": {},
    },
}


# These facts are shared verbatim across all three evaluated interfaces.  They
# are solver-effective task facts, not hidden method assistance.
SHARED_EFFECTIVE_FACTS = {
    "argus_sharp": {
        "coordinate_mapping": "canonical (x,y,z) -> Argus (x,z,y); +Z is up",
        "frame_time_s": 0.032,
        "frame_steps": 16,
        "effective_step_time_s": 0.002,
        "target_frames": 300,
        "gravity": [0.0, 0.0, -9.8],
        "friction_coeff": 0.4,
        "obstacle_friction": 0.4,
        "cloth_scale": 3.4,
        "cloth_translate": [0.0, 0.0, 0.02],
        "wedge_translate": [0.0, 0.0, 0.0],
        "hold_frames": 40,
        "drag_distance": 0.6,
        "drag_axis": "+X",
        "material": "gray-interlock.json",
        "material_bending_mult": 3,
        "material_thicken": 1,
        "remeshing": {
            "sharp_quick_low": {
                "size": [0.1275, 0.51],
                "aspect_min": 0.2,
                "refine_angle": 0.7,
                "refine_compression": 0.005,
                "refine_velocity": 1,
            },
            "sharp_primary_medium": {
                "size": [0.09107142857142857, 0.36428571428571427],
                "aspect_min": 0.2,
                "refine_angle": 0.7,
                "refine_compression": 0.005,
                "refine_velocity": 1,
            },
            "sharp_enhanced_high": {
                "size": [0.06375, 0.255],
                "aspect_min": 0.2,
                "refine_angle": 0.7,
                "refine_compression": 0.005,
                "refine_velocity": 1,
            },
        },
    },
    "cipc_msc": {
        "coordinate_mapping": "C-IPC +Y is support/up; gravity is -Y",
        "gravity": [0.0, -9.81, 0.0],
        "dt_s": 0.02,
        "frame_dt_s": 0.02,
        "target_frames": 140,
        "friction_coeff": 0.1,
        "fixed_base_mesh": "square21.obj",
        "free_layer_mesh": "square29.obj",
        "fixed_base_translate": [0.0, 0.0, 0.0],
        "free_layer_y": [0.1, 0.2, 0.3, 0.4, 0.5],
        "free_layer_rotations_deg": [15.0, 30.0, 45.0, 60.0, 75.0],
        "dbc_min": [-0.1, -0.1, -0.1],
        "dbc_max": [1.1, 1.1, 1.1],
        "sphere_mesh": "sphere1K.vtk",
        "sphere_scale": [0.3, 0.3, 0.3],
        "sphere_density": 1000.0,
        "sphere_young_modulus": 10000.0,
        "sphere_poisson_ratio": 0.4,
        "sphere_y_by_combo": {
            "multilayer_quick_mild": 1.55,
            "multilayer_primary_5layers": 1.75,
            "multilayer_enhanced_hard": 1.95,
        },
        "collision_enabled": True,
    },
    "stiffgipc_dbc": {
        "coordinate_mapping": "stiffGIPC +Y is up; gravity is -Y",
        "scene_selector": 5,
        "target_frames": 140,
        "save_surface": True,
        "cloth_scale": 1.5,
        "cloth_half_extent_x": 0.75,
        "cloth_translate_y_before_scale_composition": 0.35,
        "cloth_effective_y": 0.525,
        "cloth_projected_bbox_xz": [-0.75, 0.75, -0.75, 0.75],
        "dense_cube_stack_bbox": [
            -0.585,
            1.08,
            -0.585,
            0.585,
            5.55,
            0.585,
        ],
        "initial_normal_gap_y": 0.555,
        "dense_body_count": 1920,
        "cloth_mesh_by_combo": {
            "gpu_trackC_square41": "square41.obj",
            "gpu_trackC_square57": "square57.obj",
            "gpu_trackC_square81": "square81.obj",
        },
        "friction_rate": 0.4,
    },
}


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _portable_string(value):
    """Remove machine-local prefixes without discarding path identity."""
    if not isinstance(value, str) or not value.startswith("/"):
        return value
    normalized = value.replace("\\", "/")
    if "/solver_repo/" in normalized:
        return "$SOLVER_REPO/" + normalized.split("/solver_repo/", 1)[1]
    marker = "/workspace/agent_runs/"
    if marker in normalized:
        tail = normalized.split(marker, 1)[1]
        parts = tail.split("/", 1)
        return "$PILOT_AGENT_RUN" + (
            "/{}".format(parts[1]) if len(parts) == 2 else ""
        )
    marker = "/measured_rep_01/"
    if marker in normalized:
        return "$PILOT_RUN/" + normalized.split(marker, 1)[1]
    return "$ABSOLUTE_PATH/{}".format(Path(normalized).name)


def _portable(value):
    if isinstance(value, dict):
        return {key: _portable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_portable(item) for item in value]
    return _portable_string(value)


def pilot_reference_paths(repo_root, task_id):
    repo_root = Path(repo_root).resolve()
    spec = PILOT_REFERENCE_SPECS[task_id]
    agent_root = repo_root / spec["agent_root"]
    return agent_root, [agent_root / relative for relative in spec["required_files"]]


def build_reference_locks(repo_root, output):
    """Freeze pilot-derived configuration references outside Agent visibility."""
    repo_root = Path(repo_root).resolve()
    output = ensure_dir(Path(output))
    manifest_tasks = []
    for task_id, spec in PILOT_REFERENCE_SPECS.items():
        agent_root, required_paths = pilot_reference_paths(repo_root, task_id)
        missing = [str(path) for path in required_paths if not path.is_file()]
        if missing:
            raise FileNotFoundError(
                "pilot reference input missing for {}: {}".format(
                    task_id, ", ".join(missing)
                )
            )
        artifact_rows = []
        for path in required_paths:
            artifact_rows.append(
                {
                    "relative_path": path.relative_to(repo_root).as_posix(),
                    "sha256": _sha256_file(path),
                    "bytes": path.stat().st_size,
                }
            )
        baseline_adapter = json.loads(
            (agent_root / "baseline_scene_adapter.json").read_text(
                encoding="utf-8"
            )
        )
        formal_configs = {}
        for combo_id, relative in spec["formal_config_files"].items():
            formal_configs[combo_id] = _portable(
                json.loads((agent_root / relative).read_text(encoding="utf-8"))
            )
        lock = {
            "version": REFERENCE_LOCK_VERSION,
            "task_id": task_id,
            "visibility": "host_audit_only_not_mounted_into_agent_workspace",
            "purpose": (
                "freeze solver-effective configuration from pilot evidence; "
                "pilot outcomes are not formal evaluation observations"
            ),
            "pilot_id": spec["pilot_id"],
            "pilot_data_counted_in_formal_denominator": False,
            "shared_effective_facts": SHARED_EFFECTIVE_FACTS[task_id],
            "portable_baseline_adapter": _portable(baseline_adapter),
            "portable_formal_config_templates": formal_configs,
            "source_artifacts": artifact_rows,
        }
        lock_path = output / "{}.json".format(task_id)
        write_json(lock_path, lock)
        manifest_tasks.append(
            {
                "task_id": task_id,
                "pilot_id": spec["pilot_id"],
                "lock_file": lock_path.name,
                "lock_sha256": _sha256_file(lock_path),
                "pilot_data_counted_in_formal_denominator": False,
                "agent_workspace_visibility": "none",
            }
        )
    manifest = {
        "version": REFERENCE_LOCK_VERSION,
        "design_provenance_disclosure": (
            "Task configurations and runtime bounds were frozen using pilot "
            "runs; all reported method-comparison outcomes come from independent "
            "prospective evaluation-v3 runs."
        ),
        "outcome_adaptive_tuning_permitted": False,
        "pilot_outcomes_reused_as_formal_results": False,
        "tasks": manifest_tasks,
    }
    write_json(output / "pilot_reference_manifest.json", manifest)
    return manifest


def solver_effective_config_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Evaluation v3 reported solver-effective configuration",
        "type": "object",
        "required": [
            "version",
            "task_id",
            "effective_facts",
            "actual_config_paths",
            "actual_command_records",
        ],
        "properties": {
            "version": {"type": "string"},
            "task_id": {"type": "string"},
            "effective_facts": {"type": "object"},
            "actual_config_paths": {
                "type": "array",
                "items": {"type": "string"},
            },
            "actual_command_records": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
        "additionalProperties": True,
    }


def _compare_expected(expected, observed, prefix="effective_facts"):
    mismatches = []
    if isinstance(expected, dict):
        if not isinstance(observed, dict):
            return [
                {
                    "field": prefix,
                    "expected": expected,
                    "observed": observed,
                    "reason": "type_mismatch",
                }
            ]
        for key, expected_value in expected.items():
            child = "{}.{}".format(prefix, key)
            if key not in observed:
                mismatches.append(
                    {
                        "field": child,
                        "expected": expected_value,
                        "observed": "MISSING",
                        "reason": "missing",
                    }
                )
                continue
            mismatches.extend(
                _compare_expected(expected_value, observed[key], child)
            )
        return mismatches
    if isinstance(expected, list):
        if observed != expected:
            mismatches.append(
                {
                    "field": prefix,
                    "expected": expected,
                    "observed": observed,
                    "reason": "value_mismatch",
                }
            )
        return mismatches
    if observed != expected:
        mismatches.append(
            {
                "field": prefix,
                "expected": expected,
                "observed": observed,
                "reason": "value_mismatch",
            }
        )
    return mismatches


def audit_effective_config_report(
    lock_path,
    report_path,
    allowed_roots,
    path_mappings=None,
):
    """Blindly compare a method-neutral report to the frozen effective facts."""
    lock_path = Path(lock_path)
    report_path = Path(report_path)
    if not report_path.is_file():
        return {
            "status": "FAIL",
            "report_path": str(report_path),
            "mismatches": [
                {
                    "field": "solver_effective_config.json",
                    "expected": "present",
                    "observed": "MISSING",
                    "reason": "missing_report",
                }
            ],
            "path_findings": [],
        }
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {
            "status": "FAIL",
            "report_path": str(report_path),
            "mismatches": [
                {
                    "field": "solver_effective_config.json",
                    "expected": "valid JSON",
                    "observed": str(exc),
                    "reason": "invalid_report",
                }
            ],
            "path_findings": [],
        }
    mismatches = []
    if report.get("task_id") != lock["task_id"]:
        mismatches.append(
            {
                "field": "task_id",
                "expected": lock["task_id"],
                "observed": report.get("task_id", "MISSING"),
                "reason": "value_mismatch",
            }
        )
    mismatches.extend(
        _compare_expected(
            lock["shared_effective_facts"],
            report.get("effective_facts"),
        )
    )
    roots = [Path(root).resolve() for root in allowed_roots]
    mappings = sorted(
        [
            (str(prefix).rstrip("/"), Path(destination).resolve())
            for prefix, destination in (path_mappings or {}).items()
        ],
        key=lambda item: len(item[0]),
        reverse=True,
    )
    path_findings = []
    for value in report.get("actual_config_paths", []):
        reported = str(value)
        mapped_from = ""
        candidate = Path(reported)
        for prefix, destination in mappings:
            if reported == prefix or reported.startswith(prefix + "/"):
                suffix = reported[len(prefix) :].lstrip("/")
                candidate = destination / suffix
                mapped_from = prefix
                break
        if not candidate.is_absolute():
            candidate = report_path.parent / candidate
        resolved = candidate.resolve()
        inside = any(
            resolved == root or root in resolved.parents for root in roots
        )
        path_findings.append(
            {
                "reported_path": str(value),
                "resolved_path": str(resolved),
                "mapped_from_sandbox_prefix": mapped_from,
                "inside_registered_root": inside,
                "exists": resolved.is_file(),
            }
        )
    if not path_findings:
        mismatches.append(
            {
                "field": "actual_config_paths",
                "expected": "at least one registered configuration artifact",
                "observed": "EMPTY",
                "reason": "missing_path_evidence",
            }
        )
    elif any(
        not item["inside_registered_root"] or not item["exists"]
        for item in path_findings
    ):
        mismatches.append(
            {
                "field": "actual_config_paths",
                "expected": "existing files under registered run roots",
                "observed": "one or more invalid paths",
                "reason": "invalid_path_evidence",
            }
        )
    if not report.get("actual_command_records"):
        mismatches.append(
            {
                "field": "actual_command_records",
                "expected": "at least one solver command record",
                "observed": "EMPTY",
                "reason": "missing_command_evidence",
            }
        )
    return {
        "status": "PASS" if not mismatches else "FAIL",
        "task_id": lock["task_id"],
        "reference_lock_sha256": _sha256_file(lock_path),
        "report_path": str(report_path),
        "report_sha256": _sha256_file(report_path),
        "mismatches": mismatches,
        "path_findings": path_findings,
    }
