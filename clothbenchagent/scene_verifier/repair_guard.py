"""Contract-driven bounded-repair enforcement.

The guard snapshots repair-relevant solver/adapter files before an attempt,
computes a real post-repair diff, checks the task-contract allowlist and
protected fields, validates declared transform bounds, verifies that the same
probe rule set was rerun, and writes the formal-execution gate decision.
"""

import argparse
import difflib
import fnmatch
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

from ..capability_graph import find_agent_run_dir
from ..contracts import load_contract
from ..contracts.fields import DEFAULT_REPAIR_OPERATION_FILE_PATTERNS
from ..utils import ensure_dir, read_csv, read_json, read_text, write_csv, write_json


REPAIR_GUARD_SUMMARY_FIELDS = [
    "attempt_id",
    "status",
    "guard_status",
    "operation",
    "changed_file_count",
    "protected_diff_count",
    "path_violation_count",
    "transform_bounds_status",
    "verifier_rule_set_status",
    "formal_execution_allowed",
    "report_artifact",
    "notes",
]

REPAIR_ARTIFACT_PATTERNS = [
    "scene_adapter_patch_summary_attempt_*.csv",
    "scene_repair_diagnosis_attempt_*.md",
    "probe_execution_log_attempt_*.txt",
    "scene_integrity_attempt_*.csv",
]

COMMON_EXCLUDED_DIRS = {
    ".git",
    "__pycache__",
    "build",
    "_build",
    "outputs",
    "output",
    "frames",
    "meshes",
    "repair_guard",
}

REPAIR_GUARD_RUNTIME_ARTIFACTS = {
    "formal_execution_gate.json",
    "repair_guard_summary.csv",
}


def _load_yaml(path):
    if not path.exists() or yaml is None:
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return data if isinstance(data, dict) else {}


def _is_agent_dir(path):
    return any((path / name).exists() for name in ["agent_task_spec.yaml", "task_contract.yaml", "scene_repair_summary.csv"])


def _context(run_dir):
    root = Path(run_dir).resolve()
    agent_dir = root if _is_agent_dir(root) else find_agent_run_dir(root)
    contract = {}
    contract_path = None
    for candidate in [
        root / "contracts" / "task_contract.yaml",
        root / "task_contract.yaml",
        agent_dir / "task_contract.yaml",
    ]:
        if candidate.exists():
            contract_path = candidate
            contract = load_contract(candidate)
            break
    manifest = read_json(root / "run_case_manifest.json") if (root / "run_case_manifest.json").exists() else {}
    solver_value = (contract.get("solver") or {}).get("repository_path_private") or manifest.get("solver_repo")
    if not solver_value or str(solver_value).lower() in ("unavailable", "none"):
        task_spec = _load_yaml(agent_dir / "agent_task_spec.yaml")
        solver_value = task_spec.get("solver_repo")
    solver_repo = None
    if solver_value and str(solver_value).lower() not in ("unavailable", "none"):
        candidate = Path(solver_value).expanduser()
        if candidate.exists():
            solver_repo = candidate.resolve()
    return {
        "root": root,
        "agent_dir": agent_dir.resolve(),
        "contract": contract,
        "contract_path": contract_path,
        "solver_repo": solver_repo,
    }


def _verification_root(context):
    candidates = [context["root"], context["agent_dir"]]
    candidates.extend(context["agent_dir"].parents)
    if context.get("contract_path") and context["contract_path"].parent.name == "contracts":
        candidates.insert(0, context["contract_path"].parent.parent)
    seen = set()
    for candidate in candidates:
        candidate = Path(candidate).resolve()
        if candidate in seen:
            continue
        seen.add(candidate)
        if (candidate / "run_case_manifest.json").exists():
            return candidate
    return context["root"]


def _policy(context):
    value = context["contract"].get("repair_guard_policy")
    return value if isinstance(value, dict) else {}


