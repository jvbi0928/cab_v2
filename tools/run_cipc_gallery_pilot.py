"""Bounded non-MSC shell development pilots through production/build owners.

The model authors a fresh recipe and construction driver/config. Owner-frozen
checks are not model-generated checks and this is not an EA treatment trial.
"""
import argparse
import copy
import datetime
import json
import math
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json, instantiate_task, validate_scene_package
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.production_planner import assemble_initial_recipe
from clothbenchagent.scene_production import SceneProduction, register_production
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.proposal_access import source_inventory
from clothbenchagent.skill_runtime import build_skill_context
from clothbenchagent.capability_graph.operations import MODE_OPERATION
from clothbenchagent.asset_briefing import mesh_briefing
from tools.run_msc_from_zero import provider


SOURCE = "s01_development_protocol_20261008"


def material():
    return {"gravity": [0,-9.81,0], "dt": .02, "mu": .1, "ipc_thickness": .001, "ipc_offset": 0,
        "cloth": {"density": 472.641509, "youngs_modulus": 8210., "poisson_ratio": .243,
                  "thickness": .000318, "bending_multiplier": 100., "strain_limit": 1.0608}}


def s01_protocol(request_id):
    """Before production: mathematical shape and fixed material-point identity."""
    n = 20
    vertices = [[i/n-.5, 1., j/n-.5] for j in range(n+1) for i in range(n+1)]
    faces = []
    for j in range(n):
        for i in range(n):
            a = j*(n+1)+i
            faces.extend([[a,a+n+1,a+1], [a+1,a+n+1,a+n+2]])
    fixed = [j*(n+1) for j in range(n+1)]
    text = ("S01 development: generate one 1 m by 1 m rectangular cloth in horizontal XZ at Y=1 m, "
            "center [0,1,0], with 20 by 20 grid subdivisions (441 vertices, 800 triangles). "
            "Fix only its complete X=-0.5 m edge in all three position axes; all other vertices are dynamic. "
            "Use no obstacle, volume body, imported mesh, hidden support or prescribed motion. "
            "Start at zero velocity, gravity [0,-9.81,0] m/s2. Use the supplied unchanged C-IPC material profile, "
            "dt 0.02 s, probe 0.1 s and final development window 0.6 s. "
            "Require exact loaded geometry/constraint membership, finite states, stationary fixed edge, "
            "and a downward displacement witness. This is development validation, not equilibrium or scientific accuracy certification.")
    request = {"schema_version": "production-request-v1", "request_id": request_id, "original_text": text,
               "units": "m-s-kg", "up_axis": "y", "handedness": "right", "source_refs": [SOURCE]}
    checks = []
    def check(cid, predicate, stage, params, evidence, requirement):
        checks.append({"check_id": cid, "requirement_refs": [requirement], "predicate_id": predicate,
            "predicate_version": "1.0", "subjects": ["cloth"], "stage": stage, "phase_ref": stage,
            "parameters": params, "evidence_requirements": evidence, "mandatory": True,
            "dependencies": [] if predicate == "object.inventory" else [stage + "_inventory"], "source_refs": [SOURCE]})
    for stage in ("loaded", "probe", "formal"):
        check(stage+"_inventory", "object.inventory", stage, {}, ["object_state"], "object_identity")
        check(stage+"_fixed_edge", "boundary.selection", stage, {"vertex_ids": fixed, "constraint_type": "dirichlet"}, ["constraint"], "fixed_edge")
        check(stage+"_finite", "numerical.finite_state", stage, {"fields": ["position", "velocity", "mass", "body_force"]}, ["numerical_state"], "finite_complete_state")
    check("loaded_geometry", "geometry.reference_shape", "loaded", {"references": [{"selector": {"role": "cloth", "index": 0},
        "vertices": vertices, "faces": faces, "tets": []}], "tolerance": 1e-6, "unit": "m"}, ["vertex_positions", "mesh_topology"], "geometry")
    check("loaded_mesh_valid", "geometry.mesh_validity", "loaded", {"representation": "shell", "unit": "m"}, ["vertex_positions", "mesh_topology"], "geometry")
    for stage in ("probe", "formal"):
        check(stage+"_edge_holds", "boundary.stationary", stage, {"vertex_ids": fixed, "tolerance": 1e-10, "unit": "m"}, ["vertex_positions"], "fixed_edge")
        check(stage+"_moves_down", "motion.displacement", stage, {"axis": "y", "sign": -1, "minimum": .001,
            "maximum": 1.1, "unit": "m", "reduction": "excursion", "center_definition": "bbox_center"}, ["position"], "gravity_motion")
        check(stage+"_coverage", "evidence.coverage", stage, {"kind": "vertex_positions"}, ["vertex_positions"], "finite_complete_state")
    cloth = material()['cloth']
    native_lambda = cloth['youngs_modulus']*cloth['poisson_ratio']/(1-cloth['poisson_ratio']**2)
    native_mu = cloth['youngs_modulus']/(2*(1+cloth['poisson_ratio']))
    for name, value, unit in (("body_force_per_mass_y_min", -9.81, "m/s2"), ("body_force_per_mass_y_max", -9.81, "m/s2"),
                             ("velocity_y_min", 0., "m/s"), ("velocity_y_max", 0., "m/s"),
                             ("configured_dt", .02, "s"), ("shell_thickness", .000318, "m"),
                             ("total_mass", 472.641509*.000318, "kg"),
                             ("lame_lambda_min", native_lambda, "Pa"), ("lame_lambda_max", native_lambda, "Pa"),
                             ("shear_mu_min", native_mu, "Pa"), ("shear_mu_max", native_mu, "Pa"),
                             ("shell_bending_multiplier", cloth['bending_multiplier'], "1")):
        check("loaded_"+name, "physics.parameter_range", "loaded", {"parameter": name,
              "minimum": value-1e-8, "maximum": value+1e-8, "unit": unit}, ["effective_parameter"], "physics")
    ids = sorted({r for c in checks for r in c["requirement_refs"]})
    package = {"schema_version": "1.0", "package_id": "s01_single_fixed_edge_development", "package_version": "0.2.0",
        "definition_status": "draft", "notes": "New non-MSC developer pilot; owner checks, model recipe and construction, no formal paper labels.",
        "sources": {SOURCE: {"kind": "development_protocol", "visibility": "construction",
            "description": "S01 source prompt plus pre-run engineering parameters under approved development work; same operator, not independent human adjudication",
            "tolerance_basis": "geometry 1e-6 m float32 export allowance; fixed drift 1e-10 m unchanged target; 1 mm motion witness not physical trajectory accuracy",
            "material_basis": "retain existing C-IPC engineering material derived from native isotropic cloth index 0, E multiplier .01; no per-result tuning"}},
        "parameters": {}, "roles": {"cloth": {"count": 1, "mode": "dynamic_constraint", "representations": ["cloth"], "source_refs": [SOURCE]}},
        "requirements": [{"requirement_id": rid, "mandatory": True, "source_refs": [SOURCE]} for rid in ids],
        "phases": {stage: {"stage": stage, "start": 0., "end": end, "time_unit": "s", "max_sample_gap": .020000000001,
            "time_tolerance": 1e-12, "dependencies": [], "source_refs": [SOURCE]} for stage,end in (("loaded",0.), ("probe",.1), ("formal",.6))},
        "checks": checks, "assets": [], "references": [], "metrics": [], "access": {"cohort": "shared_task", "construction_asset_ids": []},
        "budgets": {"max_repair_attempts": 3, "max_solver_executions": 4, "max_solver_seconds": 600,
                    "max_agent_calls": 3, "max_agent_seconds": 900}}
    review = validate_scene_package(package)
    if not review["definition_valid"]:
        raise ValueError(str(review["issues"]))
    requirements = [{"requirement_id": rid, "source_span": [0,len(text)], "kind": "evidence", "subjects": ["cloth"],
        "value": {"checks": [c["check_id"] for c in checks if rid in c["requirement_refs"]]}, "unit": "1", "frame": "world",
        "phase": "development_protocol", "mandatory": True, "allowed_deviation": "frozen public development check parameters",
        "override_allowed": False, "source_refs": [SOURCE]} for rid in ids]
    intent = {"request_digest": digest(request), "reviewer": "engineering owner, not independent paper adjudication", "approval": "confirmed",
        "requirements": requirements, "checks": checks, "asset_assertions": [
            {"object_id": "cloth", "field": "vertex_count", "value": 441, "tolerance": 0},
            {"object_id": "cloth", "field": "components", "value": 1, "tolerance": 0},
            {"object_id": "cloth", "field": "bounds", "value": {"min": [-.5,1.,-.5], "max": [.5,1.,.5]}, "tolerance": 1e-6}]}
    return request, package, intent


