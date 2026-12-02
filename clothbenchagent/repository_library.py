"""Owner-maintained, explicit library selection, not live experiment learning.

The manifest pins membership and bytes. It contains reference documents only;
no directory-wide search of runs, candidate drivers, meshes or trajectories.
"""
from pathlib import Path
import re

from .contracts.strict_io import load,exact_fields
from .contracts.scene_package import digest,file_digest,immutable_json

MODES=('engineering','paper','cold')
KINDS=('repository_note','repository_profile','knowledge_snapshot')


def _sha(value):return isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) is not None


def default_selection(config_root):
    """Explicit maintenance pointer; resolved ONCE before campaign authority.

    Paper/cold callers do not consult this engineering convenience. Older
    manifests remain immutable when the next campaign selects a new version.
    """
    from .agent_workspace import safe_path,canonical_directory
    root=canonical_directory(Path(config_root).absolute())
    pointer=root/'engineering_library_current.json'
    if pointer.exists():
        canonical_directory(pointer)
        row=load(pointer,max_bytes=4096)
        exact_fields(row,{'schema_version','manifest','sha256'})
        if row['schema_version']!='engineering-library-selection-v1' or not _sha(row['sha256']):
            raise ValueError('versioned explicit default library selection required')
        target=safe_path(root,row['manifest'])
        chosen=read(target,row['sha256'])
        return dict(path=chosen['origin'],sha256=chosen['manifest_sha256'])
    legacy=root/'engineering_library/library.json'
    if legacy.exists():
        chosen=read(legacy)
        return dict(path=chosen['origin'],sha256=chosen['manifest_sha256'])
    return None


def read(path,expected_sha256=None):
    from .agent_workspace import canonical_directory,safe_path
    path=canonical_directory(Path(path).absolute())
    if expected_sha256 is not None and (not _sha(expected_sha256) or file_digest(path)!=expected_sha256):
        raise ValueError('library manifest differs from the selected experimental identity')
    row=load(path,max_bytes=256*1024)
    exact_fields(row,{'schema_version','description','entries'})
    if row['schema_version']!='engineering-library-v1' or not isinstance(row['description'],str) or not 1<=len(row['description'])<=2000:
        raise ValueError('bounded engineering library description required')
    if not isinstance(row['entries'],list) or len(row['entries'])>256:raise ValueError('at most 256 explicit reference documents')
    seen=set();entries=[]
    for entry in row['entries']:
        exact_fields(entry,{'kind','path','sha256','runtime_identity_digest'})
        if entry['kind'] not in KINDS or not _sha(entry['sha256']):raise ValueError('known reference kind and exact identity required')
        runtime=entry['runtime_identity_digest']
        if entry['kind']=='knowledge_snapshot':
            if runtime is not None:raise ValueError('snapshot contains its own per-reference applicability')
        elif not _sha(runtime):raise ValueError('repository references need explicit native identity')
        target=safe_path(path.parent,entry['path'],False)
        key=(entry['kind'],entry['sha256'])
        if key in seen:raise ValueError('duplicate library entry')
        seen.add(key);entries.append(dict(entry,absolute_path=str(target)))
    if sum(e['kind']=='knowledge_snapshot' for e in entries)>1:raise ValueError('select one frozen knowledge snapshot, not conflicting implicit merges')
    return dict(manifest=row,manifest_sha256=file_digest(path),origin=str(path),entries=entries)


def selection(path=None,mode='engineering',expected_sha256=None):
    if mode not in MODES:raise ValueError('known knowledge mode required')
    if mode=='cold':
        if path is not None or expected_sha256 is not None:raise ValueError('cold mode cannot import a library')
        return None
    if mode=='paper' and (path is None or expected_sha256 is None):
        raise ValueError('paper mode requires a pinned explicit library manifest hash')
    if path is None:
        if expected_sha256 is not None:raise ValueError('library hash without a selected manifest')
        return None
    return dict(read(path,expected_sha256),mode=mode)


def snapshot_path(selected):
    if selected is None:return None
    row=next((e for e in selected['entries'] if e['kind']=='knowledge_snapshot'),None)
    if row is None:return None
    path=Path(row['absolute_path'])
    if file_digest(path)!=row['sha256']:raise ValueError('selected knowledge snapshot changed')
    from .experience.store import read_snapshot
    read_snapshot(path)
    return path


