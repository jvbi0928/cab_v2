"""Fresh catalog garment trial on the reviewed wm2/CIPC rig; no NL-agent claim.

Measurements and flat paper are regenerated. Only configured native libraries,
the reviewed body variant, and exactly bound source motion are reused.
"""
import argparse
import json
import math
import os
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import sys
import time
import traceback
import zipfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_dynamics import DEFAULT_MOTION_ACCURACY,MOTION_ACCURACY_POLICIES,motion_accuracy_policy

REPO=Path('/home/gts/benchmark/projects/Codim-IPC-main')
GC=Path('/home/gts/benchmark/projects/GarmentCode_reference')
BUILD=ROOT/'output/garment_seam_repair_20261108/native_v2/build'
READER=ROOT/'output/garment_fitting_20261108/seam_reader_v1'
BUNDLE=ROOT/'output/body_variant_20261108/wm2_no_hair_v1/body_motion_bundle.json'
BODY=BUNDLE.parent/'body.obj'
PARENT=REPO/'Projects/FEMShell/input/wm2_15k.obj'
PYTHON='/home/gts/anaconda3/bin/python3'
GEOMETRY='/home/gts/garmentcode_env/bin/python'
NATIVE='/home/gts/anaconda3/envs/IPC/bin/python'
SELF=Path(__file__).resolve()


def read(p):return json.loads(Path(p).read_text())


def parameters(style, spacing, overrides):
    from clothbenchagent.garment_library import CATALOG
    if style not in CATALOG:
        raise ValueError('unsupported catalog style')
    if isinstance(spacing, bool) or not isinstance(spacing, (int, float)) or not math.isfinite(spacing) or not .0025 <= spacing <= .01:
        raise ValueError('nominal spacing must be between 0.0025 and 0.01 metres')
    if not isinstance(overrides, dict):
        raise ValueError('design overrides must be a JSON object')
    # The upstream parameter schema/ranges are validated by design_for during
    # production; never allow selecting arbitrary executable component classes.
    for key, value in overrides.items():
        if not isinstance(key, str) or key.startswith('meta.') or not isinstance(value, (bool, int, float)):
            raise ValueError('numeric/bool design parameters only')
        if isinstance(value, (int, float)) and not math.isfinite(value):
            raise ValueError('finite design parameters required')
    return dict(garment_style=style, nominal_spacing_m=spacing, design_overrides=dict(overrides))


def outfit_parameters(items,spacing):
    from clothbenchagent.garment_outfit import validate_items
    items=validate_items(items)
    for item in items:parameters(item['style'],spacing,item['design_overrides'])
    return dict(garment_style='outfit',nominal_spacing_m=spacing,items=items)


def validate_parameters(params):
    expected=(outfit_parameters(params['items'],params['nominal_spacing_m']) if params['garment_style']=='outfit'
        else parameters(params['garment_style'],params['nominal_spacing_m'],params['design_overrides']))
    if expected!=params:raise ValueError('trial parameters differ from canonical request')
    return params


def preliminary_translations(panel_names):
    """Reviewed GC bilateral names, not an inferred anatomical classifier.

    Non-bilateral skirt/waistband panels keep the generator's X placement.
    Exact geometry/seam-path preflight remains mandatory for every panel.
    """
    from clothbenchagent.sewn_catalog_production import preliminary_translations as shared
    return shared(panel_names)


