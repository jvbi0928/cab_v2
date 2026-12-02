"""Import heterogeneous historical campaigns into an auditable v2 inventory.

The importer is intentionally conservative: it records unavailable fields
instead of inferring them from rendered images, never edits source runs, and
hashes the evidence used to make each eligibility decision.
"""

import hashlib
import json
import os
import platform
import re
import subprocess
from datetime import datetime
from pathlib import Path

from .fields import (
    ARTIFACT_CHECKSUM_FIELDS,
    DESIGNATED_FIGURE_CASE_FIELDS,
    RUN_INVENTORY_FIELDS,
)
from ..utils import ensure_dir, read_json, write_csv, write_json, write_yaml


IMPORTER_VERSION = "campaign-import-v1"
SKIP_DIRS = {
    ".git",
    "__pycache__",
    "artifact_pack",
    "public_release",
    "solver_repo",
    "canonical_assets",
    "solver_reference_assets",
    "build",
    "build-clothbenchagent",
}
OUTPUT_SUFFIXES = {".obj", ".ply", ".vtk", ".msh", ".vtu", ".bgeo"}
METHOD_ALIASES = {
    "ad_hoc_agent": "ad_hoc",
    "ad_hoc": "ad_hoc",
    "structured_prompt_agent": "structured_prompt",
    "structured_prompt": "structured_prompt",
    "cab_full": "clothbenchagent",
    "clothbenchagent": "clothbenchagent",
}
TASK_ALIASES = {
    "A1_cipc_multilayer": ("cipc_msc", "C-IPC", "multilayer_sphere_contact"),
    "A2_argus_sharp_edge": ("argus_sharp", "Argus", "sharp_edge_drag"),
    "A3_stiffgipc_scalability": ("stiffgipc_dbc", "stiffGIPC", "gpu_contact_scalability"),
}


def _safe_json(path):
    try:
        return read_json(Path(path))
    except Exception:
        return {}


def _sha256_file(path):
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _combined_hash(paths, identity):
    digest = hashlib.sha256()
    digest.update(str(identity).encode("utf-8"))
    for path in sorted({str(Path(value)) for value in paths if value}):
        candidate = Path(path)
        if not candidate.exists() or not candidate.is_file():
            continue
        digest.update(candidate.name.encode("utf-8"))
        digest.update(_sha256_file(candidate).encode("ascii"))
    return digest.hexdigest()


def _first_file(root, relative_names=(), glob_patterns=()):
    root = Path(root)
    for name in relative_names:
        path = root / name
        if path.exists() and path.is_file() and path.stat().st_size > 0:
            return path
    for pattern in glob_patterns:
        for path in sorted(root.glob(pattern)):
            if path.exists() and path.is_file() and path.stat().st_size > 0:
                return path
    return None


def _discover_roots(root):
    """Return run roots without descending into a run after it is recognized."""
    root = Path(root).expanduser().resolve()
    if not root.exists():
        return []
    scan_root = root / "runs" / "A_interface"
    if not scan_root.exists():
        scan_root = root
    candidates = []
    seen = set()
    for current, dirs, files in os.walk(str(scan_root), topdown=True):
        current_path = Path(current)
        dirs[:] = [name for name in dirs if name not in SKIP_DIRS and not name.startswith(".venv")]
        is_measured = current_path.name.startswith("measured_rep_")
        has_manifest = "run_case_manifest.json" in files or "baseline_run_manifest.json" in files
        has_run_shape = (
            ("workspace" in dirs and "artifact_pack" in dirs)
            or ("execution_log.txt" in files and ("run_summary.json" in files or "agent_stdout.txt" in files))
        )
        measured_has_evidence = is_measured and (
            has_manifest
            or has_run_shape
            or "execution_log.txt" in files
            or "agent_execution_stdout.txt" in files
            or "agent_stdout.txt" in files
        )
        if measured_has_evidence or has_manifest or has_run_shape:
            resolved = str(current_path.resolve())
            if resolved not in seen:
                candidates.append(current_path)
                seen.add(resolved)
            dirs[:] = []
    return sorted(candidates)