def s02_protocol(request_id):
    """Second fixed-region task; reuse check algorithms, not S01's answers.

    Freeze mathematical geometry and material-point sets before any generation.
    Local XZ is rotated +90 degrees around X, then translated to [0,1,0].
    7.5 cm corner patches put their cutoff between grid rows, not on a float
    boundary. This is a development choice, not a benchmark parameter freeze.
    """
    request, package, intent = s01_protocol(request_id)
    source = 's02_development_protocol_20261009'
    text = ('S02 development: generate one 1 m by 1 m rectangular cloth, 20 by 20 grid subdivisions '
        '(441 vertices, 800 triangles), initially vertical in world XY at Z=0, centered at [0,1,0]. '
        'Rotate the generated local XZ patch +90 degrees about X, then translate to [0,1,0]; '
        'world bounds X=[-0.5,0.5], Y=[0.5,1.5], Z=0. '
        'Fix only the two upper corner patches: left X=[-0.5,-0.425], Y=[1.425,1.5], '
        'and right X=[0.425,0.5], Y=[1.425,1.5], across the full Z thickness, in all three position axes. '
        'These are two disjoint regions with four vertices each, eight in total. '
        'The intervening upper edge and every other vertex remain dynamic; do not fix a connecting edge. '
        'No obstacle, volume body, imported mesh, hidden support or prescribed motion. '
        'Start at zero velocity, gravity [0,-9.81,0] m/s2, unchanged supplied C-IPC material, '
        'dt 0.02 s, probe 0.1 s, final development window 0.6 s. '
        'Require exact loaded geometry and fixed membership, finite states, stationary corner patches, '
        'and a downward displacement witness; not equilibrium or scientific accuracy certification.')
    request.update(original_text=text, source_refs=[source])
    fixed = [0,1,19,20,21,22,40,41]
    vertices = [[i/20-.5, 1.5-j/20, 0.] for j in range(21) for i in range(21)]
    package.update(package_id='s02_two_upper_corner_regions_development', package_version='0.2.0')
    definition = package['sources'].pop(SOURCE)
    definition['description'] = 'S02 prospective engineering protocol, two upper 7.5 cm regions; not independent adjudication'
    definition['tolerance_basis'] = 'geometry 1e-6 m float32 export; fixed drift 1e-10 m; 1 mm motion witness, not trajectory accuracy'
    package['sources'][source] = definition
    def relabel(value):
        if isinstance(value, dict):
            return {k:relabel(v) for k,v in value.items()}
        if isinstance(value, list):
            return [relabel(v) for v in value]
        if isinstance(value, str):
            return source if value == SOURCE else value.replace('fixed_edge','fixed_corners').replace('edge_holds','corners_hold')
        return value
    package = relabel(package)
    for check in package['checks']:
        if check['predicate_id'] in ('boundary.selection', 'boundary.stationary'):
            check['parameters']['vertex_ids'] = list(fixed)
        if check['predicate_id'] == 'geometry.reference_shape':
            check['parameters']['references'][0]['vertices'] = vertices
    intent = relabel(intent)
    intent.update(request_digest=digest(request), checks=copy.deepcopy(package['checks']))
    for requirement in intent['requirements']:
        requirement['source_span'] = [0,len(text)]
    next(a for a in intent['asset_assertions'] if a['field']=='bounds')['value'] = {
        'min':[-.5,.5,0.], 'max':[.5,1.5,0.]}
    review = validate_scene_package(package)
    if not review['definition_valid']:
        raise ValueError(str(review['issues']))
    return request, package, intent


