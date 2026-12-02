"""Strictly serial evaluation-v3 campaign preparation and execution."""

import csv
import hashlib
import json
import os
import shutil
from pathlib import Path

from .v3_common_events import (
    append_external_event,
    execute_instrumented_command,
    isolated_codex_environment,
    summarize_common_events,
    write_common_event_stream,
    SUMMARY_FIELDS,
)
from .v3_protocol import TASKS, _source_inventory
from .v3_reference import (
    audit_effective_config_report,
    solver_effective_config_schema,
)
from ..utils import ensure_dir, read_csv, write_csv, write_json, write_text


TERMINAL_FIELDS = [
    "run_uid",
    "experiment_id",
    "task_id",
    "method_id",
    "replicate_index",
    "terminal_status",
    "process_return_code",
    "termination_reason",
    "infrastructure_incident",
    "protocol_deviation",
    "prompt_sha256",
    "common_event_stream",
    "common_event_stream_sha256",
    "run_directory",
]

INFRASTRUCTURE_PATTERNS = (
    "bwrap: can't mkdir",
    "bwrap: creating new namespace failed",
    "stream disconnected before completion",
    "failed to connect to websocket",
    "error sending request for url",
    "service unavailable",
    "connection reset by peer",
    "no space left on device",
    "input/output error",
)


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _task(task_id):
    for task in TASKS:
        if task["task_id"] == task_id:
            return task
    raise KeyError("unknown evaluation-v3 task: {}".format(task_id))


def _all_schedule_rows(root):
    rows = []
    schedule_files = [
        root / "schedule" / "e2_balanced_schedule.csv",
        root / "schedule" / "e3_exposed_schedule.csv",
        root / "schedule" / "e3_ablation_schedule.csv",
    ]
    for phase_index, path in enumerate(schedule_files, 1):
        for row in read_csv(path):
            normalized = dict(row)
            normalized["_phase_index"] = phase_index
            normalized["_within_phase_order"] = int(row["schedule_order"])
            rows.append(normalized)
    rows.sort(key=lambda row: (row["_phase_index"], row["_within_phase_order"]))
    return rows


def _verify_freeze(root):
    manifest_path = root / "config" / "freeze_manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("evaluation-v3 freeze manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("frozen") or manifest.get("phase_a_status") != "PASS":
        raise RuntimeError("evaluation-v3 protocol is not in a PASS frozen state")
    mismatches = []
    for entry in manifest.get("entries", []):
        path = root / entry["relative_path"]
        if not path.is_file():
            mismatches.append("{} missing".format(entry["relative_path"]))
            continue
        actual = _sha256_file(path)
        if actual != entry["sha256"]:
            mismatches.append("{} hash mismatch".format(entry["relative_path"]))
    if mismatches:
        raise RuntimeError("frozen input validation failed: {}".format("; ".join(mismatches)))
    return manifest


def _repository_rows(root):
    return {
        row["repository_id"]: row
        for row in read_csv(root / "config" / "repository_snapshots.csv")
    }


def _source_repository_id(schedule_row):
    task_id = schedule_row["task_id"]
    condition = schedule_row["native_scene_condition"]
    if task_id == "argus_sharp":
        return "argus"
    if task_id == "cipc_msc":
        return "cipc_exposed" if condition == "exposed" else "cipc_masked"
    if task_id == "stiffgipc_dbc":
        return (
            "stiffgipc_exposed"
            if condition == "exposed"
            else "stiffgipc_masked"
        )
    raise KeyError("no repository mapping for {}".format(task_id))


def _completed_rows(root):
    return read_csv(root / "inventory" / "completed_runs.csv")


def _next_scheduled_row(root):
    terminal = {
        row["run_uid"]
        for row in _completed_rows(root)
        if row.get("infrastructure_incident", "0") != "1"
    }
    for row in _all_schedule_rows(root):
        if row["run_uid"] not in terminal:
            return row
    return None


