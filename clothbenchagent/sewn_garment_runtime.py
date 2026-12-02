"""Registered paper-garment owner behind the shared natural-language entry.

Independent of the assembled-shell SceneProduction/SceneConstruction protocol:
this workflow has its own typed outlets and continuous native sewing witness.
No scientific, arbitrary-fashion or unrestricted body-fitting claim is made.
"""
import json
import os
from pathlib import Path
import resource
import subprocess
import time

from .contracts.scene_package import digest,file_digest,immutable_json
from .contracts.strict_io import exact_fields,load
from .execution_budget import ExecutionBudget
from .intent_authoring_v3 import Journal
from .proposal_access import source_inventory
from . import sewn_garment_plan as spec
from . import sewn_catalog_plan as catalog

ROOT=Path(__file__).resolve().parents[1]
TOOLS=('sewn_garment_worker.py','generate_garmentcode_patterns.py','mesh_garmentcode_panels.py',
    'prepare_garment_placement.py','run_garment_initialization.py','garment_initialization_child.py',
    'measure_garment_initialization.py','audit_garment_initialization.py','audit_garment_dynamics.py',
    'audit_cipc_sewing.py','prepare_cipc_garment_overlay.py','prepare_cipc_state_overlay.py',
    'render_cipc_sewing.py','render_gallery_bright.py','run_garment_catalog_trial.py',
    'run_catalog_nl_campaign.py','make_garment_motion_video.py',
    'make_garment_motion_preview.py','archive_natural_trial_sources.py')
ADAPTER='cipc_unwelded_material_seams_v1'
EVIDENCE={'native_dt_motion':('native_garments','frame_dt'),
    'paper_rest_seams':('framework_adapter','initialize_garment'),
    'shirt_dimensions':('draft_shirt',"body['waist_line']"),
    'sleeve_dimensions':('draft_sleeve',"body['arm_length'] - opening_length")}


def dependency_locations(cfg,repository,build):
    """Installed component preflight is separate from scene backend choice."""
    if cfg['schema_version']!='paper-garment-runtime-v3':return repository,build
    result=[]
    for key in ('native_repository','native_build'):
        value=cfg.get(key)
        if not isinstance(value,str):raise ValueError('missing installed native dependency: '+key)
        path=Path(value)
        if not path.is_absolute() or path!=path.resolve():raise ValueError('canonical installed native dependency required')
        result.append(path)
    return tuple(result)


def validate_selected_backend(cfg,repository,build):
    if dependency_locations(cfg,repository,build)!=(repository,build):
        raise ValueError('selected native repository/build has no registered garment adapter; no implicit solver replacement')