def s03_protocol(request_id):
    """Central positional support, not contact with a hidden support object.

    A 15 cm selection window straddles grid rows: the selected 3 x 3 nodes
    span 10 x 10 cm. All geometry/membership is defined before generation.
    """
    request, package, intent = s01_protocol(request_id)
    source = 's03_development_protocol_20261009'
    text = ('S03 development: generate one 1 m by 1 m rectangular cloth in horizontal world XZ at Y=1 m, '
        'center [0,1,0], with 20 by 20 grid subdivisions (441 vertices, 800 triangles). '
        'Fix only the central region X=[-0.075,0.075], Z=[-0.075,0.075], across its full Y thickness, '
        'in all three position axes. The 15 cm selection window contains exactly 3 by 3 vertices '
        'spanning 10 cm by 10 cm; all 432 remaining vertices, including every outer edge, stay dynamic. '
        'Use no obstacle, volume body, imported mesh, hidden support or prescribed motion. '
        'This is a fixed central cloth patch, not contact with a pedestal. '
        'Start at zero velocity, gravity [0,-9.81,0] m/s2, unchanged supplied C-IPC material, '
        'dt 0.02 s, probe 0.1 s, final development window 0.6 s. '
        'Require exact loaded geometry and central fixed membership, finite states, stationary support points '
        'and a downward displacement witness. This is development validation, not equilibrium or scientific accuracy certification.')
    request.update(original_text=text, source_refs=[source])
    fixed = [j*21+i for j in range(9,12) for i in range(9,12)]
    package.update(package_id='s03_central_fixed_region_development', package_version='0.2.0')
    definition = package['sources'].pop(SOURCE)
    definition['description'] = 'S03 prospective engineering protocol, central 15 cm selection window / 9 fixed nodes; not independent adjudication'
    package['sources'][source] = definition
    def relabel(value):
        if isinstance(value, dict):
            return {k:relabel(v) for k,v in value.items()}
        if isinstance(value, list):
            return [relabel(v) for v in value]
        if isinstance(value, str):
            return source if value == SOURCE else value.replace('fixed_edge','fixed_center').replace('edge_holds','center_holds')
        return value
    package, intent = relabel(package), relabel(intent)
    for check in package['checks']:
        if check['predicate_id'] in ('boundary.selection', 'boundary.stationary'):
            check['parameters']['vertex_ids'] = list(fixed)
    intent.update(request_digest=digest(request), checks=copy.deepcopy(package['checks']))
    for requirement in intent['requirements']:
        requirement['source_span'] = [0,len(text)]
    review = validate_scene_package(package)
    if not review['definition_valid']:
        raise ValueError(str(review['issues']))
    return request, package, intent