def produce(request):
    from tools.sewn_garment_worker import measure
    from tools.generate_garmentcode_patterns import generate,generate_outfit
    from tools.mesh_garmentcode_panels import mesh
    from clothbenchagent.cipc_body_variant import verify
    q=read(request);out=Path(q['output']);params=q['parameters']
    style=params['garment_style']
    validate_parameters(params)
    if out.exists() or out!=out.resolve():raise ValueError('fresh production directory required')
    # Parent-body section measurements are still valid for the retained torso;
    # this is not a new anatomical measurement profile or a male-body swap.
    projection=verify(BUNDLE,BODY,'Rumba_Dancing',80,REPO)
    if read(BUNDLE)['source_body']!={'path':str(PARENT),'sha256':file_digest(PARENT)}:
        raise ValueError('body variant does not derive from the measured parent')
    styles=[i['style'] for i in params['items']] if style=='outfit' else [style]
    out.mkdir(parents=True);measure(PARENT,GC,out,lower_body='straight_pants' in styles)
    immutable_json(out/'measurement_body_binding.json',dict(
        measurement_body=str(PARENT),simulation_body=str(BODY),bundle_sha256=file_digest(BUNDLE),
        retained_vertices=projection['retained_vertices'],mapping_verified=projection['mapping_verified'],
        limitation='Original wm2 landmarks and disclosed estimates, not a newly registered body profile'))
    if style=='outfit':generate_outfit(GC,out/'patterns',params['items'],out/'body_measurements.yaml')
    else:generate(GC,out/'patterns',[style],out/'body_measurements.yaml',params['design_overrides'])
    pattern=out/'patterns'/style/'pattern.json'
    paper=read(pattern)
    if style=='outfit':
        owners=paper['garment_composition']['panel_sources']
        original=preliminary_translations([o['source_panel'] for o in owners.values()])
        shifts={name:original[o['source_panel']] for name,o in owners.items()}
    else:shifts=preliminary_translations(paper['pattern']['panels'])
    immutable_json(out/'initial_placement.json',shifts)
    mesh(GC,pattern,out/'mesh',params['nominal_spacing_m']*100,placement_path=out/'initial_placement.json')
    receipt=dict(schema_version='registered-paper-production-v1',request_sha256=file_digest(request),
        newly_generated=True,reused_garment=False,source_garment_assets=[],parameters=params,
        artifacts={p.relative_to(out).as_posix():file_digest(p) for p in out.rglob('*') if p.is_file()},
        autonomous_nl=False,natural_language_workflow_registered=False,
        scope='Fresh catalog garment and unwelded mesh. Receipt certifies production identity only, not NL workflow registration or simulation.')
    immutable_json(out/'production_receipt.json',receipt)


def verify_production(out,request):
    receipt=read(out/'production_receipt.json');q=read(request)
    if (receipt['request_sha256']!=file_digest(request) or receipt['parameters']!=q['parameters'] or
            not receipt['newly_generated'] or receipt['reused_garment'] or receipt['source_garment_assets']):
        raise ValueError('fresh production provenance differs')
    for rel,sha in receipt['artifacts'].items():
        p=out/rel
        if p!=p.resolve() or out not in p.parents or file_digest(p)!=sha:raise ValueError('production artifact differs')
    from clothbenchagent.garment_library import CATALOG
    generation=read(out/'patterns/receipt.json');mesh=read(out/'mesh/receipt.json')
    style=q['parameters']['garment_style']
    if style=='outfit':
        from clothbenchagent.garment_outfit import compose_patterns,mesh_garment_owners
        items=q['parameters']['items']
        if generation['items']!=items:raise ValueError('outfit differs from request')
        jobs=[(out/'patterns/items'/i['id'],i['style'],i['design_overrides']) for i in items]
        sources={i['id']:read(out/'patterns/items'/i['id']/i['style']/'pattern.json') for i in items}
        if compose_patterns(items,sources)!=read(out/'patterns/outfit/pattern.json'):
            raise ValueError('outfit changed material panels or seams')
        mesh_garment_owners(read(out/'mesh/panel_mesh.json'))
    else:jobs=[(out/'patterns',style,q['parameters']['design_overrides'])]
    for folder,part_style,overrides in jobs:
        part=read(folder/'receipt.json')
        if [r['style'] for r in part['results']]!=[part_style]:raise ValueError('wrong garment style')
        design=read(folder/part_style/'resolved_design.json');expected=dict(CATALOG[part_style]);expected.update(overrides)
        for path,value in expected.items():
            leaf=design
            for key in path.split('.'):leaf=leaf[key]
            if leaf['v']!=value:raise ValueError('design differs: '+path)
    for mapping in (generation['sources'],mesh['inputs']):
        if any(file_digest(p)!=sha for p,sha in mapping.items()):raise ValueError('production source changed')
    if mesh['target_spacing_m']!=q['parameters']['nominal_spacing_m'] or not mesh['constraints']:
        raise ValueError('wrong resolution or missing seams')
    return receipt


