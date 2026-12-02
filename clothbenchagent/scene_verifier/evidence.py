from pathlib import Path
import json

from ..capability_graph import find_agent_run_dir
from ..contracts import load_contract as _load_contract
from ..utils import read_csv, read_json, read_text


def _rel(path, base):
    try:
        return Path(path).relative_to(base).as_posix()
    except Exception:
        try:
            return Path(path).name
        except Exception:
            return "unavailable"


def load_task_contract(run_dir):
    path = Path(run_dir) / "contracts" / "task_contract.yaml"
    return _load_contract(path) if path.exists() else {}


def load_capability_graph(run_dir):
    agent_dir = find_agent_run_dir(run_dir)
    path = agent_dir / "solver_capability_graph.json"
    return read_json(path) if path.exists() else {}


def load_scene_adapter(agent_dir):
    agent_dir = Path(agent_dir)
    for name in ["baseline_scene_adapter.json", "scene_adapter.json"]:
        path = agent_dir / name
        if path.exists():
            return path, read_json(path)
    return None, {}


def load_position_reports(agent_dir, include_self_reported_integrity=True):
    agent_dir = Path(agent_dir)
    data = {}
    names = [
        "baseline_placement_report.csv",
        "position_relation_report.csv",
        "position_invariant_diff_report.csv",
    ]
    if include_self_reported_integrity:
        names.extend(
            [
                "scene_integrity_attempt_0.csv",
                "scene_integrity_attempt_1.csv",
                "scene_integrity_attempt_2.csv",
                "scene_integrity_attempt_3.csv",
            ]
        )
    for name in names:
        path = agent_dir / name
        data[name] = read_csv(path)
    return data


def load_probe_artifacts(agent_dir, include_self_reported_integrity=True):
    agent_dir = Path(agent_dir)
    data = {
        "probe_logs": {},
        "scene_integrity_attempts": {},
        "generated_files_inventory": read_csv(agent_dir / "generated_files_inventory.csv"),
        "execution_limited_summary": read_csv(agent_dir / "execution_limited_summary.csv"),
    }
    for path in sorted(agent_dir.glob("probe_execution_log_attempt_*.txt")):
        data["probe_logs"][path.name] = read_text(path, "")
    if include_self_reported_integrity:
        integrity_paths = list(agent_dir.glob("scene_integrity_attempt_*.csv"))
        formal_report = agent_dir / "scene_integrity_check_report.csv"
        if formal_report.exists():
            integrity_paths.append(formal_report)
        for path in sorted(integrity_paths):
            rows = read_csv(path)
            if path.name == "scene_integrity_check_report.csv":
                # This file is also the verifier's own output.  On a second run,
                # do not feed generated rule descriptions/reasons back in as
                # scene evidence: descriptions such as "not tiny/off-center"
                # contain the same reserved sentinels used to identify planted
                # failures.  Keep only the legacy, author-supplied evidence
                # columns so externally authored formal reports remain useful.
                evidence_fields = {"combo_id", "check_id", "status", "evidence", "notes"}
                rows = [
                    {key: value for key, value in row.items() if key in evidence_fields}
                    for row in rows
                ]
            data["scene_integrity_attempts"][path.name] = rows
    return data


def load_motion_traces(agent_dir):
    agent_dir = Path(agent_dir)
    names = [
        "sphere_motion_trace.csv",
        "sphere_pose_per_frame.csv",
        "sphere_pose_trace.csv",
        "contact_proxy_trace.csv",
        "obstacle_motion_trace.csv",
        "wedge_motion_trace.csv",
        "pose_trace.csv",
    ]
    data = {}
    for name in names:
        path = agent_dir / name
        if path.exists():
            data[name] = read_csv(path)
    for path in sorted(agent_dir.rglob("*motion*trace*.csv")):
        data.setdefault(_rel(path, agent_dir), read_csv(path))
    for path in sorted(agent_dir.rglob("*pose*frame*.csv")):
        data.setdefault(_rel(path, agent_dir), read_csv(path))
    for path in sorted(agent_dir.rglob("*contact*trace*.csv")):
        data.setdefault(_rel(path, agent_dir), read_csv(path))
    return data


def find_frame_outputs(agent_dir):
    agent_dir = Path(agent_dir)
    patterns = [
        "0*.obj",
        "*_00.obj",
        "sphere_*.obj",
        "wedge_*.obj",
        "sphere_frames/*.obj",
        "outputs/**/*.obj",
    ]
    found = []
    seen = set()
    for pattern in patterns:
        for path in agent_dir.glob(pattern):
            if path.is_file() and str(path) not in seen:
                found.append(path)
                seen.add(str(path))
    return sorted(found)


def load_all_evidence(run_dir, include_self_reported_integrity=True):
    run_dir = Path(run_dir)
    manifest_path = run_dir / "run_case_manifest.json"
    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    agent_dir = find_agent_run_dir(run_dir)
    contract = load_task_contract(run_dir)
    graph = load_capability_graph(run_dir)
    adapter_path, adapter = load_scene_adapter(agent_dir)
    position_reports = load_position_reports(
        agent_dir,
        include_self_reported_integrity=include_self_reported_integrity,
    )
    probe_artifacts = load_probe_artifacts(
        agent_dir,
        include_self_reported_integrity=include_self_reported_integrity,
    )
    motion_traces = load_motion_traces(agent_dir)
    frame_outputs = find_frame_outputs(agent_dir)
    text_parts = []
    contract_combo_ids = []
    for row in contract.get("experiment_plan", {}).get("combinations", []) or []:
        if row.get("combo_id"):
            contract_combo_ids.append(row.get("combo_id"))
    text_parts.append(
        "contract_metadata case_slug={} solver={} combo_ids={}".format(
            contract.get("case", {}).get("case_slug", ""),
            contract.get("solver", {}).get("name", ""),
            " ".join(contract_combo_ids),
        )
    )
    for label, value in [
        ("manifest", manifest),
        ("graph", graph),
        ("adapter", adapter),
        ("position_reports", position_reports),
        ("probe_artifacts", probe_artifacts),
        ("motion_traces", motion_traces),
    ]:
        try:
            text_parts.append(label + " " + json.dumps(value, ensure_ascii=False, sort_keys=True))
        except Exception:
            text_parts.append(label + " " + str(value))
    text_parts.extend([_rel(path, agent_dir) for path in frame_outputs])
    return {
        "run_dir": run_dir,
        "manifest": manifest,
        "agent_dir": agent_dir,
        "contract": contract,
        "graph": graph,
        "adapter_path": adapter_path,
        "adapter": adapter,
        "position_reports": position_reports,
        "probe_artifacts": probe_artifacts,
        "motion_traces": motion_traces,
        "frame_outputs": frame_outputs,
        "text": "\n".join(text_parts).lower(),
    }