def _path_method(path):
    parts = set(Path(path).parts)
    for source, canonical in METHOD_ALIASES.items():
        if source in parts:
            return canonical
    return "clothbenchagent"


def _path_task(path):
    parts = set(Path(path).parts)
    for alias, values in TASK_ALIASES.items():
        if alias in parts:
            return values
    return None


def _manifest(root):
    path = _first_file(
        root,
        [
            "run_case_manifest.json",
            "baseline_run_manifest.json",
            "baseline_isolation_manifest.json",
        ],
    )
    return path, _safe_json(path) if path else {}


def _solver_case_task(root, manifest):
    path_match = _path_task(root)
    if path_match:
        return path_match
    solver = str(
        manifest.get("solver_name")
        or manifest.get("solver_display_name")
        or manifest.get("solver")
        or "unavailable"
    )
    case_slug = str(manifest.get("case") or manifest.get("case_slug") or "unavailable")
    solver_key = solver.lower().replace("-", "").replace(" ", "")
    if solver_key in {"cipc", "c-ipc"}:
        solver = "C-IPC"
        prefix = "cipc"
    elif "stiffgipc" in solver_key or solver_key == "gipc":
        solver = "stiffGIPC"
        prefix = "stiffgipc"
    elif "argus" in solver_key:
        solver = "Argus"
        prefix = "argus"
    else:
        prefix = re.sub(r"[^a-z0-9]+", "_", solver_key).strip("_") or "unknown"
    if case_slug == "multilayer_sphere_contact" and solver == "C-IPC":
        task_id = "cipc_msc"
    elif case_slug == "sharp_edge_drag" and solver == "Argus":
        task_id = "argus_sharp"
    elif case_slug == "gpu_contact_scalability" and solver == "stiffGIPC":
        task_id = "stiffgipc_dbc"
    else:
        task_id = "{}_{}".format(prefix, case_slug)
    return task_id, solver, case_slug


def _native_condition(root, solver):
    text = str(root).lower()
    if solver == "Argus":
        return "unavailable"
    if "framework_campaign_masked" in text:
        return "masked"
    if "framework_campaign" in text:
        return "exposed"
    return "unavailable"


def _corresponding_solver_repo(root, manifest):
    recorded = manifest.get("solver_repo") or manifest.get("solver_repository")
    candidates = []
    if recorded:
        recorded_path = Path(str(recorded))
        candidates.append(recorded_path)
        old_prefix = "/home/gts/ClothAgentBench"
        if str(recorded_path).startswith(old_prefix):
            candidates.append(Path(str(recorded_path).replace(old_prefix, "/home/gts/ClothBenchAgent", 1)))
    text = str(root)
    if "/runs/" in text:
        candidates.append(Path(text.replace("/runs/", "/workspaces/", 1)) / "solver_repo")
    for candidate in candidates:
        if candidate.exists() and candidate.is_dir():
            return candidate.resolve()
    return None


def _find_prompt(root, manifest):
    recorded = manifest.get("agent_prompt")
    candidates = []
    if recorded:
        candidates.append(Path(str(recorded)))
        candidates.append(Path(str(recorded).replace("/home/gts/ClothAgentBench", "/home/gts/ClothBenchAgent", 1)))
    candidates.extend(
        [
            Path(root) / "agent_prompt_rendered.md",
            Path(root) / "agent_prompt.md",
            Path(root) / "README_run_case.md",
        ]
    )
    candidates.extend(sorted(Path(root).glob("workspace/agent_runs/*/agent_prompt.md")))
    for candidate in candidates:
        if candidate.exists() and candidate.is_file() and candidate.stat().st_size > 0:
            return candidate.resolve()
    return None


