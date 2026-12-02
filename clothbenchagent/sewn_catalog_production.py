"""Shared fresh catalog production and independent metadata/identity checks."""
from pathlib import Path

from .contracts.scene_package import immutable_json,file_digest
from .contracts.strict_io import load
from . import sewn_garment_plan as legacy
from .sewn_catalog_plan import NO_HAIR_BODY,NO_HAIR_SHA


def body_resources(cfg,repository,body_profile):
    if cfg.get('body_asset_package'):
        from .body_asset_package import load_package
        package=load_package(cfg['body_asset_package'])
        if body_profile!=NO_HAIR_BODY:raise ValueError('body not provided by configured default asset package')
        return package['measurement_body'],package['body'],package['bundle']
    parent=Path(repository)/legacy.BODY_PROFILE['native_relative_path']
    if file_digest(parent)!=legacy.BODY_SHA:raise ValueError('measurement body changed')
    if body_profile==legacy.BODY:return parent,parent,None
    if body_profile!=NO_HAIR_BODY or not cfg.get('body_motion_bundle'):
        raise ValueError('selected body profile is not configured')
    bundle=Path(cfg['body_motion_bundle']);record=load(bundle);body=Path(record['body']['path'])
    if record['source_body']!=dict(path=str(parent),sha256=legacy.BODY_SHA) or file_digest(body)!=NO_HAIR_SHA:
        raise ValueError('registered projected body identity mismatch')
    return parent,body,bundle


def preliminary_translations(panel_names):
    placement=legacy.BODY_PROFILE['preliminary_panel_translation_m'];shifts={}
    for name in panel_names:
        sign=1 if name.startswith('left_') else -1 if name.startswith('right_') else 0
        if name in ('pant_f_l','pant_b_l'):sign=1
        elif name in ('pant_f_r','pant_b_r'):sign=-1
        shifts[name]=[placement['bilateral_separation']*sign,placement['raise_y'],0.]
    return shifts


def produce(request):
    from tools.sewn_garment_worker import measure
    from tools.generate_garmentcode_patterns import generate,generate_outfit
    from tools.mesh_garmentcode_panels import mesh
    from .cipc_body_variant import verify
    q=load(request);params=q['binding']['parameters'];cfg=q['runtime'];out=Path(q['output'])
    gc=Path(cfg['garmentcode_repository']);repo=Path(q['repository'])
    if out.exists() or out!=out.resolve():raise ValueError('fresh canonical production directory required')
    parent,body,bundle=body_resources(cfg,repo,params['body_profile'])
    projection=verify(bundle,body,params['motion_sequence'],params['motion_frames'],repo) if bundle else None
    items=params['items'];out.mkdir(parents=True)
    measure(parent,gc,out,lower_body=any(i['style']=='straight_pants' for i in items))
    immutable_json(out/'measurement_body_binding.json',dict(measurement_body=dict(path=str(parent),sha256=file_digest(parent)),
        simulation_body=dict(path=str(body),sha256=file_digest(body)),profile=params['body_profile'],
        bundle=dict(path=str(bundle),sha256=file_digest(bundle)) if bundle else None,
        mapping_verified=projection['mapping_verified'] if projection else True,
        retained_vertices=projection['retained_vertices'] if projection else None,
        limitation='Parent landmarks and explicit estimated fields, not automatic anatomy; projected coordinates independently verified.'))
    style=params['garment_style']
    if len(items)>1:generate_outfit(gc,out/'patterns',items,out/'body_measurements.yaml')
    else:generate(gc,out/'patterns',[style],out/'body_measurements.yaml',items[0]['design_overrides'])
    pattern=out/'patterns'/style/'pattern.json';paper=load(pattern)
    if len(items)>1:
        owners=paper['garment_composition']['panel_sources']
        original=preliminary_translations([o['source_panel'] for o in owners.values()])
        shifts={name:original[o['source_panel']] for name,o in owners.items()}
    else:shifts=preliminary_translations(paper['pattern']['panels'])
    immutable_json(out/'initial_placement.json',shifts)
    mesh(gc,pattern,out/'mesh',params['nominal_spacing_m']*100,placement_path=out/'initial_placement.json')
    metadata=load(out/'mesh/panel_mesh.json');dimensions={}
    for panel in metadata['panels']:
        name=panel['name'];paper_panel=paper['pattern']['panels'][name]
        vertices=paper_panel['vertices'];start=panel['vertex_start'];end=start+panel['vertex_count']
        points=metadata['placed'][start:end]
        dimensions[name]=dict(garment_id=panel.get('garment_id',items[0]['id']),
            paper_control_vertex_extent_cm=[max(p[k] for p in vertices)-min(p[k] for p in vertices) for k in range(2)],
            initial_world_min_m=[min(p[k] for p in points) for k in range(3)],
            initial_world_max_m=[max(p[k] for p in points) for k in range(3)])
    immutable_json(out/'garment_dimensions.json',dict(panels=dimensions,
        scope='Actual paper control-vertex extents and initial mesh bounds; not curved seam arclength, worn hem height or anatomical fit certification.'))
    immutable_json(out/'production_receipt.json',dict(schema_version='registered-paper-production-v2',
        request_sha256=file_digest(request),parameters=params,newly_generated=True,reused_garment=False,source_garment_assets=[],
        artifacts={p.relative_to(out).as_posix():file_digest(p) for p in out.rglob('*') if p.is_file()},
        scope='Fresh measured catalog papers and unwelded meshes; production alone is not autonomous or simulation acceptance.'))


