"""Predeclared, resource-bounded development experiments; never formal MSC PASS.

Plan before running. Each case directory is exclusive and consumes its one
allocation even on failure. A later invocation cannot silently retry a case.
Uses the audited native probe child unchanged, in the IPC Python environment.
"""
import argparse
import datetime
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def unredirected(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path,) + tuple(path.parents)):
        raise ValueError("redirected calibration path")
    return path


def make_plan(root, repository, build_directory, config_path, normal_wall_seconds=600,
              case_set="all", parent_plan_path=None):
    root = unredirected(root)
    if (root / "plan.json").exists():
        raise ValueError("plan already exists; do not overwrite experiment history")
    if type(normal_wall_seconds) is not int or not 1 <= normal_wall_seconds <= 7200:
        raise ValueError("explicit normal-run wall budget in 1..7200 seconds required")
    if case_set not in ("all", "controls"):
        raise ValueError("registered case set required")
    config = load(config_path)
    repository, build = Path(repository).resolve(), Path(build_directory).resolve()
    binaries = list(build.glob("JGSL*.so"))
    if len(binaries) != 1:
        raise ValueError("exactly one explicit native binary required")
    # This is an MSC development fixture, not a generic solver input generator.
    if (config["free_layer_angles_deg"] != [15, 30, 45, 60, 75] or
            config["dt"] != .02 or config["frame_dt"] != .02):
        raise ValueError("audited MSC layout/time-step required; no implicit retuning")
    inputs = [Path(config_path).resolve(), binaries[0], Path(__file__).resolve(),
              ROOT/"tools/run_cipc_observation_probe.py", ROOT/"clothbenchagent/native_cipc.py",
              ROOT/"clothbenchagent/canonical_scenes/packages/multilayer_sphere_compression.draft.json"]
    inputs += [Path(p).resolve() for p in config["assets"].values()]
    inputs += sorted((repository/"Python/Drivers").glob("*.py"))
    if not (repository/"Python/Drivers/FEMDiscreteShellBase.py").is_file():
        raise ValueError("audited native driver unavailable")
    cases = [
        {"case_id": "normal_on", "observe": "on", "constraints": "base_range", "steps": 60,
         "label": "unmodified_primary_configuration_candidate_not_physical_ground_truth", "wall_seconds": normal_wall_seconds, "output_mib": 512},
        {"case_id": "normal_off", "observe": "off", "constraints": "base_range", "steps": 60,
         "label": "same_configuration_observation_control", "wall_seconds": normal_wall_seconds, "output_mib": 512},
        {"case_id": "injected_all_fixed", "observe": "on", "constraints": "global_after_all", "steps": 2,
         "label": "deliberately_wrong_native_DBC_all_components_fixed", "wall_seconds": 30, "output_mib": 64},
        {"case_id": "injected_base_unfixed", "observe": "on", "constraints": "none", "steps": 2,
         "label": "deliberately_wrong_native_DBC_base_not_fixed", "wall_seconds": 30, "output_mib": 64}]
    if case_set == "controls":
        cases = cases[:2]
    parent = None
    if parent_plan_path is not None:
        parent_path = unredirected(parent_plan_path)
        previous = load(parent_path)
        if (previous.get("schema") != "msc-contact-calibration-v1" or
                digest(previous["config"]) != digest(config) or
                previous["input_sha256"][previous["binary"]] != file_digest(binaries[0])):
            raise ValueError("continuation must retain the same configuration and native binary")
        executions = {}
        for case in previous["cases"]:
            path = parent_path.parent/case["case_id"]/"execution.json"
            if not path.is_file() or load(path)["plan_digest"] != digest(previous):
                raise ValueError("parent plan has unfinished or mismatched executions")
            executions[str(path)] = file_digest(path)
        parent = {"plan_path": str(parent_path), "plan_sha256": file_digest(parent_path),
                  "plan_digest": digest(previous), "execution_records_sha256": executions,
                  "restart_mode": "from_initial_state_not_checkpoint", "earlier_attempts_remain_in_history": True}
    plan = {"schema": "msc-contact-calibration-v1", "created_at": now(),
            "scope": "development contact-window observation validation, not formal scientific acceptance",
            "repository": str(repository), "build_directory": str(build),
            "binary": str(binaries[0]), "config": config, "config_digest": digest(config),
            "input_sha256": {str(p): file_digest(p) for p in inputs}, "cases": cases,
            "budgets": {"max_solver_executions": len(cases), "allocated_wall_seconds": sum(c["wall_seconds"] for c in cases),
                        "allocated_output_mib": sum(c["output_mib"] for c in cases), "memory_mib_per_case": 8192, "threads_per_case": 1},
            "analysis": {"contact_metric": "ipc_final_constraint_count", "positive_threshold": 0,
                         "target_pair": ["shell:5", "volume:0"],
                         "contact_interpretation": "completed substep final Newton constraint witness; not force or continuous nonpenetration",
                         "acceleration_hard_threshold": None, "edge_strain_hard_threshold": None,
                         "replay_interventions": ["remove_middle_frame", "change_connectivity", "single_vertex_1m_jump"],
                         "inference_limits": "one deterministic configuration; no independent physical labels or general false-positive-rate estimate"},
            "formal_msc_accepted": False, "automatic_retries": False,
            "disk_limit_semantics": "per-file hard RLIMIT_FSIZE and total-directory sampled stop; overshoot recorded"}
    if parent is not None:
        plan["continuation"] = parent
    immutable_json(root/"plan.json", plan)
    return plan