PROTOCOLS = {'S01': s01_protocol, 'S02': s02_protocol, 'S03': s03_protocol}


def production_orientation(candidate_id):
    if candidate_id not in PROTOCOLS:
        raise ValueError('unsupported pilot')
    return ('vertical world XY, rotate local XZ +90 degrees about X before translation'
            if candidate_id == 'S02' else 'horizontal local XZ; no rotation')


def development_entry(plan, candidate_id):
    body = dict(plan); body.pop('plan_digest')
    if digest(body) != plan['plan_digest'] or candidate_id not in PROTOCOLS:
        raise ValueError('wrong or changed prospective plan / unsupported pilot')
    entries = [r for r in plan['candidates'] if r['candidate_id'] == candidate_id]
    if (len(entries) != 1 or entries[0]['split_proposal'] != 'development' or
            entries[0]['gallery_generation_gate'] != 'DEVELOPMENT_ONLY' or
            entries[0]['gallery_repository'] != 'cipc'):
        raise ValueError('cannot develop against reserved test family')
    return entries[0]


def construction_policy(root, production, instance, repository, build, total, candidate_id='S01', profile=None, controlled_python=True):
    from clothbenchagent.cipc_materials import prepare_material_inputs
    dependencies = {}
    def dep(key, path, category):
        path = Path(path).resolve()
        dependencies[key] = {"path": str(path), "sha256": file_digest(path), "category": category}
    dep("python", "/home/gts/anaconda3/envs/IPC/bin/python3.10", "executable")
    binaries = list(build.glob("JGSL*.so"))
    if len(binaries) != 1:
        raise ValueError("exactly one configured JGSL binary required")
    dep("jgsl", binaries[0], "source")
    for i, path in enumerate(sorted((repository / "Python/Drivers").glob("*.py"))):
        dep("native_driver_"+str(i), path, "source")
    material_review, material_sources = prepare_material_inputs(repository, root, material() if profile is None else profile)
    dependencies.update(material_sources)
    for name in ("cipc_shell_driver.py", "native_cipc.py", "asset_formats.py", "contracts/scene_package.py", "contracts/strict_io.py"):
        dep("bridge_"+name.replace("/", "_"), ROOT/"clothbenchagent"/name, "source")
    for asset in instance["assets"]:
        dep(asset["asset_id"], production / asset["path"], "asset")
    result = load(production / "production_result.json")
    for i, relative in enumerate(sorted(result["artifacts"])):
        dep("production_"+str(i), production / relative, "provenance")
    for name in ("production_result.json", "registration_receipt.json"):
        dep(name, production / name, "provenance")
    # Resolve transitive libraries without changing the configured runtime.
    for key in ("python", "jgsl"):
        output = subprocess.check_output(["ldd", dependencies[key]["path"]], universal_newlines=True)
        if "not found" in output:
            raise ValueError("unresolved configured native library")
        for line in output.splitlines():
            for value in line.split():
                if value.startswith("/"):
                    p = Path(value).resolve()
                    dep("linked_"+file_digest(p), p, "library")
    plan = {"evidence_basis": "measured_solver_run", "dependency_inventory_confirmed": True, "execution_budget": total,
        "production_binding": {"root": str(production), "result_sha256": file_digest(production/"production_result.json"),
                               "receipt_sha256": file_digest(production/"registration_receipt.json")},
        "repair_policy": {"allowed_json_fields": {"config": ["/objects/0/constraint_boxes" if candidate_id=='S02' else "/objects/0/constraint_box", "/objects/0/mode"]}},
        "execution_environment": {"cohort": candidate_id.lower()+"_development", "os": platform.platform(), "hardware": platform.machine(),
            "threads": 1, "gpu": "not_applicable_CPU", "time_step": .02, "resolution": "one cloth, 441 vertices, 800 triangles",
            "stopping_criteria": "loaded=0, probe=5, formal=30; fixed duration, no extension"},
        "stages": {stage: {"argv": ["{input:python}", "{input:driver}", "--config", "{input:config}",
                "--repository", str(repository), "--build-directory", str(build)], "cwd": "{candidate_dir}", "timeout_seconds": timeout,
                "sources": [{"path": "observations/observations.jsonl", "origin": "runtime_export", "adapter_id": "cipc-native-jsonl-v1"}]}
            for stage, timeout in (("loaded",60), ("probe",120), ("formal",300))}}
    policy = {"schema_version": "scene-construction-v1", "candidate_namespace": root.relative_to(ROOT).as_posix()+"/candidates",
        "dependency_inventory_confirmed": True, "agent_isolation_reviewed": True, "max_generated_bytes": 30000,
        "evidence_basis": "measured_solver_run", "files": {"config": {"path": "config.json", "category": "config"},
                                                          "driver": {"path": "driver.py", "category": "source"}},
        "dependencies": dependencies, "plan": plan, "required_operations": {"cloth": [MODE_OPERATION]},
        "material_review": material_review,
        "isolation_review": "Existing isolated model-only provider, bounded source reader, no native execution by proposal agent. Independent paper evaluator process not yet certified."}
    if controlled_python:
        from clothbenchagent.cipc_runtime_profile import configure
        policy=configure(policy,repository,build)
    return policy