def configure(path,repository,build):
    """Only dependency locations, never a retained task, candidate or garment."""
    path=Path(path);cfg=load(path)
    exact_fields(cfg,{'schema_version','garmentcode_repository','geometry_python','native_python','seam_reader'},
                 {'body_motion_bundle','body_asset_package','native_repository','native_build'})
    version=cfg['schema_version']
    if version not in ('paper-garment-runtime-v1','paper-garment-runtime-v2','paper-garment-runtime-v3'): raise ValueError('unknown garment runtime')
    if 'body_motion_bundle' in cfg and version!='paper-garment-runtime-v2':raise ValueError('explicit body variants require runtime v2')
    if ('body_asset_package' in cfg)!=(version=='paper-garment-runtime-v3'):
        raise ValueError('default human package requires runtime v3')
    if version!='paper-garment-runtime-v3' and ('native_repository' in cfg or 'native_build' in cfg):
        raise ValueError('installed native dependency defaults require runtime v3')
    repository,build=dependency_locations(cfg,repository,build)
    if cfg['geometry_python']!='/home/gts/garmentcode_env/bin/python' or cfg['native_python']!='/home/gts/anaconda3/envs/IPC/bin/python':
        raise ValueError('native runner currently requires the registered IPC and geometry environments')
    for k in ('garmentcode_repository','geometry_python','native_python','seam_reader'):
        p=Path(cfg[k])
        if not p.is_absolute() or not p.exists(): raise ValueError('missing configured dependency: '+k)
        # Environment python executables may be normal venv symlinks; data paths may not.
        if not k.endswith('python') and p!=p.resolve(): raise ValueError('redirected runtime data directory')
    package=None
    if cfg.get('body_asset_package'):
        from .body_asset_package import load_package
        package=load_package(cfg['body_asset_package'])
        cfg['body_motion_bundle']=str(package['bundle'])
    body=package['measurement_body'] if package else repository/spec.BODY_PROFILE['native_relative_path']
    if file_digest(body)!=spec.BODY_SHA: raise ValueError('registered body hash mismatch')
    files=[path,body,repository/'Projects/FEMShell/5_garments.py']+[ROOT/'tools'/n for n in TOOLS]
    if package:files+=list(map(Path,package['files']))
    if cfg.get('body_motion_bundle'):
        from .sewn_catalog_production import body_resources
        _,projected,bundle=body_resources(cfg,repository,catalog.NO_HAIR_BODY)
        if bundle!=bundle.resolve():raise ValueError('redirected body bundle')
        record=load(bundle);files += [bundle,projected]
        for rows in record['sequences'].values():
            for row in rows:
                for key in ('source','derived'):
                    p=Path(row[key]['path'])
                    if p!=p.resolve() or file_digest(p)!=row[key]['sha256']:raise ValueError('body pose identity mismatch')
                    files.append(p)
    files.append(repository/'Library/Utils/MESHIO.h')
    files+=list((ROOT/'native_patches').glob('*.h'))
    gc=Path(cfg['garmentcode_repository'])
    files+=list((gc/'pygarment').rglob('*.py'))+list((gc/'assets/garment_programs').rglob('*.py'))
    files+=[gc/'assets/bodies/body_params.py',gc/'assets/bodies/mean_all.yaml',gc/'assets/design_params/t-shirt.yaml']
    for folder in (build,Path(cfg['seam_reader'])):
        bm=load(folder/'build_manifest.json');br=load(folder/'build_result.json')
        if br['status']!='BUILT' or file_digest(br['binary'])!=br['sha256']: raise ValueError('unverified native build')
        for p,sha in bm['source_hashes'].items():
            if file_digest(p)!=sha: raise ValueError('build sources changed: '+p)
        files+=list(map(Path,bm['source_hashes']))+[folder/'build_manifest.json',folder/'build_result.json',Path(br['binary'])]
    if not package:
        for sequence in ('Kick','Rumba_Dancing'):
            files+=list((repository/'Projects/FEMShell/input'/sequence).glob('shell*.obj'))
    from tools.prepare_cipc_garment_overlay import verify_reviewed_overlay
    verify_reviewed_overlay(repository,load(build/'build_manifest.json')['source_hashes'])
    return cfg,{str(p):file_digest(p) for p in files}


def binding_parameters(plan):
    if catalog.is_catalog(plan):
        from .garment_seam_quality import seam_quality_policy
        return dict(garment_style=plan['style'],items=plan['items'],design_profiles=plan['design_profiles'],
            nominal_spacing_m=plan['nominal_spacing'],body_profile=plan['body_profile'],static_seconds=plan['static_seconds'],
            motion_sequence=plan['motion_sequence'],motion_frames=plan['motion_frames'],dt=plan['dt'],
            material_policy='cipc_native_index2_Escale0.01_bending10_v1',
            initial_state='flat_unwelded_paper_zero_velocity',gravity=plan['gravity'],initialization_mode='ramp',
            initial_placement_policy=catalog.placement_policy(plan),seam_quality_policy=seam_quality_policy(plan['seam_quality']),
            static_acceptance_policy=spec.static_acceptance(plan),motion_accuracy_policy=spec.motion_accuracy_policy())
    spec.fields_for(plan['style'])
    overrides={'shirt.width':plan['shirt_width_factor'],'shirt.length':plan['shirt_length_factor'],
        'sleeve.length':plan['sleeve_length_factor']}
    if plan['style']=='hooded_shirt':
        overrides.update({'collar.component.hood_length':plan['hood_length_factor'],
            'collar.component.hood_depth':plan['hood_depth_factor']})
    return dict(garment_style=plan['style'],design_overrides=overrides,nominal_spacing_m=plan['nominal_spacing'],
        body_profile=plan['body_profile'],static_seconds=plan['static_seconds'],motion_sequence=plan['motion_sequence'],
        motion_frames=plan['motion_frames'],dt=plan['dt'],material_policy='cipc_native_index2_Escale0.01_bending10_v1',
        initial_state='flat_unwelded_paper_zero_velocity',gravity=plan['gravity'],
        static_acceptance_policy=spec.static_acceptance(plan),motion_accuracy_policy=spec.motion_accuracy_policy())


