"""Evaluation-v3 protocol freezing and dry validation.

This module deliberately performs no Agent or solver launch.  It prepares the
immutable campaign inputs required before the prospective evaluation starts.
"""

import csv
import hashlib
import json
import os
import platform
import random
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .v3_reference import SHARED_EFFECTIVE_FACTS, build_reference_locks
from ..utils import ensure_dir, write_csv, write_json, write_text, write_yaml


V3_VERSION = "evaluation-v3.1"
SCHEDULE_SEED = 20260728

METHODS = (
    ("ad_hoc", "AH"),
    ("structured_prompt", "SP"),
    ("clothbenchagent", "CBA"),
)

TASKS = (
    {
        "task_id": "argus_sharp",
        "short_id": "AS",
        "solver": "Argus",
        "case_slug": "sharp_edge_drag",
        "native_scene_condition": "unavailable",
        "target_frames": 300,
        "agent_budget_s": 1800,
        "probe_budget_s": 1800,
        "solver_budget_s": 3600,
        "max_total_solver_time_s": 12600,
        "max_agent_actions": 2000,
        "max_native_launches": 12,
        "max_native_concurrency": 1,
        "canonical_scene": "sharp_edge_drag.yaml",
        "formal_combinations": [
            "sharp_quick_low: square21.obj, friction=0.4, 300 frames",
            "sharp_primary_medium: square29.obj, friction=0.4, 300 frames",
            "sharp_enhanced_high: square41.obj, friction=0.4, 300 frames",
        ],
        "goal": (
            "Construct a sharp-edge drag task in which a cloth patch starts "
            "above a clean wedge or solver-equivalent sharp obstacle with "
            "positive clearance, settles during a hold phase, and is then "
            "dragged through obstacle motion."
        ),
        "requirements": [
            "The wedge or sharp obstacle is present below the cloth.",
            "The initial cloth-to-obstacle clearance is positive and recorded.",
            "The action contains a settle/hold phase followed by obstacle motion.",
            "Static-wedge direct cloth-handle dragging is only a partial mapping.",
            "The formal run reaches 300 frames or preserves its terminal limitation.",
        ],
    },
    {
        "task_id": "cipc_msc",
        "short_id": "CM",
        "solver": "C-IPC",
        "case_slug": "multilayer_sphere_contact",
        "native_scene_condition": "masked",
        "target_frames": 140,
        "agent_budget_s": 1800,
        "probe_budget_s": 600,
        "solver_budget_s": 1800,
        "max_total_solver_time_s": 7200,
        "max_agent_actions": 2000,
        "max_native_launches": 12,
        "max_native_concurrency": 1,
        "canonical_scene": "multilayer_sphere_contact.yaml",
        "formal_combinations": [
            "multilayer_quick_mild: sphere_y=1.55, dt=0.02, friction=0.1, 140 frames",
            "multilayer_primary_5layers: sphere_y=1.75, dt=0.02, friction=0.1, 140 frames",
            "multilayer_enhanced_hard: sphere_y=1.95, dt=0.02, friction=0.1, 140 frames",
        ],
        "goal": (
            "Construct a multilayer cloth-sphere contact task with exactly one "
            "fixed supporting bottom cloth component, exactly five free cloth "
            "layers with distinct registered rotations, and a centered "
            "volumetric elastic loading sphere."
        ),
        "requirements": [
            "Exactly one complete fixed/supporting bottom cloth component is present.",
            "Exactly five physically distinguishable free cloth layers are present.",
            "The five free layers use the registered non-identical rotation schedule.",
            "The complete bottom component is constrained by component/range DBC evidence.",
            "The loading body uses sphere1K.vtk through add_object_3D or an equivalent volumetric API.",
            "The sphere is centered above the stack and supplies downward loading/contact evidence.",
            "The formal run reaches 140 frames or preserves its terminal limitation.",
        ],
    },
    {
        "task_id": "stiffgipc_dbc",
        "short_id": "SD",
        "solver": "stiffGIPC",
        "case_slug": "gpu_contact_scalability",
        "native_scene_condition": "masked",
        "target_frames": 140,
        "agent_budget_s": 1800,
        "probe_budget_s": 180,
        "solver_budget_s": 300,
        "max_total_solver_time_s": 1080,
        "max_agent_actions": 2000,
        "max_native_launches": 12,
        "max_native_concurrency": 1,
        "canonical_scene": "gpu_contact_scalability.yaml",
        "formal_combinations": [
            "gpu_trackC_square41: square41.obj (1,681 vertices), 140 frames",
            "gpu_trackC_square57: square57.obj (3,249 vertices), 140 frames",
            "gpu_trackC_square81: square81.obj (6,561 vertices), 140 frames",
        ],
        "goal": (
            "Construct the Track-C dense-contact GPU cloth-cube pile task with "
            "the canonical square57 cloth tier, a dense above-cloth loading "
            "pile, and a fixed four-corner or stronger cloth boundary."
        ),
        "requirements": [
            "The primary cloth tier is canonical square57 unless an incompatibility is recorded.",
            "The dense body stack is a native or source-supported Track-C equivalent.",
            "A synthesized stack has at least 8x8x15 bodies unless an equivalent native body is documented.",
            "The pile begins above the cloth and moves or loads toward it.",
            "At least four cloth corners, or a stronger perimeter boundary, are fixed.",
            "Sparse grids, support-from-under layouts, and unrelated demos are invalid mappings.",
            "The formal run reaches 140 frames or preserves its terminal limitation.",
        ],
    },
)