def construction_access():
    from clothbenchagent.cipc_materials import SOURCES
    return {"repository_root": str(ROOT), "file_ids": {"bridge_cipc_shell_driver.py": "source", "bridge_native_cipc.py": "source",
        "bridge_asset_formats.py": "source",
        "bridge_contracts_scene_package.py": "source", "bridge_contracts_strict_io.py": "source",
        "config": "config", "driver": "source", **{key: 'source' for key in SOURCES}}, "max_file_bytes": 128*1024, "max_total_bytes": 384*1024}


def construction_docs(root):
    return [ROOT/"docs/construction_proposal_api.md", root/"request.json", root/"public_asset_briefing.json",
        root/"material_contract.json", root/'material_review.json', ROOT/"docs/cipc_shell_bridge_api.md",
        ROOT/"clothbenchagent/capability_graph/adapter_check.py", ROOT/"clothbenchagent/capability_graph/operations.py"]


def token_authorization(root, total_tokens, authorization_path=None, candidate_id='S01'):
    if type(total_tokens) is not int or total_tokens <= 0:
        raise ValueError('positive integer total token limit required')
    if candidate_id not in PROTOCOLS:
        raise ValueError('unsupported pilot')
    if candidate_id == 'S01' and total_tokens <= 180000 and authorization_path is None:
        return None
    if authorization_path is None:
        raise ValueError('higher pilot budget requires a new-trial authorization')
    path = Path(authorization_path).absolute()
    if any(p.is_symlink() for p in (path,)+tuple(path.parents)):
        raise ValueError('redirected budget authorization')
    before = file_digest(path)
    authority = load(path)
    schema_ok = ((candidate_id == 'S01' and authority.get('schema_version') == 's01-development-budget-authorization-v1') or
        (authority.get('schema_version') == 'shell-development-budget-authorization-v2' and authority.get('candidate_id') == candidate_id))
    if (not schema_ok or
            authority.get('trial_root') != str(Path(root).absolute()) or
            type(authority.get('max_tokens')) is not int or authority['max_tokens'] != total_tokens or
            type(authority.get('max_proposal_calls')) is not int or authority['max_proposal_calls'] != 4 or
            authority.get('user_approved') is not True or not isinstance(authority.get('user_message'),str) or
            not authority['user_message'].strip() or
            authority.get('token_mode') != 'enforce' or authority.get('independent_trial') is not True):
        raise ValueError('budget authorization does not bind this independent trial and its limits')
    previous = Path(authority['previous_result_path']).absolute()
    if previous == Path(root).absolute()/'result.json' or file_digest(previous) != authority['previous_result_sha256']:
        raise ValueError('previous result differs from budget authorization')
    if file_digest(path) != before:
        raise ValueError('budget authorization changed during read')
    return {'path':str(path),'sha256':before,'record':authority}


def preflight_history(prior_root, authorization, candidate_id):
    """Carry one verified zero-model preflight failure; never reset its call/time.

    This deliberately does not resume successful, billable, partial, or chained
    trials. Those need the full continuation protocol, not this narrow restart.
    """
    if prior_root is None:
        return None
    prior = Path(prior_root).absolute()
    if any(p.is_symlink() for p in (prior,)+tuple(prior.parents)):
        raise ValueError('redirected prior preflight')
    error_path = prior/'pipeline_error.json'
    if (authorization is None or authorization['record']['previous_result_path'] != str(error_path) or
            file_digest(error_path) != authorization['record']['previous_result_sha256']):
        raise ValueError('restart authority must bind the prior failed preflight')
    result, authority = load(error_path), load(prior/'authority.json')
    audit_path = prior/'production_ledger/call_1/output/codex_usage_audit.json'
    audit = load(audit_path)
    if (result.get('status') != 'ERROR' or result.get('candidate_id') != candidate_id or
            result.get('error') != 'WorkflowBudgetExceeded: provider stopped live before more work: initial_response_reserve_unavailable' or
            authority.get('candidate_id') != candidate_id or authority.get('prior_failed_work') or
            authority['execution_budget']['limits']['tokens'] != authorization['record']['max_tokens'] or
            audit.get('model_started') is not False or audit.get('input_tokens') != 0 or audit.get('output_tokens') != 0 or
            list(prior.glob('*_ledger/call_*/output/codex_events.jsonl')) or
            list(prior.glob('asset_attempt_*'))):
        raise ValueError('only one zero-model admission failure can be restarted here')
    execution = result['execution_budget']['totals']
    proposal = result['proposal_budget']['totals']
    if (not result['execution_budget']['token_accounting']['complete'] or
            not result['proposal_budget']['token_accounting']['complete'] or
            any(execution[k] != (1 if k=='proposal_calls' else 0) for k in
                ('production_runs','solver_runs','proposal_calls','tool_calls','tokens')) or
            proposal['calls'] != 1 or proposal['tokens'] != 0 or
            ExecutionBudget(authority['execution_budget']).summary()['totals'] != execution or
            any(not math.isfinite(v) or v < 0 for v in (execution['active_seconds'],proposal['seconds']))):
        raise ValueError('prior preflight costs are incomplete or inconsistent')
    return {'root':str(prior),'result_path':str(error_path),'result_sha256':file_digest(error_path),
        'usage_audit_sha256':file_digest(audit_path),'execution_totals':dict(execution),
        'proposal_totals':dict(proposal),'model_invocations':0,'artifact_reuse':False}