def invoke(argv,log,timeout):
    print(json.dumps(dict(starting=argv,log=str(log))),flush=True)
    env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1')
    for key in ('CBA_NATIVE_OBSERVATIONS','CIPC_MAX_FRAMES','LD_PRELOAD'):env.pop(key,None)
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(12*1024**3,12*1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE,(512*1024**2,512*1024**2))
    started=time.monotonic();timed_out=False
    with log.open('x') as stream:
        child=subprocess.Popen(argv,cwd=str(ROOT),env=env,stdout=stream,stderr=subprocess.STDOUT,
            start_new_session=True,preexec_fn=limits)
        try:code=child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out=True;os.killpg(child.pid,signal.SIGTERM)
            try:code=child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid,signal.SIGKILL);code=child.wait()
    result=dict(argv=argv,returncode=code,timed_out=timed_out,wall_seconds=time.monotonic()-started,
        log_sha256=file_digest(log))
    immutable_json(str(log)+'.receipt.json',result)
    return result


def native_command(reference, output, accuracy_policy=DEFAULT_MOTION_ACCURACY,initialization_mode='fixed',
                   seam_quality='strict-2mm-v1'):
    from clothbenchagent.garment_seam_quality import seam_quality_policy
    seam_quality_policy(seam_quality)
    motion_accuracy_policy(accuracy_policy)
    from clothbenchagent.garment_initialization import policy
    policy(initialization_mode)
    return [PYTHON,'-B',str(ROOT/'tools/run_garment_initialization.py'),
        '--reference-request',str(reference),'--output',str(output),
        '--observer-build',str(BUILD),'--body-motion-bundle',str(BUNDLE),
        '--mode',initialization_mode,'--max-steps','120','--static-seconds','5','--sequence','Rumba_Dancing',
        '--motion-frames','80','--timeout-seconds','7200','--stability-policy','bounded-v1',
        '--settling-seconds','10','--motion-accuracy-policy',accuracy_policy,'--seam-quality-policy',seam_quality]


def initial_export_profile(repository):
    """Reviewed CIPC writer contract; never assume the precision of another repo."""
    path=Path(repository)/'Library/Utils/MESHIO.h';source=path.read_text()
    start=source.index('void Write_TriMesh_Obj(');end=source.index('void Write_TriMesh_Tex_Obj(',start)
    body=source[start:end]
    if body.count('fprintf(file, "v %le %le %le\\n", x(0), x(1), x(2));')!=1:
        raise ValueError('unreviewed native OBJ writer: update export precision profile')
    return dict(float_format='.6e',source=str(path.resolve()),sha256=file_digest(path))


