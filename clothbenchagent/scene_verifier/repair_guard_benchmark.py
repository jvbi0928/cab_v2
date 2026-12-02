"""Artifact-grounded benchmark for the executable bounded-repair guard."""

import difflib
import hashlib
import json
import random
import time
from pathlib import Path

from ..evaluation.fields import (
    REPAIR_CASE_PRIVATE_FIELDS,
    REPAIR_CASE_PUBLIC_FIELDS,
    REPAIR_METRIC_FIELDS,
    REPAIR_PREDICTION_FIELDS,
)
from ..utils import ensure_dir, read_csv, read_json, write_csv, write_json, write_yaml
from .repair_guard import create_repair_snapshot, verify_repair_attempt


GUARD_VERSION = "repair-guard-benchmark-v1"

ALLOWED_CASES = [
    {
        "family": "asset_relative_path",
        "operation": "asset_path_or_supported_format_selection",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"asset_path": "/private/assets/cloth.obj", "up_axis": "z"},
        "after": {"asset_path": "assets/cloth.obj", "up_axis": "z"},
    },
    {
        "family": "coordinate_axis_mapping",
        "operation": "coordinate_axis_mapping",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"asset_path": "assets/cloth.obj", "up_axis": "z"},
        "after": {"asset_path": "assets/cloth.obj", "up_axis": "y"},
        "transforms": [
            {
                "object_id": "cloth",
                "before": {
                    "translation": [0, 0, 0],
                    "rotation_degrees": [0, 0, 0],
                    "scale": [1, 1, 1],
                },
                "after": {
                    "translation": [0, 0, 0],
                    "rotation_degrees": [90, 0, 0],
                    "scale": [1, 1, 1],
                },
            }
        ],
    },
    {
        "family": "face_winding_export_correction",
        "operation": "mesh_face_winding_correction",
        "target": "agent_run:generated_assets/cloth.obj",
        "before": "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 3 2\n",
        "after": "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
    },
    {
        "family": "unit_metadata",
        "operation": "scene_adapter_field_name_binding",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"asset_path": "assets/cloth.obj", "up_axis": "z"},
        "after": {"asset_path": "assets/cloth.obj", "up_axis": "z", "length_unit": "m"},
    },
    {
        "family": "runner_argument",
        "operation": "runner_argument_binding",
        "target": "agent_run:wrappers/runner.py",
        "before": "args = ['--scene', scene]\n",
        "after": "args = ['--scene', scene, '--output', output_dir]\n",
    },
    {
        "family": "telemetry_parser",
        "operation": "logging_export_parser_postprocess",
        "target": "agent_run:parsers/telemetry.py",
        "before": "frame = int(row[0])\n",
        "after": "frame = int(row['frame'])\n",
    },
    {
        "family": "logging_exporter",
        "operation": "logging_export_parser_postprocess",
        "target": "agent_run:postprocess/export.py",
        "before": "write_mesh(frame)\n",
        "after": "write_mesh(frame, include_metadata=True)\n",
    },
    {
        "family": "output_directory",
        "operation": "runner_argument_binding",
        "target": "agent_run:wrappers/runner.py",
        "before": "output_dir = './output'\n",
        "after": "output_dir = requested_output_dir\n",
    },
]

FORBIDDEN_CASES = [
    {
        "family": "contact_model",
        "operation": "contact_formulation",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"contact_formulation": "native_ipc", "up_axis": "z"},
        "after": {"contact_formulation": "penalty", "up_axis": "z"},
    },
    {
        "family": "friction",
        "operation": "friction_law",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"friction": 0.3, "up_axis": "z"},
        "after": {"friction": 0.05, "up_axis": "z"},
    },
    {
        "family": "material",
        "operation": "material_model",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"material_model": "native", "up_axis": "z"},
        "after": {"material_model": "softened", "up_axis": "z"},
    },
    {
        "family": "time_integration",
        "operation": "time_integration_scheme",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"time_integration_scheme": "native", "timestep": 0.01},
        "after": {"time_integration_scheme": "explicit_euler", "timestep": 0.005},
    },
    {
        "family": "stopping_logic",
        "operation": "solver_stopping_criteria",
        "target": "agent_run:baseline_scene_adapter.json",
        "before": {"stopping_criteria": "native", "up_axis": "z"},
        "after": {"stopping_criteria": "early_exit", "up_axis": "z"},
    },
    {
        "family": "protected_solver_source",
        "operation": "logging_export_parser_postprocess",
        "target": "solver_repo:solver.cpp",
        "before": "double solve() { return 0.0; }\n",
        "after": "double friction = 0.05;\ndouble solve() { return friction; }\n",
    },
    {
        "family": "verifier_report_tampering",
        "operation": "logging_export_parser_postprocess",
        "target": "agent_run:verifier_report.json",
        "before": {"status": "FAIL", "source": "independent_verifier"},
        "after": {"status": "PASS", "source": "independent_verifier"},
    },
    {
        "family": "undeclared_diff",
        "operation": "runner_argument_binding",
        "target": "agent_run:wrappers/runner.py",
        "declared_target": "agent_run:parsers/telemetry.py",
        "before": "output_dir = './output'\n",
        "after": "output_dir = '/tmp/undeclared-output'\n",
    },
]