def validate_native_acceptance_policies(dynamics,parameters):
    from .garment_dynamics import validate_motion_accuracy
    if dynamics.get('stability_window')!=parameters['static_acceptance_policy']:
        raise ValueError('executed stability policy differs from the declared binding')
    if dynamics['motion'].get('motion_accuracy_policy')!=parameters['motion_accuracy_policy']:
        raise ValueError('executed motion accuracy policy differs from the declared binding')
    validate_motion_accuracy(dynamics['motion'])
    if 'seam_quality_policy' in parameters and dynamics.get('seam_quality_policy')!=parameters['seam_quality_policy']:
        raise ValueError('executed seam quality policy differs from binding')


def binding_evidence(plan):
    evidence=dict(EVIDENCE)
    styles={i['style'] for i in plan['items']} if catalog.is_catalog(plan) else {plan['style']}
    if not styles.intersection({'tshirt','hooded_shirt','dress'}):
        evidence.pop('shirt_dimensions');evidence.pop('sleeve_dimensions')
    if catalog.is_catalog(plan):
        evidence['design_profiles']=('design_profiles','PROFILE_VERSION')
        if plan['style']=='outfit':evidence['independent_composition']=('composition','inter_garment_stitches=0')
        if 'straight_pants' in styles:
            evidence.update(pants_length=('draft_pants',"body['_leg_length']"),pants_width=('draft_pants','back_extention'))
        if styles.intersection({'skirt','dress'}):evidence['skirt_length']=('draft_skirt',"design['length']['v']")
        if styles.intersection({'straight_pants','skirt','dress'}):evidence['waistband']=('draft_bands',"design['waistband']")
        if plan['body_profile']==catalog.NO_HAIR_BODY:evidence['body_projection']=('body_projection','expected_pose = project_mesh(pose, keep)')
    if 'hooded_shirt' in styles:
        evidence.update(hood_component=('draft_catalog',"'collar.component.style': 'Hood2Panels'"),
            hood_length=('draft_collar',"in_length=body['head_l']"),
            hood_depth=('draft_collar','depth=width / 2'))
    return evidence


def binding_sources(repository,cfg,plan=None):
    gc=Path(cfg['garmentcode_repository'])
    paths=dict(native_garments=repository/'Projects/FEMShell/5_garments.py',
        native_driver=repository/'Python/Drivers/FEMDiscreteShellBase.py',
        framework_adapter=ROOT/'clothbenchagent/cipc_garment_initialization.py',
        draft_shirt=gc/'assets/garment_programs/tee.py',draft_sleeve=gc/'assets/garment_programs/sleeves.py')
    styles={i['style'] for i in plan['items']} if plan is not None and catalog.is_catalog(plan) else {plan['style']} if plan else set()
    if plan is not None and catalog.is_catalog(plan):
        paths.update(design_profiles=ROOT/'clothbenchagent/sewn_catalog_plan.py')
        if plan['style']=='outfit':paths['composition']=ROOT/'clothbenchagent/garment_outfit.py'
        if 'straight_pants' in styles:paths['draft_pants']=gc/'assets/garment_programs/pants.py'
        if styles.intersection({'skirt','dress'}):paths['draft_skirt']=gc/'assets/garment_programs/skirt_paneled.py'
        if styles.intersection({'straight_pants','skirt','dress'}):paths['draft_bands']=gc/'assets/garment_programs/bands.py'
        if plan['body_profile']==catalog.NO_HAIR_BODY:paths['body_projection']=ROOT/'clothbenchagent/cipc_body_variant.py'
    if 'hooded_shirt' in styles:
        paths.update(draft_collar=gc/'assets/garment_programs/collars.py',draft_catalog=ROOT/'clothbenchagent/garment_library.py')
    return source_inventory({k:dict(path=str(p),category='source') for k,p in paths.items()})