def install(workspace):
    """Before any execution, import matching facts through existing validators.

    A stale engineering fact becomes an explicit investigation gap. A pinned
    paper selection fails preparation instead of silently changing its inputs.
    """
    selected=workspace.authority.get('reference_library')
    if not selected:return None
    if workspace.jobs():raise ValueError('library preparation must precede candidate execution')
    saved=workspace.owner/'library_preparation.json'
    if saved.exists():
        row=load(saved,max_bytes=256*1024)
        if row['selection_digest']!=digest(selected):raise ValueError('library preparation identity changed')
        if row['status']!='PREPARED':raise ValueError('pinned paper library references unavailable; see evidence/library_preparation.json')
        return row
    from .workspace_knowledge import import_note
    from .experience.repository import import_profile
    from .repository_environment import identity as runtime_identity
    runtime=runtime_identity(workspace);imported=[];unavailable=[];other=[]
    for entry in selected['entries']:
        if entry['kind']=='knowledge_snapshot':continue  # create() already freezes this content.
        public={k:v for k,v in entry.items() if k!='absolute_path'}
        if entry['runtime_identity_digest']!=runtime:
            other.append(dict(public,status='OTHER_RUNTIME_NOT_APPLICABLE'));continue
        try:
            from .agent_workspace import canonical_directory
            path=canonical_directory(Path(entry['absolute_path']))
            if file_digest(path)!=entry['sha256']:raise ValueError('library reference document changed')
            result=import_note(workspace,path) if entry['kind']=='repository_note' else import_profile(workspace,path)
            imported.append(dict(public,result=result,status='IMPORTED_SCOPE_REQUIRES_JUDGMENT'))
        except (ValueError,OSError) as exc:
            unavailable.append(dict(public,status='INVESTIGATE_STALE_OR_UNAVAILABLE',error=type(exc).__name__+': '+str(exc)))
    row=dict(schema_version='library-preparation-v1',selection_digest=digest(selected),mode=selected['mode'],
        manifest_sha256=selected['manifest_sha256'],imported=imported,unavailable=unavailable,other_runtimes=other,
        status='BLOCKED_PINNED_REFERENCE_UNAVAILABLE' if unavailable and selected['mode']=='paper' else 'PREPARED',
        target_drivers_imported=False,target_assets_imported=False,
        scope='Current citations/builds revalidated. Reference availability is not adoption or target parameter suitability.')
    immutable_json(saved,row)
    immutable_json(workspace.root/'evidence/library_preparation.json',row)
    if row['status']!='PREPARED':raise ValueError('pinned paper library references unavailable; see evidence/library_preparation.json')
    return row


def publish(output,snapshot=None,workspaces=(),profiles=(),description='Owner-selected engineering references; no target answers.'):
    """Explicit maintenance step. Never called by the experiment scheduler.

    ``profiles`` contains (selection_file, registered_runtime_digest) pairs.
    Workspaces contribute source-referenced notes only, not full drivers.
    Existing frozen experiments need not match today's implementation version;
    their note/source identity is checked independently and rechecked on use.
    """
    from .agent_workspace import Workspace,canonical_directory
    from .workspace_knowledge import validate
    from .repository_environment import identity as runtime_identity
    from .experience.store import read_snapshot
    from .contracts.strict_io import canonical
    output=canonical_directory(Path(output).absolute())
    if output.exists():raise ValueError('publish to a fresh library directory; never replace an active selection')
    payloads=[]
    if snapshot is not None:
        path=canonical_directory(Path(snapshot).absolute());read_snapshot(path)
        payloads.append(('knowledge_snapshot',path.read_bytes(),None))
    for root in workspaces:
        w=Workspace(canonical_directory(Path(root).absolute()))
        for path in sorted((w.owner/'repository_notes').glob('*.json')):
            row=load(path,max_bytes=64*1024)
            if (row.get('schema_version')!='repository-note-v1' or row.get('source_workspace_digest')!=digest(w.authority)
                    or row.get('runtime_identity_digest')!=runtime_identity(w)):
                raise ValueError('historical repository note identity changed')
            note=validate(w,row['note'])
            for source in note['sources']:
                if w.authority['source_inventory'].get(source['path'][7:],{}).get('sha256')!=source['sha256']:
                    raise ValueError('historical note does not bind its frozen source inventory')
            payloads.append(('repository_note',canonical(row)+b'\n',row['runtime_identity_digest']))
    for path,runtime in profiles:
        if not _sha(runtime):raise ValueError('profile selection requires registered runtime identity')
        path=canonical_directory(Path(path).absolute());row=load(path,max_bytes=64*1024)
        exact_fields(row,{'registry_root','profile_id','profile_version','roots'})
        payloads.append(('repository_profile',canonical(row)+b'\n',runtime))
    if len(payloads)>256:raise ValueError('library document allowance exceeded')
    import hashlib
    output.mkdir(parents=True);(output/'entries').mkdir();entries=[];seen=set()
    for kind,data,runtime in payloads:
        sha=hashlib.sha256(data).hexdigest();key=(kind,sha)
        if key in seen:continue
        seen.add(key);name='entries/'+sha+'.json'
        target=output/name
        if not target.exists():
            with target.open('xb') as stream:stream.write(data)
        entries.append(dict(kind=kind,path=name,sha256=sha,runtime_identity_digest=runtime))
    immutable_json(output/'library.json',dict(schema_version='engineering-library-v1',description=description,entries=entries))
    return read(output/'library.json')