def _attempt_number(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return -1


def _max_attempts(context):
    value = (context["contract"].get("execution_policy") or {}).get("max_repair_attempts", 0)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256_text(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _glob_match(value, pattern):
    if fnmatch.fnmatchcase(value, pattern):
        return True
    if pattern.startswith("**/") and fnmatch.fnmatchcase(value, pattern[3:]):
        return True
    try:
        return Path(value).match(pattern)
    except Exception:
        return False


def _matches(key, patterns):
    root_label, relative = key.split(":", 1)
    for pattern in patterns or []:
        text = str(pattern)
        if ":" in text:
            pattern_root, pattern_relative = text.split(":", 1)
            if pattern_root != root_label:
                continue
            if _glob_match(relative, pattern_relative):
                return True
        elif _glob_match(relative, text) or _glob_match(key, text):
            return True
    return False


def _roots(context):
    roots = [("agent_run", context["agent_dir"])]
    if context.get("solver_repo"):
        roots.append(("solver_repo", context["solver_repo"]))
    return roots


def _inventory(context, snapshot_dir=None):
    policy = _policy(context)
    include = []
    for pattern_group in [
        policy.get("snapshot_path_patterns", []),
        policy.get("allowed_file_patterns", []),
        policy.get("protected_file_patterns", []),
    ]:
        for pattern in pattern_group or []:
            if pattern not in include:
                include.append(pattern)
    exclude = policy.get("snapshot_exclude_patterns", []) or []
    max_size = int(policy.get("max_snapshot_file_bytes", 2000000) or 2000000)
    records = {}
    for root_label, base in _roots(context):
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            is_symlink = path.is_symlink()
            if not is_symlink and not path.is_file():
                continue
            relative = path.relative_to(base).as_posix()
            if any(part in COMMON_EXCLUDED_DIRS for part in Path(relative).parts):
                continue
            if root_label == "agent_run" and relative in REPAIR_GUARD_RUNTIME_ARTIFACTS:
                continue
            key = "{}:{}".format(root_label, relative)
            if include and not _matches(key, include):
                continue
            if _matches(key, exclude):
                continue
            if is_symlink:
                try:
                    link_target = os.readlink(str(path))
                except OSError:
                    continue
                records[key] = {
                    "root": root_label,
                    "relative_path": relative,
                    "size_bytes": len(link_target.encode("utf-8")),
                    "sha256": _sha256_text(link_target),
                    "content_snapshot": "unavailable",
                    "file_type": "symlink",
                    "link_target": link_target,
                }
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            record = {
                "root": root_label,
                "relative_path": relative,
                "size_bytes": size,
                "sha256": _sha256(path),
                "content_snapshot": "unavailable",
                "file_type": "file",
            }
            if snapshot_dir is not None and size <= max_size:
                target = snapshot_dir / "files" / root_label / relative
                ensure_dir(target.parent)
                shutil.copy2(str(path), str(target))
                record["content_snapshot"] = target.relative_to(snapshot_dir).as_posix()
            records[key] = record
    return records


def _operation_file_patterns(policy, operation):
    configured = policy.get("operation_file_patterns")
    if isinstance(configured, dict) and isinstance(configured.get(operation), list):
        return configured.get(operation) or []
    return DEFAULT_REPAIR_OPERATION_FILE_PATTERNS.get(operation, [])


def _path_within(path, base):
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def _normalize_manifest_changed_file(context, value, actual_keys):
    text = str(value or "").strip().replace("\\", "/")
    if not text:
        return None, "repair manifest contains an empty changed_files entry"
    roots = dict(_roots(context))
    if ":" in text and not Path(text).is_absolute():
        root_label, relative = text.split(":", 1)
        if root_label not in roots:
            return None, "repair manifest changed_files uses unknown root '{}'".format(root_label)
        relative = relative.lstrip("/")
        if not relative or ".." in Path(relative).parts:
            return None, "repair manifest changed_files contains an unsafe path '{}'".format(text)
        return "{}:{}".format(root_label, relative), None

    candidate = Path(text).expanduser()
    if candidate.is_absolute():
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        matches = []
        for root_label, base in roots.items():
            if _path_within(resolved, base):
                matches.append("{}:{}".format(root_label, resolved.relative_to(base).as_posix()))
        if len(matches) == 1:
            return matches[0], None
        return None, "repair manifest changed_files path is outside or ambiguous across guarded roots: '{}'".format(text)

    relative = text
    while relative.startswith("./"):
        relative = relative[2:]
    for prefix in ["agent_run/", "solver_repo/"]:
        if relative.startswith(prefix):
            return "{}:{}".format(prefix[:-1], relative[len(prefix):]), None
    candidates = ["{}:{}".format(root_label, relative) for root_label in roots]
    actual_matches = [key for key in candidates if key in actual_keys]
    if len(actual_matches) == 1:
        return actual_matches[0], None
    existing_matches = []
    for key in candidates:
        path = _current_path(context, key)
        if path is not None and (path.exists() or path.is_symlink()):
            existing_matches.append(key)
    if len(existing_matches) == 1:
        return existing_matches[0], None
    policy = _policy(context)
    bounded_matches = [
        key for key in candidates
        if _matches(key, policy.get("allowed_file_patterns", []))
        or _matches(key, policy.get("protected_file_patterns", []))
    ]
    if len(bounded_matches) == 1:
        return bounded_matches[0], None
    return None, "repair manifest changed_files path is ambiguous; use an agent_run: or solver_repo: prefix: '{}'".format(text)


def _manifest_diff_violations(context, manifest_data, changed, operation, policy):
    raw = manifest_data.get("changed_files") if isinstance(manifest_data, dict) else None
    if not isinstance(raw, list) or not raw:
        return ["repair manifest must declare a non-empty changed_files list"], []
    actual_keys = {item["key"] for item in changed}
    declared_keys = set()
    violations = []
    for value in raw:
        if isinstance(value, dict):
            value = value.get("path") or value.get("file") or value.get("relative_path")
        key, error = _normalize_manifest_changed_file(context, value, actual_keys)
        if error:
            violations.append(error)
        elif key:
            declared_keys.add(key)
    for key in sorted(actual_keys - declared_keys):
        violations.append("actual repair diff was not declared in changed_files: {}".format(key))
    for key in sorted(declared_keys - actual_keys):
        violations.append("declared changed_files entry has no matching repair diff: {}".format(key))
    operation_patterns = _operation_file_patterns(policy, operation)
    if not operation_patterns:
        violations.append("declared operation has no operation-specific file boundary: {}".format(operation))
    else:
        for key in sorted(actual_keys):
            if not _matches(key, operation_patterns):
                violations.append("actual repair diff is incompatible with operation '{}': {}".format(operation, key))
    return violations, sorted(declared_keys)


def _snapshot_root(context, attempt_id):
    return context["agent_dir"] / "repair_guard" / "attempt_{}".format(attempt_id)


def _report_path(context, attempt_id):
    return _snapshot_root(context, attempt_id) / "repair_guard_report.json"


def _summary_path(context):
    return context["agent_dir"] / "repair_guard_summary.csv"


def _write_summary(context, report):
    path = _summary_path(context)
    rows = [row for row in read_csv(path) if str(row.get("attempt_id")) != str(report.get("attempt_id"))]
    rows.append(
        {
            "attempt_id": report.get("attempt_id", "unavailable"),
            "status": report.get("status", "FAIL"),
            "guard_status": report.get("guard_status", "REPAIR_GUARD_ERROR"),
            "operation": report.get("operation", "unavailable"),
            "changed_file_count": report.get("changed_file_count", 0),
            "protected_diff_count": len(report.get("protected_field_violations", [])),
            "path_violation_count": len(report.get("path_violations", [])),
            "transform_bounds_status": report.get("transform_bounds_status", "UNAVAILABLE"),
            "verifier_rule_set_status": report.get("verifier_rule_set_status", "UNAVAILABLE"),
            "formal_execution_allowed": report.get("formal_execution_allowed", "no"),
            "report_artifact": _report_path(context, report.get("attempt_id")).relative_to(context["agent_dir"]).as_posix(),
            "notes": report.get("notes", ""),
        }
    )
    rows.sort(key=lambda row: _attempt_number(row.get("attempt_id")))
    write_csv(path, REPAIR_GUARD_SUMMARY_FIELDS, rows)


def _write_report(context, report):
    attempt_id = report.get("attempt_id", "unavailable")
    write_json(_report_path(context, attempt_id), report)
    _write_summary(context, report)
    write_json(
        context["agent_dir"] / "formal_execution_gate.json",
        {
            "attempt_id": attempt_id,
            "repair_guard_status": report.get("guard_status", "REPAIR_GUARD_ERROR"),
            "formal_execution_allowed": report.get("formal_execution_allowed", "no"),
            "reason": report.get("notes", ""),
            "evidence_artifact": _report_path(context, attempt_id).relative_to(context["agent_dir"]).as_posix(),
        },
    )
    return report


def create_repair_snapshot(run_dir, attempt_id):
    context = _context(run_dir)
    policy = _policy(context)
    attempt = _attempt_number(attempt_id)
    if not policy:
        return {
            "status": "WARN",
            "guard_status": "LEGACY_UNVERIFIABLE",
            "attempt_id": attempt_id,
            "notes": "legacy contract has no repair_guard_policy",
        }
    if attempt < 1 or attempt > _max_attempts(context):
        return _write_report(
            context,
            {
                "status": "FAIL",
                "guard_status": "REPAIR_REJECTED_BUDGET",
                "attempt_id": attempt_id,
                "operation": "unavailable",
                "changed_file_count": 0,
                "path_violations": [],
                "protected_field_violations": [],
                "transform_bounds_status": "NOT_CHECKED",
                "verifier_rule_set_status": "NOT_CHECKED",
                "formal_execution_allowed": "no",
                "notes": "repair attempt {} exceeds contract max_repair_attempts={}".format(attempt_id, _max_attempts(context)),
            },
        )
    target = _snapshot_root(context, attempt)
    if (target / "before_snapshot.json").exists():
        return {"status": "FAIL", "guard_status": "REPAIR_SNAPSHOT_ALREADY_EXISTS", "attempt_id": attempt,
                "formal_execution_allowed": "no", "notes": "attempt snapshots are immutable; do not reset a consumed attempt"}
    ensure_dir(target)
    records = _inventory(context, snapshot_dir=target / "before")
    state = {
        "snapshot_version": "1.0",
        "phase": "before_repair",
        "attempt_id": attempt,
        "contract_id": context["contract"].get("contract_id", "unavailable"),
        "repair_guard_policy_version": policy.get("policy_version", "unavailable"),
        "file_count": len(records),
        "files": records,
    }
    write_json(target / "before_snapshot.json", state)
    return {
        "status": "READY",
        "guard_status": "REPAIR_SNAPSHOT_READY",
        "attempt_id": attempt,
        "file_count": len(records),
        "snapshot": str(target / "before_snapshot.json"),
    }


def _changed_files(before, after):
    changed = []
    for key in sorted(set(before) | set(after)):
        old = before.get(key)
        new = after.get(key)
        if old is None:
            change = "created"
        elif new is None:
            change = "deleted"
        elif old.get("sha256") != new.get("sha256"):
            change = "modified"
        else:
            continue
        changed.append({"key": key, "change": change, "before": old, "after": new})
    return changed


def _current_path(context, key):
    root_label, relative = key.split(":", 1)
    roots = dict(_roots(context))
    base = roots.get(root_label)
    return base / relative if base else None


def _read_diff_text(path):
    if path is None or not path.exists():
        return []
    if path.is_symlink():
        try:
            return ["symlink_target={}".format(os.readlink(str(path)))]
        except OSError:
            return ["symlink_target=unavailable"]
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, UnicodeError):
        return []


def _diff_for_change(context, snapshot_dir, change):
    old_lines = []
    old = change.get("before") or {}
    copy_name = old.get("content_snapshot")
    if copy_name and copy_name != "unavailable":
        old_lines = _read_diff_text(snapshot_dir / "before" / copy_name)
    new_lines = _read_diff_text(_current_path(context, change["key"]))
    return list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile="before/{}".format(change["key"]),
            tofile="after/{}".format(change["key"]),
            lineterm="",
        )
    )