def failed_production_history(prior_root, authorization, candidate_id):
    """Carry fully accounted, pre-asset failures, including all prior ancestry.

    No proposal/asset is reused and no local overrun is retroactively accepted.
    Unknown usage, completed assets, runtime work and cycles are not restartable
    through this entry. Each model event stream is bound to its usage receipt.
    """
    if prior_root is None:
        return None
    prior=Path(prior_root).absolute(); error_path=prior/'pipeline_error.json'
    if (authorization is None or authorization['record']['previous_result_path']!=str(error_path) or
            file_digest(error_path)!=authorization['record']['previous_result_sha256']):
        raise ValueError('continuation authority must bind the failed production')
    seen=set()
    def collect(folder):
        folder=Path(folder).absolute()
        if folder in seen or any(p.is_symlink() for p in (folder,)+tuple(folder.parents)):
            raise ValueError('cyclic or redirected failed production')
        seen.add(folder)
        result=load(folder/'pipeline_error.json'); authority=load(folder/'authority.json')
        if (result.get('status')!='ERROR' or result.get('candidate_id')!=candidate_id or
                authority.get('candidate_id')!=candidate_id or (folder/'result.json').exists() or
                list(folder.glob('asset_attempt_*')) or (folder/'construction').exists()):
            raise ValueError('only pre-asset failed production can continue here')
        ex=result['execution_budget']; prop=result['proposal_budget']
        if (not ex['token_accounting']['complete'] or not prop['token_accounting']['complete'] or
                ex['totals']!=ExecutionBudget(authority['execution_budget']).summary()['totals'] or
                any(ex['totals'][k]!=0 for k in ('production_runs','solver_runs','tool_calls')) or
                ex['totals']['tokens']!=prop['totals']['tokens'] or
                ex['totals']['proposal_calls']!=prop['totals']['calls'] or
                any(not math.isfinite(v) or v<0 for v in list(ex['totals'].values())+list(prop['totals'].values()))):
            raise ValueError('failed production has incomplete or inconsistent costs')
        usage_paths=sorted(folder.glob('production_ledger/call_*/output/codex_usage_audit.json'))
        if len(usage_paths)!=prop['totals']['calls'] or list(folder.glob('construction_ledger/call_*')) or list(folder.glob('repair_ledger/call_*')):
            raise ValueError('failed production call inventory differs')
        tokens=models=0; hashes={}
        for path in usage_paths:
            usage=load(path); events=path.parent/'codex_events.jsonl'
            if usage.get('model_started') is False:
                if events.exists() or usage.get('input_tokens')!=0 or usage.get('output_tokens')!=0:
                    raise ValueError('zero-model failure has model work')
            else:
                if (usage.get('model_started') is not True or usage.get('complete') is not True or
                        usage.get('unknown_inflight_tail') is not False or
                        file_digest(events)!=usage.get('events_sha256')):
                    raise ValueError('unknown failed model usage cannot be continued')
                models+=1; tokens+=usage['input_tokens']+usage['output_tokens']
                hashes[str(events.relative_to(folder))]=file_digest(events)
            hashes[str(path.relative_to(folder))]=file_digest(path)
        if tokens!=ex['totals']['tokens']:
            raise ValueError('failed model usage differs from retained ledger')
        record={'root':str(folder),'result_path':str(folder/'pipeline_error.json'),
            'result_sha256':file_digest(folder/'pipeline_error.json'),'source_hashes':hashes,
            'execution_totals':dict(ex['totals']),'proposal_totals':dict(prop['totals']),
            'model_invocations':models,'artifact_reuse':False,'prior_failed_work':None}
        parent=authority.get('prior_failed_work')
        if parent:
            if file_digest(parent['result_path'])!=parent['result_sha256']:
                raise ValueError('failed production ancestry changed')
            retained=collect(parent['root'])
            if any(retained[k]!=parent[k] for k in ('execution_totals','proposal_totals','model_invocations')):
                raise ValueError('failed production ancestry costs changed')
            record['prior_failed_work']=retained
            for kind in ('execution_totals','proposal_totals'):
                for key,value in retained[kind].items(): record[kind][key]+=value
            record['model_invocations']+=retained['model_invocations']
        return record
    return collect(prior)


