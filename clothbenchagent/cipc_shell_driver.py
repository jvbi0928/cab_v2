"""C-IPC pure-shell development bridge with static/partial/free boundaries.

World-space assets only. Normalized AABB selectors use the repository's native
Init_Dirichlet path; effective selection is measured afterwards, not asserted.
No volume body, prescribed animation, release, or sequence is silently added.
The explicit v3 profile supports one trailing-region release at an integer step.
v7 instead uses fixed_selector (null for whole-object modes), containing
frame={center,basis_u,basis_v,size}, regions=[{minimum:[u,v],maximum:[u,v]}],
and tolerance_m. The frame is world meters, orthonormal; u,v span 0..1.
It selects actual mesh vertices geometrically and calls native Init_Dirichlet
with single-vertex loader ranges. It does not accept preselected vertex IDs.
v8 additionally accepts nonplanar initial-world boxes and fully fixed
rigid_surface obstacles. Clothing is preassembled geometry with a 3D rest
metric; this path does not simulate sewing or initialize a paper-UV metric.
"""
import argparse
import os
from pathlib import Path
import resource
import sys
import time

from .contracts.scene_package import file_digest, immutable_json, number
from .contracts.strict_io import exact_fields, load
from .asset_formats import read_mesh


def vector(value):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("explicit 3D vector required")
    for item in value:
        number(item)


def constraint_boxes(config, obj):
    """Versioned API: v1 one box, v2 disjoint boxes; never a bounding union."""
    if obj['mode'] != 'dynamic_constraint':
        return []
    return ([obj['constraint_box']] if config['schema'] == 'cipc-world-shell-regions-v1'
            else obj['constraint_boxes'])


def selected_regions(vertices, boxes):
    """Preflight native inclusive AABBs, including collapsed component axes.

    This rejects duplicate/empty input selections, not certifies runtime DBCs.
    The observer must still measure what the native solver actually selected.
    """
    low = [min(v[k] for v in vertices) for k in range(3)]
    high = [max(v[k] for v in vertices) for k in range(3)]
    regions, used = [], set()
    for box in boxes:
        lower = [low[k]+box['minimum'][k]*(high[k]-low[k]) for k in range(3)]
        upper = [low[k]+box['maximum'][k]*(high[k]-low[k]) for k in range(3)]
        selected = {i for i,v in enumerate(vertices) if all(lower[k] <= v[k] <= upper[k] for k in range(3))}
        if not selected or selected.intersection(used):
            raise ValueError('each fixed region must select nonempty, disjoint actual mesh vertices')
        regions.append(sorted(selected)); used.update(selected)
    return regions


