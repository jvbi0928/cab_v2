"""Real C-IPC fault-injection fixture, not a new solver or observation mock.

Only native initial translation and whole-object DBC target selection differ
from cipc_scene_driver. Both are explicit, fingerprinted configuration fields.
No observer, checker, material, integrator or stopping rule is overridden.
"""
import argparse
import os
from pathlib import Path
import resource
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.cipc_scene_driver import validate_config as validate_base
from clothbenchagent.contracts.strict_io import load, exact_fields
from clothbenchagent.contracts.scene_package import immutable_json, file_digest, number


def validate_config(config):
    exact_fields(config, {"base", "translations", "fixed_object_ids"})
    validate_base(config["base"])
    ids = {o["object_id"] for o in config["base"]["objects"]}
    if set(config["translations"]) != ids:
        raise ValueError("every object needs an explicit native translation")
    for value in config["translations"].values():
        if not isinstance(value, list) or len(value) != 3 or any(abs(number(v)) > 10 for v in value):
            raise ValueError("bounded finite meter translation required")
    targets = config["fixed_object_ids"]
    if not isinstance(targets, list) or len(set(targets)) != len(targets) or not set(targets).issubset(ids):
        raise ValueError("unique existing fixed object IDs required")


def run(config, repository, build, output, steps):
    validate_config(config)
    output, repository, build = Path(output), Path(repository), Path(build)
    if not os.environ.get("CBA_RUN_ID") or not 0 <= steps <= 60 or os.environ.get("LD_PRELOAD"):
        raise ValueError("bounded owner-identified native run without preloading required")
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
    from clothbenchagent.native_cipc import CIPCRecorder
    sim = Drivers.FEMDiscreteShellBase("double", 3)
    vec = lambda value: Vector3d(*value)
    zero, up = vec([0,0,0]), vec([0,1,0])
    Set_Parameter("Dirichlet_ring", 0.0)
    Set_Parameter("CBA.observe", True)
    sim.cba_recorder = CIPCRecorder(output/"observations", FEM.DiscreteShell, "bbox_center", "m")
    base, loaded = config["base"], []
    for obj in base["objects"]:
        translation = vec(config["translations"][obj["object_id"]])
        if obj["representation"] == "cloth":
            counter = sim.add_shell_3D(obj["path"], translation, zero, up, 0)
        else:
            counter = sim.add_object_3D(obj["path"], translation, zero, up, 0, vec([1,1,1]))
        sim.cba_recorder.register(obj["object_id"], counter, obj["path"], obj["representation"])
        loaded.append((obj, counter))
    for obj, counter in loaded:
        if obj["object_id"] in config["fixed_object_ids"]:
            sim.set_DBC_with_range(vec([-.1]*3), vec([1.1]*3), zero, zero, up, 0, counter)
    sim.gravity = vec(base["gravity"])
    sim.dt = sim.frame_dt = base["dt"]
    sim.frame_num, sim.withCollision, sim.mu = steps, True, base["mu"]
    cloth, volume = base["cloth"], base["sphere_material"]
    sim.initialize(cloth["density"], cloth["youngs_modulus"], cloth["poisson_ratio"], cloth["thickness"], 0)
    sim.bendingStiffMult = cloth["bending_multiplier"]
    sim.kappa_s, sim.s = Vector2d(1e3,0), Vector2d(cloth["strain_limit"],0)
    sim.initialize_added_objects(vec(base["initial_velocity"]), volume["density"], volume["youngs_modulus"], volume["poisson_ratio"])
    sim.initialize_OIPC(base["ipc_thickness"], base["ipc_offset"])
    immutable_json(output/"loaded_components.json", [{"object_id":obj["object_id"], "range":list(counter),
        "asset":obj["path"], "sha256":file_digest(obj["path"]),
        "loader_transform":{"translation_m":config["translations"][obj["object_id"]], "rotation_degrees":0, "scale":[1,1,1]}}
        for obj,counter in loaded])
    started = time.monotonic()
    sim.write(0)
    for frame in range(steps):
        sim.advance_one_time_step(base["dt"])
        sim.write(frame+1)
        if sum(p.stat().st_size for p in output.rglob("*") if p.is_file()) > 512*1024**2:
            raise RuntimeError("512 MiB stage output allocation exceeded")
        if JGSL.Get_Parameter("Terminate",False):
            raise RuntimeError("native solver requested termination")
    MeshIO.Write_TetMesh_Vtk(sim.X, sim.tet, str(output/"native/all_nodes_final.vtk"))
    immutable_json(output/"child_result.json", {"run_id":os.environ["CBA_RUN_ID"], "stage":os.environ["CBA_STAGE"],
        "actual_time":sim.t, "completed_steps":steps, "newton_iterations":sim.PNIterCount,
        "simulation_seconds_including_observation_and_export":time.monotonic()-started,
        "binary":JGSL.__file__, "binary_sha256":file_digest(JGSL.__file__),
        "scope":"planted native mapping fault; not independent model evaluation"})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("config","repository","build-directory"):
        p.add_argument("--"+key, required=True)
    a = p.parse_args()
    for name in ("OMP_NUM_THREADS","MKL_NUM_THREADS","OPENBLAS_NUM_THREADS"):
        os.environ[name] = "1"
    resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    run(load(a.config),a.repository,a.build_directory,os.environ["CBA_OUTPUT_DIR"],
        {"loaded":0,"probe":5,"formal":60}[os.environ["CBA_STAGE"]])


if __name__ == "__main__": main()