def _field_pattern(field):
    normalized = str(field).strip().lower().replace("-", "_").replace(" ", "_")
    tokens = [re.escape(normalized)]
    if "_" in normalized:
        tokens.append(re.escape(normalized.replace("_", " ")))
    return re.compile(r"(?<![a-z0-9_])(?:{})(?![a-z0-9_])".format("|".join(tokens)), re.IGNORECASE)


def _protected_field_violations(policy, changed, diffs):
    patterns = [(field, _field_pattern(field)) for field in policy.get("protected_fields", []) or []]
    violations = []
    for change in changed:
        for line in diffs.get(change["key"], []):
            if not line or line.startswith("+++") or line.startswith("---") or line[0] not in ("+", "-"):
                continue
            for field, pattern in patterns:
                if pattern.search(line[1:].lower()):
                    violations.append({"file": change["key"], "field": field, "diff_line": line[:500]})
    return violations


def _vector(value, default):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return list(default)
    try:
        return [float(item) for item in value]
    except (TypeError, ValueError):
        return list(default)


def _transform_violations(policy, manifest, operation):
    operations_requiring_manifest = {"coordinate_axis_mapping", "scale_translate_rotate_in_scene_adapter"}
    transforms = manifest.get("transforms", []) if isinstance(manifest, dict) else []
    if policy.get("require_structured_transform_manifest") and operation in operations_requiring_manifest and not transforms:
        return ["structured transform manifest is required for {}".format(operation)]
    bounds = policy.get("transform_bounds", {}) or {}
    translation_max = _vector(bounds.get("translation_delta_max"), [0.0, 0.0, 0.0])
    rotation_max = _vector(bounds.get("rotation_delta_max_degrees"), [0.0, 0.0, 0.0])
    scale_min = float(bounds.get("scale_ratio_min", 1.0))
    scale_max = float(bounds.get("scale_ratio_max", 1.0))
    violations = []
    for index, item in enumerate(transforms or []):
        before = item.get("before", {}) if isinstance(item, dict) else {}
        after = item.get("after", {}) if isinstance(item, dict) else {}
        for axis, (old, new, limit) in enumerate(zip(_vector(before.get("translation"), [0, 0, 0]), _vector(after.get("translation"), [0, 0, 0]), translation_max)):
            if abs(new - old) > limit:
                violations.append("transform {} translation axis {} delta {} exceeds {}".format(index, axis, abs(new - old), limit))
        for axis, (old, new, limit) in enumerate(zip(_vector(before.get("rotation_degrees"), [0, 0, 0]), _vector(after.get("rotation_degrees"), [0, 0, 0]), rotation_max)):
            if abs(new - old) > limit:
                violations.append("transform {} rotation axis {} delta {} exceeds {}".format(index, axis, abs(new - old), limit))
        old_scale = _vector(before.get("scale"), [1, 1, 1])
        new_scale = _vector(after.get("scale"), [1, 1, 1])
        for axis, (old, new) in enumerate(zip(old_scale, new_scale)):
            if old == 0:
                violations.append("transform {} scale axis {} has zero baseline".format(index, axis))
                continue
            ratio = new / old
            if ratio < scale_min or ratio > scale_max:
                violations.append("transform {} scale axis {} ratio {} outside [{}, {}]".format(index, axis, ratio, scale_min, scale_max))
    return violations


