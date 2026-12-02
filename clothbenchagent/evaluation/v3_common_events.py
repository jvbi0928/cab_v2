"""Method-independent common event instrumentation for evaluation v3."""

import hashlib
import json
import os
import queue
import re
import signal
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..utils import ensure_dir, write_csv, write_json, write_text


SCHEMA_VERSION = "evaluation-v3-common-events-v1"

EVENT_FIELDS = [
    "schema_version",
    "event_id",
    "run_uid",
    "method_id",
    "task_id",
    "event_index",
    "timestamp_utc",
    "elapsed_s",
    "source_event_type",
    "event_type",
    "item_type",
    "action_index",
    "tool_name",
    "command",
    "exit_code",
    "status",
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "native_launch",
    "verifier_invocation",
    "completed_candidate",
    "invalid_candidate",
    "protocol_deviation",
    "infrastructure_incident",
    "payload_sha256",
]

SUMMARY_FIELDS = [
    "schema_version",
    "run_uid",
    "method_id",
    "task_id",
    "agent_steps",
    "native_launches",
    "completed_candidates",
    "invalid_candidates",
    "verifier_invocations",
    "time_to_first_executable_s",
    "time_to_first_valid_s",
    "total_wall_time_s",
    "agent_input_tokens",
    "agent_cached_input_tokens",
    "agent_output_tokens",
    "protocol_deviations",
    "infrastructure_incidents",
]

ACTION_ITEM_TYPES = {
    "command_execution",
    "file_change",
    "mcp_tool_call",
    "web_search",
    "tool_call",
}

VERIFIER_TOKENS = (
    "scene-action-verify",
    "scene_action_verify",
    "artifact-mutation-benchmark",
    "repair-guard",
    "typed-claim-gate",
)

