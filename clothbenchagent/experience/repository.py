"""Index existing repository profiles/notes without promoting new native facts."""
from pathlib import Path
from ..contracts.strict_io import exact_fields,load
from ..contracts.scene_package import file_digest,digest,immutable_json
from .records import validate
from ..repository_environment import identity as runtime_identity


def note_card(note,runtime,origin):
    return validate(dict(schema_version='engineering-experience-v1',kind='repository_fact',title=note['topic'],
        statement=note['claim'],modules=['runtime_environment'],tags=[note['topic'],'repository_note'],
        conditions=note['scope'],limitations=note['limitations'],status='observed',
        origin=dict(author='unknown',description=origin+'; source-referenced author claim, authorship is not inferred from storage location'),
        evidence=[dict(dataset_id='authorized_workspace_source',path=r['path'][7:],sha256=r['sha256']) for r in note['sources']],
        applicability=dict(stages=['PREPARING','READY','EVALUATING','REPAIRING'],source_groups=['explicit_repository_notes'],
            runtime_identity_digest=runtime),case_record=None))


def import_profile(workspace,spec_path):
    """Owner-selected registry record, verified using the existing registry validator."""
    from ..contracts.repository_profile import load_registered_repository_profile
    if workspace.authority.get('knowledge_mode')=='cold':raise ValueError('cold mode excludes historical repository profiles')
    spec=load(spec_path,max_bytes=64*1024);exact_fields(spec,{'registry_root','profile_id','profile_version','roots'})
    if workspace.jobs():raise ValueError('repository profiles must be selected before candidate execution')
    profile=load_registered_repository_profile(spec['registry_root'],spec['profile_id'],spec['profile_version'],spec['roots'])
    native=workspace.authority.get('native')
    environment=workspace.authority.get('repository_environment')
    if not native and not environment:raise ValueError('verified profile use needs an explicitly granted repository environment or native runtime')
    artifacts=profile['artifacts']
    if environment:
        from ..repository_environment import verify
        verify(environment)
        source_root=Path(spec['roots'][profile['repository']['source_root']]).resolve()
        if source_root!=Path(environment['repository']):
            raise ValueError('repository profile belongs to a different granted repository root')
        current_build=set(environment['files'].values())
        if not any(a['basis']=='build' and a['sha256'] in current_build for a in artifacts.values()):
            raise ValueError('repository profile does not bind the granted environment')
    else:
        binary=native['identity']['binary_sha256']
        if not any(a['sha256']==binary and a['basis']=='build' for a in artifacts.values()):
            raise ValueError('repository profile does not bind the current native binary')
        current_build=set(native.get('files',{}).values())|{binary}
    if any(a['basis']=='build' and a['sha256'] not in current_build for a in artifacts.values()):
        raise ValueError('repository profile build dependency is outside current native registration; binary equality alone is insufficient')
    # Without a proof of dependency independence, all profile build artifacts
    # stay required. Their current bytes were revalidated by the existing loader.
    records={};root=Path(spec['registry_root'])/spec['profile_id']/spec['profile_version'];profile_path=root/'profile.json'
    refs=[dict(dataset_id='selected_repository_registry',path=spec['profile_id']+'/'+spec['profile_version']+'/profile.json',sha256=file_digest(profile_path))]
    for collection in ('interfaces','metrics'):
        for key,row in profile[collection].items():
            if row['status']!='verified':continue
            value=dict(schema_version='engineering-experience-v1',kind='repository_fact',title=collection+':'+key,
                statement=row['meaning'],modules=['material_mapping' if collection=='interfaces' else 'evidence_delivery'],
                tags=[collection,key],conditions='; '.join(row['prerequisites']) or 'Only the original profile validation scope.',
                limitations='; '.join(row['limitations']+profile['repository']['limitations']) or 'Does not establish target scene readiness.',
                status='validated_within_scope',origin=dict(author='unknown',description='Existing registered profile '+profile['profile_id']+' '+profile['profile_version']+'; not newly discovered or validated by this task.'),
                evidence=refs,applicability=dict(stages=['PREPARING','READY','EVALUATING','REPAIRING'],
                    source_groups=['explicit_repository_profiles'],runtime_identity_digest=runtime_identity(workspace)),case_record=None)
            validate(value);records[digest(value)]=value
    retained=dict(schema_version='workspace-repository-profile-reference-v1',cards=records,
        profile_sha256=file_digest(profile_path),registration_sha256=file_digest(root/'registration.json'),
        runtime_identity_digest=runtime_identity(workspace),readiness=profile['readiness'],gaps=profile['gaps'],
        dependencies={str(Path(spec['roots'][r['root']])/r['path']):r['sha256'] for r in
            list(profile['source_refs'].values())+list(profile['artifacts'].values())},
        scope='Existing validated meanings only. No old candidate program, generated asset or trajectory is supplied.')
    key=digest(retained);folder=workspace.owner/'repository_profiles';folder.mkdir(exist_ok=True)
    if not (folder/(key+'.json')).exists():immutable_json(folder/(key+'.json'),retained)
    return dict(reference_id=key,profile_sha256=retained['profile_sha256'],cards=len(records),readiness=retained['readiness'])


def record_cards(workspace, record):
    """One shared eligibility check for local, imported and inherited facts."""
    from ..workspace_knowledge import validate as validate_note
    row=record['row'];runtime=runtime_identity(workspace)
    if row['runtime_identity_digest']!=runtime:raise ValueError('native identity changed')
    if record['kind'] in ('repository_notes','knowledge_imports'):
        note=validate_note(workspace,row['note'])
        card=note_card(note,runtime,'Explicit '+record['kind'])
        return {digest(card):card}
    if record['kind']=='repository_profiles':
        for source,sha in row['dependencies'].items():
            if Path(source).is_symlink() or file_digest(source)!=sha:
                raise ValueError('profile source/build/evidence changed or missing')
        for key,card in row['cards'].items():
            if key!=digest(validate(card)):raise ValueError('profile-derived fact identity changed')
            if card['kind']!='repository_fact' or card['applicability'].get('runtime_identity_digest')!=runtime:
                raise ValueError('profile contains non-repository or unrelated runtime facts')
        return row['cards']
    raise ValueError('unknown repository reference kind')


def references(workspace):
    """Sources are selected records, never a directory-wide experiment search."""
    from ..repository_knowledge_transfer import collect
    from ..workspace_knowledge import dependency_state
    records,unavailable=collect(workspace)
    cards={};bindings=[]
    dependencies,current=dependency_state(workspace)
    for record in records:
        bindings.append(digest(record))
        try:
            if not current:raise ValueError('current native source/build dependency changed')
            cards.update(record_cards(workspace,record))
        except (ValueError,OSError,KeyError,TypeError) as exc:
            unavailable.append(dict(reference=record['origin'],reason=str(exc)))
    return dict(cards=cards,bindings=bindings,unavailable=unavailable,
        inherited=bool(workspace.authority.get('repository_knowledge')),record_count=len(records),
        dependencies=sorted(dependencies),runtime_current=current)
