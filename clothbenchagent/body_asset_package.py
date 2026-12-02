"""Local, hash-checked default human assets, separate from solver checkouts.

Packaging changes locations only. Original licenses and provenance are retained;
the package does not assert redistribution permission for third-party motions.
"""
import copy
from pathlib import Path
import shutil

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from .garment_public_entry import DEFAULT_BODY

SCHEMA = 'framework-human-assets-v1'
BUNDLE_SCHEMA = 'framework-body-component-variant-v1'
# Reviewed asset identity, independent of absolute location. Without this pin,
# rewriting both a copied motion and its self-reported hash could replace the
# default action before a trial is frozen. This is data identity, not fit logic.
SEQUENCE_SHA = 'cdc5ff8e61841ee41dc2f305a482d9f5c5ea32902cb5171254b1bc136178172c'


def sequence_identity(rows):
    return digest([dict(source_frame=row['source_frame'],source=row['source']['sha256'],
                        derived=row['derived']['sha256']) for row in rows])


def canonical(path):
    path=Path(path)
    if not path.is_absolute() or path!=path.resolve():
        raise ValueError('canonical asset path required')
    return path


def load_package(path):
    """Validate installed inventory without depending on historical run paths."""
    from .sewn_garment_plan import BODY_SHA
    from .sewn_catalog_plan import NO_HAIR_SHA
    path=canonical(path);root=path.parent;record=load(path)
    if record.get('schema_version')!=SCHEMA or record.get('id')!=DEFAULT_BODY:
        raise ValueError('unregistered human asset package')
    if record.get('bundle')!='body_motion_bundle.json' or record.get('motion_aliases')!={'dance_v1':'Rumba_Dancing'}:
        raise ValueError('unregistered asset layout or motion alias')
    inventory=record.get('files')
    expected={'body.obj','measurement_body.obj','body_motion_bundle.json',
              'provenance/original_bundle.json','provenance/upstream_LICENSE'}
    for i in range(80):
        expected.add('Rumba_Dancing/shell%d.obj'%i)
        expected.add('reference/Projects/FEMShell/input/Rumba_Dancing/shell%d.obj'%i)
    if not isinstance(inventory,dict) or set(inventory)!=expected:
        raise ValueError('incomplete or unexpected human asset inventory')
    files={str(path):file_digest(path)}
    for relative,sha in inventory.items():
        child=root/relative
        if child!=child.resolve() or file_digest(child)!=sha:
            raise ValueError('human asset changed or redirected: '+relative)
        files[str(child)]=sha
    if inventory['body.obj']!=NO_HAIR_SHA or inventory['measurement_body.obj']!=BODY_SHA:
        raise ValueError('registered human identity mismatch')
    bundle=root/record['bundle'];data=load(bundle)
    if (data.get('schema_version')!=BUNDLE_SCHEMA or data.get('reference_repository')!='reference'
            or data.get('body')!=dict(path=str(root/'body.obj'),sha256=NO_HAIR_SHA)
            or data.get('source_body')!=dict(path=str(root/'measurement_body.obj'),sha256=BODY_SHA)
            or set(data.get('sequences',{}))!={'Rumba_Dancing'}
            or len(data['sequences']['Rumba_Dancing'])!=80):
        raise ValueError('human bundle is not bound to installed assets')
    geometry={p:sha for p,sha in files.items() if p.endswith('.obj')}
    if data.get('inputs')!=geometry:
        raise ValueError('human bundle geometry inventory mismatch')
    if sequence_identity(data['sequences']['Rumba_Dancing'])!=SEQUENCE_SHA:
        raise ValueError('registered default motion identity mismatch')
    for i,row in enumerate(data['sequences']['Rumba_Dancing']):
        if row.get('source_frame')!=i:raise ValueError('noncontiguous asset motion')
        for key,relative in (
                ('source','reference/Projects/FEMShell/input/Rumba_Dancing/shell%d.obj'%i),
                ('derived','Rumba_Dancing/shell%d.obj'%i)):
            if row.get(key)!=dict(path=str(root/relative),sha256=inventory[relative]):
                raise ValueError('motion reference outside installed package')
    return dict(manifest=path,bundle=bundle,body=root/'body.obj',
                measurement_body=root/'measurement_body.obj',files=files,record=record)