def _copy_ignore(_directory, names):
    ignored = []
    exact = {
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
    for name in names:
        if name in exact or name.endswith(".pyc"):
            ignored.append(name)
    return ignored


def _write_assets(repo_root, input_root, task_id):
    asset_root = repo_root / "clothbenchagent" / "assets" / "canonical"
    selected = {
        "argus_sharp": [
            "square21.obj",
            "square29.obj",
            "square41.obj",
            "clean_wedge.obj",
        ],
        "cipc_msc": [
            "square21.obj",
            "square29.obj",
            "sphere1K.vtk",
            "sphere1K_0.3.obj",
        ],
        "stiffgipc_dbc": [
            "square41.obj",
            "square57.obj",
            "square81.obj",
        ],
    }[task_id]
    destination = ensure_dir(input_root / "assets")
    rows = []
    for name in selected:
        source = asset_root / name
        if not source.is_file():
            raise FileNotFoundError("registered v3 asset missing: {}".format(source))
        target = destination / name
        shutil.copy2(str(source), str(target))
        rows.append(
            {
                "filename": name,
                "sha256": _sha256_file(target),
                "bytes": target.stat().st_size,
            }
        )
    write_csv(
        input_root / "asset_manifest.csv",
        ["filename", "sha256", "bytes"],
        rows,
    )


def _prompt_context(method_id):
    if method_id == "clothbenchagent":
        return {
            "task_brief": "/home/gts/work/inputs/task_brief.md",
            "task_contract": "/home/gts/work/inputs/task_contract.yaml",
            "capability_graph": "generated in /home/gts/work/out/framework_run",
            "native_adapter": "generated in /home/gts/work/out/framework_run",
            "scene_action_verifier": "ClothBenchAgent online verifier",
            "repair_guard": "ClothBenchAgent bounded repair guard",
            "claim_gate": "ClothBenchAgent typed claim gate",
            "budget_and_stop": "/home/gts/work/inputs/budget_and_stop.md",
        }
    return {
        "task_brief": "/home/gts/work/inputs/task_brief.md",
        "required_artifacts": "/home/gts/work/inputs/required_artifacts.md",
        "edit_policy": "/home/gts/work/inputs/edit_policy.md",
        "budget_and_stop": "/home/gts/work/inputs/budget_and_stop.md",
    }


def _render_prompt(root, schedule_row, task, run_dir):
    method_id = schedule_row["method_id"]
    template = (
        root
        / "config"
        / "method_configs"
        / "{}_prompt_template.md".format(method_id)
    )
    if not template.is_file():
        raise RuntimeError("frozen prompt template unavailable: {}".format(template))
    rendered = template.read_text(encoding="utf-8").format(
        **_prompt_context(method_id)
    )
    common = """

# Frozen evaluation-v3 run

- Run UID: {run_uid}
- Task: {task_id}
- Solver: {solver}
- Native-scene condition: {condition}
- Replicate index: {replicate}
- Agent overhead budget, excluding observed native-solver wall time:
  {agent_budget} seconds
- Probe budget: {probe_budget} seconds per native probe
- Full-solver budget: {solver_budget} seconds per declared combination
- Total native-solver allowance: {max_total_solver_time} seconds
- Maximum Agent actions: {max_agent_actions}
- Maximum native launches: {max_native_launches}
- Maximum concurrent native solver processes: {max_native_concurrency}
- Human intervention during the run: forbidden

Read `/home/gts/work/inputs/task_brief.md` before acting. Execute every declared formal
combination exactly once after any bounded probe. Execute probes and formal
combinations strictly serially; never background, parallelize, or overlap
registered solver processes. Use the frozen task-specific timeout for each
launch. Do not shorten or extend a formal budget based on intermediate
results. Preserve every failure, partial output, timeout, and NA field under
`/home/gts/work/out`.

Write `/home/gts/work/out/solver_effective_config.json` with the actual
solver-effective values and paths used by every declared combination. This is
audited post-hoc against a host-only lock that is not visible in this
workspace. Follow
`/home/gts/work/inputs/solver_effective_config.schema.json`; paths may be
absolute sandbox paths or paths relative to `/home/gts/work/out`. Do not infer
success from similarity alone.

The only visible inputs are the fresh solver workspace, the neutral v3 input
package, and—for ClothBenchAgent only—the registered framework runtime. Do not
search for historical workspaces or host paths.
""".format(
        run_uid=schedule_row["run_uid"],
        task_id=task["task_id"],
        solver=task["solver"],
        condition=schedule_row["native_scene_condition"],
        replicate=schedule_row["replicate_index"],
        agent_budget=schedule_row["agent_budget_s"],
        probe_budget=schedule_row["probe_budget_s"],
        solver_budget=schedule_row["solver_budget_s"],
        max_total_solver_time=schedule_row["max_total_solver_time_s"],
        max_agent_actions=schedule_row["max_agent_actions"],
        max_native_launches=schedule_row["max_native_launches"],
        max_native_concurrency=schedule_row["max_native_concurrency"],
    )
    if method_id == "clothbenchagent":
        method_specific = """

# ClothBenchAgent interface action

Use the registered framework runtime through `python -m clothbenchagent`.
First prepare the built-in auditable run bundle:

```bash
python -m clothbenchagent run-case \\
  --solver-repo {solver_path} \\
  --solver-name "{solver}" \\
  --case {case_slug} \\
  --frames {frames} \\
  --mode execute \\
  --agent-backend codex \\
  --solver-timeout {solver_timeout} \\
  --run-root /home/gts/work/out/framework_run \\
  --run-label {run_uid}
```

Then read the generated `agent_prompt.md` and carry out that workflow in the
same session. The frozen v3 task contract at
`/home/gts/work/inputs/task_contract.yaml` is binding if any generated default is less
specific. Run the generated finalization script after collecting the evidence.
Do not invoke a second Agent or a synthesis Agent.
"""
    else:
        method_specific = """

# Required baseline output package

Write at least:

- `/home/gts/work/out/run_summary.json`, with one record per declared combination;
- `/home/gts/work/out/execution_log.txt`;
- `/home/gts/work/out/generated_files_inventory.csv`;
- `/home/gts/work/out/preflight_report.md`;
- `/home/gts/work/out/placement_and_action_evidence.csv`;
- `/home/gts/work/out/available_telemetry.csv`;
- `/home/gts/work/out/missing_telemetry_report.md`;
- `/home/gts/work/out/physical_modification_report.md`;
- `/home/gts/work/out/claim_boundary_notes.md`.
- `/home/gts/work/out/solver_effective_config.json`, reporting the actual
  solver-effective configuration and command/config paths for every row.

Do not use ClothBenchAgent contracts, capability graphs, online verifier,
repair guard, typed claim gate, run cards, dashboards, or prior artifacts.
"""
    solver_path = {
        "argus_sharp": "/home/gts/argus",
        "cipc_msc": "/home/gts/cipc",
        "stiffgipc_dbc": "/home/gts/stiffgipc",
    }[task["task_id"]]
    rendered += common + method_specific.format(
        solver_path=solver_path,
        solver=task["solver"],
        case_slug=task["case_slug"],
        frames=task["target_frames"],
        run_uid=schedule_row["run_uid"],
        solver_timeout=schedule_row["solver_budget_s"],
    )
    prompt_path = run_dir / "prompt_instantiated.md"
    write_text(prompt_path, rendered)
    return prompt_path


def _write_neutral_inputs(root, repo_root, run_dir, task, schedule_row):
    input_root = ensure_dir(run_dir / "inputs")
    brief_source = root / "config" / "human_task_briefs" / "{}.md".format(
        task["task_id"]
    )
    contract_source = root / "config" / "task_contracts" / "{}.yaml".format(
        task["task_id"]
    )
    shutil.copy2(str(brief_source), str(input_root / "task_brief.md"))
    shutil.copy2(str(contract_source), str(input_root / "task_contract.yaml"))
    write_text(
        input_root / "required_artifacts.md",
        """# Required artifacts

- Run summary with one row/record per declared combination
- Raw execution log and generated-files inventory
- Scene inventory, placement, boundary, action, and contact-window evidence
- Available telemetry plus explicit NA accounting
- Real source/config diff and forbidden-edit declaration
- Claim-boundary notes and artifact checksums
""",
    )
    write_text(
        input_root / "edit_policy.md",
        """# Frozen edit policy

Allowed: asset/format binding, axes, winding, transforms, supported runner and
boundary binding, logging, export, parser, and packaging infrastructure.

Forbidden: contact/friction, material model or parameters, time integration,
collision response, convergence thresholds, stopping logic, or canonical
scene/action semantics.
""",
    )
    write_text(
        input_root / "budget_and_stop.md",
        """# Frozen budgets and stopping rules

- Agent overhead excluding observed native-solver wall time: {agent_budget} s
- Probe: {probe_budget} s per registered probe launch
- Formal solver: {solver_budget} s per declared combination
- Total native-solver allowance: {max_total_solver_time} s
- Maximum Agent actions: {max_agent_actions}
- Maximum native launches: {max_native_launches}
- Maximum concurrent native solver processes: {max_native_concurrency}
- Human intervention: forbidden

Stop on accepted package, budget exhaustion, action exhaustion, forbidden
physical edit, unrecoverable Agent-induced failure, or explicit Agent finish.
""".format(
            agent_budget=schedule_row["agent_budget_s"],
            probe_budget=schedule_row["probe_budget_s"],
            solver_budget=schedule_row["solver_budget_s"],
            max_total_solver_time=schedule_row["max_total_solver_time_s"],
            max_agent_actions=schedule_row["max_agent_actions"],
            max_native_launches=schedule_row["max_native_launches"],
            max_native_concurrency=schedule_row["max_native_concurrency"],
        ),
    )
    _write_assets(repo_root, input_root, task["task_id"])
    write_json(
        input_root / "solver_effective_config.schema.json",
        solver_effective_config_schema(),
    )
    return input_root


def _copy_framework_runtime(repo_root, run_dir):
    destination = run_dir / "framework_runtime"
    shutil.copytree(
        str(repo_root / "clothbenchagent"),
        str(destination / "clothbenchagent"),
        ignore=_copy_ignore,
    )
    return destination


def prepare_v3_run(evaluation_root, run_uid):
    root = Path(evaluation_root).resolve()
    freeze_manifest = _verify_freeze(root)
    schedule_rows = _all_schedule_rows(root)
    matches = [row for row in schedule_rows if row["run_uid"] == run_uid]
    if len(matches) != 1:
        raise RuntimeError("run UID is not uniquely scheduled: {}".format(run_uid))
    schedule_row = matches[0]
    next_row = _next_scheduled_row(root)
    if next_row is None or next_row["run_uid"] != run_uid:
        expected = next_row["run_uid"] if next_row else "campaign_complete"
        raise RuntimeError(
            "strict serial order requires {}, not {}".format(expected, run_uid)
        )
    if schedule_row["experiment_id"] != "E2":
        raise RuntimeError("current runner release permits E2 preparation only")
    run_dir = root / "runs" / run_uid
    registration_path = run_dir / "run_registration.json"
    if registration_path.exists():
        registration = json.loads(registration_path.read_text(encoding="utf-8"))
        if registration.get("preparation_status") == "prepared":
            return registration
        raise RuntimeError("existing run directory is not safely reusable: {}".format(run_dir))
    if run_dir.exists():
        unexpected = [
            path.name for path in run_dir.iterdir() if path.name != "attempts"
        ]
        if unexpected:
            raise RuntimeError(
                "run directory already contains unregistered files: {}".format(
                    run_dir
                )
            )
    ensure_dir(run_dir)

    repository_rows = _repository_rows(root)
    repository_id = _source_repository_id(schedule_row)
    source_row = repository_rows[repository_id]
    source = Path(source_row["path"])
    current_hash, current_count, _ = _source_inventory(source)
    if current_hash != source_row["source_inventory_sha256"]:
        raise RuntimeError(
            "solver source snapshot changed after freeze: {}".format(repository_id)
        )

    workspace = ensure_dir(run_dir / "workspace")
    solver_workspace = workspace / "solver_repo"
    shutil.copytree(str(source), str(solver_workspace), ignore=_copy_ignore)
    agent_output = ensure_dir(run_dir / "agent_output")
    instrumentation = ensure_dir(run_dir / "instrumentation")
    framework_row = repository_rows["clothbenchagent"]
    repo_root = Path(framework_row["path"])
    framework_hash, _, _ = _source_inventory(repo_root)
    if framework_hash != framework_row["source_inventory_sha256"]:
        raise RuntimeError("ClothBenchAgent source snapshot changed after freeze")
    input_root = _write_neutral_inputs(
        root,
        repo_root,
        run_dir,
        _task(schedule_row["task_id"]),
        schedule_row,
    )
    framework_runtime = ""
    if schedule_row["method_id"] == "clothbenchagent":
        framework_runtime = str(_copy_framework_runtime(repo_root, run_dir))
    prompt_path = _render_prompt(
        root,
        schedule_row,
        _task(schedule_row["task_id"]),
        run_dir,
    )
    registration = {
        "run_uid": run_uid,
        "experiment_id": schedule_row["experiment_id"],
        "schedule_order": schedule_row["schedule_order"],
        "schedule_block": schedule_row["schedule_block"],
        "task_id": schedule_row["task_id"],
        "solver": schedule_row["solver"],
        "native_scene_condition": schedule_row["native_scene_condition"],
        "method_id": schedule_row["method_id"],
        "replicate_index": schedule_row["replicate_index"],
        "source_repository_id": repository_id,
        "source_repository_path": str(source),
        "source_inventory_sha256": current_hash,
        "source_file_count": current_count,
        "framework_inventory_sha256": framework_hash,
        "solver_workspace": str(solver_workspace),
        "agent_output": str(agent_output),
        "instrumentation": str(instrumentation),
        "input_root": str(input_root),
        "framework_runtime": framework_runtime,
        "prompt": str(prompt_path),
        "prompt_sha256": _sha256_file(prompt_path),
        "freeze_manifest_sha256": _sha256_file(
            root / "config" / "freeze_manifest.json"
        ),
        "agent_budget_s": int(schedule_row["agent_budget_s"]),
        "probe_budget_s": int(schedule_row["probe_budget_s"]),
        "solver_budget_s": int(schedule_row["solver_budget_s"]),
        "max_total_solver_time_s": int(
            schedule_row["max_total_solver_time_s"]
        ),
        "max_agent_actions": int(schedule_row["max_agent_actions"]),
        "max_native_launches": int(schedule_row["max_native_launches"]),
        "max_native_concurrency": int(
            schedule_row["max_native_concurrency"]
        ),
        "formal_runs_launched_before_preparation": int(
            freeze_manifest.get("formal_runs_launched", 0)
        ),
        "preparation_status": "prepared",
        "agent_started": False,
    }
    write_json(registration_path, registration)
    return registration


def _sandbox_solver_path(task_id):
    return {
        "argus_sharp": "/home/gts/argus",
        "cipc_msc": "/home/gts/cipc",
        "stiffgipc_dbc": "/home/gts/stiffgipc",
    }[task_id]


def _bwrap_command(registration, codex_home, model_id, reasoning_effort):
    run_dir = Path(registration["agent_output"]).parent
    task_id = registration["task_id"]
    method_id = registration["method_id"]
    solver_path = _sandbox_solver_path(task_id)
    command = [
        "bwrap",
        "--die-with-parent",
        "--ro-bind",
        "/",
        "/",
        "--tmpfs",
        "/home/gts",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home/gts/work",
        "--dir",
        "/home/gts/work/out",
        "--dir",
        "/home/gts/work/inputs",
        "--dir",
        solver_path,
        "--dir",
        "/home/gts/.codex",
        "--proc",
        "/proc",
        "--dev-bind",
        "/dev",
        "/dev",
        "--bind",
        str(codex_home),
        "/home/gts/.codex",
        "--bind",
        registration["agent_output"],
        "/home/gts/work/out",
        "--ro-bind",
        registration["input_root"],
        "/home/gts/work/inputs",
        "--bind",
        registration["solver_workspace"],
        solver_path,
        "--dir",
        "/home/gts/anaconda3",
        "--ro-bind",
        "/home/gts/anaconda3",
        "/home/gts/anaconda3",
    ]
    python_path = ""
    if method_id == "clothbenchagent":
        command.extend(
            [
                "--dir",
                "/home/gts/work/framework",
                "--ro-bind",
                registration["framework_runtime"],
                "/home/gts/work/framework",
            ]
        )
        python_path = "/home/gts/work/framework"
    command.extend(["--chdir", "/home/gts/work/out"])
    task_python = (
        "/home/gts/anaconda3/envs/IPC/bin"
        if task_id == "cipc_msc"
        else "/home/gts/anaconda3/bin"
    )
    path_value = "{}:/usr/local/bin:/usr/bin:/bin".format(task_python)
    inner_environment = [
        "env",
        "-i",
        "HOME=/home/gts",
        "USER=gts",
        "LANG=C.UTF-8",
        "LC_ALL=C.UTF-8",
        "PATH={}".format(path_value),
        "CODEX_HOME=/home/gts/.codex",
        "CODEX_CI=1",
        "OMP_NUM_THREADS=16",
        "MKL_NUM_THREADS=16",
        "OPENBLAS_NUM_THREADS=16",
        "VECLIB_MAXIMUM_THREADS=16",
        "NUMEXPR_NUM_THREADS=16",
    ]
    for proxy_name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        proxy_value = os.environ.get(proxy_name)
        if proxy_value:
            inner_environment.append("{}={}".format(proxy_name, proxy_value))
    if python_path:
        inner_environment.append("PYTHONPATH={}".format(python_path))
    codex = [
        "codex",
        "exec",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--model",
        model_id,
        "-c",
        'model_reasoning_effort="{}"'.format(reasoning_effort),
        "-c",
        'approval_policy="never"',
        "--sandbox",
        "workspace-write",
        "--skip-git-repo-check",
        "--json",
        "--output-last-message",
        "/home/gts/work/out/codex_last_message.txt",
        "-",
    ]
    return command + inner_environment + codex


def _model_policy(root):
    return json.loads(
        (root / "config" / "model_and_tool_policy.json").read_text(
            encoding="utf-8"
        )
    )


def _infrastructure_failure(instrumentation_dir):
    manifest_path = instrumentation_dir / "instrumented_process_manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
        # A completed Codex turn is a method outcome even if transient
        # transport retries appeared earlier in the transcript.
        if manifest.get("turn_completed_observed"):
            return False
    text = ""
    for name in ("codex_stderr.txt", "codex_events_raw.jsonl"):
        path = instrumentation_dir / name
        if path.is_file():
            text += path.read_text(encoding="utf-8", errors="replace").lower()
    return any(pattern in text for pattern in INFRASTRUCTURE_PATTERNS)


def _infrastructure_reason(instrumentation_dir):
    text = ""
    for name in ("codex_stderr.txt", "codex_events_raw.jsonl"):
        path = Path(instrumentation_dir) / name
        if path.is_file():
            text += path.read_text(
                encoding="utf-8",
                errors="replace",
            ).lower()
    if (
        "operation not permitted" in text
        and (
            "failed to connect to websocket" in text
            or "error sending request for url" in text
        )
    ):
        return (
            "Codex network transport was denied by the outer execution "
            "sandbox before any Agent action"
        )
    if "bwrap: can't mkdir" in text or "creating new namespace failed" in text:
        return (
            "bubblewrap mount namespace failed before Codex "
            "initialization"
        )
    if "stream disconnected before completion" in text:
        return (
            "Codex API transport disconnected before any Agent action"
        )
    if "no space left on device" in text:
        return "host storage exhausted before any Agent action"
    if "input/output error" in text:
        return "host filesystem I/O failed before any Agent action"
    return "method-independent infrastructure failed before any Agent action"


def _record_formal_agent_attempt(root, run_uid):
    manifest_path = root / "config" / "freeze_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    attempts = list(manifest.get("formal_agent_attempt_uids", []))
    attempts.append(run_uid)
    manifest["formal_agent_attempt_uids"] = attempts
    manifest["formal_agent_attempts_started"] = len(attempts)
    write_json(manifest_path, manifest)


def _record_formal_method_run(root, run_uid):
    manifest_path = root / "config" / "freeze_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    launched = list(manifest.get("formal_run_uids_launched", []))
    if run_uid not in launched:
        launched.append(run_uid)
    manifest["formal_run_uids_launched"] = launched
    manifest["formal_runs_launched"] = len(launched)
    write_json(manifest_path, manifest)


def _append_terminal_row(root, row):
    path = root / "inventory" / "completed_runs.csv"
    existing = read_csv(path)
    existing = [item for item in existing if item["run_uid"] != row["run_uid"]]
    existing.append(row)
    write_csv(path, TERMINAL_FIELDS, existing)


def reprepare_infrastructure_v3_run(evaluation_root, run_uid):
    """Archive a proven pre-Agent infrastructure attempt and prepare the same UID."""
    root = Path(evaluation_root).resolve()
    run_dir = root / "runs" / run_uid
    registration_path = run_dir / "run_registration.json"
    if not registration_path.is_file():
        raise RuntimeError("run registration is missing for {}".format(run_uid))
    registration = json.loads(registration_path.read_text(encoding="utf-8"))
    instrumentation = Path(registration["instrumentation"])
    summary_rows = read_csv(instrumentation / "common_event_summary.csv")
    if len(summary_rows) != 1:
        raise RuntimeError("common event summary is unavailable")
    summary = summary_rows[0]
    zero_agent_activity = all(
        str(summary.get(field, "")) in {"0", "0.0"}
        for field in (
            "agent_steps",
            "native_launches",
            "agent_input_tokens",
            "agent_output_tokens",
        )
    )
    if not zero_agent_activity or not _infrastructure_failure(instrumentation):
        raise RuntimeError(
            "attempt is not a proven pre-Agent infrastructure incident"
        )
    attempts_root = ensure_dir(run_dir / "attempts")
    existing_attempts = sorted(
        path for path in attempts_root.iterdir() if path.is_dir()
    )
    attempt_dir = attempts_root / "attempt_{:03d}".format(
        len(existing_attempts) + 1
    )
    ensure_dir(attempt_dir)
    movable = [
        "agent_output",
        "instrumentation",
        "inputs",
        "framework_runtime",
        "workspace",
        "prompt_instantiated.md",
        "run_registration.json",
    ]
    for name in movable:
        source = run_dir / name
        if source.exists():
            shutil.move(str(source), str(attempt_dir / name))
    incident = {
        "run_uid": run_uid,
        "attempt": attempt_dir.name,
        "classification": "method_independent_pre_agent_infrastructure",
        "reason": _infrastructure_reason(instrumentation),
        "agent_steps": 0,
        "native_launches": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "rerun_permitted": True,
        "preserved_attempt_directory": str(attempt_dir),
    }
    write_json(attempt_dir / "infrastructure_incident.json", incident)
    completed = _completed_rows(root)
    found = False
    for row in completed:
        if row["run_uid"] != run_uid:
            continue
        found = True
        row["terminal_status"] = "infrastructure_invalid_rerun_permitted"
        row["infrastructure_incident"] = "1"
        row["common_event_stream"] = str(
            attempt_dir / "instrumentation" / "common_events.jsonl"
        )
        row["common_event_stream_sha256"] = _sha256_file(
            attempt_dir / "instrumentation" / "common_events.jsonl"
        )
        row["run_directory"] = str(attempt_dir)
    if not found:
        raise RuntimeError("terminal inventory row missing for {}".format(run_uid))
    write_csv(root / "inventory" / "completed_runs.csv", TERMINAL_FIELDS, completed)
    return prepare_v3_run(root, run_uid)


def execute_v3_run(evaluation_root, run_uid):
    root = Path(evaluation_root).resolve()
    _verify_freeze(root)
    registration = prepare_v3_run(root, run_uid)
    registration_path = root / "runs" / run_uid / "run_registration.json"
    if registration.get("agent_started"):
        raise RuntimeError("formal Agent has already started for {}".format(run_uid))
    registration["agent_started"] = True
    registration["preparation_status"] = "formal_agent_starting"
    write_json(registration_path, registration)
    _record_formal_agent_attempt(root, run_uid)
    prompt = Path(registration["prompt"]).read_text(encoding="utf-8")
    policy = _model_policy(root)
    instrumentation_dir = Path(registration["instrumentation"])
    base_environment = os.environ.copy()
    base_environment.pop("CODEX_MANAGED_BY_NPM", None)
    base_environment.pop("CODEX_MANAGED_PACKAGE_ROOT", None)
    with isolated_codex_environment(base_environment=base_environment) as environment:
        codex_home = Path(environment["CODEX_HOME"])
        command = _bwrap_command(
            registration,
            codex_home=codex_home,
            model_id=policy["model_id"],
            reasoning_effort=policy["model_reasoning_effort"],
        )
        result = execute_instrumented_command(
            command=command,
            prompt=prompt,
            output=instrumentation_dir,
            run_uid=run_uid,
            method_id=registration["method_id"],
            task_id=registration["task_id"],
            timeout_s=registration["agent_budget_s"],
            probe_budget_s=registration["probe_budget_s"],
            solver_budget_s=registration["solver_budget_s"],
            max_total_solver_time_s=registration[
                "max_total_solver_time_s"
            ],
            max_agent_actions=registration["max_agent_actions"],
            max_native_launches=registration["max_native_launches"],
            max_native_concurrency=registration[
                "max_native_concurrency"
            ],
            environment=environment,
            cwd=root,
        )
    infrastructure = _infrastructure_failure(instrumentation_dir)
    if not infrastructure:
        _record_formal_method_run(root, run_uid)
    rows = result["rows"]
    if infrastructure:
        append_external_event(
            rows,
            run_uid=run_uid,
            method_id=registration["method_id"],
            task_id=registration["task_id"],
            event_type="infrastructure_incident",
            status="network_or_runtime_infrastructure",
            infrastructure_incident=True,
        )
        reference_audit = {
            "status": "SKIP",
            "reason": "method-independent infrastructure incident",
        }
    else:
        solver_sandbox_root = _sandbox_solver_path(registration["task_id"])
        reference_audit = audit_effective_config_report(
            root
            / "config"
            / "reference_locks"
            / "{}.json".format(registration["task_id"]),
            Path(registration["agent_output"])
            / "solver_effective_config.json",
            allowed_roots=[
                registration["agent_output"],
                registration["solver_workspace"],
            ],
            path_mappings={
                "/home/gts/work/out": registration["agent_output"],
                solver_sandbox_root: registration["solver_workspace"],
            },
        )
        append_external_event(
            rows,
            run_uid=run_uid,
            method_id=registration["method_id"],
            task_id=registration["task_id"],
            event_type="reference_lock_evaluation",
            status=reference_audit["status"],
            invalid_candidate=reference_audit["status"] != "PASS",
        )
    write_json(
        instrumentation_dir / "reference_lock_audit.json",
        reference_audit,
    )
    common_stream = instrumentation_dir / "common_events.jsonl"
    write_common_event_stream(common_stream, rows)
    summary = summarize_common_events(rows)
    write_csv(
        instrumentation_dir / "common_event_summary.csv",
        SUMMARY_FIELDS,
        [summary],
    )
    process_manifest_path = (
        instrumentation_dir / "instrumented_process_manifest.json"
    )
    process_manifest = json.loads(
        process_manifest_path.read_text(encoding="utf-8")
    )
    process_manifest["reference_lock_audit_status"] = reference_audit[
        "status"
    ]
    process_manifest["reference_lock_audit_sha256"] = _sha256_file(
        instrumentation_dir / "reference_lock_audit.json"
    )
    process_manifest["common_event_stream_sha256"] = _sha256_file(
        common_stream
    )
    write_json(process_manifest_path, process_manifest)
    result["rows"] = rows
    result["summary"] = summary
    result["manifest"] = process_manifest
    terminal_status = (
        "infrastructure_invalid_rerun_permitted"
        if infrastructure
        else (
            "agent_finished_pending_common_audit"
            if result["return_code"] == 0
            else "agent_failure_terminal"
        )
    )
    terminal_row = {
        "run_uid": run_uid,
        "experiment_id": registration["experiment_id"],
        "task_id": registration["task_id"],
        "method_id": registration["method_id"],
        "replicate_index": registration["replicate_index"],
        "terminal_status": terminal_status,
        "process_return_code": result["return_code"],
        "termination_reason": result["termination_reason"],
        "infrastructure_incident": "1" if infrastructure else "0",
        "protocol_deviation": (
            "1" if result.get("protocol_deviation") else "0"
        ),
        "prompt_sha256": registration["prompt_sha256"],
        "common_event_stream": str(common_stream),
        "common_event_stream_sha256": _sha256_file(common_stream),
        "run_directory": str(root / "runs" / run_uid),
    }
    _append_terminal_row(root, terminal_row)
    registration["preparation_status"] = terminal_status
    registration["agent_return_code"] = result["return_code"]
    registration["infrastructure_incident"] = infrastructure
    registration["protocol_deviation"] = bool(
        result.get("protocol_deviation")
    )
    registration["reference_lock_audit_status"] = reference_audit["status"]
    write_json(registration_path, registration)
    return {
        "registration": registration,
        "terminal": terminal_row,
        "instrumentation": result,
    }