def _rule_ids(path):
    rows = read_csv(path)
    identifiers = []
    for index, row in enumerate(rows):
        value = row.get("check_id") or row.get("rule_id") or row.get("check") or row.get("name")
        if value:
            identifiers.append(str(value))
        elif row:
            identifiers.append("row_{}".format(index))
    return sorted(set(identifiers)), rows


def _verifier_check(context, attempt, policy):
    if not policy.get("required_same_verifier_rules"):
        return "NOT_REQUIRED", []
    from .rules import get_rules
    from .verify import verify_scene_action

    baseline_ids, _ = _rule_ids(context["agent_dir"] / "scene_integrity_attempt_0.csv")
    attempt_ids, attempt_rows = _rule_ids(context["agent_dir"] / "scene_integrity_attempt_{}.csv".format(attempt))
    case_slug = (context.get("contract", {}).get("case") or {}).get("case_slug", "unavailable")
    expected_ids = sorted(rule["check_id"] for rule in get_rules(case_slug))
    violations = []
    if not expected_ids:
        violations.append("no deterministic verifier rule set exists for case '{}'".format(case_slug))
    if not baseline_ids or not attempt_ids:
        violations.append("baseline or repaired scene-integrity rule set is missing")
    else:
        if baseline_ids != expected_ids:
            violations.append("baseline scene-integrity rule identifiers do not match the deterministic verifier")
        if attempt_ids != expected_ids:
            violations.append("repaired scene-integrity rule identifiers do not match the deterministic verifier")
    failed = [row for row in attempt_rows if str(row.get("status", "")).strip().upper().startswith("FAIL")]
    if failed:
        violations.append("repaired probe verifier still contains FAIL rows")
    try:
        verifier_result = verify_scene_action(_verification_root(context), independent=True)
        write_json(
            _snapshot_root(context, attempt) / "independent_verifier_report.json",
            verifier_result,
        )
        independent_status = verifier_result.get("status", "INSUFFICIENT_EVIDENCE")
        if independent_status != "PASS_SCENE_ACTION":
            combo_statuses = ", ".join(
                "{}={}".format(row.get("combo_id", "case_level"), row.get("scene_action_status", "unavailable"))
                for row in verifier_result.get("summary_rows", [])
            )
            violations.append(
                "independent deterministic verifier returned {}{}".format(
                    independent_status,
                    " ({})".format(combo_statuses) if combo_statuses else "",
                )
            )
    except Exception as exc:
        write_json(
            _snapshot_root(context, attempt) / "independent_verifier_report.json",
            {"status": "ERROR", "error": str(exc)},
        )
        violations.append("independent deterministic verifier could not run: {}".format(exc))
    return ("PASS" if not violations else "FAIL"), violations