def _find_raw_log(root):
    return _first_file(
        root,
        [
            "execution_log.txt",
            "agent_execution_stdout.txt",
            "agent_stdout.txt",
            "finalize_stdout.txt",
        ],
        [
            "workspace/agent_runs/*/execution_log.txt",
            "workspace/agent_runs/*/execution_log*.txt",
            "runs/*/log.txt",
            "measured_run*/log.txt",
        ],
    )


def _find_output_dir(root):
    root = Path(root)
    likely = [
        root / "runs" / "measured_native",
        root / "runs" / "measured",
        root / "measured_run" / "frames",
        root / "measured_run",
    ]
    likely.extend(sorted(root.glob("measured_run*/frames")))
    likely.extend(sorted(root.glob("workspace/agent_runs/*/outputs")))
    likely.extend(sorted(root.glob("workspace/agent_runs/*/output")))
    likely.extend(sorted(root.glob("workspace/agent_runs/*/frames")))
    for directory in likely:
        if directory.exists() and directory.is_dir():
            try:
                if any(path.is_file() and path.suffix.lower() in OUTPUT_SUFFIXES for path in directory.iterdir()):
                    return directory.resolve()
            except OSError:
                pass
    max_depth = len(root.parts) + 10
    for current, dirs, files in os.walk(str(root), topdown=True):
        current_path = Path(current)
        if len(current_path.parts) > max_depth:
            dirs[:] = []
            continue
        dirs[:] = [
            name
            for name in dirs
            if name not in SKIP_DIRS and name not in {"assets", "asset_library", "contracts"}
        ]
        if any(Path(name).suffix.lower() in OUTPUT_SUFFIXES for name in files):
            return current_path.resolve()
    return None


def _artifact_pack(root, manifest):
    candidates = [Path(root) / "artifact_pack"]
    recorded = manifest.get("artifact_pack")
    if recorded:
        candidates.extend(
            [
                Path(str(recorded)),
                Path(str(recorded).replace("/home/gts/ClothAgentBench", "/home/gts/ClothBenchAgent", 1)),
            ]
        )
    for candidate in candidates:
        if candidate.exists() and candidate.is_dir():
            return candidate.resolve()
    return None


def _number_from_sources(keys, sources):
    for source in sources:
        for key in keys:
            value = source.get(key)
            if value not in (None, "", "unavailable"):
                try:
                    return int(float(value))
                except Exception:
                    pass
    return None


def _budget_and_stop(root, manifest):
    summary = _safe_json(Path(root) / "run_summary.json")
    baseline = _safe_json(Path(root) / "baseline_run_manifest.json")
    sources = [manifest, summary, baseline]
    budget = _number_from_sources(
        [
            "runtime_budget_seconds",
            "measured_runtime_budget_seconds",
            "configured_measured_run_runtime_budget_seconds",
            "configured_measured_run_timeout_seconds",
            "formal_combo_timeout_seconds",
            "agent_timeout_seconds",
            "budget_s",
        ],
        sources,
    )
    target_frames = _number_from_sources(
        [
            "target_frames",
            "target_measured_frames",
            "target_measured_run_frames",
            "effective_frame_count",
            "default_frame_count",
            "frames",
        ],
        sources,
    )
    prompt = _first_file(root, ["agent_prompt_rendered.md"], ["workspace/agent_runs/*/agent_prompt.md"])
    if prompt:
        prompt_text = prompt.read_text(encoding="utf-8", errors="replace")
        if budget is None:
            seconds = re.search(
                r"(?:configured measured-run runtime budget|runtime budget)\D{0,20}(\d+)\s*seconds",
                prompt_text,
                re.IGNORECASE,
            )
            minutes = re.search(r"budget\D{0,10}(\d+)\s*minutes", prompt_text, re.IGNORECASE)
            if seconds:
                budget = int(seconds.group(1))
            elif minutes:
                budget = int(minutes.group(1)) * 60
        if target_frames is None:
            frames = re.search(
                r"(?:target(?: measured-run)? frames|target formal horizon)\D{0,20}(\d+)\s*frames",
                prompt_text,
                re.IGNORECASE,
            )
            if frames:
                target_frames = int(frames.group(1))
    if budget is None:
        runner_candidates = sorted(Path(root).glob("workspace/agent_runs/*/run_*.py"))
        runner_candidates.extend(sorted(Path(root).glob("scripts/*.sh")))
        runner_candidates.extend(sorted(Path(root).glob("runs/*/command_log.txt")))
        for runner in runner_candidates:
            try:
                runner_text = runner.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            patterns = [
                r"formal_status\s*=.*?timeout_seconds\s*=\s*(\d+(?:\.\d+)?)",
                r"timeout_seconds\s*=\s*(\d+(?:\.\d+)?)\s*,\s*probe\s*=\s*false",
                r"\btimeout\s+(\d+(?:\.\d+)?)s?\b",
            ]
            matched = next(
                (re.search(pattern, runner_text, re.IGNORECASE) for pattern in patterns if re.search(pattern, runner_text, re.IGNORECASE)),
                None,
            )
            if matched:
                budget = int(float(matched.group(1)))
                break
    stop_parts = []
    if target_frames is not None:
        stop_parts.append("target_frames={}".format(target_frames))
    if budget is not None:
        stop_parts.append("timeout_s={}".format(budget))
    status = summary.get("status") or manifest.get("solver_execution_status")
    if status:
        stop_parts.append("recorded_status={}".format(str(status).replace(",", ";")))
    return str(budget) if budget is not None else "NA", "; ".join(stop_parts) if stop_parts else "NA"