def validate_plan(plan):
    if plan.get("schema") != "msc-contact-calibration-v1" or plan.get("formal_msc_accepted") is not False:
        raise ValueError("development-only plan required")
    cases, budget = plan["cases"], plan["budgets"]
    ids = [c["case_id"] for c in cases]
    if len(ids) != len(set(ids)) or any(Path(i).name != i or i in ("", ".", "..") for i in ids):
        raise ValueError("unique confined case IDs required")
    for c in cases:
        for key in ("steps", "wall_seconds", "output_mib"):
            if type(c[key]) is not int or c[key] <= 0:
                raise ValueError("positive integer case budgets required")
        if c["steps"] > 140 or c["observe"] not in ("on", "off") or c["constraints"] not in ("base_range", "global_after_all", "none"):
            raise ValueError("invalid bounded case")
    if (len(cases) > budget["max_solver_executions"] or
            sum(c["wall_seconds"] for c in cases) > budget["allocated_wall_seconds"] or
            sum(c["output_mib"] for c in cases) > budget["allocated_output_mib"] or
            type(budget["memory_mib_per_case"]) is not int or budget["memory_mib_per_case"] <= 0 or
            budget["threads_per_case"] != 1):
        raise ValueError("case allocations exceed shared budget")
    if digest(plan["config"]) != plan["config_digest"]:
        raise ValueError("configuration digest mismatch")
    required = [plan["binary"], str(ROOT/"tools/run_cipc_observation_probe.py"), str(ROOT/"clothbenchagent/native_cipc.py")]
    required += list(plan["config"]["assets"].values())
    if any(str(Path(p).resolve()) not in plan["input_sha256"] for p in required):
        raise ValueError("unpinned binary/driver/asset")
    for p, expected in plan["input_sha256"].items():
        if file_digest(p) != expected:
            raise ValueError("planned input changed: " + p)
    if "continuation" in plan:
        previous = plan["continuation"]
        if (previous["restart_mode"] != "from_initial_state_not_checkpoint" or
                previous["earlier_attempts_remain_in_history"] is not True or
                file_digest(previous["plan_path"]) != previous["plan_sha256"]):
            raise ValueError("continuation history changed")
        for p, expected in previous["execution_records_sha256"].items():
            if file_digest(p) != expected:
                raise ValueError("earlier execution record changed")