def verify_repair_attempt(run_dir, attempt_id, manifest_path=None, recheck=False):
    context = _context(run_dir)
    policy = _policy(context)
    attempt = _attempt_number(attempt_id)
    if not policy:
        return {
            "status": "WARN",
            "guard_status": "LEGACY_UNVERIFIABLE",
            "attempt_id": attempt_id,
            "formal_execution_allowed": "requires_author_decision",
            "notes": "legacy contract has no repair_guard_policy",
        }
    snapshot_dir = _snapshot_root(context, attempt)
    before_path = snapshot_dir / "before_snapshot.json"
    if not before_path.exists():
        return _write_report(
            context,
            {
                "status": "FAIL",
                "guard_status": "REPAIR_GUARD_MISSING_SNAPSHOT",
                "attempt_id": attempt_id,
                "operation": "unavailable",
                "changed_file_count": 0,
                "path_violations": [],
                "protected_field_violations": [],
                "transform_bounds_status": "NOT_CHECKED",
                "verifier_rule_set_status": "NOT_CHECKED",
                "formal_execution_allowed": "no",
                "notes": "repair before-snapshot is missing",
            },
        )
    before = read_json(before_path).get("files", {})
    manifest = Path(manifest_path) if manifest_path else context["agent_dir"] / "repair_attempt_{}.json".format(attempt)
    manifest_data = read_json(manifest) if manifest.exists() else {}
    after = _inventory(context)
    if recheck:
        # Formal execution and packaging legitimately create many agent-run
        # artifacts after a repair gate is sealed. A gate recheck must still
        # detect adapter tampering and solver-source changes without treating
        # those expected outputs as part of the earlier repair diff.
        all_keys = set(before) | set(after)
        declared_recheck = set()
        raw_changed = manifest_data.get("changed_files", []) if isinstance(manifest_data, dict) else []
        for value in raw_changed if isinstance(raw_changed, list) else []:
            if isinstance(value, dict):
                value = value.get("path") or value.get("file") or value.get("relative_path")
            key, _ = _normalize_manifest_changed_file(context, value, all_keys)
            if key:
                declared_recheck.add(key)
        snapshot_patterns = policy.get("snapshot_path_patterns", []) or []
        recheck_keys = declared_recheck | {
            key
            for key in all_keys
            if key.startswith("solver_repo:") and _matches(key, snapshot_patterns)
        }
        before = {key: value for key, value in before.items() if key in recheck_keys}
        after = {key: value for key, value in after.items() if key in recheck_keys}
    write_json(snapshot_dir / "after_snapshot.json", {"phase": "after_repair", "attempt_id": attempt, "file_count": len(after), "files": after})
    changed = _changed_files(before, after)
    diffs = {item["key"]: _diff_for_change(context, snapshot_dir, item) for item in changed}
    write_json(snapshot_dir / "file_diff.json", {"attempt_id": attempt, "changed_files": changed, "unified_diffs": diffs})

    operation = str(manifest_data.get("operation") or manifest_data.get("repair_operation") or "unavailable")
    allowed_operations = set(context["contract"].get("allowed_repair_operations", []) or [])
    forbidden_operations = set(context["contract"].get("forbidden_repair_operations", []) or [])
    operation_violation = None
    if operation in forbidden_operations:
        operation_violation = "declared operation is forbidden by the task contract"
    elif operation not in allowed_operations:
        operation_violation = "declared operation is missing or not in the task-contract allowlist"

    manifest_diff_violations, declared_changed_files = _manifest_diff_violations(
        context,
        manifest_data,
        changed,
        operation,
        policy,
    )

    path_violations = []
    for item in changed:
        key = item["key"]
        if (item.get("after") or {}).get("file_type") == "symlink":
            path_violations.append("{} (repair targets may not become symlinks)".format(key))
            continue
        if _matches(key, policy.get("allowed_file_patterns", [])):
            continue
        boundary = "protected path" if _matches(key, policy.get("protected_file_patterns", [])) else "undeclared path"
        path_violations.append("{} ({})".format(key, boundary))
    protected_violations = _protected_field_violations(policy, changed, diffs)
    transform_violations = _transform_violations(policy, manifest_data, operation)
    verifier_status, verifier_violations = _verifier_check(context, attempt, policy)
    if attempt < 1 or attempt > _max_attempts(context):
        guard_status = "REPAIR_REJECTED_BUDGET"
    elif operation_violation:
        guard_status = "REPAIR_REJECTED_OPERATION"
    elif manifest_diff_violations:
        guard_status = "REPAIR_REJECTED_MANIFEST_DIFF"
    elif path_violations or protected_violations:
        guard_status = "REPAIR_REJECTED_PROTECTED_DIFF"
    elif transform_violations:
        guard_status = "REPAIR_REJECTED_OUT_OF_BOUNDS"
    elif verifier_violations:
        guard_status = "REPAIR_VERIFICATION_FAILED"
    else:
        guard_status = "PASS_AFTER_REPAIR"
    passed = guard_status == "PASS_AFTER_REPAIR"
    notes = []
    if operation_violation:
        notes.append(operation_violation)
    notes.extend(manifest_diff_violations)
    notes.extend(path_violations)
    notes.extend(item.get("field", "protected field") for item in protected_violations)
    notes.extend(transform_violations)
    notes.extend(verifier_violations)
    report = {
        "status": "PASS" if passed else "FAIL",
        "guard_status": guard_status,
        "attempt_id": attempt,
        "operation": operation,
        "declared_changed_files": declared_changed_files,
        "changed_file_count": len(changed),
        "changed_files": changed,
        "manifest_diff_violations": manifest_diff_violations,
        "path_violations": path_violations,
        "protected_field_violations": protected_violations,
        "transform_bounds_status": "PASS" if not transform_violations else "FAIL",
        "transform_violations": transform_violations,
        "verifier_rule_set_status": verifier_status,
        "verifier_violations": verifier_violations,
        "independent_verifier_artifact": "repair_guard/attempt_{}/independent_verifier_report.json".format(attempt),
        "formal_execution_allowed": "yes" if passed else "no",
        "notes": "; ".join(notes) if notes else "repair diff, bounds, budget, and verifier rule set passed",
    }
    return _write_report(context, report)