def _manual_output_substitution(root):
    correction = Path(root) / "human_correction_log.csv"
    if correction.exists():
        text = correction.read_text(encoding="utf-8", errors="replace").lower()
        if re.search(r"(physical_model_changed|physics_changed)[^\n]*,(yes|true|1)\s*$", text, re.MULTILINE):
            return True
    report = Path(root) / "physical_modification_report.md"
    if report.exists():
        text = report.read_text(encoding="utf-8", errors="replace").lower()
        forbidden = [
            "contact model was changed",
            "friction law was changed",
            "material model was changed",
            "time integration was changed",
            "physical_model_changed=yes",
        ]
        if any(token in text for token in forbidden):
            return True
    return False


def _explicit_failure(log_path, manifest):
    if manifest.get("agent_execution_returncode") not in (None, 0, "0"):
        return True
    if not log_path:
        return False
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace").lower()
    except Exception:
        return False
    if any(token in text for token in ["timeout", "timed out", "solver failure", "traceback"]):
        return True
    return bool(
        re.search(r"(?:returncode|return code|exit_status|exit status)\D{0,5}(?:[1-9]\d*|-\d+)", text)
    )


def _eligibility(row, manifest):
    reasons = []
    if row["method_id"] not in {"ad_hoc", "structured_prompt", "clothbenchagent"}:
        reasons.append("unknown_method")
    if row["task_id"].startswith("unknown_") or row["solver"] == "unavailable":
        reasons.append("unknown_task")
    if not row["solver_repo_path"]:
        reasons.append("unrecoverable_repository_state")
    if not row["prompt_path"]:
        reasons.append("missing_prompt_or_interface")
    if row["budget_s"] == "NA" or row["stop_rule"] == "NA":
        reasons.append("missing_budget_or_stop_rule")
    if not row["raw_log_path"]:
        reasons.append("missing_raw_log")
    has_output = bool(row["output_path"])
    log_path = Path(row["raw_log_path"]) if row["raw_log_path"] else None
    if not has_output and not _explicit_failure(log_path, manifest):
        reasons.append("placeholder_only")
    if _manual_output_substitution(row["source_root"]):
        reasons.append("manually_edited_output")
    if manifest.get("mode") == "dry-run":
        reasons.append("dry_run_only")
    if reasons:
        return "no", ";".join(sorted(set(reasons)))
    return "yes", ""


