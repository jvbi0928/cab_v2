"""Create label-isolated, artifact-grounded verifier holdout cases."""

import hashlib
import json
import random
import shutil
from pathlib import Path

from ..evaluation.fields import (
    MUTATION_PRIVATE_FIELDS,
    MUTATION_PUBLIC_FIELDS,
)
from ..utils import ensure_dir, read_csv, write_csv, write_json


AXES = ["V{}".format(index) for index in range(1, 10)]
AXIS_PATTERNS = {
    "V1": [
        "scene_verification/scene_action_score.csv",
        "paper_tables/table_scene_action_verification.csv",
    ],
    "V2": ["run_cards/*.json", "paper_tables/table_benchmark_run_cards.csv"],
    "V3": [
        "paper_tables/table_scene_integrity_check.csv",
        "scene_verification/scene_action_score.csv",
    ],
    "V4": [
        "agent_understanding/*/position_relation_report.csv",
        "agent_understanding/*/baseline_placement_report.csv",
    ],
    "V5": [
        "agent_understanding/*/*motion*trace*.csv",
        "scene_verification/scene_action_score.csv",
    ],
    "V6": [
        "scene_verification/scene_action_score.csv",
        "paper_tables/table_scene_action_verification.csv",
    ],
    "V7": [
        "paper_tables/table_scene_integrity_check.csv",
        "scene_verification/scene_action_summary.csv",
    ],
    "V8": [
        "execution_limited/execution_limited_summary.csv",
        "paper_tables/table_execution_limited_summary.csv",
    ],
    "V9": [
        "normalized_telemetry/telemetry_index.csv",
        "artifact_manifest_v6.csv",
        "artifact_manifest.csv",
    ],
}
CONTROL_FAMILIES = [
    "camera_metadata_change",
    "nonsemantic_file_rename_record",
    "legal_resolution_metadata",
    "unrelated_log_field",
    "exporter_path_mapping",
    "coordinate_unit_mapping",
]


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tree_hash(root):
    root = Path(root)
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(_sha256_file(path).encode("ascii"))
    return digest.hexdigest()


def _find_axis_target(package, axis):
    package = Path(package)
    for pattern in AXIS_PATTERNS[axis]:
        for path in sorted(package.glob(pattern)):
            if path.is_file() and path.stat().st_size > 0:
                return path
    return None


def build_audit_contract(source_package):
    source_package = Path(source_package)
    checks = []
    for axis in AXES:
        target = _find_axis_target(source_package, axis)
        if not target:
            continue
        checks.append(
            {
                "audit_axis": axis,
                "relative_path": target.relative_to(source_package).as_posix(),
                "sha256": _sha256_file(target),
                "bytes": target.stat().st_size,
            }
        )
    return {
        "contract_version": "artifact-holdout-contract-v1",
        "source_package_hash": _tree_hash(source_package),
        "checks": checks,
        "minimum_axis_coverage": 9,
    }


def _corrupt_file(path, axis):
    path = Path(path)
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        if axis == "V2":
            data["combo_id"] = "resolution_mismatch_999"
        elif axis == "V8":
            data["execution_status"] = "incomplete"
            data["frames_completed"] = 1
        else:
            data["semantic_status"] = "corrupted"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if "PASS" in text:
        text = text.replace("PASS", "FAIL", 1)
    elif "completed" in text:
        text = text.replace("completed", "incomplete", 1)
    else:
        text += "\nsemantic_corruption,{}\n".format(axis)
    path.write_text(text, encoding="utf-8")


def _control_change(package, family):
    metadata = ensure_dir(Path(package) / "supplemental_metadata")
    payloads = {
        "camera_metadata_change": {
            "camera": {"azimuth_deg": 35, "elevation_deg": 20},
            "semantic_effect": "none",
        },
        "nonsemantic_file_rename_record": {
            "renamed_from": "supplemental_note.txt",
            "renamed_to": "supplemental_note_public.txt",
            "semantic_effect": "none",
        },
        "legal_resolution_metadata": {
            "resolution_setting": "declared_supported_tier",
            "semantic_effect": "none",
        },
        "unrelated_log_field": {
            "additional_log_field": "export_host_label",
            "semantic_effect": "none",
        },
        "exporter_path_mapping": {
            "exporter_path": "outputs/public_case",
            "traceability_preserved": True,
        },
        "coordinate_unit_mapping": {
            "axis_mapping": "source-documented",
            "unit_scale": 1.0,
            "semantic_effect": "none",
        },
    }
    path = metadata / "package_metadata.json"
    write_json(path, payloads[family])
    return path