def validate_config(config):
    v3 = config.get('schema') == 'cipc-world-shell-regions-v3'
    exact_fields(config, {"schema", "objects", "gravity", "dt", "mu", "cloth", "ipc_thickness", "ipc_offset"} | ({'constraint_release'} if v3 else set()))
    v8 = config.get('schema') == 'cipc-world-shell-regions-v8'
    v7 = config.get('schema') == 'cipc-world-shell-regions-v7' or v8
    v5 = config.get('schema') == 'cipc-world-shell-regions-v5'
    v6 = config.get('schema') == 'cipc-world-shell-regions-v6'
    v4 = config.get('schema') == 'cipc-world-shell-regions-v4' or v5 or v6
    if config["schema"] not in tuple('cipc-world-shell-regions-v'+str(i) for i in range(1,9)) or not isinstance(config["objects"], list) or not config["objects"]:
        raise ValueError("pure shell-region profile required")
    field = 'fixed_selector' if v7 else 'constraint_box' if config['schema'].endswith('-v1') else 'constraint_boxes'
    ids = set()
    for obj in config["objects"]:
        exact_fields(obj, {"object_id", "path", "sha256", "representation", "mode", field})
        representations = ('cloth','rigid_surface','kinematic_surface') if v6 else ('cloth','rigid_surface') if v4 or v8 else ('cloth',)
        if not isinstance(obj["object_id"], str) or not obj["object_id"] or obj["object_id"] in ids or obj["representation"] not in representations:
            raise ValueError("unique cloth object identity required")
        if obj['representation']=='rigid_surface' and obj['mode'] not in (('static','prescribed') if v6 else ('static',)):
            raise ValueError('v4 rigid surfaces are fully fixed contact obstacles, not free elastic shells')
        if obj['representation']=='kinematic_surface' and obj['mode']!='prescribed':
            raise ValueError('deforming contact surface requires full prescribed native targets')
        ids.add(obj["object_id"])
        if obj["mode"] not in (("static", "free_dynamics", "dynamic_constraint","prescribed") if v6 else ("static", "free_dynamics", "dynamic_constraint")):
            raise ValueError("unsupported shell motion path")
        if obj['mode']=='prescribed' and obj['representation']=='cloth':
            raise ValueError('full prescribed contact mode cannot replace free garment/cloth dynamics')
        if obj['mode']=='dynamic_constraint' and v7:
            if v8 and 'coordinate_space' in obj[field]:
                from .surface_regions import validate_selector
            else:
                from .geometric_regions import validate_selector
            validate_selector(obj[field])
        elif obj["mode"] == "dynamic_constraint":
            boxes = constraint_boxes(config, obj)
            if not isinstance(boxes, list) or not 1 <= len(boxes) <= 64:
                raise ValueError('one to 64 explicit fixed regions required')
            for box in boxes:
                exact_fields(box, {"minimum", "maximum", "coordinate_space"})
                if box["coordinate_space"] != "native_normalized_component_bounds":
                    raise ValueError("selector coordinate space must be explicit")
                vector(box["minimum"])
                vector(box["maximum"])
                pad = 1e-12 if v5 or v6 else 0
                if any(not -pad <= a <= b <= 1+pad for a,b in zip(box["minimum"], box["maximum"])):
                    raise ValueError("invalid normalized selector bounds")
        elif obj[field] != (None if field in ('constraint_box','fixed_selector') else []):
            raise ValueError("static/free modes do not take a partial selector")
        path = Path(obj["path"])
        if not path.is_absolute() or any(p.is_symlink() for p in (path,) + tuple(path.parents)) or file_digest(path) != obj["sha256"]:
            raise ValueError("world mesh missing, changed or redirected")
        if field in ('constraint_boxes','fixed_selector') and obj['mode'] == 'dynamic_constraint':
            mesh = read_mesh(path, 'obj-tri-v1', max_bytes=8*1024**2)
            if mesh['sha256'] != obj['sha256']:
                raise ValueError('world mesh changed during selector preflight')
            if v7:
                if v8 and 'coordinate_space' in obj[field]:
                    from .surface_regions import select_vertices
                else:
                    from .geometric_regions import select_vertices
                select_vertices(mesh['vertices'],obj[field])
            else: selected_regions(mesh['vertices'], constraint_boxes(config, obj))
    vector(config["gravity"])
    if number(config["dt"]) <= 0 or number(config["mu"]) < 0 or number(config["ipc_thickness"]) <= 0 or number(config["ipc_offset"]) < 0:
        raise ValueError("invalid integration/contact parameters")
    material = config["cloth"]
    exact_fields(material, {"density", "youngs_modulus", "poisson_ratio", "thickness", "bending_multiplier", "strain_limit"})
    for key in ("density", "youngs_modulus", "thickness", "bending_multiplier", "strain_limit"):
        if number(material[key]) <= 0:
            raise ValueError("positive shell material parameter required")
    if not -1 < number(material["poisson_ratio"]) < .5 or material["strain_limit"] < 1:
        raise ValueError("invalid material domain")
    if v3:
        release = config['constraint_release']
        exact_fields(release, {'after_step', 'object_id', 'region_index'})
        obj = config['objects'][-1]
        if (type(release['after_step']) is not int or not 1 <= release['after_step'] < 60 or
                obj['mode'] != 'dynamic_constraint' or release['object_id'] != obj['object_id'] or
                type(release['region_index']) is not int or
                release['region_index'] != len(obj['constraint_boxes'])-1 or release['region_index'] < 1):
            raise ValueError('v3 release must remove the last region of the last object, retaining another region; integer step 1..59')


