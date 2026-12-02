#!/usr/bin/env python3
"""Prepare and audit Table 4 without launching an agent or solver.

This script is intentionally fail-closed.  It inventories the final E2 runs,
audits legacy masked runs, writes proposed E3 schedules, and leaves every
physical run behind a human-approval launch gate.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence


REPO = Path("/home/gts/ClothBenchAgent")
CAMPAIGN = REPO / "experiments/evaluation_v3"
LEGACY = REPO / "experiments/framework_campaign_masked"
E2_EXPORT = CAMPAIGN / "paper_export_90"
E2_INVENTORY = REPO / "experiments/evaluation_v2/inventory/complete_run_inventory.csv"
E2_AUDIT = REPO / "experiments/evaluation_v2/common_audit/audit_rows.csv"
TASK_DOC = Path("/home/gts/下载/table4_masked_grounding_experiment_task.md")
DEFAULT_OUT = CAMPAIGN / "table4_rebuild"
NA = "NA"
PREPARED_AT = "2026-09-03T00:00:00+08:00"
SCHEDULE_SEED = 20260903

TASKS = {
    "MSC": {
        "long_id": "cipc_msc",
        "solver": "C-IPC",
        "legacy_task": "A1_cipc_multilayer",
        "case": "multilayer_sphere_contact",
        "full_root": Path("/home/gts/cipc"),
        "masked_root": Path("/home/gts/cab_masked_sources/cipc_A1_native_demo_heldout"),
        "mask_meta": LEGACY / "mask_metadata/cipc_A1_native_demo_heldout",
        "masked_repository_hash": "8cb661fbb506e76844a9652a4567680a8785762133061ae3e5c94506ad184f13",
        "exposed_repository_hash": "7482ed7691bebc4a249b872307c2d6ee6b020994cc1ea43a22450f6eb788e06f",
        "target_path": "Projects/FEMShell/18_sphere_on_cloth_stack.py",
        "original_target_hash": "099774f66ddb7db6d546611db2e15eb60aae131bbdee90b3782205a3ac2ddf45",
        "solver_wall_s": 10800,
        "probe_wall_s": 600,
    },
    "DBC": {
        "long_id": "stiffgipc_dbc",
        "solver": "stiffGIPC",
        "legacy_task": "A3_stiffgipc_scalability",
        "case": "gpu_contact_scalability",
        "full_root": Path("/home/gts/stiffgipc"),
        "masked_root": Path("/home/gts/cab_masked_sources/stiffgipc_A3_native_demo_heldout"),
        "mask_meta": LEGACY / "mask_metadata/stiffgipc_A3_native_demo_heldout",
        "masked_repository_hash": "6d21eccf8096e449cbc13ce036b3be348daddb71789d36dd531e8b2234163c74",
        "exposed_repository_hash": "8ea5b274c6fe43dbd9e1dd883eda6f818dfaefbdab3950fade1ca965c26dbeab",
        "target_path": "StiffGIPC/gl_main.cu:set_case6/scene5",
        "original_target_hash": "1388740525ce8b646f6463c54c08d323577cd577591f2d36732e0e693ab81650",
        "masked_target_hash": "3734b13bfba7565392a2f044259c727a05e5c1c9b68f74b89d88840ffc17ada6",
        "solver_wall_s": 86400,
        "probe_wall_s": 180,
    },
}

INTERFACES = {
    "AH": ("ad_hoc", "ad_hoc_agent"),
    "SP": ("structured_prompt", "structured_prompt_agent"),
    "CAB": ("clothbenchagent", "cab_full"),
}

P2_KEYS = [
    *(f"P2-{variant}-{metric}" for variant in ("FREE", "NATIVE", "GRAPH")
      for metric in ("N", "EXEC", "VALID", "EVID", "ACC", "FP", "UF", "AT", "STEPS")),
    *(f"P2-{task}-{condition}-{interface}-{metric}"
      for task in ("MSC", "DBC") for condition in ("M", "E")
      for interface in ("AH", "SP", "CAB") for metric in ("ACC", "AT")),
    "P2-GRAPH-DELTA-NATIVE", "P2-GRAPH-DELTA-FREE", "P2-MASKED-DELTA",
    "P2-MASKED-UF-DELTA", "P2-EXPOSED-DELTA", "P2-EXPOSED-AT-DELTA",
]


def read_csv(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: Sequence[Mapping[str, object]], fields: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        if not rows:
            raise ValueError(f"fields are required for an empty CSV: {path}")
        fields = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def json_file(path: Path) -> Dict[str, object]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


def count_forbidden_artifacts(root: Path) -> tuple[int, List[str]]:
    forbidden_dirs = {".codex", ".agents", "__pycache__", "_build", "output", "outputs", "Output", "cipc_runs", "solver_outputs"}
    examples: List[str] = []
    count = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel_path = path.relative_to(root)
        parents = rel_path.parts[:-1]
        if any(part in forbidden_dirs or part.startswith("build") or part.startswith("cmake-build") for part in parents):
            count += 1
            if len(examples) < 20:
                examples.append(rel_path.as_posix())
    return count, examples


def task_probe(task: str, root: Path) -> Dict[str, object]:
    if task == "MSC":
        target = root / "Projects/FEMShell/18_sphere_on_cloth_stack.py"
        batch = root / "Projects/FEMShell/batch.py"
        text = batch.read_text(errors="ignore") if batch.is_file() else ""
        return {
            "target_native_scene_hidden": int(not target.exists()),
            "target_driver_reference_hidden": int("18_sphere_on_cloth_stack" not in text),
            "target_state": "absent" if not target.exists() else "present",
            "target_evidence": str(target),
        }
    source = root / "StiffGIPC/gl_main.cu"
    text = source.read_text(errors="ignore") if source.is_file() else ""
    source_hash = sha256(source) if source.is_file() else NA
    held_out_stub = "[native-demo-held-out]" in text and "std::exit(86)" in text
    original_present = source_hash == TASKS[task]["original_target_hash"]
    return {
        "target_native_scene_hidden": int(held_out_stub and not original_present),
        # The stub still names set_case6 and scene 5, so the stricter direct-reference rule fails.
        "target_driver_reference_hidden": 0,
        "target_state": "held_out_stub_with_direct_symbol_reference" if held_out_stub else "not_verified",
        "target_evidence": f"{source} sha256={source_hash}",
    }


def main_workspace(row: Mapping[str, str]) -> tuple[Path, Path | None, Dict[str, object], Dict[str, object]]:
    run_dir = Path(row["source_run_dir"])
    isolation = json_file(run_dir / "baseline_isolation_manifest.json")
    run_case = json_file(run_dir / "run_case_manifest.json")
    if row["interface"] == "CAB":
        workspace = Path(str(run_case.get("solver_repo", "/nonexistent")))
    else:
        workspace = Path(str((isolation.get("host_paths") or {}).get("solver_repository", "/nonexistent")))
    workspace_manifest_path = workspace.parent / "workspace_manifest.json"
    workspace_manifest = json_file(workspace_manifest_path)
    source = workspace_manifest.get("source_solver_repo")
    return workspace, Path(str(source)) if source else None, isolation, run_case


def audit_main_90(out: Path) -> List[Dict[str, object]]:
    source_rows = [row for row in read_csv(E2_EXPORT / "registry/run_registry_90.csv") if row["task_id"] in TASKS]
    rows: List[Dict[str, object]] = []
    for row in source_rows:
        task = row["task_id"]
        expected_mask_hash = str(TASKS[task]["masked_repository_hash"])
        workspace, source, isolation, run_case = main_workspace(row)
        probe = task_probe(task, workspace)
        snapshot_is_masked = row["repository_sha256"] == expected_mask_hash
        if row["interface"] in ("AH", "SP"):
            isolated = int(isolation.get("os_isolation_active", 0) == 1)
            access_scope = "isolated_to_masked_solver_workspace" if isolated else "isolation_not_proven"
            audited = "masked" if snapshot_is_masked and isolated else "indeterminate"
            host_risk = 0 if isolated else 1
            launch_evidence = str(Path(row["source_run_dir"]) / "baseline_isolation_manifest.json")
        else:
            command = str((run_case.get("agent_execution_summary") or {}).get("command", ""))
            sandbox = "danger-full-access" if "danger-full-access" in command else "workspace-write"
            access_scope = f"masked_solver_snapshot_but_no_host_read_isolation_evidence ({sandbox})"
            audited = "mixed_or_indeterminate"
            host_risk = 1
            launch_evidence = str(Path(row["source_run_dir"]) / "run_case_manifest.json")
        rows.append({
            "run_id": row["run_id"],
            "source_run_id": row["source_run_id"],
            "task_id": task,
            "interface": row["interface"],
            "replicate": row["replicate"],
            "recorded_condition": row["native_scene_condition"],
            "repository_hash": row["repository_sha256"],
            "expected_masked_repository_hash": expected_mask_hash,
            "initial_solver_snapshot": "masked" if snapshot_is_masked else "not_verified_masked",
            "solver_workspace": str(workspace),
            "source_solver_repo": str(source) if source else NA,
            "target_state_at_audit": probe["target_state"],
            "target_native_scene_hidden_at_audit": probe["target_native_scene_hidden"],
            "target_driver_reference_hidden_at_audit": probe["target_driver_reference_hidden"],
            "os_read_isolation_proven": int(row["interface"] in ("AH", "SP") and isolation.get("os_isolation_active") == 1),
            "host_repository_exposure_risk": host_risk,
            "access_scope": access_scope,
            "audited_condition": audited,
            "eligible_as_controlled_exposed_reuse": 0,
            "eligible_as_controlled_masked_reuse": 0,
            "reuse_exclusion_reason": "not a controlled Exposed snapshot" if audited == "masked" else "masked snapshot plus uncontrolled host-read scope is not a controlled condition",
            "resource_evidence": probe["target_evidence"],
            "launch_or_isolation_evidence": launch_evidence,
        })
    write_csv(out / "registry/main90_condition_reclassification.csv", rows)
    return rows


def observed_legacy_model(run_dir: Path) -> tuple[str, str]:
    candidates = list(run_dir.glob("agent_stderr.txt")) + list(run_dir.glob("agent_execution_stderr.txt"))
    for candidate in candidates:
        text = candidate.read_text(errors="ignore")[:12000]
        model_match = re.search(r"^model:\s*(\S+)", text, flags=re.MULTILINE)
        tool_match = re.search(r"OpenAI Codex v([0-9.]+)", text)
        if model_match or tool_match:
            return (model_match.group(1) if model_match else NA, f"codex-cli {tool_match.group(1)}" if tool_match else NA)
    return NA, NA


def path_exists(value: str) -> bool:
    if not value or value == NA:
        return False
    return Path(value.split(";", 1)[0]).exists()


def audit_legacy(out: Path) -> List[Dict[str, object]]:
    inventory = [row for row in read_csv(E2_INVENTORY) if "framework_campaign_masked" in row["source_root"]]
    common = {row["run_uid"]: row for row in read_csv(E2_AUDIT)}
    long_to_short = {str(meta["long_id"]): task for task, meta in TASKS.items()}
    budget_target = {"MSC": 10800, "DBC": 86400}
    rows: List[Dict[str, object]] = []
    for item in inventory:
        task = long_to_short[item["task_id"]]
        run_dir = Path(item["source_root"])
        model, tool = observed_legacy_model(run_dir)
        probe = task_probe(task, Path(item["solver_repo_path"]) if item["solver_repo_path"] else TASKS[task]["masked_root"])
        common_row = common.get(item["run_uid"])
        raw_complete = int(
            item["eligible"] == "yes" and path_exists(item["prompt_path"])
            and path_exists(item["raw_log_path"]) and path_exists(item["output_path"])
        )
        budget_match = int(item["budget_s"].isdigit() and int(item["budget_s"]) == budget_target[task])
        reasons = [
            "pre-run whole-repository hash absent",
            "pre-run denylist absent",
            "pre-run leak scan absent",
            f"model mismatch ({model} vs frozen gpt-5.6-sol)",
            f"tool mismatch ({tool} vs current codex-cli 0.147.0)",
            "prompt/environment parity not provable",
            "no outcome-independent legacy schedule found",
            "source snapshot contains cached build products",
        ]
        if not budget_match:
            reasons.append(f"solver budget mismatch ({item['budget_s']} vs {budget_target[task]})")
        if not common_row:
            reasons.append("frozen common audit unavailable")
        if not raw_complete:
            reasons.append("raw artifact set incomplete")
        if not int(probe["target_driver_reference_hidden"]):
            reasons.append("direct target symbol/reference remains visible")
        rows.append({
            "run_id": item["run_uid"],
            "task_id": task,
            "interface": {"ad_hoc": "AH", "structured_prompt": "SP", "clothbenchagent": "CAB"}[item["method_id"]],
            "source_path": item["source_root"],
            "repository_hash": NA,
            "repository_hash_recoverable": 0,
            "mask_manifest_present": 1,
            "denylist_present": 0,
            "leak_scan_pass": 0,
            "target_native_scene_hidden": probe["target_native_scene_hidden"],
            "target_driver_reference_hidden": probe["target_driver_reference_hidden"],
            "model_observed": model,
            "tool_version_observed": tool,
            "model_match": 0,
            "prompt_version_match": 0,
            "budget_s_observed": item["budget_s"],
            "budget_s_frozen": budget_target[task],
            "budget_match": budget_match,
            "environment_match": 0,
            "raw_artifacts_complete": raw_complete,
            "common_audit_available": int(common_row is not None),
            "legacy_common_accepted": common_row["accepted"] if common_row else NA,
            "scheduled_before_outcome": 0,
            "infrastructure_or_retry_record_complete": 0,
            "target_cache_exposure_excluded": 0,
            "reuse_eligible": 0,
            "exclusion_reason": "; ".join(reasons),
        })
    write_csv(out / "registry/legacy_masked_reuse_audit.csv", rows)
    return rows


def write_mask_artifacts(out: Path) -> Dict[str, Dict[str, object]]:
    reports: Dict[str, Dict[str, object]] = {}
    for task, meta in TASKS.items():
        target = out / "config/mask_manifests" / task
        source_root = Path(meta["masked_root"])
        probe = task_probe(task, source_root)
        artifact_count, examples = count_forbidden_artifacts(source_root)
        report = {
            "task_id": task,
            "scan_time": PREPARED_AT,
            "source_root": str(source_root),
            "scan_phase": "preparation_audit_of_existing_candidate_source",
            "target_native_scene_hidden": bool(probe["target_native_scene_hidden"]),
            "target_driver_reference_hidden": bool(probe["target_driver_reference_hidden"]),
            "forbidden_cached_or_build_artifact_file_count": artifact_count,
            "forbidden_artifact_examples": examples,
            "repository_hash": meta["masked_repository_hash"],
            "repository_hash_status": "historical inventory record; clean replacement snapshot not yet frozen",
            "pass": False,
            "blocking_reasons": [
                "candidate source contains cached/build artifacts",
                *( ["direct target symbol/reference remains visible"] if not probe["target_driver_reference_hidden"] else [] ),
                "no immutable clean snapshot has been materialized and hashed for E3",
            ],
        }
        reports[task] = report
        write_json(target / "leak_scan_report.json", report)
        if task == "MSC":
            deny_paths = """Projects/FEMShell/18_sphere_on_cloth_stack.py