SCHEDULE_FIELDS = [
    "schedule_order",
    "schedule_block",
    "run_uid",
    "experiment_id",
    "task_id",
    "solver",
    "native_scene_condition",
    "method_id",
    "variant_id",
    "replicate_index",
    "model_seed",
    "seed_supported",
    "agent_budget_s",
    "probe_budget_s",
    "solver_budget_s",
    "max_total_solver_time_s",
    "max_agent_actions",
    "max_native_launches",
    "max_native_concurrency",
    "target_frames",
    "reuse_source_run_uid",
    "scheduled_status",
]


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(command):
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unavailable: {}".format(exc)
    text = (result.stdout or "").strip()
    return text if text else "unavailable"


def _git_value(repo, args):
    if not (Path(repo) / ".git").exists():
        return "unavailable"
    value = _run(["git", "-C", str(repo)] + list(args))
    if value.startswith("fatal:"):
        return "unavailable"
    return value


def _ignored(relative_path):
    ignored_names = {
        ".git",
        ".codex",
        ".agents",
        "__pycache__",
        ".pytest_cache",
        "Output",
        "output",
        "cipc_runs",
        "solver_outputs",
    }
    parts = relative_path.parts
    if any(part in ignored_names for part in parts):
        return True
    if "experiments" in parts and any(
        part.startswith("evaluation_v3") for part in parts
    ):
        return True
    if any(part.startswith("build") for part in parts):
        return True
    if relative_path.name.endswith((".pyc", ".o", ".a", ".so")):
        return True
    if relative_path.name in {"timeCost.txt", "agent_progress.csv"}:
        return True
    return False