def pilot_budgets(root, total_tokens, history=None):
    total = {"schema_version": "execution-budget-v1", "root": str(root/"execution_budget"), "task_id": root.name,
             "limits": {"production_runs": 2, "solver_runs": 4, "proposal_calls": 4, "tool_calls": 12,
                        "tokens": total_tokens, "active_seconds": 1800}}
    campaign = {"root": str(root/"proposal_budget"), "campaign_id": root.name, "skill_mode": "on",
                "limits": {"max_calls": 4, "max_seconds": 1200, "max_tokens": total_tokens}, "execution_budget": total}
    if history:
        for key,value in history['execution_totals'].items():
            total['limits'][key] -= math.ceil(value)
        for key,value in history['proposal_totals'].items():
            campaign['limits']['max_'+key] -= math.ceil(value)
        if min(total['limits'].values()) < 0 or min(campaign['limits'].values()) <= 0:
            raise ValueError('prior work exhausted pilot budget')
    return total, campaign


def construct_and_execute(root, instance, policy, campaign):
    providers = {stage:provider(root, stage, instance['instance_digest'], campaign, construction_access(),
                 construction_docs(root), campaign['limits']['max_tokens']) for stage in ('construction','repair')}
    owner = SceneConstruction(root/'construction', instance, ROOT, policy, 'on')
    return owner.run(providers['construction'], run_after_build=True, repair_provider=providers['repair'])


