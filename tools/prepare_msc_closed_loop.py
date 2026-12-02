"""Prepare a local, explicitly development-only MSC production/build experiment.

The current interactive Codex agent authors this experiment. No unattended LLM
service, independent human label, formal MSC approval or token cost is invented.
No solver is run by this preparation/submission tool.
"""
import argparse
import copy
import datetime
import hashlib
import json
import math
import platform
import subprocess
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.asset_formats import read_mesh, inspect_mesh
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json, resolve_parameters, instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_production import SEMANTIC_FIELDS, register_production

SOURCE = "interactive_development_test_20260927"
ROLES = ["base_support", "free_layers", "loading_body"]


def clock_times():
    times = [0.]
    for _ in range(60):
        times.append(times[-1]+.02)
    return times


def objects():
    return [("base", "base_support", 0, 20, 0., 0.)] + [
        ("layer_"+str(i+1), "free_layers", i, 28, 15.*(i+1), .1*(i+1)) for i in range(5)]


def matrix(angle, height, x=0., z=0.):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [[c,0,s,x], [0,1,0,height], [-s,0,c,z], [0,0,0,1]]


def reference_cloth(n, angle, height):
    # Independent expected indexing/formula, not a read of produced geometry.
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    vertices, faces = [], []
    for j in range(n+1):
        for i in range(n+1):
            x, z = (i-n/2)/n, (j-n/2)/n
            vertices.append([c*x+s*z, height, -s*x+c*z])
    for j in range(n):
        for i in range(n):
            a = j*(n+1)+i
            faces += [[a,a+n+1,a+1], [a+1,a+n+1,a+n+2]]
    return {"vertices":vertices, "faces":faces, "tets":[]}


def physics():
    # Frozen source-derived primary material values, NOT tuned from a new run.
    return {"gravity":[0,-9.81,0], "dt":.02, "mu":.1, "initial_velocity":[0,0,0],
        "ipc_thickness":.001, "ipc_offset":0,
        "cloth":{"density":472.641509, "youngs_modulus":8210., "poisson_ratio":.243,
                 "thickness":.000318, "bending_multiplier":100., "strain_limit":1.0608},
        "sphere_material":{"density":1000., "youngs_modulus":10000., "poisson_ratio":.4}}


