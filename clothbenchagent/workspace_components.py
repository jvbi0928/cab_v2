"""Installed professional tools exposed to the autonomous workspace.

These are small asset operations, NOT scene drivers or a garment campaign.
The agent chooses their order and parameters. Requests contain data only;
trusted workers run isolated, without credentials, network or owner evidence.
"""
import copy
import math
from pathlib import Path

from .contracts.strict_io import exact_fields, load, validate_data
from .contracts.scene_package import file_digest, immutable_json, digest

ROOT=Path(__file__).resolve().parents[1]
SCHEMA='workspace-components-v1'
OPERATIONS={
    'asset.measure_features':dict(runtime='garment_geometry',required=['artifact','sections','vertex_groups'],optional=[],output='features.json',
        description='Explicit closed-surface plane sections and indexed vertex anchors in a declared frame. Levels/tolerance in metres, up to eight sections/groups. Reuses the installed section algorithm; reports open/degenerate cuts as unavailable, does not infer anatomy, fit or semantic correspondences.'),
    'asset.inspect':dict(runtime='system',required=['artifact'],optional=[],output='geometry_report.json',
        description='Measure explicit OBJ/paper-OBJ/VTK assets, topology, edge scales, seams and pose consistency. Coordinate metadata is declared, never guessed. Unknown units return unknown metric values; no native-state or fit claim.'),
    'scene.inspect_initial':dict(runtime='system',required=['objects','constraints'],optional=[],output='geometry_report.json',
        description='Inspect 1..16 explicitly identified initial artifacts and declared constraint groups. Compare bounds only within matching declared frames; AABB distance is a lower bound, not surface clearance or garment fit.'),
    'assembly.propose_alignment':dict(runtime='system',required=['source','target','anchor_pairs','max_error_m'],optional=[],output='geometry_report.json',
        description='Rigid alignment proposal from first three non-collinear vertex correspondences; verify all 3..16 pairs. Explicit metre residual tolerance, no landmark inference, least-squares claim or automatic placement.'),
    'artifact.apply_transform':dict(runtime='system',required=['artifact','rotation','translation_m','target_coordinates'],optional=[],output='mesh; poses; optional panel_mesh.json; artifact.json; geometry_report.json',
        description='Fresh proper rigid transform and explicit unit conversion. Apply identical transform to all declared poses. Preserve connectivity, embedded material coordinates, seams, ordering and pose times. No reflection, physical scaling or implicit motion inference.'),
    'mesh.surface_audit':dict(runtime='garment_geometry',required=['surface','obstacles','seam_reference','seam_tolerance_m'],
        optional=['surface_profile','obstacle_profiles'],output='geometry.json',
        description='Exact-predicate triangle surface intersections. Profiles: obj-tri-v1 (default), arcsim-obj-geometry-v1, cipc-unwelded-paper-obj-v1. Explicit surface_profile and one obstacle_profiles entry per obstacle preserve format semantics. If surface equals the explicit seam_reference, paper profile is inferred from that declaration. geometry.json contains counts under geometry, not at root. Reports pairs/counts, never acceptance or native provenance.'),
    'mesh.primitive':dict(runtime='blender',required=['shape','geometry','center','rotation_degrees'],
        optional=[],output='mesh.obj; generation.json',
        description='Existing Blender/parametric generators. shape rectangle, disk, annulus, sphere, cylinder, rounded_box or solid_sphere. Rotation is intrinsic XYZ degrees; placement uses metres. Closed cylinder local axis is Y. No solver or dynamics.'),
    'body.measure':dict(runtime='garment_geometry',required=['lower_body'],optional=[],
        output='body_measurements.yaml; body_profile_receipt.json',
        description='Measure the registered default adult using existing landmark/section code. Some fields are estimated: provenance is retained, not claimed as measured anatomy.'),
    'garment.pattern':dict(runtime='garment_geometry',required=['style','design_overrides','body_measurements'],optional=[],
        output='<style>/pattern.json and resolved_design.json; receipt.json',
        description='Fresh parametric paper garment. tshirt, hooded_shirt, skirt, dress, straight_pants. Numeric design ratios are NOT metre lengths. No draped garment is loaded.'),
    'garment.compose':dict(runtime='system',required=['items','patterns'],optional=[],
        output='pattern.json; composition.json',
        description='Compose 2..8 independently generated paper garments with namespaced panels. Preserves all seams; introduces no cross-garment stitches.'),
    'garment.mesh':dict(runtime='garment_geometry',required=['pattern','spacing_m','floor_y_m'],optional=['placement'],
        output='panel_mesh.json; stage.obj; receipt.json',
        description='Existing curved-paper mesher, 0.0025..0.01 m nominal spacing. Unwelded panels retain 2D material coordinates and explicit seam correspondences. floor_y_m is a placement offset, NOT a generated ground.'),
    'garment.place':dict(runtime='garment_geometry',required=['panel_mesh','stage','body','body_transform','clearance_m','search_policy'],optional=[],
        output='stage.obj; panel_mesh.json; placement_receipt.json',
        description='Bounded rigid paper relocation and straight-seam path clearance using existing geometric search. Preserves rest coordinates/topology/seams. Explicit body transform, no solver or native-state claim. Search policy must name an exposed generic rigid-paper policy.'),
    'body.export':dict(runtime='system',required=['motion','steps'],optional=['coordinate_frame','pose_interval_s'],
        output='body.obj; poses/*.obj; body_assets.json; optional artifact.json',
        description='Export verified default adult/poses with coordinate provenance. motion null/steps=0 or dance_v1/1..80 poses. coordinate_frame source (backward-compatible raw files with different body/pose frames) or measurement (explicit common Y-up metre frame). Optional pose_interval_s supplies source-pose timing for a full transform descriptor, not simulated duration. Assets remain explicitly reused.'),
}