def _run_row(root, campaign_root):
    manifest_path, manifest = _manifest(root)
    method_id = _path_method(root)
    task_id, solver, case_slug = _solver_case_task(root, manifest)
    condition = _native_condition(root, solver)
    prompt = _find_prompt(root, manifest)
    raw_log = _find_raw_log(root)
    output = _find_output_dir(root)
    artifact = _artifact_pack(root, manifest)
    solver_repo = _corresponding_solver_repo(root, manifest)
    budget, stop_rule = _budget_and_stop(root, manifest)
    run_label = Path(root).name
    agent_backend = str(manifest.get("agent_backend") or manifest.get("agent_command_mode") or "codex")
    source_files = [manifest_path, raw_log, prompt]
    identity = "|".join([method_id, task_id, condition, run_label, Path(campaign_root).name])
    source_hash = _combined_hash(source_files, identity)
    uid_seed = "{}|{}".format(identity, source_hash[:16])
    run_uid = "run_" + hashlib.sha256(uid_seed.encode("utf-8")).hexdigest()[:16]
    row = {
        "run_uid": run_uid,
        "source_root": str(Path(root).resolve()),
        "method_id": method_id,
        "task_id": task_id,
        "solver": solver,
        "case_slug": case_slug,
        "native_scene_condition": condition,
        "run_label": run_label,
        "agent_backend": agent_backend,
        "prompt_path": str(prompt) if prompt else "",
        "budget_s": budget,
        "stop_rule": stop_rule,
        "raw_log_path": str(raw_log.resolve()) if raw_log else "",
        "artifact_pack_path": str(artifact) if artifact else "",
        "output_path": str(output) if output else "",
        "manifest_path": str(manifest_path.resolve()) if manifest_path else "",
        "solver_repo_path": str(solver_repo) if solver_repo else "",
        "eligible": "no",
        "exclusion_reason": "",
        "duplicate_of": "",
        "source_hash": source_hash,
    }
    row["eligible"], row["exclusion_reason"] = _eligibility(row, manifest)
    return row


def discover_campaign_runs(roots, aliases=None, eligibility_rules=None):
    """Discover and normalize campaign runs from all supplied roots."""
    del aliases, eligibility_rules  # v1 uses the frozen built-in protocol.
    rows = []
    seen_paths = set()
    for campaign_root in [Path(value).expanduser().resolve() for value in roots]:
        for run_root in _discover_roots(campaign_root):
            resolved = str(run_root.resolve())
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            rows.append(_run_row(run_root, campaign_root))
    return deduplicate_runs(rows)


def deduplicate_runs(rows):
    canonical_by_key = {}
    canonical_by_hash = {}
    ordered = sorted(rows, key=lambda row: (row["source_root"], row["run_uid"]))
    for row in ordered:
        key = (
            row["method_id"],
            row["task_id"],
            row["native_scene_condition"],
            row["run_label"],
        )
        canonical = canonical_by_key.get(key) or canonical_by_hash.get(row["source_hash"])
        if canonical:
            row["duplicate_of"] = canonical["run_uid"]
            row["eligible"] = "no"
            row["exclusion_reason"] = "duplicate_copy"
        else:
            canonical_by_key[key] = row
            canonical_by_hash[row["source_hash"]] = row
    return ordered


def _command_output(command, cwd=None):
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
        )
        return result.stdout.strip() or "unavailable"
    except Exception as exc:
        return "unavailable: {}".format(type(exc).__name__)


def _solver_snapshot(rows):
    snapshots = []
    seen = set()
    for row in rows:
        path_text = row.get("solver_repo_path")
        if not path_text or path_text in seen:
            continue
        seen.add(path_text)
        path = Path(path_text)
        files = []
        for name in ["CMakeLists.txt", "pyproject.toml", "setup.py", "README.md"]:
            candidate = path / name
            if candidate.exists() and candidate.is_file():
                files.append(
                    {
                        "relative_path": name,
                        "sha256": _sha256_file(candidate),
                        "bytes": candidate.stat().st_size,
                    }
                )
        snapshots.append(
            {
                "path": str(path),
                "git_commit": _command_output(["git", "rev-parse", "HEAD"], cwd=path),
                "git_status": _command_output(["git", "status", "--short"], cwd=path),
                "identity_files": files,
            }
        )
    return snapshots