def directory_bytes(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def supervise(argv, output, env, wall_seconds, memory_mib, output_mib):
    """Record failure, timeout and disk stops; no hidden restart or cleanup."""
    def limits():
        resource.setrlimit(resource.RLIMIT_AS, (memory_mib*1024**2, memory_mib*1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (wall_seconds, wall_seconds))
        resource.setrlimit(resource.RLIMIT_FSIZE, (output_mib*1024**2, output_mib*1024**2))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    started, process, reason, error = time.monotonic(), None, None, None
    try:
        with (output/"stdout.txt").open("xb") as out, (output/"stderr.txt").open("xb") as err:
            process = subprocess.Popen(argv, cwd=str(output), env=env, stdout=out, stderr=err,
                                       start_new_session=True, preexec_fn=limits)
            while process.poll() is None:
                if time.monotonic()-started >= wall_seconds:
                    reason = "wall_budget_exhausted"
                    break
                if directory_bytes(output) > output_mib*1024**2:
                    reason = "output_budget_exhausted"
                    break
                try:
                    process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    pass
    except (Exception, KeyboardInterrupt) as exc:
        reason, error = "supervisor_exception", type(exc).__name__ + ": " + str(exc)
    finally:
        if process is not None:
            # Native child does not daemonize. Kill remaining members as well
            # so an interrupted case cannot keep consuming its allocation.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    size = directory_bytes(output)
    if reason is None:
        reason = "output_budget_exhausted" if size > output_mib*1024**2 else "completed" if process.returncode == 0 else "child_failed"
    return {"returncode": None if process is None else process.returncode,
            "timed_out": reason == "wall_budget_exhausted", "termination_reason": reason,
            "supervisor_error": error, "seconds": time.monotonic()-started,
            "output_bytes_before_execution_record": size,
            "output_budget_overshoot_bytes": max(0, size-output_mib*1024**2)}


def run_case(root, case_id):
    root = unredirected(root)
    plan = load(root/"plan.json")
    validate_plan(plan)
    matches = [c for c in plan["cases"] if c["case_id"] == case_id]
    if len(matches) != 1:
        raise ValueError("case not allocated in plan")
    case = matches[0]
    output = root/case_id
    output.mkdir(exist_ok=False)  # Exclusive reservation, even if launch fails.
    immutable_json(output/"config.json", plan["config"])
    immutable_json(output/"attempt.json", {"plan_digest": digest(plan), "case": case, "started_at": now(),
                   "solver_execution_allocation_consumed": True, "python": sys.executable,
                   "binary_sha256": plan["input_sha256"][plan["binary"]]})
    argv = [sys.executable, str(ROOT/"tools/run_cipc_observation_probe.py"), "--child",
            "--repository", plan["repository"], "--build-directory", plan["build_directory"],
            "--config", str(output/"config.json"), "--output", str(output),
            "--steps", str(case["steps"]), "--observe", case["observe"], "--constraints", case["constraints"]]
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    for key in ("LD_PRELOAD", "CIPC_MAX_FRAMES", "CBA_NATIVE_OBSERVATIONS"):
        env.pop(key, None)
    result = supervise(argv, output, env, case["wall_seconds"], plan["budgets"]["memory_mib_per_case"], case["output_mib"])
    changed = [p for p, h in plan["input_sha256"].items() if not Path(p).is_file() or file_digest(p) != h]
    result.update({"scope": plan["scope"], "argv": argv, "case_id": case_id, "label": case["label"],
                   "plan_digest": digest(plan), "finished_at": now(), "input_changes_during_run": changed,
                   "budgets": {"wall_seconds": case["wall_seconds"], "memory_mib": plan["budgets"]["memory_mib_per_case"],
                               "output_mib": case["output_mib"], "threads": 1},
                   "config_sha256": file_digest(output/"config.json"),
                   "binary_sha256": plan["input_sha256"][plan["binary"]],
                   "driver_sha256": plan["input_sha256"][str(ROOT/"tools/run_cipc_observation_probe.py")],
                   "artifacts": {p.relative_to(output).as_posix(): file_digest(p) for p in sorted(output.rglob("*")) if p.is_file()}})
    result["execution_succeeded"] = result["termination_reason"] == "completed" and not changed
    immutable_json(output/"execution.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    sub = parser.add_subparsers(dest="action")
    make = sub.add_parser("plan")
    for name in ("repository", "build-directory", "config"):
        make.add_argument("--"+name, required=True)
    make.add_argument("--normal-wall-seconds", type=int, default=600)
    make.add_argument("--case-set", choices=("all", "controls"), default="all")
    make.add_argument("--parent-plan")
    run = sub.add_parser("run")
    run.add_argument("--case", required=True)
    args = parser.parse_args()
    if args.action == "plan":
        result = make_plan(args.root, args.repository, args.build_directory, args.config,
                           args.normal_wall_seconds, args.case_set, args.parent_plan)
        print("plan_digest=" + digest(result))
        return 0
    if args.action != "run":
        parser.error("plan or run required")
    result = run_case(args.root, args.case)
    print("{}: {} ({:.3f}s)".format(args.case, result["termination_reason"], result["seconds"]))
    return 0 if result["execution_succeeded"] else 2


if __name__ == "__main__":
    sys.exit(main())