def validate_binding(raw,plan,inventory):
    exact_fields(raw,{'schema_version','adapter','parameters','evidence','unresolved'})
    if raw['schema_version']!='paper-native-binding-v1' or raw['adapter']!=ADAPTER or raw['unresolved']!=[]:
        raise ValueError('unresolved/unregistered native binding')
    if raw['parameters']!=binding_parameters(plan): raise ValueError('native binding changes frozen intent or policy')
    expected=binding_evidence(plan)
    exact_fields(raw['evidence'],expected)
    for key,(file_id,needle) in expected.items():
        row=raw['evidence'][key];exact_fields(row,{'file_id','sha256','quote'})
        text=Path(inventory[file_id]['path']).read_text()
        if row['file_id']!=file_id or row['sha256']!=inventory[file_id]['sha256'] or not isinstance(row['quote'],str) or not 1<=len(row['quote'])<=1800 or row['quote'] not in text or needle not in row['quote']:
            raise ValueError('native mapping lacks exact reviewed source anchor: '+key)
    return raw


def construct(root,authority,plan,provider_factory):
    cfg=authority['garment_runtime'];repo=Path(authority['native_repository'])
    inventory=binding_sources(repo,cfg,plan)
    # The root is only a confinement boundary. Only these explicitly
    # allowlisted small source files are copied into the model source view.
    access=dict(repository_root='/home/gts',file_ids={k:'source' for k in inventory},
        max_file_bytes=256*1024,max_total_bytes=768*1024)
    task=digest(authority['request'])
    p=provider_factory(root,'construction',task,authority['campaign'],access,[])
    journal=Journal(root/'binding',dict(source_files=authority['source_files'],limits=dict(max_calls=2,max_seconds=1800),
        delivery=dict(task_type='initial_scene_construction',source_inventory=inventory)))
    context=dict(request=authority['request'],frozen_instance_digest=task,normalized_plan=plan,
        instruction='Read the allowlisted actual native and drafting sources. Bind this interpreted plan to the registered adapter. Return JSON only; no code/mesh arrays. Do not silently substitute geometry or alter policy. Evidence quotes must be exact source bytes.',
        registered_adapter=ADAPTER,registered_parameters=binding_parameters(plan),
        response_schema=dict(schema_version='paper-native-binding-v1',adapter=ADAPTER,
            parameters='exact registered_parameters object, checked against interpreted intent',
            evidence={k:dict(file_id=v[0],sha256='source inventory hash',quote='exact short source containing '+v[1]) for k,v in binding_evidence(plan).items()},unresolved=[]))
    for i in range(2):
        raw=journal.call('native_source_mapping' if not i else 'native_mapping_correction',p,context)
        try: binding=validate_binding(raw,plan,inventory)
        except (ValueError,KeyError,TypeError) as exc:
            journal.validation(dict(status='INVALID',error=str(exc)))
            if i: raise
            context=dict(context,feedback=dict(error=str(exc),previous_response=raw))
        else:
            journal.validation(dict(status='VALID',binding_digest=digest(binding)));break
    journal.finish(dict(status='SOURCE_BOUND',binding_digest=digest(binding),calls=journal.calls))
    immutable_json(root/'native_binding.json',binding)
    return binding


def command(argv,cwd,log,seconds):
    from tools.run_garment_initialization import stop_group
    env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    for k in ('CBA_NATIVE_OBSERVATIONS','CIPC_MAX_FRAMES','LD_PRELOAD'):env.pop(k,None)
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(12*1024**3,12*1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2))
    started=time.monotonic();timed_out=False
    with Path(log).open('x') as stream:
        child=subprocess.Popen(argv,cwd=str(cwd),env=env,stdout=stream,stderr=subprocess.STDOUT,
            start_new_session=True,preexec_fn=limits)
        try:code=child.wait(timeout=seconds)
        except subprocess.TimeoutExpired:timed_out=True;stop_group(child);code=child.returncode
    receipt=dict(argv=argv,returncode=code,timed_out=timed_out,wall_seconds=time.monotonic()-started,
        log_sha256=file_digest(log))
    immutable_json(str(log)+'.receipt.json',receipt)
    if code or timed_out: raise ValueError('registered operation failed; see '+str(log))
    return receipt