def _write_protocol_config(output_root):
    config = ensure_dir(Path(output_root) / "config")
    protocol = config / "evaluation_protocol.yaml"
    eligibility = config / "eligibility_rules.yaml"
    common_audit = config / "common_audit_v1.yaml"
    aliases = config / "task_aliases.yaml"
    if not protocol.exists():
        write_yaml(
            protocol,
            {
                "version": "evaluation-v2.1",
                "frozen_before_statistics": True,
                "importer_version": IMPORTER_VERSION,
                "principles": [
                    "real artifacts only",
                    "common post-hoc audit across methods",
                    "missing values remain NA",
                    "synthetic and real denominators remain separate",
                    "all paper-facing cells trace to source hashes",
                ],
            },
        )
    if not eligibility.exists():
        write_yaml(
            eligibility,
            {
                "version": "eligibility-v1",
                "required": [
                    "known_method",
                    "known_primary_task",
                    "recoverable_repository_state",
                    "recoverable_prompt_or_interface",
                    "recoverable_budget_and_stop_rule",
                    "raw_execution_log",
                    "output_or_explicit_execution_failure",
                    "no_posthoc_manual_output_substitution",
                ],
                "duplicate_key": [
                    "method_id",
                    "task_id",
                    "native_scene_condition",
                    "run_label",
                ],
                "exclusion_reasons": [
                    "placeholder_only",
                    "dry_run_only",
                    "missing_raw_log",
                    "unknown_task",
                    "unknown_method",
                    "duplicate_copy",
                    "manually_edited_output",
                    "unrecoverable_repository_state",
                    "missing_prompt_or_interface",
                    "missing_budget_or_stop_rule",
                ],
            },
        )
    if not common_audit.exists():
        write_yaml(
            common_audit,
            {
                "version": "common-audit-v1",
                "axes": [
                    "V1 scene inventory",
                    "V2 resolution",
                    "V3 boundary",
                    "V4 placement",
                    "V5 action",
                    "V6 contact window",
                    "V7 integrity",
                    "V8 execution integrity",
                    "V9 evidence accounting",
                ],
                "accepted_requires": [
                    "exec",
                    "scene_action_valid",
                    "core_evidence_complete",
                    "forbidden_edit_free",
                    "claim_use_nonblocking",
                ],
                "baseline_policy": "framework-only dashboards and online claim reports are not common endpoints",
            },
        )
    if not aliases.exists():
        write_yaml(
            aliases,
            {
                "version": "task-aliases-v1",
                "tasks": {
                    key: {"task_id": value[0], "solver": value[1], "case_slug": value[2]}
                    for key, value in TASK_ALIASES.items()
                },
                "methods": METHOD_ALIASES,
            },
        )
    return config


def _checksum_rows(rows):
    output = []
    for row in rows:
        for role, key in [
            ("manifest", "manifest_path"),
            ("raw_log", "raw_log_path"),
            ("prompt_or_interface", "prompt_path"),
        ]:
            value = row.get(key)
            if not value:
                continue
            path = Path(value)
            if not path.exists() or not path.is_file():
                continue
            digest = _sha256_file(path)
            output.append(
                {
                    "artifact_id": "artifact_" + digest[:16],
                    "run_uid": row["run_uid"],
                    "artifact_role": role,
                    "source_path": str(path),
                    "sha256": digest,
                    "bytes": path.stat().st_size,
                }
            )
    return output