def install(source_bundle,repository,output):
    """Copy already verified geometry, retaining old evidence unmodified."""
    from .cipc_body_variant import verify,checked_file,SCHEMA as LEGACY_SCHEMA
    from .sewn_garment_plan import BODY_SHA
    from .sewn_catalog_plan import NO_HAIR_SHA
    source_bundle=canonical(source_bundle);repository=canonical(repository);output=canonical(output)
    if output.exists():raise ValueError('fresh human asset directory required; no overwrite')
    source=load(source_bundle)
    if (source.get('schema_version')!=LEGACY_SCHEMA or source['body']['sha256']!=NO_HAIR_SHA
            or source['source_body']['sha256']!=BODY_SHA
            or set(source['sequences'])!={'Rumba_Dancing'} or len(source['sequences']['Rumba_Dancing'])!=80):
        raise ValueError('only the reviewed default human and80poses may be installed')
    verify(source_bundle,checked_file(source['body']),'Rumba_Dancing',80,repository)
    if sequence_identity(source['sequences']['Rumba_Dancing'])!=SEQUENCE_SHA:
        raise ValueError('registered default motion identity mismatch')
    license_path=repository/'LICENSE'
    if not license_path.is_file():raise ValueError('upstream license record missing')
    sources={source_bundle:'provenance/original_bundle.json',license_path:'provenance/upstream_LICENSE',
             checked_file(source['body']):'body.obj',checked_file(source['source_body']):'measurement_body.obj'}
    for row in source['sequences']['Rumba_Dancing']:
        i=row['source_frame']
        sources[checked_file(row['source'])]='reference/Projects/FEMShell/input/Rumba_Dancing/shell%d.obj'%i
        sources[checked_file(row['derived'])]='Rumba_Dancing/shell%d.obj'%i
    original_hashes={str(p):file_digest(p) for p in sources}
    output.mkdir(parents=True)
    replacements={}
    for origin,relative in sources.items():
        target=output/relative;target.parent.mkdir(parents=True,exist_ok=True)
        with origin.open('rb') as src,target.open('xb') as dst:shutil.copyfileobj(src,dst)
        if file_digest(target)!=original_hashes[str(origin)] or file_digest(origin)!=original_hashes[str(origin)]:
            raise ValueError('asset changed while copying; incomplete output retained for diagnosis')
        replacements[str(origin)]=dict(path=str(target),sha256=file_digest(target))
    bundle=copy.deepcopy(source)
    bundle.update(schema_version=BUNDLE_SCHEMA,reference_repository='reference',
                  source_body=replacements[source['source_body']['path']],body=replacements[source['body']['path']])
    for row in bundle['sequences']['Rumba_Dancing']:
        for key in ('source','derived'):row[key]=replacements[row[key]['path']]
    bundle['inputs']={r['path']:r['sha256'] for r in replacements.values() if r['path'].endswith('.obj')}
    bundle['scope']='Location-only packaging of reviewed body/motion projection; no geometry, topology or animation changes. See retained original provenance.'
    immutable_json(output/'body_motion_bundle.json',bundle)
    manifest=immutable_json(output/'manifest.json',dict(schema_version=SCHEMA,id=DEFAULT_BODY,
        display_name='默认成年人体（无头发）',bundle='body_motion_bundle.json',motion_aliases={'dance_v1':'Rumba_Dancing'},
        files={p.relative_to(output).as_posix():file_digest(p) for p in output.rglob('*') if p.is_file()},
        original_sources=original_hashes,
        attribution=dict(body_and_motion='Codim-IPC input assets; original paths/hashes retained',
            projection='Framework whole-component hair removal; retained coordinates unchanged',
            redistribution='Local use only. Copied repository license is provenance, not a determination of third-party body/motion redistribution rights.')))
    installed=load_package(manifest)
    verify(installed['bundle'],installed['body'],'Rumba_Dancing',80,repository)
    return dict(id=DEFAULT_BODY,manifest=str(manifest),files=len(installed['files']),
                bytes=sum(Path(p).stat().st_size for p in installed['files']),
                geometry_unchanged=True,projection_verified=True)