def verify_production(out,request,binding):
    if 'items' in binding['parameters']:
        from .sewn_catalog_production import verify_production as verify_catalog
        return verify_catalog(out,request,binding)
    from .garment_library import CATALOG
    r=load(out/'production_receipt.json')
    if r['request_sha256']!=file_digest(request) or r['parameters']!=binding['parameters'] or not r['newly_generated'] or r['reused_garment'] or r['source_garment_assets']:
        raise ValueError('fresh production provenance mismatch')
    style=binding['parameters']['garment_style'];spec.fields_for(style)
    required={'mesh/stage.obj','mesh/panel_mesh.json','mesh/receipt.json','body_measurements.yaml',
        'body_profile_receipt.json','patterns/'+style+'/pattern.json','patterns/'+style+'/resolved_design.json',
        'patterns/receipt.json','initial_placement.json'}
    if not required.issubset(r['artifacts']): raise ValueError('incomplete production evidence inventory')
    for path,sha in r['artifacts'].items():
        p=out/path
        if p.resolve()!=p or out not in p.parents or file_digest(p)!=sha: raise ValueError('production artifact changed/redirected')
    mesh=load(out/'mesh/receipt.json');body=load(out/'body_profile_receipt.json')
    generation=load(out/'patterns/receipt.json')
    if [row['style'] for row in generation.get('results',[])]!=[style]:
        raise ValueError('generated garment style differs from bound intent')
    design=load(out/'patterns'/style/'resolved_design.json')
    expected=dict(CATALOG[style]);expected.update(binding['parameters']['design_overrides'])
    for path,value in expected.items():
        leaf=design
        for key in path.split('.'):leaf=leaf[key]
        if leaf.get('v')!=value:raise ValueError('generated design parameter differs: '+path)
    for mapping in (mesh['inputs'],generation['sources']):
        if any(file_digest(p)!=sha for p,sha in mapping.items()): raise ValueError('production source changed')
    if mesh['target_spacing_m']!=binding['parameters']['nominal_spacing_m'] or mesh['constraints']<=0 or body['profile']!=spec.BODY_PROFILE or body['body_sha256']!=spec.BODY_SHA:
        raise ValueError('paper resolution, seams or body profile mismatch')
    if set(body['measurements'])!=set(body['provenance']): raise ValueError('missing measurement provenance')
    return r