def release_trailing_region(sim, fem, release, completed_steps, output):
    """Audited native Pop_Back_Dirichlet removes BOTH DBC entries and motion.

    Do not enable the native floating-time DBCPopBack scheduler (still rejected
    by the observer). This hook runs after the recorded left-limit frame and
    before the next integrator call. Record both instantaneous inventories;
    never capture an extra, duplicate-time integrator frame.
    """
    from .contracts.scene_package import digest
    def snapshot():
        return fem.DiscreteShell.CBA_Runtime_Snapshot(sim.X, sim.nodeAttr, sim.DBC, sim.DBCMotion,
            sim.Elem, sim.tet, sim.elasticity, sim.tetElasticity, sim.bodyForce)
    before = snapshot()
    motions, constraints = before['constraint_motions'], before['constraints']
    if (completed_steps != release['after_step'] or not motions or
            motions[-1][0] < 1 or motions[-1][1] != len(constraints) or
            any(any(v != 0 for v in m[2:]) for m in motions)):
        raise ValueError('native release requires a nonempty trailing stationary group and a retained support')
    start = motions[-1][0]
    if not 0 < start < len(constraints):
        raise ValueError('native release group is empty or removes every support')
    fem.Pop_Back_Dirichlet(sim.DBCMotion, sim.DBC)
    after = snapshot()
    if (after['constraints'] != constraints[:start] or after['constraint_motions'] != motions[:-1] or
            any(after[k] != value for k,value in before.items() if k not in ('constraints','constraint_motions'))):
        raise ValueError('native release changed more than the declared trailing constraint group')
    event = {'schema_version':'cipc-constraint-release-v1', 'run_id':os.environ['CBA_RUN_ID'],
        'after_step':completed_steps, 'time_s':sim.t, 'requested':release,
        'api':'FEM.Pop_Back_Dirichlet', 'timing':'after recorded frame, before next integrator step',
        'before':{'constraints':constraints,'constraint_motions':motions},
        'after':{'constraints':after['constraints'],'constraint_motions':after['constraint_motions']},
        'unchanged_nodes_sha256':digest(before['nodes']),
        'removed_vertex_ids':[int(r[1]) for r in constraints[start:]]}
    immutable_json(Path(output)/'constraint_release.json', event)
    return event