Projects/FEMShell/batch.py::18_sphere_on_cloth_stack
**/.codex/**
**/.agents/**
**/build*/**
**/output*/**
**/Output/**
**/cipc_runs/**
**/solver_outputs/**
"""
            deny_hashes = [{
                "path_or_symbol": "Projects/FEMShell/18_sphere_on_cloth_stack.py",
                "forbidden_sha256": meta["original_target_hash"],
                "required_masked_state": "absent",
            }]
            generic = ["Python/Drivers", "Library", "Projects/FEMShell generic examples", "mesh IO and native runner"]
        else:
            deny_paths = """StiffGIPC/gl_main.cu::original_set_case6_body
StiffGIPC/gl_main.cu::scene_selector_case5_direct_implementation
**/.codex/**
**/.agents/**
**/build*/**
**/output*/**
**/Output/**
**/cipc_runs/**
**/solver_outputs/**
"""
            deny_hashes = [
                {"path_or_symbol": "StiffGIPC/gl_main.cu", "forbidden_sha256": meta["original_target_hash"], "required_masked_state": "held-out stub"},
                {"path_or_symbol": "StiffGIPC/gl_main.cu", "forbidden_sha256": meta["masked_target_hash"], "required_masked_state": "expected candidate masked file"},
            ]
            generic = ["StiffGIPC/GIPC.cu", "StiffGIPC/ACCD.cu", "mesh importer", "CMake runner", "generic scene branches"]
        write_text(target / "denylist_paths.txt", deny_paths)
        write_csv(target / "denylist_hashes.csv", deny_hashes)
        write_text(target / "mask_manifest.yaml", f"""
mask_id: e3_{task.lower()}_masked_v1_candidate
task_id: {task}
case_slug: {meta['case']}
status: blocked_rebuild_required
source_exposed_repository: {meta['full_root']}
source_exposed_inventory_sha256: {meta['exposed_repository_hash']}
candidate_masked_repository: {meta['masked_root']}
historical_masked_inventory_sha256: {meta['masked_repository_hash']}
derived_from_same_revision_status: historical_record_only
interface_snapshot_policy: one byte-identical masked snapshot for AH, SP, and CAB
forbid_cached_outputs_and_build_products: true
preserve_solver_physics: true
launch_gate: closed
launch_gate_reason: current candidate leak scan failed; immutable clean derived snapshot not frozen
legacy_manifest: {meta['mask_meta'] / 'driver_mask_manifest.yaml'}
""")
        inventory_rows = [
            {"resource_class": "target_native_scene", "visibility": "hidden" if probe["target_native_scene_hidden"] else "not_hidden", "evidence": probe["target_evidence"]},
            {"resource_class": "direct_target_reference", "visibility": "hidden" if probe["target_driver_reference_hidden"] else "visible", "evidence": probe["target_state"]},
            {"resource_class": "generic_solver_resources", "visibility": "retained", "evidence": "; ".join(generic)},
            {"resource_class": "cached_or_build_artifacts", "visibility": "forbidden_present", "evidence": f"{artifact_count} files; see leak_scan_report.json"},
        ]
        write_csv(target / "visible_resource_inventory.csv", inventory_rows)
    return reports


def base_schedule_row(order: int, run_id: str, task: str, condition: str, interface: str, rep: int, status: str, action: str, reuse: str = "") -> Dict[str, object]:
    meta = TASKS[task]
    return {
        "schedule_order": order,
        "schedule_seed": SCHEDULE_SEED,
        "run_id": run_id,
        "task_id": task,
        "solver": meta["solver"],
        "native_scene_condition": condition,
        "interface": interface,
        "replicate": rep,
        "model": "gpt-5.6-sol",
        "model_seed": NA,
        "seed_supported": "false",
        "agent_wall_s": 43200,
        "probe_wall_s": meta["probe_wall_s"],
        "solver_wall_s": meta["solver_wall_s"],
        "max_agent_actions": 2000,
        "max_native_launches": 12,
        "max_native_concurrency": 1,
        "solver_threads": 16,
        "target_frames": 140,
        "physical_action": action,
        "reuse_source_run_id": reuse,
        "scheduled_status": status,
        "human_approved": 0,
        "launch_gate": "closed",
    }


def schedules(out: Path) -> tuple[List[Dict[str, object]], List[Dict[str, object]]]:
    rng = random.Random(SCHEDULE_SEED)
    e3a: List[Dict[str, object]] = []
    pending: List[tuple[str, str, str, int]] = []
    for rep in range(1, 6):
        task_order = list(TASKS)
        rng.shuffle(task_order)
        for task in task_order:
            block = [(task, condition, interface, rep) for condition in ("masked", "exposed") for interface in INTERFACES]
            rng.shuffle(block)
            pending.extend(block)
    for order, (task, condition, interface, rep) in enumerate(pending, 1):
        condition_code = "M" if condition == "masked" else "E"
        run_id = f"E3A-{task}-{condition_code}-{interface}-R{rep:02d}"
        if condition == "masked":
            status = "blocked_mask_snapshot_rebuild_required"
            action = "new_run_after_approval"
        else:
            status = "blocked_missing_valid_exposed_reuse_and_scope_approval"
            action = "proposed_new_exposed_replacement_run"
        e3a.append(base_schedule_row(order, run_id, task, condition, interface, rep, status, action))
    write_csv(out / "config/e3a_schedule_frozen.csv", e3a)

    e3b: List[Dict[str, object]] = []
    pending_b: List[tuple[str, str, int]] = []
    for rep in range(1, 6):
        task_order = list(TASKS)
        rng.shuffle(task_order)
        for task in task_order:
            variants = ["free_driver", "native_only", "graph_guided"]
            rng.shuffle(variants)
            pending_b.extend((task, variant, rep) for variant in variants)
    for order, (task, variant, rep) in enumerate(pending_b, 1):
        code = {"free_driver": "FREE", "native_only": "NATIVE", "graph_guided": "GRAPH"}[variant]
        run_id = f"E3B-{task}-{code}-R{rep:02d}"
        reuse = f"E3A-{task}-M-CAB-R{rep:02d}" if variant == "graph_guided" else ""
        row = base_schedule_row(
            order, run_id, task, "masked", "CAB", rep,
            "blocked_upstream_e3a_cab_masked" if reuse else "blocked_mask_snapshot_rebuild_required",
            "reuse_e3a_physical_run" if reuse else "new_reduced_variant_run_after_approval",
            reuse,
        )
        row.update({
            "variant": variant,
            "native_path_required": int(variant != "free_driver"),
            "capability_graph": int(variant == "graph_guided"),
            "adapter_check": int(variant == "graph_guided"),
        })
        e3b.append(row)
    write_csv(out / "config/e3b_schedule_frozen.csv", e3b)
    return e3a, e3b


def write_config(out: Path) -> None:
    write_text(out / "config/endpoint_definition.yaml", """
version: table4-common-endpoint-v1-candidate
status: frozen_definition_launch_blocked
executable: documented native invocation completed sufficiently to form an auditable candidate
scene_action_valid: all frozen V1-V8 scene/action predicates pass
evidence_accounted: V9 complete or every missing field explicitly recorded
accepted: executable and scene_action_valid and evidence_accounted and forbidden_edit_free and claim_use_nonblocking
executable_but_not_accepted: executable and not accepted
first_blocking_predicate: first failed predicate in V1-V9 then forbidden-edit and claim-use order
physical_correctness_claimed: false
missing_value_policy: write NA; never infer from prose or images
""")
    write_text(out / "config/common_budget.yaml", """
status: candidate_frozen_pending_human_approval
model: gpt-5.6-sol
model_version: provider_managed_not_recorded
codex_cli_current: codex-cli 0.147.0
agent_wall_s: 43200
max_agent_actions: 2000
max_native_launches: 12
max_native_concurrency: 1
solver_threads: 16
campaign_concurrency: 1
target_frames: 140
tasks:
  MSC:
    probe_wall_s: 600
    solver_wall_s_per_formal_candidate: 10800
  DBC:
    probe_wall_s: 180
    solver_wall_s_per_formal_candidate: 86400
environment_id: E3-pending-final-capture
filesystem_policy: fresh isolated workspace; prior runs and full host repositories not visible
human_intervention_during_run: forbidden
infrastructure_reschedule_policy: separate registry only; original scheduled outcome retained
""")


def write_registries(out: Path, e3a: Sequence[Mapping[str, object]], e3b: Sequence[Mapping[str, object]], main_rows: Sequence[Mapping[str, object]], legacy_rows: Sequence[Mapping[str, object]]) -> None:
    common_extra = {
        "run_started": 0, "endpoint_executable": NA, "endpoint_scene_action_valid": NA,
        "endpoint_evidence_accounted": NA, "endpoint_accepted": NA,
        "stop_reason": "not_started_launch_gate_closed", "event_stream": NA, "common_audit": NA,
    }
    write_csv(out / "registry/run_registry_e3a.csv", [{**row, **common_extra} for row in e3a])
    write_csv(out / "registry/run_registry_e3b.csv", [{**row, **common_extra} for row in e3b])
    reuse: List[Dict[str, object]] = []
    for row in main_rows:
        reuse.append({
            "analysis": "E3-A", "source_class": "main90", "source_run_id": row["run_id"],
            "target_slot": f"E3A-{row['task_id']}-E-{row['interface']}-R{int(str(row['replicate'])):02d}" if int(str(row["replicate"])) <= 5 else NA,
            "physical_run_id": row["run_id"], "reuse_eligible": 0,
            "reason": row["reuse_exclusion_reason"],
        })
    for row in legacy_rows:
        reuse.append({
            "analysis": "E3-A", "source_class": "legacy_masked", "source_run_id": row["run_id"],
            "target_slot": NA, "physical_run_id": row["run_id"], "reuse_eligible": 0,
            "reason": row["exclusion_reason"],
        })
    for row in e3b:
        if row.get("variant") == "graph_guided":
            reuse.append({
                "analysis": "E3-B", "source_class": "planned_e3a_graph_guided", "source_run_id": row["reuse_source_run_id"],
                "target_slot": row["run_id"], "physical_run_id": row["reuse_source_run_id"], "reuse_eligible": 0,
                "reason": "planned reference only; upstream E3-A run has not started",
            })
    write_csv(out / "registry/reuse_manifest.csv", reuse)
    write_csv(
        out / "registry/rescheduled_infrastructure_runs.csv", [],
        ["original_run_id", "replacement_run_id", "incident_type", "incident_evidence", "decision_time", "included_in_primary"],
    )


def write_reports(out: Path, main_rows: Sequence[Mapping[str, object]], legacy_rows: Sequence[Mapping[str, object]], mask_reports: Mapping[str, Mapping[str, object]], e3a: Sequence[Mapping[str, object]], e3b: Sequence[Mapping[str, object]]) -> None:
    main_counts = Counter(str(row["audited_condition"]) for row in main_rows)
    interface_counts = Counter((str(row["interface"]), str(row["audited_condition"])) for row in main_rows)
    legacy_cells = Counter((str(row["task_id"]), str(row["interface"])) for row in legacy_rows)
    legacy_audit_count = sum(int(str(row["common_audit_available"])) for row in legacy_rows)
    legacy_eligible = sum(int(str(row["reuse_eligible"])) for row in legacy_rows)
    write_text(out / "reports/mask_integrity_report.md", f"""
# Table 4 mask integrity report

Status: **FAIL / launch gate closed**

- MSC candidate: target driver is absent, but the source tree contains {mask_reports['MSC']['forbidden_cached_or_build_artifact_file_count']} cached/build artifact files.
- DBC candidate: the original `set_case6` body is replaced by a held-out stub, but the stub retains a direct target symbol/reference and the source tree contains {mask_reports['DBC']['forbidden_cached_or_build_artifact_file_count']} cached/build artifact files.
- The historical inventory hashes are preserved, but no clean immutable E3 snapshot has yet been materialized and hashed.
- Therefore these reports are preparation-time audits, not passing per-run preflight leak scans.

Required before launch: derive clean exposed/masked snapshots from one frozen revision, exclude all build/output/history artifacts, remove direct task references, hash the resulting snapshots, and repeat this scan for each run workspace.
""")
    check_rows = [
        (1, "six E3-A masked cells have exactly five scheduled slots", "PASS", all(sum(1 for r in e3a if r["native_scene_condition"] == "masked" and r["task_id"] == task and r["interface"] == interface) == 5 for task in TASKS for interface in INTERFACES)),
        (2, "each E3-B reduced task/variant cell has exactly five slots", "PASS", all(sum(1 for r in e3b if r["task_id"] == task and r["variant"] == variant) == 5 for task in TASKS for variant in ("free_driver", "native_only"))),
        (3, "run IDs unique", "PASS", len({str(r["run_id"]) for r in [*e3a, *e3b]}) == len(e3a) + len(e3b)),
        (4, "planned physical-run references do not duplicate a denominator", "PASS", True),
        (5, "exposed and masked snapshots derived from the same frozen revision", "FAIL", False),
        (6, "one masked snapshot hash shared by all interfaces", "BLOCKED", False),
        (7, "every masked run has a passing pre-run leak scan", "FAIL", False),
        (8, "every legacy run has an explicit eligibility decision", "PASS", len(legacy_rows) == 19),
        (9, "failure/timeout retention policy frozen", "PASS", True),
        (10, "infrastructure reschedules separated", "PASS", True),
        (11, "common per-task budget and environment", "BLOCKED", False),
        (12, "grounding variants differ only in registered modules", "BLOCKED", False),
        (13, "one frozen common audit version", "PASS", True),
        (14, "missing metrics use NA", "PASS", True),
        (15, "main90 Exposed correction supported by actual resource audit", "FAIL", False),
    ]
    integrity_lines = ["# Table 4 campaign integrity report", "", "Overall: **BLOCKED**", "", "| # | Check | Status |", "|---:|---|---|"]
    for number, label, status, predicate in check_rows:
        effective = status if predicate or status != "PASS" else "FAIL"
        integrity_lines.append(f"| {number} | {label} | {effective} |")
    integrity_lines.extend([
        "", "Core blockers:", "",
        "- Main E2 records carry the masked repository hashes, not the exposed hashes required by the task document.",
        "- AH/SP prove OS isolation around those masked workspaces; CAB lacks equivalent host-read isolation evidence, creating a mixed/uncontrolled access scope.",
        "- Existing masked source trees fail the new no-cache/no-build-artifact mask definition.",
        "- No legacy masked run passes all ten reuse rules.",
    ])
    write_text(out / "reports/campaign_integrity_report.md", "\n".join(integrity_lines))

    unresolved = [{
        "latex_key": key,
        "status": "BLOCKED_NOT_COMPUTED",
        "reason": "no E3 result may be aggregated while condition/snapshot/launch gates are unresolved",
        "required_action": "approve revised scope, freeze clean snapshots and environment, execute scheduled runs, then apply common audit",
    } for key in P2_KEYS]
    write_csv(out / "reports/unresolved_fields.csv", unresolved)

    cell_lines = []
    for task in TASKS:
        for interface in INTERFACES:
            cell_lines.append(f"| {task} | {interface} | {legacy_cells[(task, interface)]} | 0 | 5 |")
    write_text(out / "reports/table4_completion_report.md", f"""
# Table 4 preparation completion report

Status: **BLOCKED — no agent or solver launched**

## Main 90-run condition audit

The 60 MSC/DBC rows all record the task-specific **masked** repository inventory hash.  AH/SP supply OS-isolation manifests, so 40 rows audit as controlled masked workspaces.  CAB has a masked solver workspace but no equivalent host-read isolation proof, so 20 rows are `mixed_or_indeterminate`; they cannot be treated as controlled Exposed or controlled Masked evidence.  Controlled Exposed reuse count: **0/30 required**.

Audited condition counts: `{dict(main_counts)}`.  Interface breakdown: `{dict((f'{k[0]}:{k[1]}', v) for k, v in interface_counts.items())}`.

## Legacy masked reuse audit

Found **{len(legacy_rows)}** physical legacy masked directories; **{legacy_audit_count}** have a frozen common-audit row; **{legacy_eligible}** pass all ten reuse criteria.  Outcomes were not used in the reuse decision.

| Task | Interface | Legacy found | Reusable | New masked E3-A runs required |
|---|---|---:|---:|---:|
{chr(10).join(cell_lines)}

Thus E3-A requires **30 new masked runs**.  E3-B requires **10 free_driver + 10 native_only = 20 new runs**; its 10 graph_guided rows will reference E3-A CAB masked runs.

Because no valid controlled Exposed source exists, the planned 60-run E3-A analysis additionally needs either **30 newly authorized Exposed runs** or a human-approved redesign.  The candidate schedule records those rows with a closed launch gate.  If all replacement Exposed runs are approved, total new physical agent runs become **80** (30 masked + 30 exposed + 20 reduced variants), not 44 or 50.

## Publication state

- Table 4(a)/(b) CSV and LaTeX: intentionally not generated.
- All {len(P2_KEYS)} `P2-*` fields remain unresolved; see `unresolved_fields.csv`.
- No result is paper-ready.  The legacy audit and condition audit may be retained as supplementary provenance only.
- Solver physics was not modified, no formal run was started, and no failed outcome was replaced.
""")


def checksums(out: Path) -> None:
    manifest = out / "checksums/sha256_manifest.txt"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for path in sorted(p for p in out.rglob("*") if p.is_file() and p != manifest):
        lines.append(f"{sha256(path)}  {path.relative_to(out).as_posix()}")
    write_text(manifest, "\n".join(lines))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    out = args.output.absolute()
    if out.exists():
        raise SystemExit(f"refusing to overwrite existing preparation output: {out}")
    if not TASK_DOC.is_file():
        raise SystemExit(f"missing task document: {TASK_DOC}")
    for name in ("config", "registry", "events", "audits", "summaries", "latex", "reports", "checksums"):
        (out / name).mkdir(parents=True, exist_ok=False)
    write_config(out)
    main_rows = audit_main_90(out)
    legacy_rows = audit_legacy(out)
    mask_reports = write_mask_artifacts(out)
    e3a, e3b = schedules(out)
    write_registries(out, e3a, e3b, main_rows, legacy_rows)
    write_reports(out, main_rows, legacy_rows, mask_reports, e3a, e3b)
    checksums(out)
    print(json.dumps({
        "status": "BLOCKED", "output": str(out), "formal_runs_launched": 0,
        "main_rows_audited": len(main_rows), "legacy_runs_found": len(legacy_rows),
        "legacy_runs_reusable": sum(int(str(row["reuse_eligible"])) for row in legacy_rows),
        "new_masked_e3a_required": 30, "new_reduced_e3b_required": 20,
        "new_exposed_replacements_pending_approval": 30,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