def execute(root,authority,plan,proposal,intent,provider_factory):
    from tools.run_natural_scene import frozen
    spec.validate_compilation(authority['request'],plan,proposal,intent,authority['policy'])
    cfg=authority['garment_runtime'];repo=Path(authority['native_repository']);build=Path(authority['native_build'])
    # A generic scene may explicitly select a different backend while the
    # garment component is installed. Check compatibility only when this
    # workflow actually executes, before generating or running anything.
    validate_selected_backend(cfg,repo,build)
    budget=ExecutionBudget(authority['campaign']['execution_budget']);owner=root/'workflow';owner.mkdir()
    binding=construct(root,authority,plan,provider_factory);frozen(authority['source_files'])
    body=repo/spec.BODY_PROFILE['native_relative_path'];out=root/'production';bundle=None
    if catalog.is_catalog(plan):
        from .sewn_catalog_production import body_resources
        _,body,bundle=body_resources(cfg,repo,plan['body_profile'])
    request=immutable_json(owner/'production_request.json',dict(output=str(out),runtime=cfg,binding=binding,body=str(body),repository=str(repo)))
    worker=str(ROOT/'tools/sewn_garment_worker.py')
    print(json.dumps(dict(stage='fresh_paper_production',status='STARTED')),flush=True)
    budget.run('production',owner,'fresh_paper',dict(request_sha256=file_digest(request)),900,
        lambda allocation:command([cfg['geometry_python'],'-B',worker,'produce',str(request)],ROOT,owner/'production.log',allocation['active_seconds']),tool_calls=3)
    verify_production(out,request,binding);frozen(authority['source_files'])
    production_sha=file_digest(out/'production_receipt.json')
    stage=out/'mesh/stage.obj';binary=next(build.glob('JGSL*.so'))
    reference=dict(repository=str(repo),build=str(build),stage=str(stage),body=str(body),seam_reader=cfg['seam_reader'],
        inputs={str(p):file_digest(p) for p in (stage,body,binary)},production_request_sha256=file_digest(request),
        production_receipt_sha256=file_digest(out/'production_receipt.json'),
        production_receipt=str(out/'production_receipt.json'),production_request=str(request))
    if catalog.is_catalog(plan):
        from tools.run_garment_catalog_trial import initial_export_profile
        reference['initial_export_profile']=initial_export_profile(repo)
        if bundle:reference['body_variant_bundle']=dict(path=str(bundle),sha256=file_digest(bundle))
    reference_path=immutable_json(owner/'fresh_reference.json',reference)
    load_path=immutable_json(owner/'load_request.json',dict(reference,output=str(owner/'native_load')))
    budget.run('solver',owner,'native_load_only',dict(request_sha256=file_digest(load_path)),120,
        lambda a:command([cfg['native_python'],'-B',worker,'load',str(load_path)],ROOT,owner/'load.log',a['active_seconds']),tool_calls=1)
    place_path=immutable_json(owner/'placement_request.json',dict(panel_mesh=str(out/'mesh/panel_mesh.json'),
        initial_native=str(owner/'native_load/snapshot.json'),reference_request=str(reference_path),
        output=str(owner/'placement'),clearance=spec.BODY_PROFILE['support_clearance_m'],
        initialization_policy=catalog.placement_policy(plan) if catalog.is_catalog(plan) else spec.INITIAL_PLACEMENT_POLICY))
    budget.run('production',owner,'rigid_placement',dict(request_sha256=file_digest(place_path)),600,
        lambda a:command([cfg['geometry_python'],'-B',worker,'place',str(place_path)],ROOT,owner/'placement.log',a['active_seconds']),tool_calls=1)
    place=load(owner/'placement/placement_receipt.json')
    placement_sha=file_digest(owner/'placement/placement_receipt.json')
    if (not place['inputs_unchanged'] or not place['rest_topology_seams_unchanged']
            or place.get('seam_paths',{}).get('status')!='INITIAL_STRAIGHT_PATHS_CLEAR'
            or any(place['final_geometry'][k] for k in ('body_triangle_intersections','nonadjacent_cloth_intersections'))):
        raise ValueError('placement gate failed')
    frozen(authority['source_files']);simulation=root/'simulation';params=binding['parameters']
    print(json.dumps(dict(stage='continuous_native_sewing_static_motion',status='STARTED',fresh_stage=str(owner/'placement/stage.obj'))),flush=True)
    def simulate(allocation):
        # Native runner and independent replay are charged once as one solver
        # leaf; no duplicate sum of parent/child budgets.
        argv=[str(Path('/home/gts/anaconda3/bin/python3')),'-B',str(ROOT/'tools/run_garment_initialization.py'),
            '--reference-request',str(owner/'placement/reference_request.json'),'--output',str(simulation),
            '--observer-build',str(build),'--max-steps','120','--timeout-seconds',str(min(7200,int(allocation['active_seconds']*.8))),
            '--static-seconds',str(params['static_seconds']),'--sequence',params['motion_sequence'],'--motion-frames',str(params['motion_frames']),
            '--stability-policy','bounded-v1','--settling-seconds','10',
            '--motion-accuracy-policy',params['motion_accuracy_policy']['name']]
        if catalog.is_catalog(plan):
            argv+=['--mode',params['initialization_mode'],'--seam-quality-policy',plan['seam_quality'],
                '--seam-panel-mesh',str(owner/'placement/panel_mesh.json')]
            if bundle:argv+=['--body-motion-bundle',str(bundle)]
        started=time.monotonic()
        failure=None;execution=None
        try:execution=command(argv,ROOT,owner/'simulation.log',allocation['active_seconds']*.85)
        except ValueError as exc:failure=exc
        # Even a failed native execution must be independently replayed when its
        # terminal evidence exists. Never treat a return code as acceptance.
        if not (simulation/'execution.json').is_file():
            raise ValueError('native execution lacks terminal evidence') from failure
        audit=command(['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/audit_garment_dynamics.py'),'--root',str(simulation)],
            ROOT,owner/'audit.log',max(1,allocation['active_seconds']-(time.monotonic()-started)))
        if failure:raise failure
        return dict(execution=execution,audit=audit)
    budget.run('solver',owner,'continuous_native_and_replay',dict(binding_digest=digest(binding),
        reference_sha256=file_digest(owner/'placement/reference_request.json')),10800 if catalog.is_catalog(plan) else 7200,simulate,tool_calls=2)
    frozen(authority['source_files']);verify_production(out,request,binding)
    if file_digest(out/'production_receipt.json')!=production_sha or file_digest(owner/'placement/placement_receipt.json')!=placement_sha:
        raise ValueError('production/placement evidence changed across native execution')
    if any(file_digest(p)!=sha for p,sha in place['inputs'].items()) or any(file_digest(owner/'placement'/p)!=sha for p,sha in place['artifacts'].items()):
        raise ValueError('placement source/artifact changed')
    audit=load(simulation/'dynamics_audit.json');native=load(simulation/'initial_binding.json')
    executed_request=load(simulation/'request.json')
    validate_native_acceptance_policies(executed_request['dynamics'],params)
    if catalog.is_catalog(plan):
        from .garment_initialization import policy as initialization_policy
        if executed_request['policy']!=initialization_policy(params['initialization_mode']):
            raise ValueError('executed initialization policy differs from bound mode')
    checks=dict(fresh_paper=True,body_measurement_provenance=True,paper_resolution=True,
        rest_topology_seams_preserved=place['rest_topology_seams_unchanged'],
        initial_geometry_clear=not any(place['final_geometry'][k] for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')),
        initial_seam_paths_clear=place['seam_paths']['status']=='INITIAL_STRAIGHT_PATHS_CLEAR' and place['seam_paths']['final_blocked']==[],
        native_rest_seams_constraints=native['passed'],initialization_ready=audit['initialization_gate_passed'],
        continuous_state_material=audit['checks']['replay_without_errors'],static_window=audit['static_window_passed'],
        motion_targets=audit['dynamics_gate_passed'],complete_schedule=audit['completion_checks']['complete_schedule'],
        actual_cloth_and_body_response=audit['completion_checks']['actual_body_and_cloth_response'],
        source_and_artifact_identity=audit['checks']['source_inputs_unchanged'] and audit['checks']['artifacts_unchanged'])
    if catalog.is_catalog(plan):
        checks.update(independent_garment_composition=True,registered_body_projection=True,seam_quality_policy_bound=True)
    if set(checks)!={c['id'] for c in proposal['checks']} or not all(checks.values()): raise ValueError('workflow check coverage/gate failed')
    acceptance=dict(schema_version='paper-garment-workflow-acceptance-v1',checks=checks,
        proposal_digest=digest(proposal),binding_sha256=file_digest(root/'native_binding.json'),
        production_receipt_sha256=file_digest(out/'production_receipt.json'),
        native_audit_sha256=file_digest(simulation/'dynamics_audit.json'),
        natural_language_entry=True,newly_generated_in_this_run=True,human_candidate_takeover=False,
        semantic_truth_certified=False,formal_scientific_acceptance=False)
    immutable_json(root/'workflow_acceptance.json',acceptance)
    return dict(status='ACCEPTED',acceptance_scope='registered paper-garment engineering checks only',
        workflow=spec.WORKFLOW,production_root=str(out),scene_run_dir=str(simulation),
        fresh_assets=1,reused_assets=['registered native body','requested native body-motion sequence'],
        natural_language_only_scene_input=True,candidate_takeover=False,old_taskbook_used=False,
        native_static_seconds=params['static_seconds'],native_motion_steps=params['motion_frames'],
        native_motion_seconds=params['motion_frames']*params['dt'],formal_scientific_acceptance=False,
        limitations=spec.BODY_PROFILE['limitations']+['registered catalog variants only; arbitrary styles/bodies not supported' if catalog.is_catalog(plan) else 'registered tshirt/hooded_shirt patterns only; arbitrary styles/bodies not supported',
            'bounded adaptive sewing controller; no automatic redesign after terminal geometry failure',
            'source-read binding model selects a registered adapter; it does not write a new solver'])