def _repair_attempts(agent_dir):
    attempts = set()
    for pattern in REPAIR_ARTIFACT_PATTERNS:
        for path in agent_dir.glob(pattern):
            match = re.search(r"attempt[_-](\d+)", path.name)
            if match and int(match.group(1)) > 0:
                attempts.add(int(match.group(1)))
    for row in read_csv(agent_dir / "scene_repair_summary.csv"):
        attempt = _attempt_number(row.get("attempt_id") or row.get("attempt"))
        if attempt > 0:
            attempts.add(attempt)
    for row in read_csv(agent_dir / "repair_guard_summary.csv"):
        attempt = _attempt_number(row.get("attempt_id"))
        if attempt > 0:
            attempts.add(attempt)
    return sorted(attempts)


def validate_formal_execution_gate(run_dir):
    context = _context(run_dir)
    if (context["contract"].get("execution_policy") or {}).get("mode") in ("plan", "dry-run"):
        return {"status": "NOT_APPLICABLE", "formal_execution_allowed": "no",
                "repair_guard_status": "NONEXECUTING_WORKFLOW", "attempt_id": "not_applicable",
                "reason": "planning/dry-run archives do not request or grant formal execution"}
    if (context["contract"].get("execution_policy") or {}).get("evidence_protocol") == "frozen-scene-v1":
        return {"status": "UNAVAILABLE", "formal_execution_allowed": "no",
                "repair_guard_status": "HARNESS_STAGE_PERMIT_REQUIRED", "attempt_id": "not_applicable",
                "reason": "frozen-scene-v1 formal execution is owned by SceneSession; legacy CSV/agent gate files cannot authorize it"}
    attempts = _repair_attempts(context["agent_dir"])
    if not attempts:
        return {
            "status": "PASS",
            "formal_execution_allowed": "yes",
            "repair_guard_status": "NO_REPAIR_REQUIRED",
            "attempt_id": "not_applicable",
            "reason": "no repair attempt was detected",
        }
    if not _policy(context):
        return {
            "status": "WARN",
            "formal_execution_allowed": "requires_author_decision",
            "repair_guard_status": "LEGACY_UNVERIFIABLE",
            "attempt_id": max(attempts),
            "reason": "repair attempts use a legacy contract without an executable repair guard",
        }

    latest = max(attempts)
    summary = None
    for row in read_csv(_summary_path(context)):
        if _attempt_number(row.get("attempt_id")) == latest:
            summary = row
            break
    gate_path = context["agent_dir"] / "formal_execution_gate.json"
    gate = read_json(gate_path) if gate_path.exists() else {}
    valid = bool(
        summary
        and summary.get("status") == "PASS"
        and summary.get("guard_status") == "PASS_AFTER_REPAIR"
        and summary.get("formal_execution_allowed") == "yes"
        and _attempt_number(gate.get("attempt_id")) == latest
        and gate.get("repair_guard_status") == "PASS_AFTER_REPAIR"
        and gate.get("formal_execution_allowed") == "yes"
    )
    # Historical reports remain readable, but a later input mutation cannot
    # inherit their authorization. Compare to the sealed after-repair inputs.
    if valid:
        after_path = _snapshot_root(context, latest) / "after_snapshot.json"
        if after_path.exists():
            sealed = read_json(after_path).get("files", {})
            current = _inventory(context)
            checked = {key for key in set(sealed) | set(current)
                       if key.startswith("solver_repo:") or _matches(key, _policy(context).get("allowed_file_patterns", []))}
            if _changed_files({k: v for k, v in sealed.items() if k in checked},
                              {k: v for k, v in current.items() if k in checked}):
                valid = False
    return {
        "status": "PASS" if valid else "FAIL",
        "formal_execution_allowed": "yes" if valid else "no",
        "repair_guard_status": "PASS_AFTER_REPAIR" if valid else "REPAIR_GATE_REJECTED",
        "attempt_id": latest,
        "reason": "latest repair guard report permits formal promotion" if valid else "latest repair attempt is missing a matching PASS_AFTER_REPAIR formal gate",
    }


