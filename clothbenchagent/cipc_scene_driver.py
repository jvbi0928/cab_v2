"""C-IPC world-asset bridge for owner-scheduled scene sessions.

No canonical asset paths or scene placement defaults. Produced geometry is
already in world meters; every loader transform is therefore identity.
This module generates observations, never acceptance decisions.
"""
import argparse
import os
from pathlib import Path
import resource
import sys
import time

from .contracts.strict_io import load, exact_fields
from .contracts.scene_package import file_digest, immutable_json, number


def validate_config(config):
    exact_fields(config, {"schema", "objects", "gravity", "dt", "mu", "cloth", "sphere_material",
                          "initial_velocity", "ipc_thickness", "ipc_offset"})
    if config["schema"] != "cipc-world-assets-v1" or not config["objects"]:
        raise ValueError("explicit world-asset profile required")
    ids = set()
    for obj in config["objects"]:
        exact_fields(obj, {"object_id", "path", "sha256", "representation", "mode"})
        if obj["object_id"] in ids or obj["representation"] not in ("cloth", "deformable") or obj["mode"] not in ("static", "free_dynamics"):
            raise ValueError("unique IDs and audited cloth/volume static/free modes required")
        ids.add(obj["object_id"])
        path = Path(obj["path"])
        if not path.is_absolute() or path.is_symlink() or file_digest(path) != obj["sha256"]:
            raise ValueError("generated world asset missing/redirected/changed")
    if not any(o["representation"] == "deformable" for o in config["objects"]):
        raise ValueError("this audited initialization profile requires a volume body")
    for key in ("gravity", "initial_velocity"):
        if len(config[key]) != 3:
            raise ValueError("explicit 3D vector required")
        for value in config[key]:
            number(value)
    if number(config["dt"]) <= 0 or number(config["mu"]) < 0:
        raise ValueError("invalid integration/contact parameters")