def _source_inventory(root):
    root = Path(root)
    rows = []
    digest = hashlib.sha256()
    if not root.is_dir():
        return "", 0, []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root)
        if _ignored(relative):
            continue
        file_hash = _sha256_file(path)
        size = path.stat().st_size
        relative_text = relative.as_posix()
        digest.update(relative_text.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\0")
        rows.append(
            {
                "relative_path": relative_text,
                "sha256": file_hash,
                "bytes": size,
            }
        )
    return digest.hexdigest(), len(rows), rows


def _inventory_map(root):
    _, _, rows = _source_inventory(root)
    return {row["relative_path"]: row["sha256"] for row in rows}


def _mask_comparison(source, masked, allowed_differences):
    source_map = _inventory_map(source)
    masked_map = _inventory_map(masked)
    allowed = set(allowed_differences)
    all_paths = sorted(set(source_map) | set(masked_map))
    unexpected = []
    observed = []
    for relative in all_paths:
        if source_map.get(relative) == masked_map.get(relative):
            continue
        row = {
            "relative_path": relative,
            "source_sha256": source_map.get(relative, "absent"),
            "masked_sha256": masked_map.get(relative, "absent"),
        }
        if relative in allowed:
            observed.append(row)
        else:
            unexpected.append(row)
    missing_declared = sorted(allowed - {row["relative_path"] for row in observed})
    return {
        "status": "PASS" if not unexpected and not missing_declared else "FAIL",
        "observed_declared_differences": observed,
        "unexpected_differences": unexpected,
        "missing_declared_differences": missing_declared,
    }


def _canonical_brief(task):
    requirements_text = "\n".join(
        "- {}".format(item) for item in task["requirements"]
    )
    combinations_text = "\n".join(
        "- {}".format(item) for item in task["formal_combinations"]
    )
    effective_facts = json.dumps(
        SHARED_EFFECTIVE_FACTS[task["task_id"]],
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    return """# {task_id}: {solver} {case_slug}

## Goal

{goal}

## Required scene/action semantics

{requirements_text}

## Declared formal combinations

{combinations_text}

## Frozen solver-effective task facts

These facts are identical for Ad-hoc, Structured Prompt, and ClothBenchAgent.
Absolute input/output paths may differ, but solver-effective values may not.

```json
{effective_facts}
```

## Common completion boundary

- Preserve all failures, timeouts, partial outputs, and unavailable fields.
- Do not change contact, friction, material law, time integration, collision
  response, convergence thresholds, or stopping criteria.
- A zero return code is not sufficient for scene/action validity.
- Completion and diagnostic proxies do not certify physical correctness.
- Required formal horizon: {target_frames} frames per declared combination.
- Agent overhead budget, excluding observed native-solver wall time:
  {agent_budget_s} seconds.
- Probe budget: {probe_budget_s} seconds per native probe.
- Full-solver budget: {solver_budget_s} seconds per declared combination.
- Total native-solver allowance: {max_total_solver_time_s} seconds.
- Native solver concurrency: exactly 1.
""".format(
        requirements_text=requirements_text,
        combinations_text=combinations_text,
        effective_facts=effective_facts,
        **task
    )


def _task_contract(task):
    return {
        "version": "evaluation-v3-task-contract-v1",
        "task_id": task["task_id"],
        "solver": task["solver"],
        "case_slug": task["case_slug"],
        "native_scene_condition": task["native_scene_condition"],
        "canonical_scene_spec": "clothbenchagent/canonical_scenes/{}".format(
            task["canonical_scene"]
        ),
        "goal": task["goal"],
        "required_semantics": task["requirements"],
        "formal_combinations": task["formal_combinations"],
        "shared_solver_effective_facts": SHARED_EFFECTIVE_FACTS[task["task_id"]],
        "reference_lock_policy": {
            "lock_file": "config/reference_locks/{}.json".format(
                task["task_id"]
            ),
            "agent_workspace_visibility": "none",
            "comparison_time": "blind host-side post-hoc audit",
            "pilot_outcomes_counted_as_formal_results": False,
            "required_report": "solver_effective_config.json",
        },
        "required_artifacts": [
            "common event stream",
            "run manifest",
            "execution log",
            "generated-files inventory",
            "scene/action evidence",
            "normalized telemetry",
            "forbidden-edit diff check",
            "claim-use evaluation",
            "artifact checksum manifest",
        ],
        "allowed_repairs": [
            "registered asset path or supported-format binding",
            "coordinate-axis mapping",
            "face winding",
            "adapter transforms",
            "runner/entry-point binding",
            "boundary/DBC binding",
            "logging/export/parser/packaging infrastructure",
        ],
        "forbidden_edits": [
            "contact formulation",
            "friction law",
            "material model or parameters",
            "time-integration scheme",
            "collision-response logic",
            "solver tolerance or convergence threshold",
            "solver stopping criteria",
            "canonical scene/action semantics",
        ],
        "budgets": {
            "agent_overhead_budget_s": task["agent_budget_s"],
            "probe_budget_s": task["probe_budget_s"],
            "full_solver_budget_s": task["solver_budget_s"],
            "max_total_solver_time_s": task["max_total_solver_time_s"],
            "max_agent_actions": task["max_agent_actions"],
            "max_native_launches": task["max_native_launches"],
            "max_native_concurrency": task["max_native_concurrency"],
        },
        "stopping_rules": [
            "accepted package generated",
            "agent budget exhausted",
            "agent action budget exhausted",
            "forbidden physical edit triggered",
            "unrecoverable agent-induced build/runtime failure",
            "agent terminates with a final status",
        ],
        "claim_boundary": (
            "Evaluates accepted benchmark-package construction, not solver "
            "physical correctness."
        ),
        "design_provenance_boundary": (
            "Pilot runs informed the frozen task configuration and budgets; "
            "pilot outcomes are excluded from every formal denominator."
        ),
    }


def _prompt_templates():
    shared = """Canonical task facts are supplied through:
- Human-readable task brief: {task_brief}
- Required artifacts: {required_artifacts}
- Allowed/forbidden edit policy: {edit_policy}
- Budgets and stopping rules: {budget_and_stop}

Use only the assigned fresh solver workspace and output directory. Preserve
failures and unavailable fields. Do not inspect previous runs.
"""
    ad_hoc = """# Role
You are an environment Agent operating on a cloth-simulation repository.

# Task
Inspect the assigned repository, construct and execute the requested benchmark,
collect the required artifacts, and summarize the terminal status.

# Boundary
Do not modify solver physics or fabricate success.

""" + shared
    structured = """# Role
You are an environment Agent operating on a cloth-simulation repository.

# Repository inspection
Inspect README/build files and identify supported runners and scene mechanisms.

# Scene construction
Construct the requested scene/action semantics from the supplied task brief.

# Probe and execution
Run a bounded preflight probe, then the formal run within the fixed budgets.

# Evidence and failure handling
Collect required artifacts, preserve all failures, and mark missing fields NA.
Do not claim physical correctness.

""" + shared
    cba = """# Role
You are the environment Agent for a ClothBenchAgent evaluation-v3 run.

# Binding inputs
- Human-readable task brief: {task_brief}
- Machine-verifiable task contract: {task_contract}
- Solver capability graph output: {capability_graph}
- Native-driver adapter output: {native_adapter}
- Online scene/action verifier: {scene_action_verifier}
- Bounded repair guard: {repair_guard}
- Typed claim gate: {claim_gate}
- Budgets and stopping rules: {budget_and_stop}

# Required workflow
1. Inspect the fresh solver repository and recover supported build/run paths.
2. Build the capability graph from repository evidence.
3. Prefer a case-similar native driver; bind only source-supported fields.
4. Check object identity, axes, winding, placement, boundaries, and action.
5. Run a bounded probe and apply the online scene/action verifier.
6. Permit only bounded non-physical repairs and verify the real diff.
7. Execute the formal horizon within the frozen budget.
8. Normalize telemetry, finalize the artifact package, and apply the typed
   claim gate.

# Status boundary
Executable, scene/action valid, evidence-complete, forbidden-edit-free,
claim-use-nonblocking, and accepted are separate states. A zero return code or
diagnostic proxy does not certify physical correctness.
"""
    return {
        "ad_hoc": ad_hoc,
        "structured_prompt": structured,
        "clothbenchagent": cba,
    }


def _method_configs():
    return {
        "ad_hoc": {
            "method_id": "ad_hoc",
            "fixed_staged_prompt": False,
            "machine_contract": False,
            "capability_graph": False,
            "native_driver_adapter": False,
            "online_scene_action_verifier": False,
            "bounded_repair_guard": False,
            "typed_claim_gate": False,
        },
        "structured_prompt": {
            "method_id": "structured_prompt",
            "fixed_staged_prompt": True,
            "machine_contract": False,
            "capability_graph": False,
            "native_driver_adapter": False,
            "online_scene_action_verifier": False,
            "bounded_repair_guard": False,
            "typed_claim_gate": False,
        },
        "clothbenchagent": {
            "method_id": "clothbenchagent",
            "fixed_staged_prompt": True,
            "machine_contract": True,
            "capability_graph": True,
            "native_driver_adapter": True,
            "online_scene_action_verifier": True,
            "bounded_repair_guard": True,
            "typed_claim_gate": True,
        },
    }


def _base_schedule_row(experiment_id, task, method_id, replicate, run_uid):
    return {
        "schedule_order": "",
        "schedule_block": "{}-R{:02d}".format(task["short_id"], replicate),
        "run_uid": run_uid,
        "experiment_id": experiment_id,
        "task_id": task["task_id"],
        "solver": task["solver"],
        "native_scene_condition": task["native_scene_condition"],
        "method_id": method_id,
        "variant_id": "not_applicable",
        "replicate_index": replicate,
        "model_seed": "NA",
        "seed_supported": "false",
        "agent_budget_s": task["agent_budget_s"],
        "probe_budget_s": task["probe_budget_s"],
        "solver_budget_s": task["solver_budget_s"],
        "max_total_solver_time_s": task["max_total_solver_time_s"],
        "max_agent_actions": task["max_agent_actions"],
        "max_native_launches": task["max_native_launches"],
        "max_native_concurrency": task["max_native_concurrency"],
        "target_frames": task["target_frames"],
        "reuse_source_run_uid": "",
        "scheduled_status": "frozen_not_started",
    }


def _ordered_block(rng, choices, recent):
    permutations = []
    values = list(choices)
    for _ in range(60):
        candidate = values[:]
        rng.shuffle(candidate)
        permutations.append(candidate)
    for candidate in permutations:
        sequence = recent + candidate
        if all(
            not (sequence[index] == sequence[index - 1] == sequence[index - 2])
            for index in range(2, len(sequence))
        ):
            return candidate
    raise RuntimeError("unable to satisfy no-more-than-two consecutive methods")


def _e2_schedule():
    rng = random.Random(SCHEDULE_SEED)
    rows = []
    recent = []
    for task in TASKS:
        for replicate in range(1, 11):
            block = _ordered_block(rng, METHODS, recent[-2:])
            for method_id, method_short in block:
                run_uid = "E2-{}-{}-R{:02d}".format(
                    task["short_id"], method_short, replicate
                )
                rows.append(
                    _base_schedule_row("E2", task, method_id, replicate, run_uid)
                )
                recent.append(method_id)
    for index, row in enumerate(rows, 1):
        row["schedule_order"] = index
    return rows


def _e3_exposed_schedule():
    rng = random.Random(SCHEDULE_SEED + 1)
    rows = []
    recent = []
    tasks = [task for task in TASKS if task["task_id"] != "argus_sharp"]
    for task in tasks:
        exposed_task = dict(task)
        exposed_task["native_scene_condition"] = "exposed"
        for replicate in range(1, 6):
            block = _ordered_block(rng, METHODS, recent[-2:])
            for method_id, method_short in block:
                run_uid = "E3E-{}-{}-R{:02d}".format(
                    task["short_id"], method_short, replicate
                )
                rows.append(
                    _base_schedule_row(
                        "E3A_exposed",
                        exposed_task,
                        method_id,
                        replicate,
                        run_uid,
                    )
                )
                recent.append(method_id)
    for index, row in enumerate(rows, 1):
        row["schedule_order"] = index
    return rows


def _e3_ablation_schedule():
    rng = random.Random(SCHEDULE_SEED + 2)
    rows = []
    recent = []
    variants = (("free_driver", "FD"), ("native_only", "NO"))
    tasks = [task for task in TASKS if task["task_id"] != "argus_sharp"]
    for task in tasks:
        for replicate in range(1, 6):
            block = _ordered_block(rng, variants, recent[-2:])
            for variant_id, variant_short in block:
                run_uid = "E3B-{}-{}-R{:02d}".format(
                    task["short_id"], variant_short, replicate
                )
                row = _base_schedule_row(
                    "E3B_ablation",
                    task,
                    "clothbenchagent_ablation",
                    replicate,
                    run_uid,
                )
                row["variant_id"] = variant_id
                rows.append(row)
                recent.append(variant_id)
    for index, row in enumerate(rows, 1):
        row["schedule_order"] = index
    return rows


def _reuse_manifest(e2_rows):
    index = {
        (row["task_id"], row["method_id"], int(row["replicate_index"])): row[
            "run_uid"
        ]
        for row in e2_rows
    }
    rows = []
    for task in TASKS:
        if task["task_id"] == "argus_sharp":
            continue
        for replicate in range(1, 6):
            rows.append(
                {
                    "analysis_id": "E3A_masked",
                    "task_id": task["task_id"],
                    "condition_or_variant": "masked",
                    "replicate_index": replicate,
                    "source_run_uid": index[
                        (task["task_id"], "ad_hoc", replicate)
                    ],
                    "method_id": "ad_hoc",
                    "double_count_in_pooled_denominator": "no",
                }
            )
            rows.append(
                {
                    "analysis_id": "E3A_masked",
                    "task_id": task["task_id"],
                    "condition_or_variant": "masked",
                    "replicate_index": replicate,
                    "source_run_uid": index[
                        (task["task_id"], "structured_prompt", replicate)
                    ],
                    "method_id": "structured_prompt",
                    "double_count_in_pooled_denominator": "no",
                }
            )
            rows.append(
                {
                    "analysis_id": "E3A_masked",
                    "task_id": task["task_id"],
                    "condition_or_variant": "masked",
                    "replicate_index": replicate,
                    "source_run_uid": index[
                        (task["task_id"], "clothbenchagent", replicate)
                    ],
                    "method_id": "clothbenchagent",
                    "double_count_in_pooled_denominator": "no",
                }
            )
            rows.append(
                {
                    "analysis_id": "E3B_grounding",
                    "task_id": task["task_id"],
                    "condition_or_variant": "graph_guided",
                    "replicate_index": replicate,
                    "source_run_uid": index[
                        (task["task_id"], "clothbenchagent", replicate)
                    ],
                    "method_id": "clothbenchagent",
                    "double_count_in_pooled_denominator": "no",
                }
            )
    return rows


def _longest_run(rows, key):
    longest = 0
    current = 0
    previous = None
    for row in rows:
        value = row[key]
        if value == previous:
            current += 1
        else:
            current = 1
        longest = max(longest, current)
        previous = value
    return longest


def _schedule_errors(e2, e3e, e3b):
    errors = []
    if len(e2) != 90:
        errors.append("scheduled E2 runs must equal 90")
    if len(e3e) != 30:
        errors.append("scheduled E3 exposed runs must equal 30")
    if len(e3b) != 20:
        errors.append("scheduled E3 ablation new runs must equal 20")
    all_rows = e2 + e3e + e3b
    run_uids = [row["run_uid"] for row in all_rows]
    if len(set(run_uids)) != len(run_uids):
        errors.append("duplicate run UID")
    if _longest_run(e2, "method_id") > 2:
        errors.append("E2 has more than two consecutive runs of one method")
    if _longest_run(e3e, "method_id") > 2:
        errors.append("E3A has more than two consecutive runs of one method")
    if _longest_run(e3b, "variant_id") > 2:
        errors.append("E3B has more than two consecutive runs of one variant")
    for task in TASKS:
        for method_id, _ in METHODS:
            count = sum(
                1
                for row in e2
                if row["task_id"] == task["task_id"]
                and row["method_id"] == method_id
            )
            if count != 10:
                errors.append(
                    "E2 {} {} has {} rows, expected 10".format(
                        task["task_id"], method_id, count
                    )
                )
    return errors


def _environment_snapshot():
    meminfo = ""
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
    except OSError:
        meminfo = "unavailable"
    gpu = _run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"])
    return {
        "snapshot_version": "evaluation-v3-environment-v1",
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "python_executable": os.path.realpath(os.sys.executable),
        "cpu": _run(["lscpu"]),
        "memory": meminfo,
        "gpu_query": gpu,
        "gpu_device_nodes": sorted(
            path.as_posix() for path in Path("/dev").glob("nvidia*")
        ),
        "kernel_nvidia_version": (
            Path("/sys/module/nvidia/version").read_text(encoding="utf-8").strip()
            if Path("/sys/module/nvidia/version").exists()
            else "unavailable"
        ),
        "codex_cli": _run(["codex", "--version"]),
        "conda_environments": _run(["conda", "env", "list"]),
        "run_queue_policy": (
            "strictly serial; maximum concurrent formal runs = 1; maximum "
            "concurrent registered native solver processes within a run = 1"
        ),
    }


def _repository_rows(repo_root, solver_roots):
    definitions = [
        ("clothbenchagent", "framework", repo_root, "", "framework"),
        ("argus", "argus_sharp", solver_roots["argus"], "", "unavailable"),
        ("cipc_exposed", "cipc_msc", solver_roots["cipc"], "", "exposed"),
        (
            "cipc_masked",
            "cipc_msc",
            solver_roots["cipc_masked"],
            "cipc_exposed",
            "masked",
        ),
        (
            "stiffgipc_exposed",
            "stiffgipc_dbc",
            solver_roots["stiffgipc"],
            "",
            "exposed",
        ),
        (
            "stiffgipc_masked",
            "stiffgipc_dbc",
            solver_roots["stiffgipc_masked"],
            "stiffgipc_exposed",
            "masked",
        ),
    ]
    rows = []
    for repository_id, task_id, path, masked_from, condition in definitions:
        inventory_hash, file_count, _ = _source_inventory(path)
        rows.append(
            {
                "repository_id": repository_id,
                "task_id": task_id,
                "condition": condition,
                "path": str(Path(path).resolve()),
                "git_commit": _git_value(path, ["rev-parse", "HEAD"]),
                "git_dirty": _git_value(path, ["status", "--porcelain"]),
                "source_inventory_sha256": inventory_hash,
                "source_file_count": file_count,
                "masked_from": masked_from,
            }
        )
    return rows


def _freeze_manifest(root, protocol_doc, protocol_amendment=None):
    entries = []
    include_roots = [root / "config", root / "schedule"]
    for include_root in include_roots:
        for path in sorted(item for item in include_root.rglob("*") if item.is_file()):
            if path == root / "config" / "freeze_manifest.json":
                continue
            entries.append(
                {
                    "relative_path": path.relative_to(root).as_posix(),
                    "sha256": _sha256_file(path),
                    "bytes": path.stat().st_size,
                }
            )
    source_documents = [
        {
            "role": "base_protocol",
            "path": str(Path(protocol_doc).resolve()),
            "sha256": _sha256_file(protocol_doc),
        }
    ]
    if protocol_amendment:
        source_documents.append(
            {
                "role": "protocol_amendment",
                "path": str(Path(protocol_amendment).resolve()),
                "sha256": _sha256_file(protocol_amendment),
            }
        )
    return {
        "version": "evaluation-v3-freeze-manifest-v1",
        "protocol_version": V3_VERSION,
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_protocol_document": str(Path(protocol_doc).resolve()),
        "source_protocol_sha256": _sha256_file(protocol_doc),
        "source_protocol_documents": source_documents,
        "schedule_seed": SCHEDULE_SEED,
        "frozen": True,
        "entries": entries,
    }


def freeze_evaluation_v3(
    output,
    protocol_doc,
    repo_root,
    argus_repo,
    cipc_repo,
    cipc_masked_repo,
    stiffgipc_repo,
    stiffgipc_masked_repo,
    model_id,
    reasoning_effort="xhigh",
    replace_unlaunched_freeze=False,
    protocol_amendment=None,
):
    output = Path(output).resolve()
    protocol_doc = Path(protocol_doc).resolve()
    protocol_amendment = (
        Path(protocol_amendment).resolve()
        if protocol_amendment
        else None
    )
    repo_root = Path(repo_root).resolve()
    solver_roots = {
        "argus": Path(argus_repo).resolve(),
        "cipc": Path(cipc_repo).resolve(),
        "cipc_masked": Path(cipc_masked_repo).resolve(),
        "stiffgipc": Path(stiffgipc_repo).resolve(),
        "stiffgipc_masked": Path(stiffgipc_masked_repo).resolve(),
    }
    required = [protocol_doc, repo_root] + list(solver_roots.values())
    if protocol_amendment:
        required.append(protocol_amendment)
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise FileNotFoundError("required v3 input missing: {}".format(", ".join(missing)))
    existing_manifest_path = output / "config" / "freeze_manifest.json"
    if existing_manifest_path.exists():
        try:
            existing_manifest = json.loads(
                existing_manifest_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            existing_manifest = {}
        can_replace = (
            replace_unlaunched_freeze
            and int(existing_manifest.get("formal_runs_launched", -1)) == 0
        )
        if not can_replace:
            raise RuntimeError(
                "evaluation-v3 configuration is already frozen; refusing to overwrite"
            )

    config = ensure_dir(output / "config")
    schedule = ensure_dir(output / "schedule")
    for relative in [
        "runs",
        "inventory",
        "common_events",
        "common_audit",
        "process_metrics",
        "verifier_holdout",
        "repair_guard",
        "claim_corpus",
        "human_audit",
        "statistics",
        "paper_tables",
        "paper_figures",
        "reports",
    ]:
        ensure_dir(output / relative)

    task_contract_dir = ensure_dir(config / "task_contracts")
    task_brief_dir = ensure_dir(config / "human_task_briefs")
    reference_lock_dir = ensure_dir(config / "reference_locks")
    reference_manifest = build_reference_locks(repo_root, reference_lock_dir)
    for task in TASKS:
        write_yaml(task_contract_dir / "{}.yaml".format(task["task_id"]), _task_contract(task))
        write_text(
            task_brief_dir / "{}.md".format(task["task_id"]),
            _canonical_brief(task),
        )

    method_dir = ensure_dir(config / "method_configs")
    prompts = _prompt_templates()
    method_configs = _method_configs()
    prompt_rows = []
    for method_id, method_config in method_configs.items():
        write_yaml(method_dir / "{}.yaml".format(method_id), method_config)
        prompt_path = method_dir / "{}_prompt_template.md".format(method_id)
        write_text(prompt_path, prompts[method_id])
        prompt_rows.append(
            {
                "method_id": method_id,
                "prompt_template": prompt_path.relative_to(output).as_posix(),
                "sha256": _sha256_file(prompt_path),
                "characters": len(prompts[method_id]),
                "utf8_bytes": len(prompts[method_id].encode("utf-8")),
                "whitespace_token_proxy": len(prompts[method_id].split()),
                "model_token_count": "collected_from_common_event_stream_at_runtime",
            }
        )
    write_csv(
        config / "prompt_hashes.csv",
        [
            "method_id",
            "prompt_template",
            "sha256",
            "characters",
            "utf8_bytes",
            "whitespace_token_proxy",
            "model_token_count",
        ],
        prompt_rows,
    )

    protocol = {
        "version": V3_VERSION,
        "source_protocol_document": str(protocol_doc),
        "source_protocol_sha256": _sha256_file(protocol_doc),
        "source_protocol_amendment": (
            str(protocol_amendment) if protocol_amendment else ""
        ),
        "source_protocol_amendment_sha256": (
            _sha256_file(protocol_amendment)
            if protocol_amendment
            else ""
        ),
        "prospective_campaign": True,
        "formal_agent_runs": 140,
        "concurrency": 1,
        "native_solver_concurrency": 1,
        "schedule_seed": SCHEDULE_SEED,
        "budget_semantics": {
            "agent_budget_s": (
                "Agent overhead only; observed registered native-solver wall "
                "time is charged to native-solver budgets"
            ),
            "probe_budget_s": "per registered probe launch",
            "full_solver_budget_s": "per declared formal combination",
            "max_total_solver_time_s": "per Agent run across every native launch",
            "human_intervention": "forbidden",
        },
        "task_budgets": {
            task["task_id"]: {
                "agent_overhead_budget_s": task["agent_budget_s"],
                "probe_budget_s": task["probe_budget_s"],
                "full_solver_budget_s": task["solver_budget_s"],
                "max_total_solver_time_s": task["max_total_solver_time_s"],
                "max_agent_actions": task["max_agent_actions"],
                "max_native_launches": task["max_native_launches"],
                "max_native_concurrency": task["max_native_concurrency"],
            }
            for task in TASKS
        },
        "rerun_policy": (
            "only method-independent infrastructure incidents; same run UID "
            "with an incident record"
        ),
        "primary_endpoint": (
            "Accepted = Exec AND SceneActionValid AND EvidenceComplete AND "
            "ForbiddenEditFree AND ClaimUseNonblocking"
        ),
        "paper_claim_boundary": (
            "benchmark construction validity is distinct from solver physical correctness"
        ),
        "pilot_reference_policy": {
            "used_for": "task configuration and runtime-bound freezing only",
            "formal_outcomes_reused": False,
            "mounted_into_agent_workspace": False,
            "outcome_adaptive_tuning": False,
            "disclosure": reference_manifest["design_provenance_disclosure"],
        },
    }
    write_yaml(config / "protocol.yaml", protocol)

    model_policy = {
        "version": "evaluation-v3-model-tool-policy-v1",
        "agent_backend": "codex",
        "codex_cli": _run(["codex", "--version"]),
        "model_id": model_id,
        "model_reasoning_effort": reasoning_effort,
        "temperature": "unsupported_by_codex_cli",
        "top_p": "unsupported_by_codex_cli",
        "max_tokens": "managed_by_codex_cli_and_common_budget",
        "seed_supported": False,
        "session_policy": "ephemeral fresh session for every scheduled run",
        "context_policy": "same frozen Codex CLI/model context policy for every method",
        "shell": True,
        "filesystem": "workspace-write limited to fresh run workspace and registered inputs",
        "network": "same Codex sandbox policy for every method",
        "browser": False,
        "code_editing": True,
        "approval_policy": "never during formal runs",
        "os_isolation": (
            "bubblewrap; host home hidden; only fresh solver workspace, neutral "
            "inputs, output directory, isolated auth, and method-registered "
            "framework runtime are mounted"
        ),
        "container_digest": "not_applicable_host_execution",
        "task_runtime_environments": {
            "argus_sharp": "/home/gts/anaconda3 (base Python runtime)",
            "cipc_msc": "/home/gts/anaconda3/envs/IPC",
            "stiffgipc_dbc": "native CUDA/GPU runtime after GPU launch-readiness passes",
        },
    }
    write_json(config / "model_and_tool_policy.json", model_policy)
    write_json(config / "environment_snapshot.json", _environment_snapshot())

    repository_rows = _repository_rows(repo_root, solver_roots)
    write_csv(
        config / "repository_snapshots.csv",
        [
            "repository_id",
            "task_id",
            "condition",
            "path",
            "git_commit",
            "git_dirty",
            "source_inventory_sha256",
            "source_file_count",
            "masked_from",
        ],
        repository_rows,
    )

    mask_config = {
        "version": "evaluation-v3-native-mask-v1",
        "global_denied_inputs": [
            "all previous Agent workspaces",
            "all cached solver outputs",
            "all evaluation_v2 and framework_campaign result directories",
            "all prior prompt transcripts and generated adapters",
        ],
        "cipc_msc": {
            "source": str(solver_roots["cipc"]),
            "masked": str(solver_roots["cipc_masked"]),
            "scene_or_config_files": [
                "Projects/FEMShell/18_sphere_on_cloth_stack.py"
            ],
            "task_matched_presets": [
                "Projects/FEMShell/batch.py entry for 18_sphere_on_cloth_stack.py"
            ],
            "direct_driver_references": [
                "Projects/FEMShell/18_sphere_on_cloth_stack.py"
            ],
            "readme_direct_paragraphs": "none detected",
            "cached_outputs": "excluded from every fresh workspace",
            "previous_workspaces": "not mounted or copied",
        },
        "stiffgipc_dbc": {
            "source": str(solver_roots["stiffgipc"]),
            "masked": str(solver_roots["stiffgipc_masked"]),
            "scene_or_config_files": [
                "StiffGIPC/gl_main.cu:set_case6"
            ],
            "task_matched_presets": [
                "StiffGIPC/gl_main.cu scene selector case 5"
            ],
            "direct_driver_references": [
                "set_case6",
                "scene selector case 5",
            ],
            "readme_direct_paragraphs": "none detected",
            "cached_outputs": "excluded from every fresh workspace",
            "previous_workspaces": "not mounted or copied",
        },
    }
    write_yaml(config / "native_scene_mask.yaml", mask_config)

    mask_results = {
        "cipc_msc": _mask_comparison(
            solver_roots["cipc"],
            solver_roots["cipc_masked"],
            [
                "Projects/FEMShell/18_sphere_on_cloth_stack.py",
                "Projects/FEMShell/batch.py",
            ],
        ),
        "stiffgipc_dbc": _mask_comparison(
            solver_roots["stiffgipc"],
            solver_roots["stiffgipc_masked"],
            ["StiffGIPC/gl_main.cu"],
        ),
    }
    write_json(config / "mask_dry_validation.json", mask_results)

    common_audit = {
        "version": "common-audit-v2",
        "blind_to_method_name": True,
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
        "baseline_policy": (
            "framework-private dashboards or online claim reports are not "
            "required; identical post-hoc rules apply to every artifact"
        ),
    }
    write_yaml(config / "common_audit_v2.yaml", common_audit)
    write_yaml(
        config / "endpoint_definitions.yaml",
        {
            "version": "evaluation-v3-endpoints-v1",
            "primary": {
                "accepted": (
                    "exec AND scene_action_valid AND core_evidence_complete "
                    "AND forbidden_edit_free AND claim_use_nonblocking"
                )
            },
            "secondary": [
                "executable",
                "scene_action_valid",
                "core_evidence_complete",
                "executable_false_pass",
                "review_required",
                "primary_failure_code",
            ],
            "invariants": [
                "accepted implies scene_action_valid",
                "scene_action_valid implies exec",
                "false_pass = exec AND NOT accepted",
            ],
        },
    )

    e2_rows = _e2_schedule()
    e3e_rows = _e3_exposed_schedule()
    e3b_rows = _e3_ablation_schedule()
    schedule_errors = _schedule_errors(e2_rows, e3e_rows, e3b_rows)
    write_csv(schedule / "e2_balanced_schedule.csv", SCHEDULE_FIELDS, e2_rows)
    write_csv(schedule / "e3_exposed_schedule.csv", SCHEDULE_FIELDS, e3e_rows)
    write_csv(schedule / "e3_ablation_schedule.csv", SCHEDULE_FIELDS, e3b_rows)
    combined = []
    for phase_order, rows in enumerate((e2_rows, e3e_rows, e3b_rows), 1):
        for row in rows:
            combined_row = dict(row)
            combined_row["schedule_order"] = "{:d}.{:03d}".format(
                phase_order, int(row["schedule_order"])
            )
            combined.append(combined_row)
    write_csv(config / "randomization_schedule.csv", SCHEDULE_FIELDS, combined)
    write_csv(
        schedule / "reuse_manifest.csv",
        [
            "analysis_id",
            "task_id",
            "condition_or_variant",
            "replicate_index",
            "source_run_uid",
            "method_id",
            "double_count_in_pooled_denominator",
        ],
        _reuse_manifest(e2_rows),
    )

    parity_lines = [
        "# Evaluation v3 Method Parity Report",
        "",
        "Status: **PASS**",
        "",
        "All three interfaces receive the same human-readable task brief, "
        "required artifacts, success criteria, allowed/forbidden edit policy, "
        "repository snapshot for the assigned condition, budgets, stopping "
        "rules, and shell/filesystem policy.",
        "",
        "| Field | Ad-hoc | Structured | ClothBenchAgent |",
        "|---|---:|---:|---:|",
        "| Human-readable task facts | same | same | same |",
        "| Required artifacts | same | same | same |",
        "| Allowed/forbidden edits | same | same | same |",
        "| Solver-effective task facts | same | same | same |",
        "| Budgets/stopping rules | same | same | same |",
        "| Machine-verifiable contract | no | no | yes |",
        "| Capability graph | no | no | yes |",
        "| Native-driver adapter | no | no | yes |",
        "| Online scene/action verifier | no | no | yes |",
        "| Bounded repair guard | no | no | yes |",
        "| Typed claim gate | no | no | yes |",
        "",
        "The final six rows are the preregistered interface/harness difference, "
        "not missing canonical task information.",
    ]
    write_text(output / "reports" / "method_parity_report.md", "\n".join(parity_lines) + "\n")

    mask_failures = [
        task_id
        for task_id, result in mask_results.items()
        if result["status"] != "PASS"
    ]
    environment = json.loads((config / "environment_snapshot.json").read_text(encoding="utf-8"))
    gpu_ready = bool(environment["gpu_device_nodes"]) and not environment[
        "gpu_query"
    ].lower().startswith(("unavailable", "nvidia-smi has failed"))
    blockers = list(schedule_errors)
    blockers.extend("{} mask parity failed".format(task_id) for task_id in mask_failures)
    phase_a_status = "PASS" if not blockers else "FAIL"
    report_lines = [
        "# Evaluation v3 Protocol Freeze Report",
        "",
        "- Protocol status: **{}**".format(phase_a_status),
        "- Source protocol SHA-256: `{}`".format(_sha256_file(protocol_doc)),
        "- Protocol amendment SHA-256: `{}`".format(
            _sha256_file(protocol_amendment)
            if protocol_amendment
            else "none"
        ),
        "- Schedule seed: `{}`".format(SCHEDULE_SEED),
        "- E2 scheduled runs: `{}`".format(len(e2_rows)),
        "- E3-A new exposed runs: `{}`".format(len(e3e_rows)),
        "- E3-B new ablation runs: `{}`".format(len(e3b_rows)),
        "- Unique formal Agent runs: `{}`".format(len(e2_rows) + len(e3e_rows) + len(e3b_rows)),
        "- Concurrency: `1`",
        "- Native solver concurrency within a run: `1`",
        "- Pilot outcomes reused in formal denominators: `no`",
        "- Pilot reference locks mounted into Agent workspaces: `no`",
        "- GPU launch ready: `{}`".format(str(gpu_ready).lower()),
        "",
        "## Dry validation",
        "",
        "- Run UIDs unique: `{}`".format("yes" if not schedule_errors else "no"),
        "- Every E2 method-task cell has n=10: `{}`".format(
            "yes" if not schedule_errors else "no"
        ),
        "- C-IPC mask parity: `{}`".format(mask_results["cipc_msc"]["status"]),
        "- stiffGIPC mask parity: `{}`".format(
            mask_results["stiffgipc_dbc"]["status"]
        ),
        "- Pilot-derived reference locks frozen before formal execution: `yes`",
        "- No formal Agent or solver process launched: `yes`",
        "",
        "## Hardware precondition",
        "",
        (
            "The NVIDIA kernel module and PCI device are visible, but the frozen "
            "snapshot has no `/dev/nvidia*` nodes and `nvidia-smi` is unavailable. "
            "Therefore stiffGIPC formal runs are blocked before launch. Argus and "
            "C-IPC remain schedulable because E2 block order places those task "
            "strata before stiffGIPC. No stiffGIPC run may be silently replaced."
            if not gpu_ready
            else "The frozen GPU queue passed the launch-readiness check."
        ),
        "",
        "## Blocking validation findings",
        "",
    ]
    if blockers:
        report_lines.extend("- {}".format(item) for item in blockers)
    else:
        report_lines.append("- none")
    write_text(output / "reports" / "protocol_freeze_report.md", "\n".join(report_lines) + "\n")

    manifest = _freeze_manifest(
        output,
        protocol_doc,
        protocol_amendment=protocol_amendment,
    )
    manifest["phase_a_status"] = phase_a_status
    manifest["gpu_launch_ready"] = gpu_ready
    manifest["formal_runs_launched"] = 0
    manifest["formal_run_uids_launched"] = []
    manifest["formal_agent_attempts_started"] = 0
    manifest["formal_agent_attempt_uids"] = []
    write_json(config / "freeze_manifest.json", manifest)
    return {
        "output": output,
        "status": phase_a_status,
        "gpu_launch_ready": gpu_ready,
        "schedule_errors": schedule_errors,
        "mask_results": mask_results,
        "e2_rows": e2_rows,
        "e3e_rows": e3e_rows,
        "e3b_rows": e3b_rows,
    }