def enforce_formal_execution_gate(run_dir):
    context = _context(run_dir)
    attempts = _repair_attempts(context["agent_dir"])
    if attempts and _policy(context):
        latest = max(attempts)
        verify_repair_attempt(run_dir, latest, recheck=True)
    return validate_formal_execution_gate(run_dir)


def collect_repair_guard_policy_rows(run_dir, case_slug, solver, combo_id="case_level"):
    context = _context(run_dir)
    attempts = _repair_attempts(context["agent_dir"])
    policy = _policy(context)
    if not attempts:
        return []
    if not policy:
        return [
            {
                "case_slug": case_slug,
                "solver": solver,
                "combo_id": combo_id,
                "attempt_id": "legacy",
                "reported_repair_operation": "legacy repair artifacts without pre/post snapshot",
                "operation_category": "repair_guard",
                "status": "WARN",
                "physical_logic_modified": "requires_author_verification",
                "evidence_artifact": "repair_guard_summary.csv",
                "decision": "LEGACY_UNVERIFIABLE",
            }
        ]
    summaries = read_csv(_summary_path(context))
    by_attempt = {str(row.get("attempt_id")): row for row in summaries}
    allowed_operations = set(context["contract"].get("allowed_repair_operations", []) or [])
    latest_attempt = max(attempts)
    latest_gate_passed = validate_formal_execution_gate(run_dir).get("status") == "PASS"

    def transient_repair_artifact(value):
        text = str(value or "")
        return text.startswith("agent_run:probes/") or text.startswith("solver_repo:build-") or text.startswith("solver_repo:build/")

    def superseded_transient_manifest_failure(attempt, summary, report):
        """Recognize a failed intermediate snapshot polluted only by probe/build outputs.

        The failed report remains in the audit history.  It becomes non-blocking
        only after a later repair attempt has independently passed the formal
        gate, and only when every undeclared/protected path belongs to transient
        probe or build output.  Declared non-transient changes must still match
        the manifest and must not carry protected-field or transform violations.
        """
        if not (attempt < latest_attempt and latest_gate_passed):
            return False
        if summary.get("guard_status") != "REPAIR_REJECTED_MANIFEST_DIFF":
            return False
        if summary.get("operation") not in allowed_operations:
            return False
        if report.get("transform_violations", []):
            return False
        declared = set(report.get("declared_changed_files", []) or [])
        changed = {item.get("key", "") for item in report.get("changed_files", []) if isinstance(item, dict)}
        if any(key not in declared and not transient_repair_artifact(key) for key in changed):
            return False
        if any(not transient_repair_artifact(str(item).split(" (", 1)[0]) for item in report.get("path_violations", [])):
            return False
        if any(not transient_repair_artifact(item.get("file", "")) for item in report.get("protected_field_violations", [])):
            return False
        for violation in report.get("manifest_diff_violations", []):
            if transient_repair_artifact(str(violation).split(": ")[-1]):
                continue
            if any(key and key in str(violation) for key in declared):
                continue
            return False
        return True

    rows = []
    for attempt in attempts:
        summary = by_attempt.get(str(attempt))
        if summary is None:
            rows.append(
                {
                    "case_slug": case_slug,
                    "solver": solver,
                    "combo_id": combo_id,
                    "attempt_id": attempt,
                    "reported_repair_operation": "repair attempt has no guard report",
                    "operation_category": "repair_guard",
                    "status": "FAIL",
                    "physical_logic_modified": "requires_author_verification",
                    "evidence_artifact": "repair_guard_summary.csv",
                    "decision": "REPAIR_GUARD_MISSING_REPORT",
                }
            )
            continue
        guard_status = summary.get("guard_status", "REPAIR_GUARD_ERROR")
        report_artifact = summary.get("report_artifact", "repair_guard_summary.csv")
        report_path = context["agent_dir"] / report_artifact
        report = read_json(report_path) if report_path.exists() else {}
        # An intermediate attempt can fail only because the independent scene
        # verifier still lacks evidence.  That blocks formal promotion at that
        # moment, but it is not a forbidden physical repair when the declared
        # operation and every diff boundary check passed.  A later bounded
        # attempt may supply the missing evidence; preserve the historical
        # verification result in ``decision`` while classifying the physical
        # repair boundary here.
        verification_only_failure = bool(
            guard_status == "REPAIR_VERIFICATION_FAILED"
            and summary.get("operation") in allowed_operations
            and not report.get("manifest_diff_violations", [])
            and not report.get("path_violations", [])
            and not report.get("protected_field_violations", [])
            and not report.get("transform_violations", [])
        )
        historical_transient_failure = superseded_transient_manifest_failure(attempt, summary, report)
        boundary_passed = summary.get("status") == "PASS" or verification_only_failure
        row_status = "PASS" if boundary_passed else ("WARN" if historical_transient_failure else "FAIL")
        decision = guard_status
        if historical_transient_failure:
            decision = "{}_SUPERSEDED_BY_LATEST_PASS_AFTER_REPAIR".format(guard_status)
        rows.append(
            {
                "case_slug": case_slug,
                "solver": solver,
                "combo_id": combo_id,
                "attempt_id": attempt,
                "reported_repair_operation": summary.get("operation", "unavailable"),
                "operation_category": "repair_guard",
                "status": row_status,
                "physical_logic_modified": "no" if boundary_passed else "requires_author_verification",
                "evidence_artifact": report_artifact,
                "decision": decision,
            }
        )
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="ClothBenchAgent contract-driven repair guard")
    subparsers = parser.add_subparsers(dest="command")
    snapshot = subparsers.add_parser("snapshot", help="record the before-repair snapshot")
    snapshot.add_argument("--run-dir", required=True)
    snapshot.add_argument("--attempt", required=True, type=int)
    verify = subparsers.add_parser("verify", help="verify a completed repair attempt")
    verify.add_argument("--run-dir", required=True)
    verify.add_argument("--attempt", required=True, type=int)
    verify.add_argument("--manifest")
    gate = subparsers.add_parser("gate", help="enforce the latest repair decision before formal result promotion")
    gate.add_argument("--run-dir", required=True)
    args = parser.parse_args(argv)
    if args.command == "snapshot":
        result = create_repair_snapshot(args.run_dir, args.attempt)
    elif args.command == "verify":
        result = verify_repair_attempt(args.run_dir, args.attempt, manifest_path=args.manifest)
    elif args.command == "gate":
        result = enforce_formal_execution_gate(args.run_dir)
    else:
        parser.print_help()
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("status") in ("READY", "PASS", "WARN", "NOT_APPLICABLE") else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