def main(output, params, accuracy_policy=DEFAULT_MOTION_ACCURACY,initialization_mode='fixed',
         seam_quality='strict-2mm-v1'):
    from clothbenchagent.garment_seam_quality import seam_quality_policy
    quality=seam_quality_policy(seam_quality)
    motion_accuracy_policy(accuracy_policy)
    from clothbenchagent.garment_initialization import policy
    initialization=policy(initialization_mode)
    OUT=Path(output)
    validate_parameters(params)
    if seam_quality=='dynamic-3mm-v1' and params['nominal_spacing_m']!=.01:
        raise ValueError('dynamic-3mm-v1 candidate is currently scoped to nominal 10 mm garment mesh')
    if OUT.exists() or OUT!=OUT.resolve():raise ValueError('fresh canonical batch required')
    if shutil.disk_usage(str(OUT.parent)).free<12*1024**3:raise ValueError('less than 12 GiB free on experiment volume')
    OUT.mkdir();production=OUT/'production';simulation=OUT/'continuous'
    source_list=[SELF]+sorted((ROOT/'clothbenchagent').rglob('*.py'))
    source_list+=[ROOT/'tools'/name for name in ('sewn_garment_worker.py','generate_garmentcode_patterns.py',
        'mesh_garmentcode_panels.py','prepare_garment_placement.py','run_garment_initialization.py',
        'garment_initialization_child.py','measure_garment_initialization.py','audit_cipc_sewing.py',
        'audit_garment_initialization.py','audit_garment_dynamics.py','report_garment_dynamics.py',
        'render_cipc_sewing.py','render_gallery_bright.py','prepare_cipc_garment_overlay.py','prepare_cipc_state_overlay.py')]
    source_hashes={str(p):file_digest(p) for p in source_list}
    immutable_json(OUT/'batch_plan.json',dict(
        description='Fresh catalog '+params['garment_style']+' on the reviewed wm2 body; no cloth pins',
        parameters=params,source_hashes=source_hashes,body_sha256=file_digest(BODY),bundle_sha256=file_digest(BUNDLE),
        motion_accuracy_policy=accuracy_policy,static_seconds=5.,additional_total_wait_seconds=10.,
        motion_sequence='Rumba_Dancing',motion_frames=80,dt=.04,
        initialization_policy='fixed-100' if initialization_mode=='fixed' else 'ramp-initial-1-max-100',
        initialization_configuration=initialization,
        seam_quality_policy=quality,
        material='unchanged CIPC index2, E scale 0.01, bending 10, mu 0.2, native Rayleigh damping',
        model_calls=0,autonomous_nl=False,new_flat_paper=True,reused_garment=False,
        note='Engineering catalog trial, not an autonomous NL workflow. All failure records retained.'))
    with zipfile.ZipFile(str(OUT/'batch_sources.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
        for p in source_list:archive.write(str(p),str(p).lstrip('/'))
    result=dict(engineering_gate_passed=False,model_calls=0,autonomous_nl=False,stages={})
    started=time.monotonic()
    try:
        request=immutable_json(OUT/'production_request.json',dict(schema='engineering-paper-production-request-v1',
            output=str(production),parameters=params,measurement_body=str(PARENT),simulation_body=str(BODY)))
        result['stages']['production']=invoke([GEOMETRY,'-B',str(SELF),'--produce',str(request)],OUT/'production.log',900)
        if result['stages']['production']['returncode']:raise ValueError('fresh garment production failed')
        verify_production(production,request)
        stage=production/'mesh/stage.obj';binary=Path(read(BUILD/'build_result.json')['binary'])
        reference=dict(repository=str(REPO),build=str(BUILD),stage=str(stage),body=str(BODY),seam_reader=str(READER),
            initial_export_profile=initial_export_profile(REPO),
            body_variant_bundle=dict(path=str(BUNDLE),sha256=file_digest(BUNDLE)),
            inputs={str(p):file_digest(p) for p in (stage,BODY,binary)},
            production_request=str(request),production_request_sha256=file_digest(request),
            production_receipt=str(production/'production_receipt.json'),
            production_receipt_sha256=file_digest(production/'production_receipt.json'))
        ref=immutable_json(OUT/'fresh_reference.json',reference)
        load=immutable_json(OUT/'load_request.json',dict(reference,output=str(OUT/'native_load')))
        worker=ROOT/'tools/sewn_garment_worker.py'
        result['stages']['load']=invoke([NATIVE,'-B',str(worker),'load',str(load)],OUT/'load.log',180)
        if result['stages']['load']['returncode']:raise ValueError('fresh native load failed')
        from clothbenchagent.garment_placement import INITIAL_PLACEMENT_POLICY,MULTISCALE_INITIAL_PLACEMENT_POLICY
        place=immutable_json(OUT/'placement_request.json',dict(panel_mesh=str(production/'mesh/panel_mesh.json'),
            initial_native=str(OUT/'native_load/snapshot.json'),reference_request=str(ref),
            output=str(OUT/'placement'),clearance=.008,
            initialization_policy=MULTISCALE_INITIAL_PLACEMENT_POLICY if params['garment_style']=='outfit' else INITIAL_PLACEMENT_POLICY))
        result['stages']['placement']=invoke([GEOMETRY,'-B',str(worker),'place',str(place)],OUT/'placement.log',600)
        if result['stages']['placement']['returncode']:raise ValueError('collision/seam-path placement preflight failed')
        placed=read(OUT/'placement/placement_receipt.json')
        if (not placed['inputs_unchanged'] or not placed['rest_topology_seams_unchanged'] or
                placed['seam_paths']['final_blocked'] or any(placed['final_geometry'][k] for k in
                    ('body_triangle_intersections','nonadjacent_cloth_intersections'))):
            raise ValueError('invalid placement evidence')
        native=invoke(native_command(OUT/'placement/reference_request.json',simulation,accuracy_policy,initialization_mode,seam_quality)+
            ['--seam-panel-mesh',str(OUT/'placement/panel_mesh.json')],
            OUT/'native_runner.log',7500)
        result['stages']['native']=native
        # Audit failure runs too. A child exit code is never physics acceptance.
        if (simulation/'execution.json').exists():
            result['stages']['audit']=invoke([PYTHON,'-B',str(ROOT/'tools/audit_garment_dynamics.py'),
                '--root',str(simulation)],OUT/'audit.log',1800)
            if (simulation/'dynamics_audit.json').exists():
                audited=read(simulation/'dynamics_audit.json')
                result['audit_sha256']=file_digest(simulation/'dynamics_audit.json')
                result['engineering_gate_passed']=bool(native['returncode']==0 and
                    result['stages']['audit']['returncode']==0 and audited['dynamics_gate_passed'] and not audited['errors'])
                result['stages']['summary']=invoke([PYTHON,'-B',str(ROOT/'tools/report_garment_dynamics.py'),
                    '--root',str(simulation)],OUT/'summary.log',60)
            paths=sorted(simulation.glob('sample_*.json'))+sorted((simulation/'dynamics').glob('sample_*.json'))
            if paths:
                rows=[read(p) for p in paths];ids={0,rows[-1]['step'],read(sorted(simulation.glob('sample_*.json'))[-1])['step']}
                moving=[r for r in rows if r.get('phase')=='body_motion']
                if moving:ids.add(moving[len(moving)//2]['step'])
                argv=['/usr/local/bin/blender','-b','-t','2','--python',str(ROOT/'tools/render_cipc_sewing.py'),
                    '--','--root',str(simulation),'--output',str(OUT/'preview'),'--full-body']
                if params['garment_style']=='outfit':argv+=['--panel-mesh',str(OUT/'placement/panel_mesh.json')]
                for step in sorted(ids):argv+=['--step',str(step)]
                result['stages']['render']=invoke(argv,OUT/'render.log',600)
        verify_production(production,request)
    except Exception as error:
        result['error']=str(error);traceback.print_exc()
    result['sources_unchanged']=all(Path(p).is_file() and file_digest(p)==sha for p,sha in source_hashes.items())
    result['engineering_gate_passed']=bool(result['engineering_gate_passed'] and result['sources_unchanged'] and not result.get('error'))
    result['wall_seconds']=time.monotonic()-started
    immutable_json(OUT/'batch_result.json',result)
    print(json.dumps(result),flush=True)
    return 0 if result['engineering_gate_passed'] else 2


def argument_parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--produce', help=argparse.SUPPRESS)
    p.add_argument('--output')
    from clothbenchagent.garment_library import CATALOG
    p.add_argument('--style', choices=sorted(CATALOG))
    p.add_argument('--outfit-json',help='JSON list of independent garment items with id, style and design_overrides')
    p.add_argument('--spacing-m', type=float, default=.01)
    p.add_argument('--design-overrides', default='{}', help='JSON object of numeric/bool overrides')
    p.add_argument('--motion-accuracy-policy', choices=MOTION_ACCURACY_POLICIES,default=DEFAULT_MOTION_ACCURACY,
        help='Default absolute-5mm-v3; historical motion accuracy policies remain available')
    p.add_argument('--initialization-mode',choices=('fixed','ramp'),default='fixed',
        help='Explicit existing initialization controller mode; does not relax collision, stretch or seam gates')
    from clothbenchagent.garment_seam_quality import SEAM_QUALITY_POLICIES,DEFAULT_SEAM_QUALITY
    p.add_argument('--seam-quality-policy',choices=SEAM_QUALITY_POLICIES,default=DEFAULT_SEAM_QUALITY,
        help='Explicit candidate: dynamic-3mm-v1 uses 2 mm initialization/static/geometry and 3 mm motion limit')
    return p


if __name__=='__main__':
    p=argument_parser();args=p.parse_args()
    if args.produce:
        if args.output or args.style or args.outfit_json:
            p.error('--produce cannot be combined with trial arguments')
        produce(Path(args.produce))
    else:
        if not args.output or bool(args.style)==bool(args.outfit_json):
            p.error('--output and exactly one of --style / --outfit-json are required')
        if args.outfit_json and args.design_overrides!='{}':p.error('outfit overrides belong to each item')
        params=(outfit_parameters(read(args.outfit_json),args.spacing_m) if args.outfit_json else
            parameters(args.style,args.spacing_m,json.loads(args.design_overrides)))
        sys.exit(main(args.output, params,
            args.motion_accuracy_policy,args.initialization_mode,args.seam_quality_policy))
