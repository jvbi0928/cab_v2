#!/usr/bin/env python3
"""Two-frame development geometry probe, NOT MSC or a matched solver benchmark.

Uses unchanged native simulateoffline/generate commands. Does not modify source,
claim native DOFs/contact forces, or deserialize .bin outside the native tool.
"""
import argparse
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.asset_formats import read_mesh, inspect_mesh
from clothbenchagent.contracts.scene_package import immutable_json, file_digest


def run(argv, cwd, output, timeout):
    output.mkdir()
    started = time.monotonic()
    environment = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    def limits():
        resource.setrlimit(resource.RLIMIT_AS, (8*1024**3, 8*1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE, (128*1024**2, 128*1024**2))
    with (output/"stdout.txt").open("wb") as stdout, (output/"stderr.txt").open("wb") as stderr:
        process = subprocess.Popen(argv, cwd=str(cwd), env=environment, stdout=stdout, stderr=stderr,
                                   start_new_session=True, preexec_fn=limits)
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    return {"argv":argv, "returncode":process.returncode, "timed_out":timed_out, "wall_seconds":time.monotonic()-started}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    repo, output = Path(args.repository).resolve(), Path(args.output).absolute()
    if any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError("redirected probe output")
    output.mkdir(parents=True, exist_ok=False)
    config = {"frame_time":.04, "frame_steps":8, "end_time":.08,
              "cloths":[{"mesh":"meshes/square4.obj", "transform":{"translate":[-.5,-.5,.55]},
                         "materials":[{"data":"materials/gray-interlock.json", "thicken":2}],
                         "remeshing":{"refine_angle":.3, "refine_compression":.005, "refine_velocity":.5,
                                      "size":[.01,.2], "aspect_min":.2}}],
              "obstacles":[{"mesh":"meshes/square.obj", "transform":{"translate":[-1,-1,0], "scale":3}}],
              "gravity":[0,0,-9.8], "disable":["popfilter"],
              "magic":{"repulsion_thickness":.005,"collision_stiffness":1000000}}
    immutable_json(output/"probe_config.json", config)
    dependencies = ["bin/arcsim", "meshes/square4.obj", "meshes/square.obj", "materials/gray-interlock.json", "conf/cloth_on_plane.json",
                    "src/main.cpp", "src/conf.cpp", "src/runphysics.cpp", "src/displayreplay.cpp", "src/io.cpp", "LICENSE"]
    hashes = {name:file_digest(repo/name) for name in dependencies}
    report = {"scope":"development-only two-frame cloth-on-plane geometry probe; not MSC, not a shared-task ranking",
              "baseline_source":"conf/cloth_on_plane.json", "development_change":"declared separate 0.08-second probe window instead of the source demo's 4 seconds",
              "dependency_hashes":hashes, "solver_executions":0, "native_postprocess_calls":0,
              "thread_environment":{"OMP_NUM_THREADS":"1", "OPENBLAS_NUM_THREADS":"1"},
              "budgets":{"per_process_timeout_seconds":30, "memory_bytes":8*1024**3, "per_file_bytes":128*1024**2},
              "license_scope":"local noncommercial research; retain repository LICENSE and required scholarly acknowledgments",
              "capabilities":{"world_geometry":"not_run", "effective_dofs":"observation_gap", "native_pair_contact":"observation_gap",
                              "free_volume_sphere":"not_in_this_task"}, "status":"PREPARED"}
    if args.execute:
        native_output = output/"native"
        # This local native build's ensure_existing_directory returns without
        # creating anything. The harness owns and creates the exact output dir.
        native_output.mkdir()
        # copy_file is also a no-op in this local source. Preserve the exact
        # harness input for the native replay tool, without labeling it runtime telemetry.
        immutable_json(native_output/"conf.json", config)
        report["configuration_copy_origin"] = "harness input copy, not runtime-effective settings evidence"
        command = [str(repo/"bin/arcsim"), "simulateoffline", str(output/"probe_config.json"), str(native_output)]
        report["simulation"] = run(command, repo, output/"simulation_process", 30)
        report["solver_executions"] = 1
        report["status"] = "EXECUTION_FAILED"
        if report["simulation"]["returncode"] == 0:
            report["postprocess"] = run([str(repo/"bin/arcsim"), "generate", str(native_output)], repo, output/"postprocess", 30)
            report["native_postprocess_calls"] = 1
            if report["postprocess"]["returncode"] == 0:
                frames = []
                for frame in range(3):
                    path = native_output/("{:05d}_00.obj".format(frame))
                    mesh = read_mesh(path, "arcsim-obj-geometry-v1")
                    stats = inspect_mesh(mesh, "shell")
                    stats.pop("surface_faces")
                    frames.append({"frame":frame, "time":frame*config["frame_time"], "time_basis":"source-audited frame_time mapping; no independent native clock telemetry",
                                   "path":path.relative_to(output).as_posix(), "sha256":file_digest(path), "geometry":stats,
                                   "uninterpreted_native_fields":mesh["uninterpreted_native_fields"]})
                report.update(status="GEOMETRY_PROBE_COMPLETED", frames=frames)
                report["capabilities"]["world_geometry"] = "verified_actual_native_export"
        report["dependencies_unchanged"] = hashes == {name:file_digest(repo/name) for name in dependencies}
        if not report["dependencies_unchanged"]:
            report["status"] = "DEPENDENCY_CHANGED"
    immutable_json(output/"probe_report.json", report)
    print(report["status"])
    return 0 if report["status"] in ("PREPARED", "GEOMETRY_PROBE_COMPLETED") else 2


if __name__ == "__main__":
    sys.exit(main())