def run(root, repository, build, plan_path, total_tokens=180000, authorization_path=None, candidate_id='S01', prior_failed_run=None):
    root, repository, build = Path(root).absolute(), Path(repository).absolute(), Path(build).absolute()
    authorization = token_authorization(root, total_tokens, authorization_path, candidate_id)
    history = failed_production_history(prior_failed_run, authorization, candidate_id)
    plan = load(plan_path)
    development_entry(plan, candidate_id)
    if root.exists() or any(p.is_symlink() for p in (root,) + tuple(root.parents)):
        raise ValueError("new nonredirected pilot directory required")
    root.relative_to(ROOT)
    root.mkdir(parents=True)
    # Source investigation and explicit selection precede production/registration;
    # construction revalidates these exact snapshots instead of silently rereading.
    from clothbenchagent.cipc_materials import prepare_material_inputs
    prepare_material_inputs(repository, root, material())
    request, package, intent = PROTOCOLS[candidate_id](root.name)
    for name, value in (("request.json",request), ("owner_package.json",package), ("owner_intent.json",intent), ("material_contract.json",material())):
        immutable_json(root/name, value)
    total, campaign = pilot_budgets(root, total_tokens, history)
    immutable_json(root/"authority.json", {"candidate_id": candidate_id, "plan_path": str(Path(plan_path).absolute()), "plan_sha256": file_digest(plan_path),
        "scope": "one bounded development pilot, not formal ablation/benchmark", "execution_budget": total,
        "token_budget_authorization":authorization, "runtime_repair_connected":True,
        "prior_failed_work":history,
        "no_external_mesh_inputs": True, "owner_frozen_checks": True, "model_authors": ["recipe", "driver", "config", "mapping", "capabilities"],
        "independent_human_review": False, "provider": "existing configured isolated Codex provider, same model/effort as MSC development",
        "code": {str(p.relative_to(ROOT)): file_digest(p) for p in (Path(__file__).resolve(), ROOT/"clothbenchagent/cipc_shell_driver.py")}})
    access = {"repository_root": str(ROOT), "file_ids": {"production_api": "source"}, "max_file_bytes": 128*1024, "max_total_bytes": 128*1024}
    production_allowance = min(120000, campaign['limits']['max_tokens'])
    planner = provider(root, "production", digest(request), campaign, access, [], production_allowance)
    context = {"task_type": "initial_production_recipe", "request": request, "repository_root": str(ROOT),
        "source_inventory": source_inventory({"production_api": {"path": str(ROOT/"docs/production_recipe_api.md"), "category": "source"}}),
        "skill_mode": "on", "skill": build_skill_context("initial_scene_mapping"), "procedures": None,
        "agent_call_timeout_seconds": 300, "agent_token_allowance": production_allowance,
        "proposal_contract": {"type": "production_recipe", "required_fields": ["type", "request_digest", "recipe"],
            "request_digest": digest(request), "instructions": "Return a newly authored registered recipe only. Owner attaches frozen checks. No input assets. Exactly one rectangular cloth: object_id/task_role cloth, representation shell, mechanical_role cloth, motion_mode dynamic_constraint. Compose into requested world placement, then export. Do not add a sphere or volume. Regions may be empty; native constraint selection is downstream, not a support mesh."},
        "requirements": [{"id": r["requirement_id"], "mandatory": True, "subjects": ["cloth"]} for r in intent["requirements"]],
        "geometry_specification": {"size_m": [1,1], "segments": [20,20], "center_world": [0,1,0],
            "orientation": production_orientation(candidate_id)},
        "feedback": None}
    production = None
    try:
        for attempt in (1,2):
            response = planner.invoke(context, candidate_id.lower()+"_recipe_"+str(attempt))
            immutable_json(root/("model_recipe_"+str(attempt)+".json"), response)
            try:
                proposal = assemble_initial_recipe(request, package, intent, response)
                policy = {"blender": "/usr/local/bin/blender", "blender_version": "Blender 4.5.4 LTS", "preview_fps": 50,
                    "allowed_asset_ids": [], "execution_budget": total, "budgets": {"max_tool_calls": 6,
                    "max_wall_seconds": 120, "max_memory_bytes": 8*1024**3, "max_disk_bytes": 64*1024**2,
                    "max_outputs": 30, "max_asset_repairs": 0, "max_retries": 0, "max_agent_calls": 0, "max_agent_tokens": 0}}
                path = root/("asset_attempt_"+str(attempt))
                result = SceneProduction(path, request, policy, {}, root).run(proposal, intent)
                immutable_json(root/("recipe_binding_"+str(attempt)+".json"), {"recipe_unchanged": proposal["recipe"] == response["recipe"],
                    "response_sha256": file_digest(root/("model_recipe_"+str(attempt)+".json")), "owner_package_digest": digest(package)})
                print(json.dumps({"stage": "production", "attempt": attempt, "status": result["status"]}), flush=True)
                if result["status"] == "PRODUCED":
                    production = path
                    break
                context["feedback"] = {"result": result}
            except (ValueError, KeyError, TypeError) as exc:
                context["feedback"] = {"error": str(exc)}
            immutable_json(root/("production_feedback_"+str(attempt)+".json"), context["feedback"])
        if production is None:
            raise RuntimeError("no accepted fresh "+candidate_id+" assets within bounded attempts")
        submitted = load(production/"scene_package.draft.json")
        submitted["definition_status"] = "confirmed"
        confirmation = {"author": "engineering owner under user-approved development scope; not formal paper sign-off",
                        "confirmed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "package_digest": digest(submitted)}
        record = register_production(production, root/"registry", confirmation)
        instance = instantiate_task(record, {}, production)
        immutable_json(root/"frozen_instance.json", instance)
        # Only public assets: no private reference mesh/trajectory or full
        # numeric buffers. Carry the original task text across the stage boundary.
        briefings = [mesh_briefing(production/a["path"], a["sha256"],
                     a["format_profile"], "m", "world") for a in instance["assets"] if a["visibility"] == "construction"]
        immutable_json(root/"public_asset_briefing.json", briefings)
        policy = construction_policy(root, production, instance, repository, build, total, candidate_id)
        immutable_json(root/"construction_policy.json", policy)
        result = construct_and_execute(root, instance, policy, campaign)
        summary = {k: result.get(k) for k in ("status", "reason", "agent_calls", "solver_executions", "repair_attempts", "scene_run_dir")}
        summary.update(candidate_id=candidate_id, evidence_level="development_live", formal_ready=False,
                       production_root=str(production), proposal_budget=planner.summary(), execution_budget=ExecutionBudget(total).summary())
        immutable_json(root/"result.json", summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ("proposal_budget", "execution_budget")}), flush=True)
        return 0 if result["status"] == "ACCEPTED" else 1
    except Exception as exc:
        immutable_json(root/"pipeline_error.json", {"status": "ERROR", "error": type(exc).__name__+": "+str(exc),
            "candidate_id": candidate_id, "formal_ready": False, "proposal_budget": planner.summary(), "execution_budget": ExecutionBudget(total).summary()})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "repository", "build-directory", "plan"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument('--total-tokens', type=int, default=180000)
    parser.add_argument('--budget-authorization', help='Bound owner authorization for a changed independent-trial budget')
    parser.add_argument('--candidate', choices=sorted(PROTOCOLS), default='S01')
    parser.add_argument('--prior-failed-run',help='Carry fully accounted pre-asset production failures and all ancestor costs')
    args = parser.parse_args()
    if not args.execute:
        parser.error("--execute required for one bounded live Agent/native development run")
    return run(args.root, args.repository, args.build_directory, args.plan, args.total_tokens, args.budget_authorization, args.candidate, args.prior_failed_run)


if __name__ == "__main__":
    sys.exit(main())