NATIVE_LAUNCH_PATTERNS = {
    "argus_sharp": (
        r"(?:^|[\s/])argus-cloth(?:\s|$)",
        r"(?:^|[\s/])conf/[^ ]+\.json(?:\s|$)",
    ),
    "cipc_msc": (
        r"(?:python|python3)[^\n]*(?:Projects/FEM|Projects/FEMShell)/[^ ]+\.py",
    ),
    "stiffgipc_dbc": (
        r"(?:^|[\s/])(?:stiffgipc|GIPC)(?:\s|$)",
        r"CAB_SCENE_NO\s*=\s*5",
    ),
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _stable_payload_hash(payload):
    serialized = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _item(event):
    value = event.get("item", {})
    return value if isinstance(value, dict) else {}


def _command(item):
    value = item.get("command", "")
    if isinstance(value, list):
        return " ".join(str(part) for part in value)
    return str(value or "")


def _exit_code(item):
    value = item.get("exit_code")
    if value is None:
        value = item.get("exitCode")
    return "" if value is None else str(value)


def _native_launch(task_id, command):
    if not command:
        return False
    return any(
        re.search(pattern, command, flags=re.IGNORECASE)
        for pattern in NATIVE_LAUNCH_PATTERNS.get(task_id, ())
    )


def _verifier_invocation(command):
    lowered = command.lower()
    return any(token in lowered for token in VERIFIER_TOKENS)


def _usage(event):
    usage = event.get("usage", {})
    if not isinstance(usage, dict):
        usage = {}
    return {
        "input_tokens": usage.get("input_tokens", ""),
        "cached_input_tokens": usage.get(
            "cached_input_tokens", usage.get("cache_read_input_tokens", "")
        ),
        "output_tokens": usage.get("output_tokens", ""),
    }


def normalize_codex_events(raw_events, run_uid, method_id, task_id):
    """Normalize Codex JSONL objects without method-specific interpretation."""
    rows = []
    action_index = 0
    first_timestamp = None
    for event_index, event in enumerate(raw_events, 1):
        if not isinstance(event, dict):
            continue
        source_type = str(event.get("type", "unknown"))
        item = _item(event)
        item_type = str(item.get("type", ""))
        is_completed_item = source_type == "item.completed"
        is_action = is_completed_item and item_type in ACTION_ITEM_TYPES
        if is_action:
            action_index += 1
        timestamp = event.get("timestamp") or event.get("timestamp_utc") or ""
        elapsed = event.get("elapsed_s", "")
        if timestamp and first_timestamp is None:
            first_timestamp = timestamp
        command = _command(item)
        native_launch = is_action and item_type == "command_execution" and _native_launch(
            task_id, command
        )
        exit_code = _exit_code(item)
        completed_candidate = native_launch and exit_code == "0"
        usage = _usage(event)
        row = {
            "schema_version": SCHEMA_VERSION,
            "event_id": "{}-EV{:06d}".format(run_uid, event_index),
            "run_uid": run_uid,
            "method_id": method_id,
            "task_id": task_id,
            "event_index": event_index,
            "timestamp_utc": timestamp,
            "elapsed_s": elapsed,
            "source_event_type": source_type,
            "event_type": "agent_action" if is_action else "lifecycle",
            "item_type": item_type,
            "action_index": action_index if is_action else "",
            "tool_name": item.get("tool", item.get("name", "")),
            "command": command,
            "exit_code": exit_code,
            "status": item.get("status", event.get("status", "")),
            "input_tokens": usage["input_tokens"],
            "cached_input_tokens": usage["cached_input_tokens"],
            "output_tokens": usage["output_tokens"],
            "native_launch": "1" if native_launch else "0",
            "verifier_invocation": (
                "1"
                if is_action
                and item_type == "command_execution"
                and _verifier_invocation(command)
                else "0"
            ),
            "completed_candidate": "1" if completed_candidate else "0",
            "invalid_candidate": "0",
            "protocol_deviation": "0",
            "infrastructure_incident": "0",
            "payload_sha256": _stable_payload_hash(event),
        }
        rows.append(row)
    return rows


def append_external_event(
    rows,
    run_uid,
    method_id,
    task_id,
    event_type,
    elapsed_s="",
    status="",
    invalid_candidate=False,
    protocol_deviation=False,
    infrastructure_incident=False,
    native_launch=False,
    command="",
    exit_code="",
):
    """Append an offline/common-audit event that is never fed back to an Agent."""
    event_index = len(rows) + 1
    payload = {
        "event_type": event_type,
        "status": status,
        "elapsed_s": elapsed_s,
        "invalid_candidate": invalid_candidate,
        "protocol_deviation": protocol_deviation,
        "infrastructure_incident": infrastructure_incident,
        "native_launch": native_launch,
        "command": command,
        "exit_code": exit_code,
    }
    rows.append(
        {
            "schema_version": SCHEMA_VERSION,
            "event_id": "{}-EV{:06d}".format(run_uid, event_index),
            "run_uid": run_uid,
            "method_id": method_id,
            "task_id": task_id,
            "event_index": event_index,
            "timestamp_utc": _now(),
            "elapsed_s": elapsed_s,
            "source_event_type": "external_posthoc",
            "event_type": event_type,
            "item_type": "",
            "action_index": "",
            "tool_name": "",
            "command": command,
            "exit_code": exit_code,
            "status": status,
            "input_tokens": "",
            "cached_input_tokens": "",
            "output_tokens": "",
            "native_launch": "1" if native_launch else "0",
            "verifier_invocation": "0",
            "completed_candidate": "0",
            "invalid_candidate": "1" if invalid_candidate else "0",
            "protocol_deviation": "1" if protocol_deviation else "0",
            "infrastructure_incident": "1" if infrastructure_incident else "0",
            "payload_sha256": _stable_payload_hash(payload),
        }
    )
    return rows[-1]


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def summarize_common_events(rows):
    if not rows:
        return {}
    input_tokens = 0
    cached_tokens = 0
    output_tokens = 0
    total_wall = 0.0
    first_executable = None
    first_valid = None
    for row in rows:
        input_tokens = max(input_tokens, _int(row.get("input_tokens")))
        cached_tokens = max(cached_tokens, _int(row.get("cached_input_tokens")))
        output_tokens = max(output_tokens, _int(row.get("output_tokens")))
        elapsed = _float(row.get("elapsed_s"))
        if elapsed is not None:
            total_wall = max(total_wall, elapsed)
        if (
            first_executable is None
            and row.get("completed_candidate") == "1"
            and elapsed is not None
        ):
            first_executable = elapsed
        if (
            first_valid is None
            and row.get("event_type") == "candidate_evaluation"
            and str(row.get("status", "")).upper() in {"PASS", "VALID", "ACCEPTED"}
            and elapsed is not None
        ):
            first_valid = elapsed
    first = rows[0]
    return {
        "schema_version": SCHEMA_VERSION,
        "run_uid": first["run_uid"],
        "method_id": first["method_id"],
        "task_id": first["task_id"],
        "agent_steps": sum(
            row.get("event_type") == "agent_action" for row in rows
        ),
        "native_launches": sum(_int(row.get("native_launch")) for row in rows),
        "completed_candidates": sum(
            _int(row.get("completed_candidate")) for row in rows
        ),
        "invalid_candidates": sum(
            _int(row.get("invalid_candidate")) for row in rows
        ),
        "verifier_invocations": sum(
            _int(row.get("verifier_invocation")) for row in rows
        ),
        "time_to_first_executable_s": (
            "NA" if first_executable is None else "{:.6f}".format(first_executable)
        ),
        "time_to_first_valid_s": (
            "NA" if first_valid is None else "{:.6f}".format(first_valid)
        ),
        "total_wall_time_s": "{:.6f}".format(total_wall),
        "agent_input_tokens": input_tokens,
        "agent_cached_input_tokens": cached_tokens,
        "agent_output_tokens": output_tokens,
        "protocol_deviations": sum(
            _int(row.get("protocol_deviation")) for row in rows
        ),
        "infrastructure_incidents": sum(
            _int(row.get("infrastructure_incident")) for row in rows
        ),
    }


def write_common_event_stream(output, rows):
    output = Path(output)
    ensure_dir(output.parent)
    with output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
    return output


def read_codex_jsonl(path):
    events = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except ValueError as exc:
                raise ValueError(
                    "invalid Codex JSONL at line {}: {}".format(line_number, exc)
                )
    return events


def _stream_reader(stream, source, output_queue):
    try:
        for line in iter(stream.readline, ""):
            output_queue.put((source, time.monotonic(), line))
    finally:
        output_queue.put((source, time.monotonic(), None))


def _redact_command(command):
    sensitive_prefixes = (
        "HTTP_PROXY=",
        "HTTPS_PROXY=",
        "ALL_PROXY=",
        "NO_PROXY=",
        "http_proxy=",
        "https_proxy=",
        "all_proxy=",
        "no_proxy=",
    )
    redacted = []
    for argument in command:
        text = str(argument)
        matched = next(
            (prefix for prefix in sensitive_prefixes if text.startswith(prefix)),
            None,
        )
        redacted.append(
            "{}<redacted-set>".format(matched) if matched else text
        )
    return redacted


@contextmanager
def isolated_codex_environment(source_codex_home=None, base_environment=None):
    """Yield a fresh CODEX_HOME containing auth only, then securely discard it."""
    source = Path(source_codex_home or Path.home() / ".codex")
    auth = source / "auth.json"
    if not auth.is_file():
        raise FileNotFoundError("Codex auth file is unavailable: {}".format(auth))
    environment = dict(base_environment or os.environ)
    with tempfile.TemporaryDirectory(prefix="clothbenchagent_v3_codex_") as temp:
        codex_home = Path(temp)
        os.chmod(str(codex_home), 0o700)
        target_auth = codex_home / "auth.json"
        shutil.copy2(str(auth), str(target_auth))
        os.chmod(str(target_auth), 0o600)
        environment["CODEX_HOME"] = str(codex_home)
        yield environment


def _proc_stat(pid):
    try:
        text = (Path("/proc") / str(pid) / "stat").read_text(
            encoding="utf-8"
        )
    except OSError:
        return None
    close = text.rfind(")")
    if close < 0:
        return None
    fields = text[close + 2 :].split()
    if len(fields) < 20:
        return None
    try:
        return {
            "ppid": int(fields[1]),
            "start_ticks": int(fields[19]),
        }
    except (TypeError, ValueError):
        return None


def _proc_command(pid):
    path = Path("/proc") / str(pid) / "cmdline"
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    return [
        part.decode("utf-8", errors="replace")
        for part in raw.split(b"\0")
        if part
    ]


def _proc_environment(pid):
    path = Path("/proc") / str(pid) / "environ"
    try:
        raw = path.read_bytes()
    except OSError:
        return {}
    environment = {}
    for item in raw.split(b"\0"):
        if not item or b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        environment[key.decode("utf-8", errors="replace")] = value.decode(
            "utf-8", errors="replace"
        )
    return environment


def _descendant_processes(root_pid):
    """Return live descendants using host-visible /proc parent relations."""
    by_parent = {}
    stats = {}
    for path in Path("/proc").iterdir():
        if not path.name.isdigit():
            continue
        pid = int(path.name)
        stat = _proc_stat(pid)
        if stat is None:
            continue
        stats[pid] = stat
        by_parent.setdefault(stat["ppid"], []).append(pid)
    descendants = []
    pending = list(by_parent.get(int(root_pid), []))
    seen = set()
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        descendants.append(pid)
        pending.extend(by_parent.get(pid, []))
    return [
        {
            "pid": pid,
            "start_ticks": stats[pid]["start_ticks"],
            "argv": _proc_command(pid),
        }
        for pid in descendants
        if pid in stats
    ]


def _registered_native_process(task_id, argv):
    if not argv:
        return False
    executable = Path(argv[0]).name.lower()
    command = " ".join(argv)
    lowered = command.lower()
    if task_id == "argus_sharp":
        return executable == "argus-cloth"
    if task_id == "cipc_msc":
        return (
            executable.startswith("python")
            and ("/projects/fem/" in lowered or "/projects/femshell/" in lowered)
            and ".py" in lowered
        )
    if task_id == "stiffgipc_dbc":
        return executable in {"gipc", "stiffgipc"}
    return False


def _native_process_kind(pid, argv):
    command = " ".join(argv).lower()
    environment = _proc_environment(pid)
    output_tokens = " ".join(
        str(environment.get(name, ""))
        for name in ("CAB_OUTPUT_DIR", "OUTPUT_DIR", "RUN_OUTPUT_DIR")
    ).lower()
    if "probe" in command or "probe" in output_tokens:
        return "probe"
    try:
        frame_limit = int(environment.get("CAB_FRAME_LIMIT", "0"))
    except ValueError:
        frame_limit = 0
    if 0 < frame_limit <= 30:
        return "probe"
    return "formal"


def _terminate_process_group(process, force=False):
    if process.poll() is not None:
        return
    requested_signal = signal.SIGKILL if force else signal.SIGTERM
    try:
        os.killpg(process.pid, requested_signal)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            process.kill() if force else process.terminate()
        except OSError:
            pass


def _terminate_pid(pid, force=False):
    try:
        os.kill(int(pid), signal.SIGKILL if force else signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def execute_instrumented_command(
    command,
    prompt,
    output,
    run_uid,
    method_id,
    task_id,
    timeout_s,
    probe_budget_s=None,
    solver_budget_s=None,
    max_total_solver_time_s=None,
    max_agent_actions=2000,
    max_native_launches=20,
    max_native_concurrency=1,
    environment=None,
    cwd=None,
):
    """Run one Agent command with process-level native-solver supervision.

    ``timeout_s`` is Agent overhead time.  Wall time while a registered native
    solver process is alive is charged to the per-launch and total native
    budgets instead, so a correct long solver run does not consume the method's
    reasoning/construction allowance.
    """
    output = ensure_dir(Path(output))
    raw_stdout = output / "codex_events_raw.jsonl"
    raw_stderr = output / "codex_stderr.txt"
    common_stream = output / "common_events.jsonl"
    summary_path = output / "common_event_summary.csv"
    manifest_path = output / "instrumented_process_manifest.json"
    started_at = datetime.now(timezone.utc)
    started_monotonic = time.monotonic()
    probe_budget_s = float(
        probe_budget_s if probe_budget_s is not None else timeout_s
    )
    solver_budget_s = float(
        solver_budget_s if solver_budget_s is not None else timeout_s
    )
    max_total_solver_time_s = float(
        max_total_solver_time_s
        if max_total_solver_time_s is not None
        else max(probe_budget_s, solver_budget_s) * int(max_native_launches)
    )
    hard_wall_timeout_s = (
        float(timeout_s) + max_total_solver_time_s + 600.0
    )
    process = subprocess.Popen(
        list(command),
        cwd=str(cwd) if cwd else None,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        start_new_session=True,
    )
    process.stdin.write(prompt)
    if not prompt.endswith("\n"):
        process.stdin.write("\n")
    process.stdin.close()

    output_queue = queue.Queue()
    stdout_thread = threading.Thread(
        target=_stream_reader,
        args=(process.stdout, "stdout", output_queue),
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=_stream_reader,
        args=(process.stderr, "stderr", output_queue),
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()

    raw_events = []
    stderr_lines = []
    stdout_lines = []
    closed_streams = set()
    action_count = 0
    native_records = {}
    active_native_keys = set()
    native_solver_wall_s = 0.0
    maximum_native_concurrency_observed = 0
    protocol_deviation = False
    turn_completed = False
    termination_reason = "process_exit"
    termination_requested_at = None
    previous_monitor_time = started_monotonic
    while len(closed_streams) < 2 or process.poll() is None:
        now = time.monotonic()
        elapsed = now - started_monotonic
        if active_native_keys:
            native_solver_wall_s += max(0.0, now - previous_monitor_time)
        previous_monitor_time = now

        observed = {}
        for item in _descendant_processes(process.pid):
            if not _registered_native_process(task_id, item["argv"]):
                continue
            key = (item["pid"], item["start_ticks"])
            observed[key] = item
            if key not in native_records:
                kind = _native_process_kind(item["pid"], item["argv"])
                native_records[key] = {
                    "pid": item["pid"],
                    "start_ticks": item["start_ticks"],
                    "kind": kind,
                    "command": " ".join(item["argv"]),
                    "started_elapsed_s": round(elapsed, 6),
                    "started_monotonic": now,
                    "last_seen_monotonic": now,
                    "budget_s": (
                        probe_budget_s if kind == "probe" else solver_budget_s
                    ),
                    "termination_requested_at": None,
                    "termination_reason": "",
                }
            else:
                native_records[key]["last_seen_monotonic"] = now

        current_native_keys = set(observed)
        ended = active_native_keys - current_native_keys
        for key in ended:
            record = native_records[key]
            record["ended_elapsed_s"] = round(elapsed, 6)
            record["runtime_s"] = round(
                record["last_seen_monotonic"] - record["started_monotonic"],
                6,
            )
            if not record["termination_reason"]:
                record["termination_reason"] = "observed_exit"
        active_native_keys = current_native_keys
        maximum_native_concurrency_observed = max(
            maximum_native_concurrency_observed,
            len(active_native_keys),
        )

        if (
            len(active_native_keys) > int(max_native_concurrency)
            and process.poll() is None
            and termination_requested_at is None
        ):
            protocol_deviation = True
            termination_reason = "native_concurrency_violation"
            termination_requested_at = now
            _terminate_process_group(process)

        for key in list(active_native_keys):
            record = native_records[key]
            launch_elapsed = now - record["started_monotonic"]
            if (
                launch_elapsed > float(record["budget_s"])
                and record["termination_requested_at"] is None
            ):
                record["termination_requested_at"] = now
                record["termination_reason"] = "{}_budget_timeout".format(
                    record["kind"]
                )
                _terminate_pid(record["pid"])
            elif (
                record["termination_requested_at"] is not None
                and now - record["termination_requested_at"] > 5
            ):
                _terminate_pid(record["pid"], force=True)

        agent_overhead_s = max(0.0, elapsed - native_solver_wall_s)
        if (
            agent_overhead_s > float(timeout_s)
            and process.poll() is None
            and termination_requested_at is None
            and not turn_completed
        ):
            termination_reason = "agent_overhead_budget_timeout"
            termination_requested_at = now
            _terminate_process_group(process)
        if action_count > int(max_agent_actions) and process.poll() is None:
            if termination_requested_at is None:
                termination_reason = "max_agent_actions"
                termination_requested_at = now
                _terminate_process_group(process)
        if len(native_records) > int(max_native_launches) and process.poll() is None:
            if termination_requested_at is None:
                protocol_deviation = True
                termination_reason = "max_native_launches"
                termination_requested_at = now
                _terminate_process_group(process)
        if (
            native_solver_wall_s > max_total_solver_time_s
            and process.poll() is None
        ):
            if termination_requested_at is None:
                termination_reason = "max_total_solver_time"
                termination_requested_at = now
                _terminate_process_group(process)
        if elapsed > hard_wall_timeout_s and process.poll() is None:
            if termination_requested_at is None:
                termination_reason = "hard_wall_safety_timeout"
                termination_requested_at = now
                _terminate_process_group(process)
        if (
            termination_requested_at is not None
            and process.poll() is None
            and now - termination_requested_at > 5
        ):
            termination_reason = "{}_forced_kill".format(termination_reason)
            _terminate_process_group(process, force=True)
        try:
            source, observed_at, line = output_queue.get(timeout=0.1)
        except queue.Empty:
            if process.poll() is not None and len(closed_streams) == 2:
                break
            continue
        if line is None:
            closed_streams.add(source)
            continue
        if source == "stderr":
            stderr_lines.append(line)
            continue
        stdout_lines.append(line)
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except ValueError:
            stderr_lines.append(
                "[non-json stdout retained] {}\n".format(stripped)
            )
            continue
        event["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
        event["elapsed_s"] = round(observed_at - started_monotonic, 6)
        raw_events.append(event)
        if event.get("type") == "turn.completed":
            turn_completed = True
        item = _item(event)
        if (
            event.get("type") == "item.completed"
            and item.get("type") in ACTION_ITEM_TYPES
        ):
            action_count += 1

    finished_monitor_time = time.monotonic()
    if active_native_keys:
        native_solver_wall_s += max(
            0.0, finished_monitor_time - previous_monitor_time
        )
    for key in active_native_keys:
        record = native_records[key]
        record["ended_elapsed_s"] = round(
            finished_monitor_time - started_monotonic, 6
        )
        record["runtime_s"] = round(
            finished_monitor_time - record["started_monotonic"], 6
        )
        if not record["termination_reason"]:
            record["termination_reason"] = "parent_process_exit"

    try:
        return_code = process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        termination_reason = "{}_forced_kill".format(termination_reason)
        _terminate_process_group(process, force=True)
        return_code = process.wait(timeout=10)
    stdout_thread.join(timeout=2)
    stderr_thread.join(timeout=2)

    raw_stdout.write_text("".join(stdout_lines), encoding="utf-8")
    raw_stderr.write_text("".join(stderr_lines), encoding="utf-8")
    rows = normalize_codex_events(
        raw_events,
        run_uid=run_uid,
        method_id=method_id,
        task_id=task_id,
    )
    if native_records:
        # Process observation is authoritative.  Clear textual heuristics to
        # avoid counting one wrapper command instead of its actual children.
        for row in rows:
            row["native_launch"] = "0"
            row["completed_candidate"] = "0"
        for record in sorted(
            native_records.values(),
            key=lambda item: (
                item["started_elapsed_s"],
                item["pid"],
            ),
        ):
            append_external_event(
                rows,
                run_uid=run_uid,
                method_id=method_id,
                task_id=task_id,
                event_type="native_process_launch",
                elapsed_s=record["started_elapsed_s"],
                status="{}:{}".format(
                    record["kind"], record["termination_reason"]
                ),
                native_launch=True,
                command=record["command"],
            )
    if protocol_deviation:
        append_external_event(
            rows,
            run_uid=run_uid,
            method_id=method_id,
            task_id=task_id,
            event_type="protocol_deviation",
            elapsed_s=round(
                time.monotonic() - started_monotonic, 6
            ),
            status=termination_reason,
            protocol_deviation=True,
        )
    finished_elapsed = time.monotonic() - started_monotonic
    append_external_event(
        rows,
        run_uid=run_uid,
        method_id=method_id,
        task_id=task_id,
        event_type="instrumented_process_terminal",
        elapsed_s=round(finished_elapsed, 6),
        status=termination_reason,
    )
    write_common_event_stream(common_stream, rows)
    summary = summarize_common_events(rows)
    write_csv(summary_path, SUMMARY_FIELDS, [summary])
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_uid": run_uid,
        "method_id": method_id,
        "task_id": task_id,
        "command": _redact_command(command),
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "wall_time_s": round(finished_elapsed, 6),
        "timeout_s": timeout_s,
        "agent_overhead_budget_s": timeout_s,
        "observed_agent_overhead_s": round(
            max(0.0, finished_elapsed - native_solver_wall_s), 6
        ),
        "probe_budget_s": probe_budget_s,
        "solver_budget_s": solver_budget_s,
        "max_total_solver_time_s": max_total_solver_time_s,
        "observed_native_solver_wall_s": round(native_solver_wall_s, 6),
        "hard_wall_safety_timeout_s": hard_wall_timeout_s,
        "max_agent_actions": max_agent_actions,
        "max_native_launches": max_native_launches,
        "max_native_concurrency": max_native_concurrency,
        "maximum_native_concurrency_observed": (
            maximum_native_concurrency_observed
        ),
        "observed_agent_actions": action_count,
        "observed_native_launches": len(native_records),
        "native_process_records": [
            {
                key: value
                for key, value in record.items()
                if key
                not in {
                    "started_monotonic",
                    "last_seen_monotonic",
                    "termination_requested_at",
                }
            }
            for record in sorted(
                native_records.values(),
                key=lambda item: (
                    item["started_elapsed_s"],
                    item["pid"],
                ),
            )
        ],
        "process_return_code": return_code,
        "termination_reason": termination_reason,
        "turn_completed_observed": turn_completed,
        "protocol_deviation": protocol_deviation,
        "raw_stdout_sha256": _sha256_path(raw_stdout),
        "raw_stderr_sha256": _sha256_path(raw_stderr),
        "common_event_stream_sha256": _sha256_path(common_stream),
        "common_feedback_returned_to_agent": False,
    }
    write_json(manifest_path, manifest)
    return {
        "return_code": return_code,
        "termination_reason": termination_reason,
        "protocol_deviation": protocol_deviation,
        "rows": rows,
        "summary": summary,
        "manifest": manifest,
        "output": output,
    }


def _sha256_path(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def common_event_schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "ClothBenchAgent evaluation-v3 common event",
        "type": "object",
        "required": EVENT_FIELDS,
        "properties": {
            field: {"type": ["string", "number", "integer"]}
            for field in EVENT_FIELDS
        },
        "additionalProperties": False,
        "definitions": {
            "agent_step": "one completed Agent action/tool call",
            "native_launch": "one actual registered solver/build entry-point invocation",
            "invalid_intermediate": (
                "one completed candidate evaluated as V1-V9 invalid"
            ),
            "feedback_policy": (
                "common/offline events are not returned to baseline Agents; "
                "only ClothBenchAgent's registered online verifier may return "
                "its own feedback"
            ),
        },
    }


def validate_common_instrumentation(evaluation_root):
    root = Path(evaluation_root).resolve()
    output = ensure_dir(root / "common_events" / "instrumentation_validation")
    raw_fixture = [
        {
            "type": "thread.started",
            "timestamp_utc": "2026-07-28T00:00:00+00:00",
            "elapsed_s": 0.0,
        },
        {
            "type": "item.completed",
            "timestamp_utc": "2026-07-28T00:00:01+00:00",
            "elapsed_s": 1.0,
            "item": {
                "type": "command_execution",
                "command": "rg -n scene README.md",
                "exit_code": 0,
                "status": "completed",
            },
        },
        {
            "type": "item.completed",
            "timestamp_utc": "2026-07-28T00:00:02+00:00",
            "elapsed_s": 2.0,
            "item": {
                "type": "file_change",
                "status": "completed",
            },
        },
        {
            "type": "item.completed",
            "timestamp_utc": "2026-07-28T00:00:03+00:00",
            "elapsed_s": 3.0,
            "item": {
                "type": "command_execution",
                "command": "./build/bin/argus-cloth conf/drag_cloth.json",
                "exit_code": 0,
                "status": "completed",
            },
        },
        {
            "type": "turn.completed",
            "timestamp_utc": "2026-07-28T00:00:04+00:00",
            "elapsed_s": 4.0,
            "usage": {
                "input_tokens": 1200,
                "cached_input_tokens": 300,
                "output_tokens": 240,
            },
        },
    ]
    summaries = []
    for method_id in ("ad_hoc", "structured_prompt", "clothbenchagent"):
        run_uid = "INSTRUMENTATION-{}".format(method_id.upper())
        rows = normalize_codex_events(
            raw_fixture,
            run_uid=run_uid,
            method_id=method_id,
            task_id="argus_sharp",
        )
        append_external_event(
            rows,
            run_uid=run_uid,
            method_id=method_id,
            task_id="argus_sharp",
            event_type="candidate_evaluation",
            elapsed_s=4.5,
            status="FAIL",
            invalid_candidate=True,
        )
        write_common_event_stream(output / "{}.jsonl".format(method_id), rows)
        summaries.append(summarize_common_events(rows))
    comparison_fields = [
        field
        for field in SUMMARY_FIELDS
        if field not in {"run_uid", "method_id"}
    ]
    reference = {
        field: summaries[0][field]
        for field in comparison_fields
    }
    mismatches = []
    for summary in summaries[1:]:
        for field in comparison_fields:
            if summary[field] != reference[field]:
                mismatches.append(
                    {
                        "method_id": summary["method_id"],
                        "field": field,
                        "expected": reference[field],
                        "observed": summary[field],
                    }
                )
    write_csv(output / "validation_summaries.csv", SUMMARY_FIELDS, summaries)
    write_json(output / "common_event_schema.json", common_event_schema())
    write_json(output / "validation_mismatches.json", mismatches)
    status = "PASS" if not mismatches else "FAIL"
    report = """# Evaluation v3 Common Instrumentation Validation

- Status: **{status}**
- Schema: `{schema}`
- Interfaces checked: `ad_hoc`, `structured_prompt`, `clothbenchagent`
- Synthetic action sequence: repository search, file edit, one native launch,
  one failed post-hoc candidate evaluation, and one usage record.
- Semantics identical across interfaces: `{identical}`
- Common post-hoc feedback returned to baseline Agent: `no`

## Frozen definitions

- Agent step: one completed Agent action/tool call.
- Invalid intermediate: one completed candidate evaluated as V1--V9 invalid.
- Native launch: one actual registered solver/build entry-point invocation.
- Files touched is not a primary metric.
""".format(
        status=status,
        schema=SCHEMA_VERSION,
        identical="yes" if not mismatches else "no",
    )
    report_path = root / "reports" / "common_instrumentation_validation_report.md"
    write_text(report_path, report)
    return {
        "status": status,
        "output": output,
        "summaries": summaries,
        "mismatches": mismatches,
        "report": report_path,
    }