def register(spec):
    """Owner-only installation. Missing dependencies remain explicit."""
    from .agent_workspace import canonical_directory
    exact_fields(spec,{'blender'},{'garment_runtime'})
    blender=Path(spec['blender']).resolve()
    if not blender.is_file():raise ValueError('installed Blender executable missing')
    cfg=dict(schema_version=SCHEMA,blender=str(blender),blender_root=str(blender.parent),
        files={str(blender):file_digest(blender)},garment=None,
        dependency_scope='Executable and declared source/data hashes; not a complete OS/shared-library attestation')
    if spec.get('garment_runtime'):
        import json
        import subprocess
        path=canonical_directory(spec['garment_runtime']);g=load(path)
        if g.get('schema_version')=='garment-geometry-installation-v1':
            exact_fields(g,{'schema_version','garmentcode_repository','geometry_python','body_asset_package'})
        else:
            exact_fields(g,{'schema_version','garmentcode_repository','geometry_python','native_python','seam_reader'},
                {'native_repository','native_build','body_motion_bundle','body_asset_package'})
        if g['schema_version'] not in ('paper-garment-runtime-v3','garment-geometry-installation-v1') or not g.get('body_asset_package'):
            raise ValueError('component installation requires the independent default human asset package')
        repo=canonical_directory(g['garmentcode_repository']);python=Path(g['geometry_python'])
        if not python.is_file() or not repo.is_dir():raise ValueError('garment geometry runtime missing')
        # A venv executable may link into a separate base interpreter. Mounting
        # only the venv hides that interpreter/stdlib. Discover actual roots,
        # never open the whole home directory to solve missing dependencies.
        probe=subprocess.run([str(python),'-I','-B','-c','import sys,json; print(json.dumps([sys.prefix,sys.base_prefix]))'],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=15,universal_newlines=True,
            env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'})
        roots=sorted(set(json.loads(probe.stdout)))
        for value in roots:
            root=canonical_directory(value)
            if not root.is_dir() or root in (Path('/'),Path('/home'),Path('/home/gts'),ROOT) or len(root.parts)<3:
                raise ValueError('specific installed Python environment required')
        from .body_asset_package import load_package
        package=load_package(g['body_asset_package'])
        cfg['garment']=dict(repository=str(repo),python=str(python),python_roots=roots,
            body_package=str(package['manifest']),body=str(package['body']),measurement_body=str(package['measurement_body']),
            bundle=str(package['bundle']))
        cfg['files'].update(package['files'])
        cfg['files'][str(path)]=file_digest(path);cfg['files'][str(python.resolve())]=file_digest(python)
        for root in roots:
            marker=Path(root)/'pyvenv.cfg'
            if marker.is_file():cfg['files'][str(marker)]=file_digest(marker)
        for p in repo.rglob('*'):
            if '.git' in p.relative_to(repo).parts or '__pycache__' in p.parts:continue
            if p.is_file() and (p.suffix in ('.py','.yaml','.json') or p.name=='LICENSE'):
                if p!=p.resolve():raise ValueError('redirected garment source')
                cfg['files'][str(p)]=file_digest(p)
    # Freeze the reused implementation, including tool scripts not covered by
    # the old workspace's package-only manifest. No experiment assets included.
    for folder in (ROOT/'clothbenchagent',ROOT/'tools'):
        for p in folder.rglob('*.py'):
            if p.is_symlink():raise ValueError('redirected component implementation')
            cfg['files'][str(p)]=file_digest(p)
    return cfg


def verify(config):
    if config.get('schema_version')!=SCHEMA:raise ValueError('unknown component registration')
    for path,sha in config['files'].items():
        if file_digest(path)!=sha:raise ValueError('registered component dependency changed: '+path)


def revision_registration(previous,current):
    """Explicit framework revision may change its code, not external assets.

    Historical component outputs keep their OLD receipts. This does not
    relabel old generation as execution of the new component implementation.
    """
    if {k:v for k,v in previous.items() if k!='files'}!={k:v for k,v in current.items() if k!='files'}:
        raise ValueError('component installation identity changed across preparation recovery')
    def framework(path):
        p=Path(path)
        return p.suffix=='.py' and any(root in p.parents for root in (ROOT/'clothbenchagent',ROOT/'tools'))
    old={p:s for p,s in previous['files'].items() if not framework(p)}
    new={p:s for p,s in current['files'].items() if not framework(p)}
    if old!=new:raise ValueError('external component runtime/source/body/motion assets changed across recovery')
    verify(current)
    changes={p:dict(before=previous['files'].get(p),after=current['files'].get(p))
        for p in set(previous['files'])|set(current['files']) if previous['files'].get(p)!=current['files'].get(p)}
    return dict(schema_version='component-framework-revision-v1',previous_digest=digest(previous),current_digest=digest(current),
        framework_changes=changes,external_installation_unchanged=True,old_outputs_regenerated=False)


def catalog(config,component=None):
    from .initialization_methods import catalog as method_catalog
    from .artifact_geometry import descriptor_contract
    operations=copy.deepcopy(OPERATIONS)
    if component is not None:
        if component not in operations:raise ValueError('unknown component; call components() for installed names')
        operations={component:operations[component]}
    for name,row in operations.items():
        row['available']=bool(config and ((row['runtime']=='system' and name!='body.export') or name=='mesh.primitive' or config.get('garment')))
        row['unavailable_reason']=None if row['available'] else 'Component runtime not installed in this workspace'
        row['cost_class']='bounded_search_or_meshing' if name in ('garment.mesh','garment.place','mesh.surface_audit') else 'linear_geometry_or_drafting'
        row['dependencies']=[row['runtime']]+(['registered human asset package'] if name.startswith('body.') else [])
        row['units_and_coordinates']='Declared in artifact or operation fields; see source/components/README.md. No unit or frame guessing.'
        row['request_help']=request_help(name,compact=component is None)
    return dict(schema_version=SCHEMA,operations=operations,initialization_methods=method_catalog(),
        shared_contracts=dict(artifact_descriptor=descriptor_contract()),
        effects='Reads hash-bound inputs; writes fresh output directory and retained owner receipt. Never overwrites inputs, advances native time or accepts a scene.',
        permissions='Isolated worker; no network, credentials, arbitrary executable, or writable owner evidence.',
        resources='Shares job wall-time, process memory/file and workspace output allowances; cost classes are qualitative, not measured guarantees.',
        reproducibility='No implicit random seed. Installed implementation/input hashes retained; floating-point/library differences may affect exact bytes.',
        request_fields=['output (fresh work/ directory)','parameters (operation-specific object)'],
        call='component_exec(component, request=<inline object or work/request.json>, seconds, wait=true) joins the same job. Inspect terminal result BEFORE the next dependent operation; one active job per workspace. For async wait=false, follow returned next_call with its actual job ID.',
        authority='Asset production only. No component result accepts a scene, proves fit or replaces native observations.',
        garment_execution='New autonomous garment native execution/observation must be separately registered; asset availability does not imply that execution is connected.')


def request_help(component,request=None,compact=False):
    if component not in OPERATIONS:return dict(known_components=sorted(OPERATIONS))
    op=OPERATIONS[component];p=request.get('parameters') if isinstance(request,dict) else None
    contracts={}
    from .artifact_geometry import descriptor_contract
    artifact=(dict(type='object',**{'$ref':'#/shared_contracts/artifact_descriptor'}) if compact else descriptor_contract())
    if component in ('asset.inspect','artifact.apply_transform','asset.measure_features'):
        contracts['artifact']=artifact
    elif component=='assembly.propose_alignment':
        contracts.update(source=artifact,target=artifact)
    elif component=='scene.inspect_initial':
        contracts['objects']=dict(type='array',minItems=1,maxItems=16,items=dict(type='object',
            required=['object_id','artifact'],additionalProperties=False,
            properties=dict(object_id=dict(type='string'),artifact=artifact)))
    return dict(component=component,required_fields=op['required'],optional_fields=op['optional'],
        parameter_contracts=contracts,
        actual_fields=sorted(p) if isinstance(p,dict) else None,
        request_shape=dict(output='work/<fresh-directory>',parameters={k:'<supply '+k+'>' for k in op['required']}),
        shape_is_executable_example=False,field_semantics=op['description'],
        detailed_contract='source/components/README.md',
        help_scope='Shape and field correction only; no inferred physics parameters or scene solution.')


class ComponentRequestError(ValueError):
    def __init__(self,error,component,request):
        super().__init__(str(error));self.tool_help=request_help(component,request)


def sources(config):
    """Actual component definitions/parameter ranges, never prior scene answers."""
    result={'asset_component_source':[str(ROOT/'clothbenchagent'/name) for name in
        ('production_blender.py','tet_sphere.py','rounded_box.py','garment_library.py','garment_outfit.py','garment_geometry.py',
         'garment_placement.py','garment_seam_paths.py','garment_initialization.py','initialization_methods.py','stability_window.py','seam_loading.py','relaxed_seam_loading.py','coordinated_seam_loading.py','artifact_geometry.py','asset_features.py','body_asset_coordinates.py')]}
    if config.get('garment'):
        repo=Path(config['garment']['repository'])
        paths=[repo/'assets/design_params/t-shirt.yaml',repo/'assets/bodies/body_params.py']
        for folder in ('assets/garment_programs','pygarment'):paths.extend(sorted((repo/folder).rglob('*.py')))
        result['paper_component_source']=list(map(str,paths))
    return result


def _positive(value):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<value<=1000:
        raise ValueError('bounded positive dimension required')


def validate_request(component,request):
    """No opaque kwargs, executable code, host paths or silent defaults."""
    from .agent_workspace import relative_path
    validate_data(request)
    if component not in OPERATIONS:raise ValueError('unknown component')
    exact_fields(request,{'output','parameters'})
    out=relative_path(request['output'])
    if len(out.parts)<2 or out.parts[0]!='work':raise ValueError('fresh output must be below work/')
    p=request['parameters'];op=OPERATIONS[component];exact_fields(p,op['required'],op['optional'])
    inputs=[]
    if component=='asset.measure_features':
        from .asset_features import validate
        inputs=validate(p)
    elif component in ('asset.inspect','scene.inspect_initial','assembly.propose_alignment','artifact.apply_transform'):
        from .artifact_geometry import validate_operation
        inputs=validate_operation(component,p)
    elif component=='mesh.surface_audit':
        if not isinstance(p['obstacles'],list) or len(p['obstacles'])>8 or len(set(p['obstacles']))!=len(p['obstacles']):raise ValueError('0..8 distinct obstacle paths required')
        if type(p['seam_tolerance_m']) not in (int,float) or not 0<=p['seam_tolerance_m']<=.05:raise ValueError('explicit bounded seam adjacency tolerance required')
        from .surface_geometry import SURFACE_PROFILES
        if 'surface_profile' in p and p['surface_profile'] not in SURFACE_PROFILES:raise ValueError('unsupported surface profile')
        if 'obstacle_profiles' in p and (not isinstance(p['obstacle_profiles'],list) or
                len(p['obstacle_profiles'])!=len(p['obstacles']) or any(v not in SURFACE_PROFILES for v in p['obstacle_profiles'])):
            raise ValueError('obstacle profiles must match explicit obstacles')
        inputs=[p['surface']]+p['obstacles']
        if p['seam_reference'] is not None:inputs.append(p['seam_reference'])
    elif component=='mesh.primitive':
        shape=p['shape'];g=p['geometry']
        fields={'rectangle':{'size','segments'},'disk':{'radius','segments'},'annulus':{'radii','segments'},
            'sphere':{'radius','segments','rings'},'cylinder':{'radius','height','segments'},
            'rounded_box':{'size','rounding_radius','rounding_segments'},'solid_sphere':{'radius','subdivisions'}}
        if shape not in fields:raise ValueError('unregistered mesh primitive')
        exact_fields(g,fields[shape])
        for key in ('center','rotation_degrees'):
            if not isinstance(p[key],list) or len(p[key])!=3 or any(type(v) not in (int,float) or abs(v)>1e6 for v in p[key]):raise ValueError('explicit finite three-vector required')
        for key in ('radius','height','rounding_radius'):
            if key in g:_positive(g[key])
        if shape in ('rectangle','rounded_box'):
            if not isinstance(g['size'],list) or len(g['size'])!=(2 if shape=='rectangle' else 3):raise ValueError('shape dimension count mismatch')
            for v in g['size']:_positive(v)
        if shape=='annulus':
            if not isinstance(g['radii'],list) or len(g['radii'])!=2 or not 0<g['radii'][0]<g['radii'][1]<=1000:raise ValueError('annulus requires ordered positive radii')
        counts=[]
        for key in ('segments','rings','rounding_segments','subdivisions'):
            if key in g:counts.extend(g[key] if isinstance(g[key],list) else [g[key]])
        if any(type(v) is not int or not 1<=v<=256 for v in counts):raise ValueError('bounded integer tessellation required')
        if shape in ('rectangle','disk','annulus'):
            if not isinstance(g['segments'],list) or len(g['segments'])!=2:raise ValueError('two tessellation counts required')
            if shape!='rectangle' and g['segments'][0]<3:raise ValueError('insufficient circumferential tessellation')
        elif shape in ('sphere','cylinder'):
            if type(g['segments']) is not int or g['segments']<3:raise ValueError('insufficient circumferential tessellation')
            if shape=='sphere' and (type(g['rings']) is not int or g['rings']<3):raise ValueError('insufficient sphere rings')
        if shape=='solid_sphere':
            from .tet_sphere import validate_parameters
            validate_parameters(g['radius'],g['subdivisions'])
        if shape=='rounded_box':
            from .rounded_box import validate_parameters
            validate_parameters(g['size'],g['rounding_radius'],g['rounding_segments'])
    elif component=='body.measure':
        if type(p['lower_body']) is not bool:raise ValueError('explicit boolean required')
    elif component=='garment.pattern':
        from .garment_library import CATALOG
        if p['style'] not in CATALOG or not isinstance(p['design_overrides'],dict):raise ValueError('registered garment style and explicit overrides required')
        inputs.append(p['body_measurements'])
    elif component=='garment.compose':
        from .garment_outfit import validate_items
        items=validate_items(p['items'])
        if not isinstance(p['patterns'],dict) or set(p['patterns'])!={i['id'] for i in items}:raise ValueError('one pattern per independent garment required')
        inputs.extend(p['patterns'].values())
    elif component=='garment.mesh':
        if type(p['spacing_m']) not in (int,float) or not .0025<=p['spacing_m']<=.01:raise ValueError('paper spacing must be 0.0025..0.01 m')
        if type(p['floor_y_m']) not in (int,float) or abs(p['floor_y_m'])>1000:raise ValueError('finite placement offset required')
        inputs.append(p['pattern'])
        if 'placement' in p:inputs.append(p['placement'])
    elif component=='body.export':
        if not ((p['motion'] is None and type(p['steps']) is int and p['steps']==0) or
                (p['motion']=='dance_v1' and type(p['steps']) is int and 1<=p['steps']<=80)):
            raise ValueError('only explicit registered body/pose export supported')
        if p.get('coordinate_frame','source') not in ('source','measurement'):raise ValueError('explicit source or measurement coordinate frame required')
        if 'pose_interval_s' in p and (not p['motion'] or type(p['pose_interval_s']) not in (int,float) or
                not math.isfinite(p['pose_interval_s']) or not 0<p['pose_interval_s']<=.1):
            raise ValueError('positive bounded pose_interval_s is only meaningful for a declared motion')
    elif component=='garment.place':
        from .garment_placement import REGISTERED_INITIAL_PLACEMENT_POLICIES
        if p['search_policy'] not in [q['schema_version'] for q in REGISTERED_INITIAL_PLACEMENT_POLICIES]:raise ValueError('unknown bounded placement search policy')
        if type(p['clearance_m']) not in (int,float) or not .001<=p['clearance_m']<=.05:raise ValueError('placement clearance must be 1..50 mm')
        t=p['body_transform'];exact_fields(t,{'translation','scale','rotation_center','rotation_axis','angle_degrees'})
        for key in ('translation','scale','rotation_center','rotation_axis'):
            if not isinstance(t[key],list) or len(t[key])!=3 or any(type(v) not in (int,float) or abs(v)>1000 for v in t[key]):raise ValueError('finite explicit body transform required')
        angle=t['angle_degrees'];axis=t['rotation_axis']
        if type(angle) not in (int,float) or abs(angle)>36000 or not any(axis) or any(v<=0 for v in t['scale']) or angle and abs(sum(x*x for x in axis)-1)>1e-8:
            raise ValueError('nondegenerate native-compatible body transform required')
        inputs.extend(p[k] for k in ('panel_mesh','stage','body'))
    for value in inputs:
        path=relative_path(value)
        if len(path.parts)<2 or path.parts[0]!='work':raise ValueError('component input must be a workspace artifact')
        if out==path or out in path.parents:raise ValueError('component output cannot contain its inputs')
    return sorted(set(inputs))


def freeze(workspace,component,path):
    """Validate before spending a job; retain original inputs in its spec."""
    config=workspace.authority.get('components')
    if component not in catalog(config)['operations'] or not catalog(config)['operations'][component]['available']:
        raise ValueError('component is not available in this workspace')
    verify(config)
    inline=isinstance(path,dict)
    if inline:
        from .workspace_decisions import proposal
        request=proposal(workspace,path)
        request_sha=digest(request)
    else:
        if not isinstance(path,str) or not path.startswith('work/'):raise ValueError('component request must be an inline object or work/ file')
        source=workspace.file(path);request=load(source,max_bytes=128*1024);request_sha=file_digest(source)
    try:inputs=validate_request(component,request)
    except (ValueError,KeyError,TypeError) as exc:raise ComponentRequestError(exc,component,request) from exc
    from .agent_workspace import safe_path
    output=safe_path(workspace.root,request['output'],exists=False)
    if output.exists():raise ValueError('fresh component output required; existing data never overwritten')
    records={p:dict(path=str(workspace.file(p)),sha256=file_digest(workspace.file(p))) for p in inputs}
    return dict(component=component,request=request,request_path=None if inline else path,
        request_encoding='inline-canonical-json-v1' if inline else 'file-bytes',request_sha256=request_sha,inputs=records)


def run(workspace,folder,spec):
    """One bounded isolated component operation; no implicit workflow steps."""
    import json
    import shutil
    from .workspace_job import sandbox_command,check_work_limits
    from .process_receipt import run_process
    from .agent_workspace import inventory
    from .workspace_progress import check_cancel
    config=workspace.authority['components'];verify(config);call=spec['component_call']
    component=call['component'];request=call['request'];validate_request(component,request)
    if call.get('request_encoding')=='inline-canonical-json-v1':
        if call['request_path'] is not None or digest(request)!=call['request_sha256']:raise ValueError('inline component request changed')
    elif file_digest(workspace.file(call['request_path']))!=call['request_sha256']:raise ValueError('component request changed')
    inputs=folder/'component_inputs';inputs.mkdir();paths={};frozen={}
    for index,(name,row) in enumerate(sorted(call['inputs'].items())):
        src=workspace.file(name)
        if file_digest(src)!=row['sha256']:raise ValueError('component input changed')
        dest=inputs/(str(index)+src.suffix);shutil.copyfile(str(src),str(dest))
        if file_digest(dest)!=row['sha256']:raise ValueError('component input changed while freezing')
        paths[name]='/component/inputs/'+dest.name
        frozen[name]=dict(path=str(dest),sha256=row['sha256'],bytes=dest.stat().st_size)
    immutable_json(folder/'component_input_snapshot.json',dict(request_sha256=call['request_sha256'],files=frozen))
    output=workspace.file('work')/request['output'].split('/',1)[1]
    if output.exists():raise ValueError('component output already exists')
    staging=folder/'component_output';staging.mkdir()
    payload=dict(component=component,parameters=request['parameters'],inputs=paths,
        output='/component/output/artifacts',requested_output=request['output'],installation=config)
    request_file=immutable_json(folder/'component_request.json',payload)
    worker='/component/framework/tools/workspace_component_worker.py'
    runtime=OPERATIONS[component]['runtime'];mounts=[]
    if runtime=='blender':
        executable=config['blender'];argv=[executable,'--background','--factory-startup','--disable-autoexec','--threads','2','--python',worker,'--','/component/request.json']
        mounts+=['--ro-bind',config['blender_root'],config['blender_root']]
    else:
        executable=config['garment']['python'] if runtime=='garment_geometry' else '/usr/bin/python3'
        argv=[executable,'-B',worker,'/component/request.json']
    if runtime=='garment_geometry':
        g=config['garment']
        for root in g['python_roots']:mounts+=['--ro-bind',root,root]
        mounts+=['--ro-bind',g['repository'],g['repository']]
    if component.startswith('body.'):
        human=str(Path(config['garment']['body_package']).parent)
        mounts+=['--ro-bind',human,human]
    mounts+=['--ro-bind',str(ROOT/'clothbenchagent'),'/component/framework/clothbenchagent',
        '--ro-bind',str(ROOT/'tools'),'/component/framework/tools','--ro-bind',str(inputs),'/component/inputs',
        '--ro-bind',str(request_file),'/component/request.json',
        '--bind',str(staging),'/component/output',
        '--setenv','OMP_NUM_THREADS','1','--setenv','OPENBLAS_NUM_THREADS','1',
        '--setenv','MKL_NUM_THREADS','1','--setenv','MPLCONFIGDIR','/tmp/matplotlib']
    command=sandbox_command(workspace,dict(spec,argv=argv),work_readonly=True);command[1:1]=mounts
    # Trusted worker is code, data request cannot select an executable/module.
    # Existing job supervisor already applies per-process resource ceilings.
    process=folder/'process';process.mkdir()
    def monitor():check_cancel(workspace,folder);check_work_limits(workspace,extra=staging)
    receipt=run_process(command,workspace.work,{'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},spec['seconds'],process,monitor=monitor)
    verify(config)
    check_work_limits(workspace,extra=staging)
    for name,row in call['inputs'].items():
        if file_digest(workspace.file(name))!=row['sha256']:raise ValueError('component modified input artifact')
    generated=staging/'artifacts'
    if generated.exists():
        # Publish only after the child stopped and paths/quotas were checked.
        # Valid partial outputs are retained too, never disguised as success.
        inventory(generated,workspace.limits)
        output.parent.mkdir(parents=True,exist_ok=True);generated.rename(output)
    after=inventory(workspace.work,workspace.limits)
    good=receipt['returncode']==0 and not receipt['timed_out'] and not receipt.get('monitor_error')
    result=dict(status='COMPLETE' if good else 'PROCESS_FAILED',process=receipt,component=component,
        origin='registered_asset_component_not_simulation',scene_accepted=False,physics_certified=False,
        output_inventory=after,request_sha256=call['request_sha256'])
    if good:
        report=load(output/'component_result.json')
        if report['component']!=component or report['simulated'] or report['scene_accepted']:raise ValueError('invalid component result scope')
        artifacts={p:v for p,v in after.items() if p.startswith(request['output'].split('/',1)[1]+'/')}
        if not artifacts:raise ValueError('component returned no artifacts')
        result.update(component_result=report,artifacts=artifacts)
        immutable_json(folder/'component_receipt.json',dict(component=component,request=call,artifacts=artifacts,
            summary=report,simulated=False,scene_accepted=False))
    return result