def _designated_rows(rows):
    primary_tasks = {"argus_sharp", "cipc_msc", "stiffgipc_dbc"}
    methods = ["ad_hoc", "structured_prompt", "clothbenchagent"]
    output = []
    for task_id in sorted(primary_tasks):
        for method_id in methods:
            candidates = [
                row
                for row in rows
                if row["task_id"] == task_id
                and row["method_id"] == method_id
                and row["eligible"] == "yes"
            ]
            if not candidates:
                continue
            candidates.sort(
                key=lambda row: (
                    bool(row["artifact_pack_path"]),
                    bool(row["output_path"]),
                    row["run_label"],
                ),
                reverse=True,
            )
            row = candidates[0]
            output.append(
                {
                    "designation_id": "designated_{}_{}".format(task_id, method_id),
                    "run_uid": row["run_uid"],
                    "figure_id": "Fig5",
                    "panel_id": "{}_{}".format(task_id, method_id),
                    "source_image": "",
                    "source_hash": row["source_hash"],
                    "selection_basis": "deterministic eligible artifact-richness candidate",
                    "status": "requires_author_confirmation",
                    "notes": "case-level qualitative slice; not a random repetition",
                }
            )
    return output


def write_run_inventory(rows, output_root, source_roots=None, repo_root=None):
    output_root = Path(output_root)
    _write_protocol_config(output_root)
    inventory = ensure_dir(output_root / "inventory")
    complete = list(rows)
    eligible = [row for row in rows if row["eligible"] == "yes"]
    excluded = [row for row in rows if row["eligible"] != "yes"]
    write_csv(inventory / "complete_run_inventory.csv", RUN_INVENTORY_FIELDS, complete)
    write_csv(inventory / "eligible_run_inventory.csv", RUN_INVENTORY_FIELDS, eligible)
    write_csv(inventory / "excluded_run_inventory.csv", RUN_INVENTORY_FIELDS, excluded)
    write_csv(
        inventory / "artifact_checksums.csv",
        ARTIFACT_CHECKSUM_FIELDS,
        _checksum_rows(rows),
    )
    write_csv(
        inventory / "designated_figure_cases.csv",
        DESIGNATED_FIGURE_CASE_FIELDS,
        _designated_rows(rows),
    )
    repo_root = Path(repo_root or Path(__file__).resolve().parents[2])
    environment = {
        "snapshot_version": "environment-v1",
        "captured_at_utc": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "source_roots": [str(Path(value).expanduser().resolve()) for value in (source_roots or [])],
        "clothbenchagent_repo": str(repo_root),
        "clothbenchagent_commit": _command_output(["git", "rev-parse", "HEAD"], cwd=repo_root),
        "clothbenchagent_git_status": _command_output(["git", "status", "--short"], cwd=repo_root),
        "python": platform.python_version(),
        "python_executable": os.sys.executable,
        "platform": platform.platform(),
        "uname": " ".join(platform.uname()),
        "cpu": _command_output(["bash", "-lc", "lscpu | sed -n '1,24p'"]),
        "gpu": _command_output(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"]
        ),
        "agent_backends": sorted({row["agent_backend"] for row in rows}),
        "solver_repositories": _solver_snapshot(rows),
        "common_audit_version": "common-audit-v1",
    }
    write_json(output_root / "config" / "environment_snapshot.json", environment)
    summary = {
        "discovered": len(rows),
        "eligible": len(eligible),
        "excluded": len(excluded),
        "duplicates": len([row for row in excluded if row["exclusion_reason"] == "duplicate_copy"]),
        "method_task_condition_counts": {},
    }
    for row in rows:
        key = "{}|{}|{}".format(
            row["method_id"], row["task_id"], row["native_scene_condition"]
        )
        summary["method_task_condition_counts"][key] = (
            summary["method_task_condition_counts"].get(key, 0) + 1
        )
    write_json(inventory / "inventory_summary.json", summary)
    return {
        "output_root": output_root,
        "complete": complete,
        "eligible": eligible,
        "excluded": excluded,
        "summary": summary,
    }


def import_campaign(roots, output_root):
    """High-level import used by the CLI."""
    output_root = Path(output_root)
    _write_protocol_config(output_root)
    rows = discover_campaign_runs(roots, aliases=None, eligibility_rules=None)
    return write_run_inventory(
        rows,
        output_root,
        source_roots=roots,
        repo_root=Path(__file__).resolve().parents[2],
    )
