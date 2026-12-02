"""Bounded real C-IPC observation probes, never formal MSC acceptance.

The child uses actual native loader return ranges, material storage, DBCs,
integration steps and contact stencils. Off/on runs use the same binary and
configuration; final snapshots and native outputs permit independent replay.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load


def child(args):
    config, output = load(args.config), Path(args.output).resolve()
    repo, build = Path(args.repository).resolve(), Path(args.build_directory).resolve()
    os.environ["CIPC_OUTPUT_FOLDER"] = str(output/"native")
    os.environ["CBA_RUN_ID"] = output.name
    sys.path.insert(0, str(build))
    import JGSL
    if Path(JGSL.__file__).resolve().parent != build:
        raise ValueError("wrong native binary imported")
    sys.path.insert(0, str(repo/"Python"))
    import Drivers
    from clothbenchagent.native_cipc import CIPCRecorder
    from JGSL import FEM, MeshIO, Vector2d, Vector3d, Set_Parameter
    backend = FEM.DiscreteShell
    sim = Drivers.FEMDiscreteShellBase("double", 3)
    vec = lambda values: Vector3d(*values)
    zero, up = vec([0, 0, 0]), vec([0, 1, 0])
    Set_Parameter("Dirichlet_ring", 0.0)
    Set_Parameter("CBA.observe", args.observe == "on")
    backend.CBA_Reset_Observation()
    if args.observe == "on":
        sim.cba_recorder = CIPCRecorder(output/"observations", backend, "bbox_center", "m")
    components = []
    def register(oid, counter, asset, representation):
        components.append({"object_id": oid, "range": list(counter), "asset_sha256": file_digest(asset), "representation": representation})
        if sim.cba_recorder:
            sim.cba_recorder.register(oid, counter, asset, representation)
    base = sim.add_shell_3D(config["assets"]["base"], zero, zero, up, 0)
    register("shell:0", base, config["assets"]["base"], "cloth")
    for i, angle in enumerate(config["free_layer_angles_deg"]):
        position = config.get("free_layer_translations", [[0, (j+1)*config["layer_spacing"], 0] for j in range(len(config["free_layer_angles_deg"]))])[i]
        counter = sim.add_shell_3D(config["assets"]["layer"], vec(position), zero, up, angle)
        register("shell:"+str(i+1), counter, config["assets"]["layer"], "cloth")
    sphere = sim.add_object_3D(config["assets"]["sphere"], vec(config["sphere_translate"]), zero, vec([1,0,0]), 0, vec(config["sphere_scale"]))
    register("volume:0", sphere, config["assets"]["sphere"], "deformable")
    # This deliberately occurs AFTER all loading: range identity, not insertion
    # timing or a source-text keyword, must establish what is actually fixed.
    if args.constraints == "base_range":
        sim.set_DBC_with_range(vec([-.1,-.1,-.1]), vec([1.1,1.1,1.1]), zero, zero, up, 0, base)
    elif args.constraints == "global_after_all":
        sim.set_DBC(vec([-.1,-.1,-.1]), vec([1.1,1.1,1.1]), zero, zero, up, 0)
    sim.gravity = vec(config["gravity"])
    sim.dt, sim.frame_dt, sim.frame_num = config["dt"], config["frame_dt"], args.steps
    sim.withCollision, sim.mu = True, config["mu"]
    cloth, sphere_material = config["cloth"], config["sphere_material"]
    sim.initialize(cloth["density"], cloth["youngs_modulus"], cloth["poisson_ratio"], cloth["thickness"], 0)
    sim.bendingStiffMult = cloth["bending_multiplier"]
    sim.kappa_s, sim.s = Vector2d(1e3, 0), Vector2d(cloth["strain_limit"], 0)
    sim.initialize_added_objects(vec(config["sphere_initial_velocity"]), sphere_material["density"], sphere_material["youngs_modulus"], sphere_material["poisson_ratio"])
    sim.initialize_OIPC(config["ipc_thickness"], config["ipc_offset"])
    immutable_json(output/"loaded_components.json", components)
    started = time.perf_counter()
    sim.write(0)
    step_times = []
    for frame in range(args.steps):
        before = time.perf_counter()
        sim.advance_one_time_step(config["dt"])
        step_times.append(time.perf_counter()-before)
        sim.write(frame+1)
        if JGSL.Get_Parameter("Terminate", False):
            break
    simulation_seconds = time.perf_counter()-started
    # Off-mode only reads once AFTER integration. No observation capture was
    # enabled during its steps; this final read cannot alter prior trajectories.
    Set_Parameter("CBA.observe", True)
    final = backend.CBA_Runtime_Snapshot(sim.X, sim.nodeAttr, sim.DBC, sim.DBCMotion, sim.Elem, sim.tet,
                                         sim.elasticity, sim.tetElasticity, sim.bodyForce)
    immutable_json(output/"final_snapshot.json", final)
    MeshIO.Write_TetMesh_Vtk(sim.X, sim.tet, str(output/"native"/"all_nodes_final.vtk"))
    immutable_json(output/"child_result.json", {"scope": config["purpose"], "actual_time": sim.t,
        "observe": args.observe, "constraints": args.constraints, "requested_steps": args.steps,
        "termination_flag": JGSL.Get_Parameter("Terminate", False), "step_seconds": step_times,
        "simulation_seconds_including_observation_and_export": simulation_seconds,
        "total_newton_iterations": sim.PNIterCount, "binary": JGSL.__file__, "binary_sha256": file_digest(JGSL.__file__)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("repository", "build-directory", "config", "output"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument("--steps", type=int, required=True)
    parser.add_argument("--observe", choices=("on", "off"), required=True)
    parser.add_argument("--constraints", choices=("base_range", "global_after_all", "none"), default="base_range")
    parser.add_argument("--timeout-seconds", type=int, default=120)
    parser.add_argument("--memory-mib", type=int, default=8192)
    parser.add_argument("--child", action="store_true")
    args = parser.parse_args()
    if args.child:
        child(args)
        return 0
    if not 0 <= args.steps <= 10 or args.timeout_seconds <= 0 or args.memory_mib <= 0:
        raise ValueError("bounded development-only 0..10 steps and positive budgets required")
    output = Path(args.output).absolute()
    if any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError("redirected output")
    output.mkdir(parents=True, exist_ok=False)
    config = load(args.config)
    immutable_json(output/"config.json", config)
    argv = [sys.executable, str(Path(__file__).resolve()), "--child", "--repository", str(Path(args.repository).resolve()),
            "--build-directory", str(Path(args.build_directory).resolve()), "--config", str(output/"config.json"),
            "--output", str(output), "--steps", str(args.steps), "--observe", args.observe, "--constraints", args.constraints]
    def limits():
        resource.setrlimit(resource.RLIMIT_AS, (args.memory_mib*1024**2, args.memory_mib*1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (args.timeout_seconds, args.timeout_seconds))
        resource.setrlimit(resource.RLIMIT_FSIZE, (256*1024**2, 256*1024**2))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    for key in ("LD_PRELOAD", "CIPC_MAX_FRAMES", "CBA_NATIVE_OBSERVATIONS"):
        env.pop(key, None)
    started = time.monotonic()
    with (output/"stdout.txt").open("xb") as out, (output/"stderr.txt").open("xb") as err:
        process = subprocess.Popen(argv, cwd=str(output), env=env, stdout=out, stderr=err, start_new_session=True, preexec_fn=limits)
        timeout = False
        try:
            process.wait(timeout=args.timeout_seconds)
        except subprocess.TimeoutExpired:
            timeout = True
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    record = {"scope": "development native observation probe, not frozen MSC acceptance", "argv": argv,
              "returncode": process.returncode, "timed_out": timeout, "seconds": time.monotonic()-started,
              "budgets": {"wall_seconds": args.timeout_seconds, "memory_mib": args.memory_mib, "threads": 1},
              "config_sha256": file_digest(output/"config.json"), "driver_sha256": file_digest(__file__),
              "artifacts": {p.relative_to(output).as_posix(): file_digest(p) for p in sorted(output.rglob("*")) if p.is_file()}}
    immutable_json(output/"execution.json", record)
    print(json.dumps({k:v for k,v in record.items() if k not in ("artifacts", "argv")}, ensure_ascii=False))
    return 0 if process.returncode == 0 and not timeout else 2


if __name__ == "__main__":
    sys.exit(main())