def verify_production(out,request,binding):
    from .garment_library import CATALOG
    from .garment_outfit import compose_patterns,mesh_garment_owners
    q=load(request);r=load(out/'production_receipt.json');params=binding['parameters'];items=params['items']
    if (r['request_sha256']!=file_digest(request) or r['parameters']!=params or
            r.get('newly_generated') is not True or r.get('reused_garment') is not False or r.get('source_garment_assets')!=[]):
        raise ValueError('fresh catalog production provenance mismatch')
    jobs=[(out/'patterns/items'/i['id'],i) for i in items] if len(items)>1 else [(out/'patterns',items[0])]
    required={'mesh/stage.obj','mesh/panel_mesh.json','mesh/receipt.json','body_measurements.yaml',
        'body_profile_receipt.json','measurement_body_binding.json','garment_dimensions.json','initial_placement.json','patterns/receipt.json',
        'patterns/'+params['garment_style']+'/pattern.json'}
    for folder,item in jobs:
        required.update((p.relative_to(out).as_posix() for p in
            (folder/'receipt.json',folder/item['style']/'pattern.json',folder/item['style']/'resolved_design.json')))
    if not required.issubset(r['artifacts']):raise ValueError('incomplete catalog production inventory')
    for rel,sha in r['artifacts'].items():
        p=out/rel
        if p!=p.resolve() or out not in p.parents or file_digest(p)!=sha:raise ValueError('production artifact changed/redirected')
    generation=load(out/'patterns/receipt.json');mesh=load(out/'mesh/receipt.json')
    if len(items)>1:
        if generation['items']!=items:raise ValueError('outfit differs from bound intent')
        sources={i['id']:load(folder/i['style']/'pattern.json') for folder,i in jobs}
        if compose_patterns(items,sources)!=load(out/'patterns/outfit/pattern.json'):
            raise ValueError('outfit changed material panels or seams')
        if mesh_garment_owners(load(out/'mesh/panel_mesh.json')) is None:
            raise ValueError('missing outfit mesh ownership')
        if generation['component_receipts']!={i['id']:file_digest(folder/'receipt.json') for folder,i in jobs}:
            raise ValueError('component receipt binding changed')
    for folder,item in jobs:
        part=load(folder/'receipt.json')
        if [x['style'] for x in part['results']]!=[item['style']]:raise ValueError('wrong garment style')
        expected=dict(CATALOG[item['style']]);expected.update(item['design_overrides'])
        design=load(folder/item['style']/'resolved_design.json')
        for key,value in expected.items():
            leaf=design
            for field in key.split('.'):leaf=leaf[field]
            if leaf['v']!=value:raise ValueError('generated design parameter differs: '+key)
        if any(file_digest(p)!=sha for p,sha in part['sources'].items()):raise ValueError('component source changed')
    for mapping in (generation['sources'],mesh['inputs']):
        if any(file_digest(p)!=sha for p,sha in mapping.items()):raise ValueError('production source changed')
    if mesh['target_spacing_m']!=params['nominal_spacing_m'] or mesh['constraints']<=0:
        raise ValueError('resolution or seam coverage mismatch')
    measured=load(out/'body_profile_receipt.json');bound=load(out/'measurement_body_binding.json')
    parent,body,bundle=body_resources(q['runtime'],Path(q['repository']),params['body_profile'])
    if (measured['profile']!=legacy.BODY_PROFILE or measured['body_sha256']!=legacy.BODY_SHA or
            measured['body_measurements_sha256']!=file_digest(out/'body_measurements.yaml') or
            set(measured['measurements'])!=set(measured['provenance'])):
        raise ValueError('measurement identity/provenance mismatch')
    if (bound['profile']!=params['body_profile'] or bound['mapping_verified'] is not True or
            bound['measurement_body']!=dict(path=str(parent),sha256=file_digest(parent)) or
            bound['simulation_body']!=dict(path=str(body),sha256=file_digest(body)) or
            bound['bundle']!=(dict(path=str(bundle),sha256=file_digest(bundle)) if bundle else None)):
        raise ValueError('measurement/simulation body binding differs')
    if any(i['style']=='straight_pants' for i in items) and not measured.get('lower_body_sections'):
        raise ValueError('pants require per-run lower body sections')
    return r
