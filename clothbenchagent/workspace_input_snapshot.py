"""Read-only access to retained job inputs, NEVER a read of changing work files."""
import shutil
import tempfile
import zipfile
from pathlib import Path

from .contracts.scene_package import digest,file_digest,immutable_json
from .contracts.strict_io import load


def export_inputs(workspace,job,paths):
    from .workspace_progress import job_folder
    from .agent_workspace import relative_path,safe_path,inventory
    folder=job_folder(workspace,job);spec=load(folder/'spec.json')
    if spec.get('authority_digest')!=digest(workspace.authority):raise ValueError('input snapshot belongs to another workspace')
    if not isinstance(paths,list) or not 1<=len(paths)<=16 or any(not isinstance(p,str) for p in paths) or len(set(paths))!=len(paths):
        raise ValueError('1..16 distinct explicit work input paths required')
    names={}
    for path in paths:
        rel=relative_path(path)
        if len(rel.parts)<2 or rel.parts[0]!='work':raise ValueError('snapshot reads only registered work inputs')
        name='/'.join(rel.parts[1:])
        if name not in spec['input_inventory']:raise ValueError('not an input of this job: '+path)
        names[path]=name
    maximum=min(64*1024**2,workspace.limits['max_work_bytes'])
    size=sum(spec['input_inventory'][k]['bytes'] for k in names.values())
    if size>maximum:raise ValueError('selected input snapshot exceeds bounded export grant')
    identity=dict(job=job,spec_sha256=file_digest(folder/'spec.json'),
        inputs={p:spec['input_inventory'][k] for p,k in sorted(names.items())})
    destination=workspace.root/'evidence'/('input_'+job+'_'+digest(identity)[:16])
    if destination.exists():
        manifest=load(safe_path(destination,'identity.json'))
        if manifest['identity']!=identity:raise ValueError('input snapshot identity changed')
        if set(manifest['files'])!=set(names):raise ValueError('input snapshot coverage changed')
        for path,row in manifest['files'].items():
            expected='evidence/'+destination.name+'/files/'+names[path]
            if row['path']!=expected or file_digest(safe_path(workspace.root,row['path']))!=identity['inputs'][path]['sha256']:
                raise ValueError('exported input snapshot changed')
        return manifest
    # Avoid multiplying large evidence exports indefinitely. This shares the
    # existing workspace evidence allowance, not a hidden new unlimited cache.
    existing=inventory(workspace.root/'evidence',workspace.limits)
    if sum(v['bytes'] for v in existing.values())+size+32768>workspace.limits['max_work_bytes']:
        raise ValueError('input snapshot would exceed evidence allowance')
    if len(existing)+len(paths)+1>workspace.limits['max_work_files']:raise ValueError('input snapshot file allowance exceeded')
    # Only this operation's private temporary directory is cleaned on failure.
    # No partially copied file becomes visible as evidence.
    with tempfile.TemporaryDirectory(prefix='input_export_',dir=str(workspace.owner)) as temporary:
        payload=Path(temporary)/'payload';payload.mkdir()
        return _copy(workspace,folder,payload,destination,spec,identity,names,existing)


def _copy(workspace,folder,temp,destination,spec,identity,names,existing):
    from .agent_workspace import safe_path,inventory
    archive=safe_path(folder,'candidate_sources.zip');files={}
    if file_digest(archive)!=spec.get('candidate_sources_sha256'):raise ValueError('retained source archive changed')
    components={};retained=folder/'component_input_snapshot.json'
    if retained.exists():
        record=load(retained);call=spec.get('component_call') or {}
        if record['request_sha256']!=call.get('request_sha256') or set(record['files'])!=set(call.get('inputs',{})):
            raise ValueError('component input snapshot disagrees with job request')
        for name,row in record['files'].items():
            if row['sha256']!=call['inputs'][name]['sha256']:raise ValueError('component input snapshot identity changed')
        components=record['files']
    # Do not extract archive paths. Resolve only the exact requested input names.
    with zipfile.ZipFile(str(archive)) as z:
        members=z.namelist()
        if len(set(members))!=len(members):raise ValueError('ambiguous input source archive')
        for path,name in sorted(names.items()):
            expected=spec['input_inventory'][name];target=temp/'files'/name;target.parent.mkdir(parents=True,exist_ok=True)
            frozen=(spec.get('native_assets') or {}).get(path) or (spec.get('auxiliary_assets') or {}).get(path)
            input_directory='inputs';frozen_origin='frozen_native_input'
            if frozen is None and path in components:
                frozen=components[path];input_directory='component_inputs';frozen_origin='frozen_component_input'
            if name in members:
                info=z.getinfo(name)
                if info.file_size!=expected['bytes']:raise ValueError('archived input size mismatch')
                with z.open(name) as src,target.open('xb') as dst:shutil.copyfileobj(src,dst)
                origin='candidate_source_archive'
            elif frozen:
                if frozen['sha256']!=expected['sha256']:raise ValueError('frozen mesh differs from job input')
                src=Path(frozen['path'])
                if src.parent!=folder/input_directory:raise ValueError('frozen asset outside job input directory')
                src=safe_path(folder,input_directory+'/'+src.name)
                if src.stat().st_size!=expected['bytes'] or file_digest(src)!=expected['sha256']:raise ValueError('frozen asset changed')
                with src.open('rb') as stream,target.open('xb') as dst:shutil.copyfileobj(stream,dst)
                origin=frozen_origin
            else:
                raise ValueError('input bytes were not retained; live work is not a snapshot: '+path)
            if file_digest(target)!=expected['sha256']:raise ValueError('input snapshot digest mismatch')
            files[path]=dict(path='evidence/'+destination.name+'/files/'+name,sha256=expected['sha256'],bytes=expected['bytes'],origin=origin)
    manifest=dict(identity=identity,files=files,read_only=True,
        scope='Original retained job inputs, not current solver state or live work; unavailable inputs are not substituted.')
    immutable_json(temp/'identity.json',manifest)
    # Include the actual manifest in per-file and combined evidence quotas,
    # not only the input byte count and conservative preflight reservation.
    published=inventory(temp,workspace.limits)
    if (sum(r['bytes'] for r in published.values())+sum(r['bytes'] for r in existing.values())>workspace.limits['max_work_bytes'] or
            len(published)+len(existing)>workspace.limits['max_work_files']):
        raise ValueError('input snapshot would exceed evidence allowance')
    temp.rename(destination)
    return manifest