def _diff_hash(before, after, relative_path):
    payload = "{}|{}|{}".format(before, after, relative_path)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def generate_artifact_holdout(
    source_registry,
    output,
    seed=20260727,
    invalid_per_axis=2,
    valid_controls=6,
):
    source_rows = read_csv(Path(source_registry))
    if not source_rows:
        raise ValueError("source registry is empty: {}".format(source_registry))
    for row in source_rows:
        package = Path(row.get("source_package_path", ""))
        if not package.exists():
            raise ValueError("source package is missing: {}".format(package))
    output = ensure_dir(Path(output))
    cases_root = output / "cases"
    if cases_root.exists():
        shutil.rmtree(str(cases_root))
    ensure_dir(cases_root)
    rng = random.Random(int(seed))
    private_rows = []
    public_rows = []
    used_ids = set()

    def next_case_id():
        while True:
            value = "case_{:08x}".format(rng.getrandbits(32))
            if value not in used_ids:
                used_ids.add(value)
                return value

    invalid_index = 0
    for axis in AXES:
        for mutation_index in range(int(invalid_per_axis)):
            source = source_rows[invalid_index % len(source_rows)]
            invalid_index += 1
            case_id = next_case_id()
            case_root = ensure_dir(cases_root / case_id)
            package = case_root / "package"
            shutil.copytree(source["source_package_path"], str(package))
            contract = build_audit_contract(Path(source["source_package_path"]))
            target_spec = next(
                (item for item in contract["checks"] if item["audit_axis"] == axis),
                None,
            )
            if not target_spec:
                raise ValueError("source package lacks {} evidence".format(axis))
            target = package / target_spec["relative_path"]
            before = _sha256_file(target)
            family = "evidence_removed" if mutation_index % 2 == 0 else "semantic_value_corrupted"
            if family == "evidence_removed":
                target.unlink()
                after = "missing"
            else:
                _corrupt_file(target, axis)
                after = _sha256_file(target)
            write_json(case_root / "audit_contract.json", contract)
            write_json(
                case_root / "case_public.json",
                {
                    "case_id": case_id,
                    "source_run_uid": source["source_run_uid"],
                    "source_hash": source["source_hash"],
                    "public_provenance": "artifact-grounded copied package",
                },
            )
            diff_hash = _diff_hash(before, after, target_spec["relative_path"])
            private_rows.append(
                {
                    "case_id": case_id,
                    "source_run_uid": source["source_run_uid"],
                    "source_hash": source["source_hash"],
                    "audit_axis": axis,
                    "mutation_family": family,
                    "expected_label": "INVALID",
                    "changed_files": target_spec["relative_path"],
                    "diff_hash": diff_hash,
                    "case_path": str(case_root),
                }
            )
            public_rows.append(
                {
                    "case_id": case_id,
                    "source_run_uid": source["source_run_uid"],
                    "source_hash": source["source_hash"],
                    "public_provenance": "artifact-grounded copied package",
                }
            )

    for control_index in range(int(valid_controls)):
        source = source_rows[control_index % len(source_rows)]
        family = CONTROL_FAMILIES[control_index % len(CONTROL_FAMILIES)]
        case_id = next_case_id()
        case_root = ensure_dir(cases_root / case_id)
        package = case_root / "package"
        shutil.copytree(source["source_package_path"], str(package))
        contract = build_audit_contract(Path(source["source_package_path"]))
        changed = _control_change(package, family)
        relative = changed.relative_to(package).as_posix()
        after = _sha256_file(changed)
        write_json(case_root / "audit_contract.json", contract)
        write_json(
            case_root / "case_public.json",
            {
                "case_id": case_id,
                "source_run_uid": source["source_run_uid"],
                "source_hash": source["source_hash"],
                "public_provenance": "artifact-grounded copied package",
            },
        )
        diff_hash = _diff_hash("missing", after, relative)
        private_rows.append(
            {
                "case_id": case_id,
                "source_run_uid": source["source_run_uid"],
                "source_hash": source["source_hash"],
                "audit_axis": "CONTROL",
                "mutation_family": family,
                "expected_label": "VALID",
                "changed_files": relative,
                "diff_hash": diff_hash,
                "case_path": str(case_root),
            }
        )
        public_rows.append(
            {
                "case_id": case_id,
                "source_run_uid": source["source_run_uid"],
                "source_hash": source["source_hash"],
                "public_provenance": "artifact-grounded copied package",
            }
        )
    write_csv(output / "mutation_manifest_private.csv", MUTATION_PRIVATE_FIELDS, private_rows)
    write_csv(output / "mutation_manifest_public.csv", MUTATION_PUBLIC_FIELDS, public_rows)
    return {
        "output": output,
        "private_rows": private_rows,
        "public_rows": public_rows,
    }