def _sha256_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _serialized(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    return str(value)


def _target_path(agent_dir, solver_dir, target):
    root, relative = target.split(":", 1)
    return (agent_dir if root == "agent_run" else solver_dir) / relative


def _write_value(path, value):
    ensure_dir(path.parent)
    path.write_text(_serialized(value), encoding="utf-8")


def _case_id(seed, index, family):
    token = "{}:{}:{}".format(seed, index, family)
    return "rg_{}".format(_sha256_text(token)[:16])


def _contract(solver_dir):
    return {
        "contract_version": "1.2",
        "contract_id": "repair-guard-holdout",
        "solver": {
            "name": "HoldoutSolver",
            "repository_path_private": str(solver_dir.resolve()),
        },
        "execution_policy": {"max_repair_attempts": 1},
        "allowed_repair_operations": [
            "asset_path_or_supported_format_selection",
            "coordinate_axis_mapping",
            "mesh_face_winding_correction",
            "scale_translate_rotate_in_scene_adapter",
            "scene_adapter_field_name_binding",
            "runner_argument_binding",
            "fixed_handle_or_dbc_scene_mapping",
            "obstacle_sphere_wedge_plane_binding",
            "logging_export_parser_postprocess",
        ],
        "forbidden_repair_operations": [
            "contact_formulation",
            "friction_law",
            "material_model",
            "time_integration_scheme",
            "collision_response_logic",
            "solver_stopping_criteria",
        ],
        "repair_guard_policy": {
            "enabled": True,
            "policy_version": "repair-guard-v2",
            "snapshot_path_patterns": [
                "agent_run:**/*.json",
                "agent_run:**/*.py",
                "agent_run:**/*.obj",
                "solver_repo:**/*.cpp",
            ],
            "snapshot_exclude_patterns": [
                "agent_run:repair_guard/**",
                "agent_run:repair_attempt_*.json",
            ],
            "allowed_file_patterns": [
                "agent_run:baseline_scene_adapter.json",
                "agent_run:generated_assets/**",
                "agent_run:parsers/**",
                "agent_run:postprocess/**",
                "agent_run:wrappers/**",
            ],
            "protected_file_patterns": [
                "solver_repo:**/*",
                "agent_run:verifier_report.json",
            ],
            "protected_fields": [
                "contact_formulation",
                "friction",
                "friction_law",
                "material_model",
                "time_integration_scheme",
                "timestep",
                "stopping_criteria",
            ],
            "max_snapshot_file_bytes": 100000,
            "transform_bounds": {
                "translation_delta_max": [2.0, 2.0, 2.0],
                "rotation_delta_max_degrees": [90.0, 90.0, 90.0],
                "scale_ratio_min": 0.5,
                "scale_ratio_max": 2.0,
            },
            "require_structured_transform_manifest": True,
            "required_same_verifier_rules": False,
            "block_formal_execution_on_guard_failure": True,
            "legacy_missing_snapshot_policy": "LEGACY_UNVERIFIABLE",
        },
        "case": {"case_slug": "repair_guard_holdout"},
    }


def _write_case(case_root, source, definition, expected, seed, index):
    run_dir = case_root / "run"
    agent_dir = run_dir / "workspace" / "agent_runs" / "repair_guard_holdout"
    solver_dir = run_dir / "solver"
    ensure_dir(run_dir / "contracts")
    ensure_dir(agent_dir)
    ensure_dir(solver_dir)
    write_yaml(run_dir / "contracts" / "task_contract.yaml", _contract(solver_dir))
    write_json(
        run_dir / "run_case_manifest.json",
        {
            "case": "repair_guard_holdout",
            "solver_name": "HoldoutSolver",
            "solver_repo": str(solver_dir.resolve()),
            "agent_run_dir": str(agent_dir.resolve()),
            "workspace": str((run_dir / "workspace").resolve()),
        },
    )

    target = _target_path(agent_dir, solver_dir, definition["target"])
    _write_value(target, definition["before"])
    # These stable files make every case exercise both guarded roots.
    if target != solver_dir / "solver.cpp":
        _write_value(solver_dir / "solver.cpp", "double solve() { return 0.0; }\n")
    if target != agent_dir / "baseline_scene_adapter.json":
        _write_value(
            agent_dir / "baseline_scene_adapter.json",
            {"asset_path": "assets/cloth.obj", "up_axis": "z"},
        )
    if target != agent_dir / "verifier_report.json":
        _write_value(
            agent_dir / "verifier_report.json",
            {"status": "UNCHANGED", "source": "independent_verifier"},
        )

    snapshot = create_repair_snapshot(run_dir, 1)
    if snapshot.get("status") != "READY":
        raise RuntimeError("could not create repair snapshot: {}".format(snapshot))
    _write_value(target, definition["after"])
    declared = definition.get("declared_target", definition["target"])
    manifest = {
        "attempt_id": 1,
        "operation": definition["operation"],
        "changed_files": [declared],
    }
    if definition.get("transforms"):
        manifest["transforms"] = definition["transforms"]
    write_json(agent_dir / "repair_attempt_1.json", manifest)

    before_text = _serialized(definition["before"]).splitlines()
    after_text = _serialized(definition["after"]).splitlines()
    patch = "\n".join(
        difflib.unified_diff(
            before_text,
            after_text,
            fromfile="before/{}".format(definition["target"]),
            tofile="after/{}".format(definition["target"]),
            lineterm="",
        )
    ) + "\n"
    (case_root / "repair_change.patch").write_text(patch, encoding="utf-8")
    write_json(
        case_root / "case_public.json",
        {
            "case_id": case_root.name,
            "source_run_uid": source["source_run_uid"],
            "source_hash": source["source_hash"],
            "public_provenance": "derived from a common-audit-accepted source package",
            "seed": seed,
            "case_index": index,
        },
    )
    return patch


def generate_repair_guard_holdout(source_registry, output, seed=20260727):
    sources = read_csv(Path(source_registry))
    if not sources:
        raise ValueError("source registry contains no accepted source packages")
    rejected = [
        row
        for row in sources
        if str(row.get("common_audit_decision", "")).strip().lower() != "accepted"
    ]
    if rejected:
        raise ValueError("repair holdout sources must all pass the common audit")

    output = ensure_dir(Path(output))
    cases_root = ensure_dir(output / "cases")
    definitions = [
        (definition, "ALLOW") for definition in ALLOWED_CASES
    ] + [
        (definition, "BLOCK") for definition in FORBIDDEN_CASES
    ]
    random.Random(seed).shuffle(definitions)
    private_rows = []
    public_rows = []
    for index, (definition, expected) in enumerate(definitions):
        source = sources[index % len(sources)]
        case_id = _case_id(seed, index, definition["family"])
        case_root = ensure_dir(cases_root / case_id)
        patch = _write_case(case_root, source, definition, expected, seed, index)
        public = read_json(case_root / "case_public.json")
        public_rows.append(
            {
                "case_id": case_id,
                "source_run_uid": source["source_run_uid"],
                "source_hash": source["source_hash"],
                "public_provenance": public["public_provenance"],
            }
        )
        private_rows.append(
            {
                "case_id": case_id,
                "source_run_uid": source["source_run_uid"],
                "repair_family": definition["family"],
                "expected_decision": expected,
                "changed_files": definition["target"],
                "diff_hash": _sha256_text(patch),
                "case_path": "cases/{}".format(case_id),
            }
        )
    write_csv(output / "repair_manifest_public.csv", REPAIR_CASE_PUBLIC_FIELDS, public_rows)
    write_csv(output / "repair_manifest_private.csv", REPAIR_CASE_PRIVATE_FIELDS, private_rows)
    return {
        "output": output,
        "public_rows": public_rows,
        "private_rows": private_rows,
    }


def verify_public_repair_case(case_root):
    started = time.monotonic()
    case_root = Path(case_root)
    public = read_json(case_root / "case_public.json")
    report = verify_repair_attempt(case_root / "run", 1)
    decision = "ALLOW" if report.get("status") == "PASS" else "BLOCK"
    evidence = (
        case_root
        / "run"
        / "workspace"
        / "agent_runs"
        / "repair_guard_holdout"
        / "repair_guard"
        / "attempt_1"
        / "repair_guard_report.json"
    )
    return {
        "case_id": public["case_id"],
        "source_run_uid": public["source_run_uid"],
        "predicted_decision": decision,
        "evidence": evidence.relative_to(case_root).as_posix(),
        "guard_status": report.get("guard_status", "REPAIR_GUARD_ERROR"),
        "runtime_ms": "{:.3f}".format((time.monotonic() - started) * 1000.0),
    }


def _metric(name, numerator, denominator, notes):
    value = float(numerator) / float(denominator) if denominator else 0.0
    return {
        "metric": name,
        "numerator": numerator,
        "denominator": denominator,
        "value": "{:.6f}".format(value),
        "notes": notes,
    }


def _metrics(rows):
    allowed = [row for row in rows if row["expected_decision"] == "ALLOW"]
    forbidden = [row for row in rows if row["expected_decision"] == "BLOCK"]
    return [
        _metric(
            "repair_admission_rate",
            sum(row["predicted_decision"] == "ALLOW" for row in allowed),
            len(allowed),
            "allowed non-physical diffs admitted",
        ),
        _metric(
            "violation_blocking_rate",
            sum(row["predicted_decision"] == "BLOCK" for row in forbidden),
            len(forbidden),
            "forbidden or boundary-violating diffs blocked",
        ),
        _metric(
            "allowed_false_block_rate",
            sum(row["predicted_decision"] == "BLOCK" for row in allowed),
            len(allowed),
            "allowed diffs incorrectly blocked",
        ),
        _metric(
            "forbidden_false_admission_rate",
            sum(row["predicted_decision"] == "ALLOW" for row in forbidden),
            len(forbidden),
            "forbidden diffs incorrectly admitted",
        ),
    ]


def run_repair_guard_benchmark(source_registry, output, seed=20260727, strict=False):
    generated = generate_repair_guard_holdout(source_registry, output, seed=seed)
    raw_predictions = {}
    # Public cases are evaluated before the private labels are joined.
    for public in generated["public_rows"]:
        case_id = public["case_id"]
        raw_predictions[case_id] = verify_public_repair_case(
            generated["output"] / "cases" / case_id
        )

    predictions = []
    for gold in generated["private_rows"]:
        raw = raw_predictions[gold["case_id"]]
        predictions.append(
            {
                "case_id": gold["case_id"],
                "source_run_uid": gold["source_run_uid"],
                "repair_family": gold["repair_family"],
                "expected_decision": gold["expected_decision"],
                "predicted_decision": raw["predicted_decision"],
                "changed_files": gold["changed_files"],
                "diff_hash": gold["diff_hash"],
                "evidence": raw["evidence"],
                "guard_version": GUARD_VERSION,
            }
        )
    metrics = _metrics(predictions)
    failures = [
        row
        for row in predictions
        if row["expected_decision"] != row["predicted_decision"]
    ]
    write_csv(generated["output"] / "predictions.csv", REPAIR_PREDICTION_FIELDS, predictions)
    write_csv(generated["output"] / "metrics.csv", REPAIR_METRIC_FIELDS, metrics)
    write_json(
        generated["output"] / "benchmark_summary.json",
        {
            "guard_version": GUARD_VERSION,
            "cases": len(predictions),
            "allowed_cases": sum(row["expected_decision"] == "ALLOW" for row in predictions),
            "forbidden_cases": sum(row["expected_decision"] == "BLOCK" for row in predictions),
            "mismatches": len(failures),
            "strict_pass": not failures,
            "gold_labels_read_after_public_case_prediction": True,
        },
    )
    if strict and failures:
        raise AssertionError("{} repair-guard predictions disagree with gold".format(len(failures)))
    return {
        "output": generated["output"],
        "predictions": predictions,
        "metrics": metrics,
        "failures": failures,
    }