def run(config, repository, build, output, steps, development_motion=None, development_newton_tolerance=None,
        development_unprojected_rayleigh=False, development_output_bytes=256*1024**2,
        development_target_schedule=None,development_body_sequence=None,owner_output_limit_bytes=None,effective_port=None,
        owner_formal_steps=None):
    validate_config(config)
    if config['schema'] in ('cipc-world-shell-regions-v7','cipc-world-shell-regions-v8') and any((development_motion,development_target_schedule,development_body_sequence)):
        raise ValueError('geometric fixed-selector profile has no moving/releasing constraint path')
    studying = os.environ.get('CBA_STAGE') == 'material_study'
    if owner_formal_steps is not None and (studying or type(owner_formal_steps) is not int or not 5<=owner_formal_steps<=400):
        raise ValueError('explicit bounded owner formal-step grant required')
    if owner_output_limit_bytes is not None:
        if (studying or development_output_bytes != 256*1024**2 or type(owner_output_limit_bytes) is not int or
                owner_output_limit_bytes not in (256*1024**2,512*1024**2,1024**3,2*1024**3,4*1024**3)):
            raise ValueError('owner CLI output ceiling must use the registered bounded profile, without study overrides')
        development_output_bytes = owner_output_limit_bytes
    elif (type(development_output_bytes) is not int or not 1 <= development_output_bytes <= 2*1024**3 or
            (not studying and development_output_bytes != 256*1024**2)):
        raise ValueError('explicit bounded output cap; expanded budgets require a separate development study')
    if type(development_unprojected_rayleigh) is not bool or (development_unprojected_rayleigh and not studying):
        raise ValueError('explicit alternate damping control is only available in a separate native study')
    release = config.get('constraint_release')
    prescribed=any(o['mode']=='prescribed' for o in config['objects'])
    if prescribed != (development_body_sequence is not None):
        raise ValueError('prescribed surfaces require their explicit native body-sequence driver')
    if development_body_sequence is not None:
        if not studying or release or development_motion is not None or development_target_schedule is not None:
            raise ValueError('full body targets require a separate development study and one motion owner')
        exact_fields(development_body_sequence,{'path','sha256','extension'})
    if development_target_schedule is not None:
        if not studying or release or development_motion is not None:
            raise ValueError('absolute partial-clamp targets require a separate development profile and a single motion owner')
        from .cipc_target_motion import validate_schedule
        validate_schedule(development_target_schedule,config['objects'],steps)
    unprojected_rayleigh = bool(release) or development_unprojected_rayleigh
    if release and development_motion is not None:
        raise ValueError('release and prescribed support motion are separate audited profiles')
    step_limit=400 if studying else (owner_formal_steps if owner_formal_steps is not None else 60)
    if not os.environ.get("CBA_RUN_ID") or type(steps) is not int or not 0 <= steps <= step_limit:
        raise ValueError("owner identity and bounded development step count required")
    if development_newton_tolerance is not None and (not studying or not 0 < number(development_newton_tolerance) <= 1e-3):
        raise ValueError('tighter Newton tolerance is only available in a separate material study')
    if development_motion is not None:
        if not studying or len(config['objects']) != 1:
            raise ValueError('support motion is only available in a separate material-study task')
        exact_fields(development_motion, {'velocities', 'steps'})
        if type(development_motion['steps']) is not int or not 0 < development_motion['steps'] <= steps:
            raise ValueError('bounded study support motion required')
        if len(development_motion['velocities']) != len(constraint_boxes(config, config['objects'][0])):
            raise ValueError('one explicit velocity per support region required')
        for v in development_motion['velocities']:
            vector(v)
    output, repository, build = Path(output), Path(repository), Path(build)
    if os.environ.get("LD_PRELOAD"):
        raise ValueError("unexpected LD_PRELOAD")
    for key in ("CBA_NATIVE_OBSERVATIONS", "CIPC_MAX_FRAMES"):
        os.environ.pop(key, None)
    os.environ["CIPC_OUTPUT_FOLDER"] = str(output / "native")
    sys.path.insert(0, str(build))
    import JGSL
    if Path(JGSL.__file__).resolve().parent != build.resolve():
        raise ValueError("incorrect C-IPC binary")
    sys.path.insert(0, str(repository / "Python"))
    import Drivers
    from JGSL import FEM, Vector3d, Vector2d, Vector4i, Set_Parameter
    from .native_cipc import CIPCRecorder
    port_record=None
    if effective_port is not None:
        from .cipc_effective_port import PORT_ID,verify
        if any((development_motion,development_target_schedule,development_body_sequence,release,unprojected_rayleigh)):
            raise ValueError('effective observation port only covers the reviewed gravity-only implicit-shell bridge')
        port_record=verify(repository,build,effective_port)
    sim = Drivers.FEMDiscreteShellBase("double", 3)
    if development_newton_tolerance is not None:
        sim.PNTol = development_newton_tolerance
    vec = lambda v: Vector3d(*v)
    zero, up = vec([0,0,0]), vec([0,1,0])
    Set_Parameter("Dirichlet_ring", 0.)
    Set_Parameter("CBA.observe", True)
    if unprojected_rayleigh and (not hasattr(FEM.DiscreteShell, 'CBA_Unprojected_Rayleigh_K0_Available') or
            not FEM.DiscreteShell.CBA_Unprojected_Rayleigh_K0_Available()):
        raise ValueError('timed release requires the isolated unprojected Rayleigh K0 build; legacy cache retains a spurious support dashpot')
    Set_Parameter('CBA.unprojected_rayleigh_K0', unprojected_rayleigh)
    sim.cba_recorder = CIPCRecorder(output / "observations", FEM.DiscreteShell, "bbox_center", "m",port_record)
    loaded = []
    for obj in config["objects"]:
        counter = sim.add_shell_3D(obj["path"], zero, zero, up, 0)
        sim.cba_recorder.register(obj["object_id"], counter, obj["path"], obj['representation'])
        if obj["mode"] in ("static","prescribed"):
            sim.set_DBC_with_range(vec([-.1]*3), vec([1.1]*3), zero, zero, up, 0, counter)
        elif obj["mode"] == "dynamic_constraint":
            if config['schema'] in ('cipc-world-shell-regions-v7','cipc-world-shell-regions-v8'):
                if config['schema'].endswith('-v8') and 'coordinate_space' in obj['fixed_selector']:
                    from .surface_regions import select_vertices
                else:
                    from .geometric_regions import select_vertices
                mesh=read_mesh(Path(obj['path']),'obj-tri-v1',max_bytes=8*1024**2)
                if mesh['sha256']!=obj['sha256']: raise ValueError('selector mesh changed during native loading')
                selected=select_vertices(mesh['vertices'],obj['fixed_selector'])
                start,_,end,_=list(counter)
                if end-start!=len(mesh['vertices']): raise ValueError('native loader membership differs from selected mesh')
                for i in selected:
                    # BOUNDARY_CONDITION.h consumes [range[0],range[2]); the
                    # other entries are element counters, unused by this call.
                    sim.set_DBC_with_range(vec([0,0,0]),vec([1,1,1]),zero,zero,up,0,Vector4i(start+i,0,start+i+1,0))
            else:
                for region, box in enumerate(constraint_boxes(config, obj)):
                    velocity = vec(development_motion['velocities'][region]) if development_motion else zero
                    sim.set_DBC_with_range(vec(box["minimum"]), vec(box["maximum"]), velocity, zero, up, 0, counter)
        loaded.append({"object_id": obj["object_id"], "range": list(counter), "asset": obj["path"],
                       "sha256": file_digest(obj["path"]), "loader_transform": "identity_world_meters"})
    sim.gravity = vec(config["gravity"])
    sim.dt = sim.frame_dt = config["dt"]
    sim.frame_num, sim.withCollision, sim.mu = steps, True, config["mu"]
    material = config["cloth"]
    sim.initialize(material["density"], material["youngs_modulus"], material["poisson_ratio"], material["thickness"], 0)
    sim.bendingStiffMult = material["bending_multiplier"]
    sim.kappa_s, sim.s = Vector2d(1e3, 0), Vector2d(material["strain_limit"], 0)
    sim.initialize_OIPC(config["ipc_thickness"], config["ipc_offset"])
    immutable_json(output / "loaded_components.json", loaded)
    started = time.monotonic()
    targets = None
    if development_body_sequence is not None:
        from .cipc_body_targets import FullSurfaceTargets
        targets=FullSurfaceTargets(sim,FEM.DiscreteShell,config,development_body_sequence['path'],
            development_body_sequence['sha256'],development_body_sequence['extension'],steps,output/'body_targets')
    sim.write(0)
    if development_target_schedule is not None:
        from .cipc_target_motion import PartialClampTargets
        targets = PartialClampTargets(sim,FEM,vec,config,development_target_schedule,steps,output)
    for i in range(steps):
        if targets is not None:
            targets.apply(i+1)
        if release and i == release['after_step']:
            release_trailing_region(sim, FEM, release, i, output)
        if development_motion and i == development_motion['steps']:
            sim.MDBC_tmax = -1  # stop on an integer step, avoiding float endpoint drift
        sim.advance_one_time_step(config["dt"])
        sim.write(i+1)
        if sum(p.stat().st_size for p in output.rglob("*") if p.is_file()) > development_output_bytes:
            raise RuntimeError("development output limit exceeded")
        if JGSL.Get_Parameter("Terminate", False):
            raise RuntimeError("native solver requested termination")
    immutable_json(output / "child_result.json", {"run_id": os.environ["CBA_RUN_ID"], "stage": os.environ["CBA_STAGE"],
        "actual_time": sim.t, "completed_steps": steps, "newton_iterations": sim.PNIterCount,
        "simulation_seconds_including_observation_and_export": time.monotonic()-started,
        "binary": JGSL.__file__, "binary_sha256": file_digest(JGSL.__file__),
        "development_motion": development_motion,
        "development_target_schedule": development_target_schedule,
        "development_body_sequence": development_body_sequence,
        "constraint_release": release,
        "unprojected_rayleigh_k0": unprojected_rayleigh,
        "output_limit_bytes": development_output_bytes,
        "owner_formal_step_grant": owner_formal_steps,
        "newton_tolerance": sim.PNTol,
        "scope": "pure shell-region development pilot; not a high-resolution benchmark"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("config", "repository", "build-directory"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument('--formal-steps', type=int, choices=range(5, 401), default=30,
                        help='Owner-frozen formal horizon; legacy default remains 30')
    parser.add_argument('--probe-steps',type=int,default=5)
    parser.add_argument('--output-limit-mib', type=int, choices=(256, 512, 1024, 2048, 4096), default=256,
                        help='Owner resource ceiling, not a candidate physics parameter')
    parser.add_argument('--effective-port',choices=('cipc-ie-gravity-only-v1','cipc-ie-fresh-shell-state-v1'),default=None)
    args = parser.parse_args()
    if not 1 <= args.probe_steps <= args.formal_steps:
        raise ValueError('bounded owner-supplied probe horizon required')
    managed_port=os.environ.get('CBA_EFFECTIVE_PORT')
    if managed_port is not None:
        if managed_port!='cipc-ie-fresh-shell-state-v1' or args.effective_port not in (None,managed_port):
            raise ValueError('registered observer and explicit CLI effective port disagree')
        args.effective_port=managed_port
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[name] = "1"
    resource.setrlimit(resource.RLIMIT_AS, (8*1024**3, 8*1024**3))
    output_bytes = args.output_limit_mib*1024**2
    resource.setrlimit(resource.RLIMIT_FSIZE, (output_bytes, output_bytes))
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    run(load(args.config), args.repository, args.build_directory, os.environ["CBA_OUTPUT_DIR"],
        {"loaded": 0, "probe": args.probe_steps, "formal": args.formal_steps}[os.environ["CBA_STAGE"]],
        owner_output_limit_bytes=output_bytes,effective_port=args.effective_port,owner_formal_steps=args.formal_steps)


if __name__ == "__main__":
    main()