def reference_generated_sphere(radius, subdivisions):
    """Pre-production mathematical oracle, not a read/copy of a mesh asset.

    Explicit cell templates and flat indexing are separate from generator code.
    Both implement the declared geometry specification, not independent human
    truth or a reference physical trajectory.
    """
    from clothbenchagent.tet_sphere import validate_parameters
    validate_parameters(radius, subdivisions)
    n, width = subdivisions, subdivisions+1
    vertices, tets = [], []
    for index in range(width**3):
        coord = [2*(index//width**axis % width)/n-1 for axis in range(3)]
        point = []
        for axis in range(3):
            a, b = coord[(axis+1) % 3]**2, coord[(axis+2) % 3]**2
            point.append(radius*coord[axis]*math.sqrt((6-3*a-3*b+2*a*b)/6))
        vertices.append(point)
    corners = [0, 1, width, width+1, width**2, width**2+1, width**2+width, width**2+width+1]
    templates = ((0,1,3,7),(0,5,1,7),(0,3,2,7),(0,2,6,7),(0,4,5,7),(0,6,4,7))
    for index in range(n**3):
        base = index % n+width*(index//n % n)+width**2*(index//n**2)
        tets.extend([[base+corners[c] for c in cell] for cell in templates])
    return {"vertices":vertices,"faces":[],"tets":tets}


def prepare(root, repository, build, ball_source="approved", sphere_radius=.15, sphere_subdivisions=10, author_recipe=True):
    if ball_source not in ("approved", "generated"):
        raise ValueError("explicit approved/generated sphere source required")
    root.mkdir(parents=True, exist_ok=False)
    source_id = "interactive_all_generated_test_20260928" if ball_source == "generated" else SOURCE
    if ball_source == "generated":
        source = reference_generated_sphere(sphere_radius, sphere_subdivisions)
        scale, translate = 1., [0.,1.75,0.]
    else:
        sphere = repository/"Projects/FEM/input/sphere1K.vtk"
        source = read_mesh(sphere, "vtk-legacy-ascii-tet4-v1")
        bounds = inspect_mesh(source, "tet")["bounds"]
        scale = .3
        translate = [-scale*(bounds["min"][0]+bounds["max"][0])/2, 1.75,
                     -scale*(bounds["min"][2]+bounds["max"][2])/2]
    stats = inspect_mesh(source, "tet")
    refs = [dict(reference_cloth(n, a, y), selector={"role":role,"index":index})
            for _,role,index,n,a,y in objects()]
    sphere_ref = {"vertices":[[scale*v[k]+translate[k] for k in range(3)] for v in source["vertices"]],
                  "faces":[], "tets":source["tets"], "selector":{"role":"loading_body","index":0}}
    refs.append(sphere_ref)
    times = clock_times()
    numerical_margin = 1e-6  # predeclared world-meter float32 export allowance
    values = {"alignment_tolerance":numerical_margin, "probe_end_seconds":times[5], "formal_end_seconds":times[-1],
        "max_sample_gap":max(b-a for a,b in zip(times,times[1:])), "time_tolerance":0.,
        "layer_gap_minimum":.1-numerical_margin, "layer_gap_maximum":.1+numerical_margin,
        "base_drift_tolerance":1e-10, "motion_center_definition":"bbox_center",
        "probe_downward_minimum":.5*(.5*9.81*.1**2),
        "probe_downward_maximum":1.5*(9.81*.02**2*5*6/2),
        "contact_metric":"ipc_final_constraint_count", "contact_threshold":0,
        "contact_start_seconds":times[1], "max_contact_sample_gap":max(b-a for a,b in zip(times,times[1:]))}
    original = ROOT/"clothbenchagent/canonical_scenes/packages/multilayer_sphere_compression.draft.json"
    package = copy.deepcopy(load(original))
    package.update(package_id="msc_generated_assets_development", package_version="0.1.0", definition_status="draft",
        notes="Local engineering protocol authorized for this closed-loop test; not formal MSC scientific approval. Generated regular-grid cloth is a new asset discretization, not byte-equivalent to canonical Houdini meshes.")
    if ball_source == "generated":
        package.update(package_id="msc_all_generated_development", package_version="0.1.0",
            notes="All seven mesh assets generated from parameters with no mesh inputs. Ball radius 0.15 m by default, new structured tetrahedral discretization; not trajectory-equivalent to the prior reused ball. Local development protocol, not formal scientific approval.")
    package["sources"][source_id] = {"visibility":"construction", "description":"User requested complete local MSC workflow using configured repository; Codex freezes engineering test expectations before production. Same operator, not independent human review.",
        "original_package_sha256":file_digest(original), "geometry_tolerance_basis":"1e-6 m conservative arithmetic allowance for Blender binary32 world coordinates at <2 m; not calibrated physics tolerance",
        "probe_bounds_basis":"half analytic continuous fall to 1.5 times semi-implicit discrete fall at dt=.02 and n=5; development motion witness only",
        "contact_basis":"final converged Newton IPC constraint set; no force or continuous nonpenetration inference"}
    for key,value in values.items():
        spec = package["parameters"][key]
        spec.update(default=value, default_source_refs=[source_id], source_refs=[source_id])
        spec.pop("confirmation_needed", None)
    parameters = {k:v["default"] for k,v in package["parameters"].items()}
    package["roles"] = resolve_parameters(package["roles"], parameters)
    package["assets"], package["references"], package["asset_gaps"] = [], [], []
    package["access"]["construction_asset_ids"] = []
    package["budgets"] = {"max_repair_attempts":3, "max_solver_executions":6, "max_solver_seconds":4200,
                          "max_agent_calls":4, "max_agent_seconds":1800}
    prior_gaps = {r["requirement_id"]:r.pop("gap") for r in package["requirements"] if "gap" in r}
    def check(cid, reqs, predicate, subjects, params, evidence, phase="loaded"):
        package["checks"].append({"check_id":cid, "requirement_refs":reqs, "predicate_id":predicate, "predicate_version":"1.0",
            "subjects":subjects, "stage":package["phases"][phase]["stage"], "phase_ref":phase, "parameters":params,
            "evidence_requirements":evidence, "mandatory":True, "dependencies":[package["phases"][phase]["stage"]+"_objects_and_modes"], "source_refs":[source_id]})
    check("loaded_complete_reference_geometry", ["layer_order_spacing_rotations","fixed_base_and_support_extent","loading_body_geometry_and_initial_state"],
          "geometry.reference_shape", ROLES, {"references":refs,"tolerance":numerical_margin,"unit":"m"}, ["vertex_positions","mesh_topology"])
    for role, rep in (("base_support","shell"),("free_layers","shell"),("loading_body","tet")):
        check("loaded_valid_"+role, ["objects_and_modes"], "geometry.mesh_validity", [role], {"representation":rep,"unit":"m"}, ["vertex_positions","mesh_topology"])
    def parameter(cid, roles, name, value, unit, tolerance, phase="loaded", req="material_friction_and_time_step"):
        check(cid, [req], "physics.parameter_range", roles, {"parameter":name, "minimum":value-tolerance,"maximum":value+tolerance,"unit":unit}, ["effective_parameter"], phase)
    for axis,gravity in zip("xyz",[0,-9.81,0]):
        for suffix in ("_min","_max"):
            parameter("loaded_gravity_"+axis+suffix, ROLES,"body_force_per_mass_"+axis+suffix, gravity,"m/s2",1e-10, req="downward_gravity_loading")
            parameter("loaded_velocity_"+axis+suffix, ROLES,"velocity_"+axis+suffix,0.,"m/s",1e-12,req="loading_body_geometry_and_initial_state")
    p = physics()
    for prefix,roles,material in (("cloth",ROLES[:2],p["cloth"]),("ball",["loading_body"],p["sphere_material"])):
        e, nu = material["youngs_modulus"], material["poisson_ratio"]
        lam = e*nu/(1-nu*nu) if prefix == "cloth" else e*nu/((1+nu)*(1-2*nu))
        for name,value in (("lame_lambda",lam),("shear_mu",e/(2*(1+nu)))):
            for suffix in ("_min","_max"):
                parameter("loaded_"+prefix+"_"+name+suffix,roles,name+suffix,value,"Pa",abs(value)*1e-10)
    parameter("loaded_cloth_mass",ROLES[:2],"total_mass",p["cloth"]["density"]*p["cloth"]["thickness"],"kg",1e-6)
    parameter("loaded_ball_mass",["loading_body"],"total_mass",stats["volume"]*scale**3*1000,"kg",1e-4)
    parameter("loaded_shell_thickness",ROLES[:2],"shell_thickness",p["cloth"]["thickness"],"m",0.)
    parameter("loaded_bending_multiplier",ROLES[:2],"shell_bending_multiplier",100.,"1",0.)
    for name,value,unit in (("configured_dt",.02,"s"),("uniform_friction_mu",.1,"1"),("collision_enabled",1,"1")):
        parameter("loaded_"+name,ROLES,name,value,unit,0.)
    for name,value,unit in (("integrator_dt",.02,"s"),("integrator_uniform_friction_mu",.1,"1"),("integrator_collision_enabled",1,"1")):
        parameter("formal_"+name,ROLES,name,value,unit,0.,"formal_contact")
    # Author expectations exist independently of candidate recipe/output bytes.
    text = "MSC development: one freely falling volumetric elastic ball; five free cloth layers and one entire fixed cloth base. Initial centered loading only. Six 1 m cloth patches; layer spacing 0.1 m; rotations 0/15/30/45/60/75 degrees. Reuse the approved tetrahedral sphere at scale 0.3 and translation height 1.75 m, zero initial velocity. Preserve primary material, friction 0.1, gravity -9.81 Y and dt 0.02. Generate actual assets, verify loaded geometry, observe 0.1 s probe and 1.2 s development run, require sphere-top contact and complete pair histories. No independent scientific acceptance is inferred."
    if ball_source == "generated":
        text = text.replace("Reuse the approved tetrahedral sphere at scale 0.3 and translation height 1.75 m, zero initial velocity.",
            "Generate all seven meshes from numerical parameters, with no mesh inputs or prescribed animation. Generate a solid sphere of radius {} m using spherified-cube-tet4-v1 at {} subdivisions per cube axis; center [0,1.75,0] m, zero initial velocity.".format(sphere_radius,sphere_subdivisions))
    request = {"schema_version":"production-request-v1","request_id":root.name,"original_text":text,"units":"m-s-kg","up_axis":"y","handedness":"right","source_refs":[source_id]}
    requirements = []
    for r in package["requirements"]:
        outlets = [c for c in package["checks"] if r["requirement_id"] in c["requirement_refs"]]
        requirements.append({"requirement_id":r["requirement_id"],"source_span":[0,len(text)],"kind":"evidence",
            "subjects":sorted({s for c in outlets for s in c["subjects"]}), "value":{"checks":[c["check_id"] for c in outlets]},
            "unit":"1","frame":"world","phase":"development_protocol","mandatory":r["mandatory"],
            "allowed_deviation":"predeclared engineering checks; see owner_package.json", "override_allowed":False,"source_refs":[source_id]})
    assertions = []
    for oid, ref in zip([o[0] for o in objects()]+["ball"],refs):
        st = inspect_mesh(ref,"tet" if ref["tets"] else "shell")
        assertions += [{"object_id":oid,"field":k,"value":st[k],"tolerance":numerical_margin if k=="bounds" else 0}
                       for k in ("vertex_count","tet_count","components","bounds")]
    audit = {"request_digest":digest(request),"reviewer":"Codex engineering owner; predeclared mathematical/source references; same operator, not independent human labels",
             "approval":"confirmed","requirements":requirements,"checks":package["checks"],"asset_assertions":assertions}
    for name,data in (("request.json",request),("owner_package.json",package),("owner_intent.json",audit),
                      ("expectation_references.json",refs),("source_gap_resolution.json",{"prior_gaps":prior_gaps,"new_check_ids":[c["check_id"] for c in package["checks"]][18:],"formal_msc_accepted":False})):
        immutable_json(root/name,data)
    if not author_recipe:
        if ball_source != 'generated':
            raise ValueError('from-zero protocol prohibits reused mesh assets')
        # Owner semantics/checks are frozen above; no candidate recipe is made.
        policy = {"blender":"/usr/local/bin/blender","blender_version":"Blender 4.5.4 LTS",
            "preview_fps":50,"allowed_asset_ids":[], "budgets":{"max_tool_calls":9,
                "max_wall_seconds":180,"max_memory_bytes":8*1024**3,"max_disk_bytes":128*1024**2,
                "max_outputs":60,"max_asset_repairs":0,"max_retries":0,"max_agent_calls":0,"max_agent_tokens":0}}
        immutable_json(root/'production_policy.json', policy)
        immutable_json(root/'asset_registry.json', {})
        immutable_json(root/'experiment_plan.json', {'scope':'autonomous_from_zero_engineering_test',
            'repository':str(repository), 'build_directory':str(build), 'steps':{'loaded':0,'probe':5,'formal':60},
            'formal_msc_accepted':False, 'independent_human_review':False,
            'source_package_sha256':file_digest(original)})
        immutable_json(root/'asset_generation_plan.json', {'ball_source':'generated', 'external_mesh_inputs':[],
            'reference_basis':'pre-production mathematical oracle; not an authored recipe or produced mesh',
            'sphere_radius':sphere_radius, 'sphere_subdivisions':sphere_subdivisions,
            'base_segments':[20,20], 'layer_segments':[28,28], 'expected_vertices':stats['vertex_count'],
            'expected_tets':stats['tet_count'], 'recipe_authored':False})
        return
    all_ids = [r["requirement_id"] for r in requirements]
    def op(oid,tool,p,parents,version="1.0"):
        return {"operation_id":oid,"tool_id":tool,"tool_version":version,"requirement_refs":all_ids,"depends_on":parents,"parameters":p}
    recipe = []
    for oid,role,_,n,_,_ in objects():
        recipe.append(op("make_"+oid,"create_cloth_patch",{"object_id":oid,"task_role":role,"representation":"shell","mechanical_role":"cloth",
            "motion_mode":"static" if oid=="base" else "free_dynamics","regions":{"all":{"kind":"all"}},"shape":"rectangle","size":[1,1],"segments":[n,n]},[]))
    ball = {"object_id":"ball","task_role":"loading_body","representation":"tet","mechanical_role":"elastic_loading_body",
            "motion_mode":"free_dynamics","regions":{}}
    if ball_source == "generated":
        ball.update(shape="sphere", radius=sphere_radius, subdivisions=sphere_subdivisions, mesh_profile="spherified-cube-tet4-v1")
    else:
        ball.update(shape="asset", asset_ref="source_sphere", uniform_rest_scale=scale)
    recipe.append(op("make_ball","create_contact_body",ball,[],"1.2" if ball_source == "generated" else "1.1"))
    placements = [{"object_id":oid,"matrix":matrix(a,y)} for oid,_,_,_,a,y in objects()]
    placements.append({"object_id":"ball","matrix":matrix(0,translate[1],translate[0],translate[2])})
    recipe.append(op("place","compose_scene",{"objects":placements},[op["operation_id"] for op in recipe]))
    recipe.append(op("export","validate_and_export",{"object_ids":[p["object_id"] for p in placements],"profile":"canonical-mesh-v1"},["place"]))
    proposal = {"schema_version":"production-proposal-v1","request_digest":digest(request),"requirements":[dict(r,implementation_refs=["export"],verification_refs=r["value"]["checks"]) for r in requirements],"recipe":recipe,"scene_package":package}
    policy = {"blender":"/usr/local/bin/blender","blender_version":"Blender 4.5.4 LTS","preview_fps":50,"allowed_asset_ids":[] if ball_source == "generated" else ["source_sphere"],
        "budgets":{"max_tool_calls":9,"max_wall_seconds":120,"max_memory_bytes":8*1024**3,"max_disk_bytes":128*1024**2,"max_outputs":60,"max_asset_repairs":0,"max_retries":0,"max_agent_calls":0,"max_agent_tokens":0}}
    registry = {} if ball_source == "generated" else {"source_sphere":{"path":sphere.relative_to(repository).as_posix(),"sha256":file_digest(sphere),"profile":"vtk-legacy-ascii-tet4-v1",
        "license":{"identifier":"LicenseRef-Local-Research-Use","use_permitted":True,"source":"Existing user-supplied research asset and task authorization for local reuse; repository LICENSE is Apache-2.0, asset-specific redistribution not independently established.","redistribution_permitted":False},"initialized":True}}
    for name,data in (("production_proposal.json",proposal),("production_policy.json",policy),("asset_registry.json",registry),
        ("experiment_plan.json",{"scope":"interactive_agent_development_closed_loop","repository":str(repository),"build_directory":str(build),
         "production_attempts":1,"solver_executions_max":6,"solver_wall_seconds_max":4200,"expected_stages":["loaded","probe","formal"],
         "steps":{"loaded":0,"probe":5,"formal":60},"skill":"on","formal_msc_accepted":False,"independent_human_review":False,
         "additional_model_api_calls":0,"interactive_conversation_token_cost":None,"source_package_sha256":file_digest(original)})):
        immutable_json(root/name,data)
    immutable_json(root/"asset_generation_plan.json", {"ball_source":ball_source,
        "sphere_parameters":ball, "external_mesh_inputs":list(registry),
        "expected_vertices":stats["vertex_count"], "expected_tets":stats["tet_count"],
        "reference_basis":"pre-production explicit mathematical cube-cell templates" if ball_source == "generated" else "approved source mesh",
        "independent_human_review":False,"trajectory_equivalence_to_prior_run_claimed":False})


def bind(root, production_root=None, mailbox=True):
    experiment = load(root/"experiment_plan.json")
    production = Path(production_root) if production_root is not None else root/"production"
    package = load(production/"scene_package.draft.json")
    package["definition_status"] = "confirmed"
    confirmation = {"author":"Codex local engineering test owner under user authorization; not scientific author sign-off",
                    "confirmed_at":datetime.datetime.now(datetime.timezone.utc).isoformat(),"package_digest":digest(package)}
    immutable_json(root/"development_confirmation.json",confirmation)
    record = register_production(production,root/"registry",confirmation)
    instance = instantiate_task(record,{},production)
    immutable_json(root/"frozen_instance.json",instance)
    repository, build = Path(experiment["repository"]), Path(experiment["build_directory"])
    python = Path("/home/gts/anaconda3/envs/IPC/bin/python").resolve()
    dependencies = {}
    def dep(key,path,category):
        path=Path(path).resolve()
        dependencies[key]={"path":str(path),"sha256":file_digest(path),"category":category}
    dep("python",python,"executable")
    binaries=list(build.glob("JGSL*.so"))
    if len(binaries)!=1: raise ValueError("exactly one pinned binary required")
    dep("jgsl",binaries[0],"source")
    for i,path in enumerate(sorted((repository/"Python/Drivers").glob("*.py"))): dep("native_driver_"+str(i),path,"source")
    for name in ("cipc_scene_driver.py","native_cipc.py","contracts/scene_package.py","contracts/strict_io.py"):
        dep("bridge_"+name.replace("/","_"),ROOT/"clothbenchagent"/name,"source")
    for entry in instance["assets"]: dep(entry["asset_id"],production/entry["path"],"asset")
    result=load(production/"production_result.json")
    ball_geometry = result["assets"]["ball"]["geometry"]
    for i,relative in enumerate(sorted(result["artifacts"])): dep("production_"+str(i),production/relative,"provenance")
    for name in ("production_result.json","registration_receipt.json"): dep(name,production/name,"provenance")
    plan={"evidence_basis":"measured_solver_run","dependency_inventory_confirmed":True,
        "production_binding":{"root":str(production),"result_sha256":file_digest(production/"production_result.json"),"receipt_sha256":file_digest(production/"registration_receipt.json")},
        "repair_policy":{"allowed_json_fields":{}},
        "execution_environment":{"cohort":"local_development_generated_assets","os":platform.platform(),"hardware":platform.machine(),"threads":1,"gpu":"not_applicable_CPU",
            "time_step":.02,"resolution":"base 441, five cloths 841 each, sphere {} vertices and {} tets".format(ball_geometry["vertex_count"],ball_geometry["tet_count"]),"stopping_criteria":"loaded=0, probe=5, formal=60 steps; no adaptive extension"},
        "stages":{stage:{"argv":["{input:python}","{input:driver}","--config","{input:config}","--repository",str(repository),"--build-directory",str(build)],
                          "cwd":"{candidate_dir}","timeout_seconds":limit,
                          "sources":[{"path":"observations/observations.jsonl","origin":"runtime_export","adapter_id":"cipc-native-jsonl-v1"}]}
                  for stage,limit in (("loaded",60),("probe",180),("formal",3600))}}
    policy={"schema_version":"scene-construction-v1","candidate_namespace":root.relative_to(ROOT).as_posix()+"/candidates",
        "dependency_inventory_confirmed":True,"agent_isolation_reviewed":True,"max_generated_bytes":50000,"evidence_basis":"measured_solver_run",
        "files":{"config":{"path":"config.json","category":"config"},"driver":{"path":"driver.py","category":"source"}},"dependencies":dependencies,"plan":plan,
        "isolation_review":"Trusted current conversational agent; proposal-only mailbox, no external model process. Same-UID hashing is not OS access isolation."}
    immutable_json(root/"construction_policy.json",policy)
    if mailbox:
        immutable_json(root/"proposal_command.json",[str(Path(sys.executable).resolve()),str(ROOT/"tools/scene_proposal_mailbox.py"),"--mailbox",str(root/"mailbox")])
    immutable_json(root/"registration_path.json",{"path":str(record)})


def submit(root, context_path):
    context=load(context_path)
    if context["task_type"]!="initial_scene_construction":
        raise ValueError("repairs require a new evidence-based interactive proposal, not this initial builder")
    instance=context["construction_view"]
    config=dict(physics(),schema="cipc-world-assets-v1",objects=[])
    for oid,role,index,_,_,_ in objects()+[("ball","loading_body",0,0,0,0)]:
        entry=context["construction_policy"]["dependencies"][oid]
        config["objects"].append({"object_id":"volume:0" if oid=="ball" else "shell:"+str(0 if oid=="base" else index+1),
            "path":entry["path"],"sha256":entry["sha256"],"representation":"deformable" if oid=="ball" else "cloth",
            "mode":"static" if oid=="base" else "free_dynamics"})
    driver="import sys\nsys.path.insert(0, {!r})\nfrom clothbenchagent.cipc_scene_driver import main\nif __name__ == '__main__':\n    main()\n".format(str(ROOT))
    refs=[]
    for path,symbol in ((ROOT/"clothbenchagent/cipc_scene_driver.py","def run("),):
        line=next(i for i,s in enumerate(path.read_text().splitlines(),1) if symbol in s)
        refs.append({"path":path.relative_to(ROOT).as_posix(),"sha256":file_digest(path),"symbol":symbol,"line":line})
    mapping={"instance_digest":context["frozen_instance_digest"],"combo_id":"cipc-generated-world-assets","repository_version":digest(refs),"roles":{}}
    capabilities={"repository_version":mapping["repository_version"],"capabilities":[]}
    for role,ids,rep,mode in (("base_support",["shell:0"],"cloth","static"),("free_layers",["shell:"+str(i) for i in range(1,6)],"cloth","free_dynamics"),("loading_body",["volume:0"],"deformable","free_dynamics")):
        binding={"capability_id":"world_asset_"+role,"field_path":"objects","data_type":"array","unit":"m","entrypoint":"run",
                 "mode":mode,"representation":rep,"object_ids":ids,"verified_features":["native_component_identity","world_vertices","effective_constraints"]}
        mapping["roles"][role]=binding
        capabilities["capabilities"].append({k:binding[k] for k in ("capability_id","field_path","data_type","unit","entrypoint")})
        capabilities["capabilities"][-1].update(status="supported",modes=[mode],representations=[rep],features=binding["verified_features"],source_refs=refs)
    proposal={"type":"construction","instance_digest":context["frozen_instance_digest"],"files":{"driver":driver,"config":json.dumps(config,indent=2)},"mapping":mapping,"capabilities":capabilities}
    immutable_json(root/"mailbox"/(digest(context)+".response.json"),{"context_digest":digest(context),"proposal":proposal})


def lock_libraries(root):
    policy=load(root/"construction_policy.json")
    reports={}
    for key in ("python","jgsl"):
        target=policy["dependencies"][key]["path"]
        text=subprocess.check_output(["ldd",target],universal_newlines=True)
        if "not found" in text: raise ValueError("unresolved native linked library")
        reports[key]=text
        for line in text.splitlines():
            fields=line.split()
            paths=[v for v in fields if v.startswith("/")]
            for value in paths:
                path=Path(value).resolve()
                sha=file_digest(path)
                policy["dependencies"]["linked_library_"+sha]={"path":str(path),"sha256":sha,"category":"library"}
    immutable_json(root/"linked_libraries.json",{"method":"ldd on actual Python and JGSL; transitive dynamic links, not a complete OS lock","outputs":reports})
    policy["dependencies"]["interactive_preparation"]={"path":str(Path(__file__).resolve()),"sha256":file_digest(__file__),"category":"source"}
    immutable_json(root/"construction_policy.linked.json",policy)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","bind","submit","lock-libraries")); p.add_argument("--root",required=True)
    p.add_argument("--repository"); p.add_argument("--build-directory"); p.add_argument("--context")
    p.add_argument("--ball-source",choices=("approved","generated"),default="approved")
    p.add_argument("--sphere-radius",type=float,default=.15); p.add_argument("--sphere-subdivisions",type=int,default=10)
    a=p.parse_args(); root=Path(a.root).resolve()
    if a.action=="prepare": prepare(root,Path(a.repository).resolve(),Path(a.build_directory).resolve(),a.ball_source,a.sphere_radius,a.sphere_subdivisions)
    elif a.action=="bind": bind(root)
    elif a.action=="lock-libraries": lock_libraries(root)
    else: submit(root,a.context)
    print(json.dumps({"action":a.action,"root":str(root),"solver_executions":0}))


if __name__=="__main__": main()