def run(config, repository, build, output, steps, development_unprojected_rayleigh=False,
        development_output_bytes=512*1024**2, owner_output_limit_bytes=None):
    validate_config(config)
    output, repository, build = Path(output), Path(repository), Path(build)
    studying=os.environ.get('CBA_STAGE')=='material_study'
    if (type(development_unprojected_rayleigh) is not bool or
            type(development_output_bytes) is not int or not 1<=development_output_bytes<=4*1024**3 or
            (not studying and (development_unprojected_rayleigh or development_output_bytes!=512*1024**2))):
        raise ValueError('explicit alternate damping/output budget requires a separate owner development study')
    if owner_output_limit_bytes is not None:
        from .native_execution_limits import output_bytes
        if studying or development_output_bytes!=512*1024**2:
            raise ValueError('owner output ceiling cannot be mixed with study overrides')
        development_output_bytes=output_bytes(owner_output_limit_bytes)
    if not os.environ.get("CBA_RUN_ID") or type(steps) is not int or not 0 <= steps <= 400:
        raise ValueError("owner execution identity and bounded step allocation required")
    # No stale user-environment observer or preload can silently change this run.
    if os.environ.get("LD_PRELOAD"):
        raise ValueError("unexpected LD_PRELOAD; use the correctly linked IPC build")
    for key in ("CBA_NATIVE_OBSERVATIONS", "CIPC_MAX_FRAMES"):
        os.environ.pop(key, None)
    os.environ["CIPC_OUTPUT_FOLDER"] = str(output/"native")
    sys.path.insert(0, str(build))
    import JGSL
    if Path(JGSL.__file__).resolve().parent != build.resolve():
        raise ValueError("incorrect C-IPC binary loaded")
    sys.path.insert(0, str(repository/"Python"))
    import Drivers
    from JGSL import FEM, MeshIO, Vector3d, Vector2d, Set_Parameter
    from .native_cipc import CIPCRecorder
    backend = FEM.DiscreteShell
    sim = Drivers.FEMDiscreteShellBase("double", 3)
    vec = lambda value: Vector3d(*value)
    zero, up = vec([0, 0, 0]), vec([0, 1, 0])
    Set_Parameter("Dirichlet_ring", 0.0)
    Set_Parameter("CBA.observe", True)
    if development_unprojected_rayleigh and (not hasattr(backend,'CBA_Unprojected_Rayleigh_K0_Available') or
            not backend.CBA_Unprojected_Rayleigh_K0_Available()):
        raise ValueError('development damping control requires the isolated reviewed native build')
    Set_Parameter('CBA.unprojected_rayleigh_K0',development_unprojected_rayleigh)
    sim.cba_recorder = CIPCRecorder(output/"observations", backend, "bbox_center", "m")
    loaded = []
    for obj in config["objects"]:
        if obj["representation"] == "cloth":
            counter = sim.add_shell_3D(obj["path"], zero, zero, up, 0)
        else:
            counter = sim.add_object_3D(obj["path"], zero, zero, up, 0, vec([1, 1, 1]))
        sim.cba_recorder.register(obj["object_id"], counter, obj["path"], obj["representation"])
        loaded.append((obj, counter))
    for obj, counter in loaded:
        if obj["mode"] == "static":
            sim.set_DBC_with_range(vec([-.1]*3), vec([1.1]*3), zero, zero, up, 0, counter)
    sim.gravity = vec(config["gravity"])
    sim.dt = sim.frame_dt = config["dt"]
    sim.frame_num, sim.withCollision, sim.mu = steps, True, config["mu"]
    cloth, volume = config["cloth"], config["sphere_material"]
    sim.initialize(cloth["density"], cloth["youngs_modulus"], cloth["poisson_ratio"], cloth["thickness"], 0)
    sim.bendingStiffMult = cloth["bending_multiplier"]
    sim.kappa_s, sim.s = Vector2d(1e3, 0), Vector2d(cloth["strain_limit"], 0)
    sim.initialize_added_objects(vec(config["initial_velocity"]), volume["density"], volume["youngs_modulus"], volume["poisson_ratio"])
    sim.initialize_OIPC(config["ipc_thickness"], config["ipc_offset"])
    immutable_json(output/"loaded_components.json", [{"object_id": obj["object_id"], "range": list(counter),
        "asset": obj["path"], "sha256": file_digest(obj["path"]), "loader_transform": "identity_world_meters"} for obj,counter in loaded])
    started = time.monotonic()
    sim.write(0)
    for frame in range(steps):
        sim.advance_one_time_step(config["dt"])
        sim.write(frame+1)
        if sum(p.stat().st_size for p in output.rglob("*") if p.is_file()) > development_output_bytes:
            raise RuntimeError("explicit stage output allocation exceeded (sampled at completed steps)")
        if JGSL.Get_Parameter("Terminate", False):
            raise RuntimeError("native solver requested termination")
    MeshIO.Write_TetMesh_Vtk(sim.X, sim.tet, str(output/"native/all_nodes_final.vtk"))
    immutable_json(output/"child_result.json", {"run_id": os.environ["CBA_RUN_ID"], "stage": os.environ["CBA_STAGE"],
        "actual_time": sim.t, "completed_steps": steps, "newton_iterations": sim.PNIterCount,
        "simulation_seconds_including_observation_and_export": time.monotonic()-started,
        "binary": JGSL.__file__, "binary_sha256": file_digest(JGSL.__file__),
        "unprojected_rayleigh_k0":development_unprojected_rayleigh,
        "output_limit_bytes":development_output_bytes,
        "scope": "development closed-loop, not formal scientific acceptance"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("config", "repository", "build-directory"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument('--probe-steps',type=int,default=5)
    parser.add_argument('--formal-steps',type=int,default=60)
    parser.add_argument('--output-limit-mib',type=int,choices=(256,512,1024,2048,4096),default=512)
    args = parser.parse_args()
    # The execution owner supplies stage; candidates cannot choose a shorter run.
    if not 1 <= args.probe_steps <= args.formal_steps <= 400:
        raise ValueError('bounded owner-supplied stage horizons required')
    steps = {"loaded": 0, "probe": args.probe_steps, "formal": args.formal_steps}[os.environ["CBA_STAGE"]]
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[name] = "1"
    resource.setrlimit(resource.RLIMIT_AS, (8*1024**3, 8*1024**3))
    output_limit=args.output_limit_mib*1024**2
    resource.setrlimit(resource.RLIMIT_FSIZE, (output_limit, output_limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    run(load(args.config), args.repository, args.build_directory, os.environ["CBA_OUTPUT_DIR"], steps,
        owner_output_limit_bytes=output_limit)
