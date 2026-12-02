"""Immutable candidate intake, not a second registry or a self-certification API.

Candidate code is copied as bytes and NEVER imported in this process. Formal
admission must later consume independent validation artifacts and the existing
repository profile. A submitted manifest, successful process, or model claim
cannot transition a bundle out of DRAFT.
"""
from pathlib import Path
import re
import tempfile

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.atomic_publication import lock

SCHEMA = 'repository-adapter-bundle-v1'
EXECUTABLE_SCHEMA = 'repository-adapter-bundle-v2'
STATES = ('DRAFT', 'BASE_VALIDATED', 'TRIAL_ADMITTED', 'E2E_VALIDATED',
          'REUSE_VALIDATED', 'REGISTERED', 'STALE')
MAX_BYTES = 8*1024**2


def document_contract(schema=EXECUTABLE_SCHEMA):
    from .workspace_submission_schema import adapter_bundle
    return adapter_bundle(schema)


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_.-]{0,99}', value):
        raise ValueError('bounded lower-case identifier required')


def _texts(value, label, maximum=64):
    if not isinstance(value, list) or len(value)>maximum or any(
            not isinstance(s,str) or not s.strip() or len(s.encode())>4000 for s in value):
        raise ValueError('bounded strings required: '+label)


def validate(workspace, value):
    from .agent_workspace import relative_path
    from .repository_environment import verify
    strict_io.validate_data(value)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'adapter_submit',value)
    if not isinstance(value, dict) or value.get('schema_version') not in (SCHEMA, EXECUTABLE_SCHEMA):
        raise ValueError('unknown adapter bundle schema')
    strict_io.exact_fields(value, set(document_contract(value['schema_version'])['required']))
    _identifier(value['adapter_id'])
    if not isinstance(value['version'],str) or not re.fullmatch(r'\d+\.\d+\.\d+',value['version']):
        raise ValueError('explicit semantic adapter version required')
    environment=workspace.authority.get('repository_environment')
    if environment is None:
        raise ValueError('adapter intake requires a repository environment, not a preintegrated port')
    verify(environment)
    if value['environment_identity']!=environment['identity']:
        raise ValueError('adapter belongs to another repository environment')
    files=value['files'];payload={};total=0
    if not isinstance(files,dict) or not 1<=len(files)<=128:
        raise ValueError('bounded explicit adapter files required')
    for name,sha in files.items():
        rel=relative_path(name)
        if rel.parts[0]!='work' or rel.suffix.lower() not in ('.py','.cpp','.c','.h','.hpp','.json','.md','.txt','.cmake','.sh','.toml','.yaml','.yml'):
            raise ValueError('bundle files are work/ source/config, not assets, trajectories or owner files')
        path=workspace.file(name)
        if not path.is_file() or path.stat().st_size>MAX_BYTES:
            raise ValueError('bounded regular adapter file required')
        with path.open('rb') as stream:data=stream.read(MAX_BYTES+1)
        total+=len(data)
        if total>MAX_BYTES:
            raise ValueError('adapter source bundle byte grant exceeded')
        import hashlib
        if not isinstance(sha,str) or hashlib.sha256(data).hexdigest()!=sha:
            raise ValueError('adapter file changed before submission: '+name)
        payload[name]=data
    entries=value['entrypoints']
    if not isinstance(entries,dict) or not 1<=len(entries)<=16:
        raise ValueError('explicit entrypoint files required')
    for name,path in entries.items():
        _identifier(name)
        if not isinstance(path,str) or path not in files:
            raise ValueError('entrypoint must refer to a bundled file')
    if value['schema_version'] == EXECUTABLE_SCHEMA:
        from .repository_adapter_protocol import execution_contract
        execution_contract(value['execution'], files, entries, payload)
    capabilities=value['capabilities']
    if not isinstance(capabilities,list) or not 1<=len(capabilities)<=64:
        raise ValueError('bounded capability claims required')
    ids=set()
    for row in capabilities:
        strict_io.exact_fields(row,{'id','prerequisites','limitations'})
        _identifier(row['id'])
        if row['id'] in ids:
            raise ValueError('duplicate capability')
        ids.add(row['id'])
        _texts(row['prerequisites'],'prerequisites');_texts(row['limitations'],'limitations')
        for name in row['prerequisites']:_identifier(name)
    # Dependencies may name an environmental capability not implemented by
    # this bundle; they remain unresolved claims until independent validation.
    refs=value['source_refs']
    if not isinstance(refs,list) or not 1<=len(refs)<=64:
        raise ValueError('source-grounded adapter proposal required')
    for row in refs:
        strict_io.exact_fields(row,{'path','sha256','start','end'})
        rel=relative_path(row['path'])
        if rel.parts[0]!='source':raise ValueError('source references must address source/')
        if len(rel.parts)<3 or rel.parts[1] in ('task','runtime','knowledge','geometry_reference','adaptation','components','observation_contract','revision'):
            raise ValueError('cite repository source, not framework instructions or target requirements')
        path=workspace.file(row['path'])
        item=workspace.authority['source_inventory'].get('/'.join(rel.parts[1:]))
        if item is None or row['sha256']!=item['sha256'] or file_digest(path)!=row['sha256']:
            raise ValueError('adapter source reference changed or not authorized')
        if type(row['start']) is not int or type(row['end']) is not int or not 1<=row['start']<=row['end']<=len(path.read_text().splitlines()):
            raise ValueError('source line range outside actual file')
    plan=value['validation_plan']
    if not isinstance(plan,list) or not 1<=len(plan)<=64:
        raise ValueError('bounded discriminating validation plan required')
    tests=set();covered=set()
    for row in plan:
        strict_io.exact_fields(row,{'id','capability_ids','question','positive_expectation','negative_expectation'})
        _identifier(row['id'])
        if row['id'] in tests:raise ValueError('duplicate validation case')
        tests.add(row['id']);_texts(row['capability_ids'],'capability_ids')
        if not row['capability_ids'] or not set(row['capability_ids'])<=ids:
            raise ValueError('validation case must address declared capabilities')
        covered.update(row['capability_ids'])
        _texts([row[k] for k in ('question','positive_expectation','negative_expectation')],'test expectations')
    if covered!=ids:raise ValueError('every capability needs a proposed distinguishing test')
    _texts(value['limitations'],'limitations')
    if len(strict_io.canonical(value))>256*1024:raise ValueError('bounded manifest required')
    return payload


def retained(workspace, key, executable=False):
    """Verify immutable bytes without requiring the mutable work copy to exist."""
    from .agent_workspace import relative_path
    from .repository_environment import verify
    if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
        raise ValueError('explicit adapter bundle digest required')
    base = workspace.owner/'adapter_candidates'/key
    if any(p.is_symlink() for p in (base,) + tuple(base.parents)):
        raise ValueError('redirected retained adapter')
    manifest = strict_io.load(base/'manifest.json', max_bytes=256*1024)
    receipt = strict_io.load(base/'receipt.json')
    if digest(manifest) != key or receipt['bundle_digest'] != key or receipt['authority_digest'] != digest(workspace.authority):
        raise ValueError('retained adapter identity changed')
    cfg = workspace.authority.get('repository_environment')
    if cfg is None or manifest['environment_identity'] != cfg['identity']:
        raise ValueError('retained adapter environment differs')
    verify(cfg)
    actual = set()
    for path in (base/'files').rglob('*'):
        if path.is_symlink(): raise ValueError('redirected retained adapter file')
        if path.is_file(): actual.add(path.relative_to(base/'files').as_posix())
    if actual != set(manifest['files']):
        raise ValueError('retained adapter dependency inventory changed')
    for name, sha in manifest['files'].items():
        rel = relative_path(name)
        path = strict_io.confined(base/'files', rel.as_posix())
        if file_digest(path) != sha:
            raise ValueError('retained adapter file changed: ' + name)
    if executable and manifest['schema_version'] != EXECUTABLE_SCHEMA:
        raise ValueError('legacy draft has no executable task contract; submit a new v2 bundle, do not rewrite history')
    return manifest, base


def submit(workspace, value, _validation_origin=None):
    if workspace.running():raise ValueError('wait for active jobs before freezing adapter inputs')
    from .workspace_decisions import proposal
    value=proposal(workspace,value,max_bytes=256*1024)
    payload=validate(workspace,value)
    base=workspace.owner/'adapter_candidates'
    base.mkdir(exist_ok=True)
    key=digest(value)
    result=dict(schema_version='adapter-candidate-receipt-v1',bundle_digest=key,
        adapter_id=value['adapter_id'],version=value['version'],state='DRAFT',
        environment_identity=value['environment_identity'],authority_digest=digest(workspace.authority),
        author_origin='candidate_workspace_submission',
        authorship_scope='submission provenance, NOT proof of model-only authorship or absence of reused answers',
        capability_states={r['id']:'DRAFT' for r in value['capabilities']},
        validation_status='NOT_RUN',trial_admitted=False,scene_accepted=False,
        next_action='Independent base verification must precede trial admission. Do not invoke a legacy target port as a substitute.')
    if _validation_origin is not None:
        # Owner-only caller. The model-facing adapter_submit contract accepts
        # document only and cannot select provenance or execution authority.
        if (strict_io.load(workspace.owner/'validation_replay_origin.json')!=_validation_origin or
                _validation_origin['bundle_digest']!=key or _validation_origin['model_invocations']!=0 or
                _validation_origin['role']!='validation_only_not_target_child'):
            raise ValueError('invalid owner validation replay provenance')
        result.update(author_origin='owner_replay_of_immutable_candidate',
            authorship_scope='Exact historical candidate bytes, externally replayed for validation; NOT a new internal-Agent trial.',
            validation_replay_source=_validation_origin)
    with lock(base/'.publication.lock'):
        dest=base/key
        if dest.exists():
            if strict_io.load(dest/'manifest.json')!=value or strict_io.load(dest/'receipt.json')!=result:
                raise ValueError('immutable adapter candidate collision')
            for name,sha in value['files'].items():
                if file_digest(dest/'files'/name)!=sha:raise ValueError('retained candidate changed')
        else:
            for old in base.glob('*/manifest.json'):
                if old.parent.name.startswith('.'):continue
                row=strict_io.load(old)
                if row['adapter_id']==value['adapter_id'] and row['version']==value['version'] and row!=value:
                    raise ValueError('adapter version is immutable; submit an explicitly new version')
            if len([p for p in base.glob('*/manifest.json') if not p.parent.name.startswith('.')])>=128:
                raise ValueError('adapter candidate allowance exhausted')
            staging=Path(tempfile.mkdtemp(prefix='.pending-',dir=str(base)))
            for name,data in payload.items():
                target=staging/'files'/name;target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as stream:stream.write(data)
            immutable_json(staging/'manifest.json',value)
            immutable_json(staging/'receipt.json',result)
            staging.rename(dest)
    evidence=workspace.root/'evidence/adapter_candidates';evidence.mkdir(exist_ok=True)
    if not (evidence/(key+'.json')).exists():immutable_json(evidence/(key+'.json'),result)
    return dict(result,evidence_path='evidence/adapter_candidates/'+key+'.json')


def status(workspace):
    rows=[]
    for path in sorted((workspace.owner/'adapter_candidates').glob('*/receipt.json')):
        if path.parent.name.startswith('.'):continue
        row=strict_io.load(path)
        rows.append({k:row[k] for k in ('bundle_digest','adapter_id','version','state','capability_states','validation_status')})
    return dict(candidates=rows,scene_accepted=False,
        scope='Candidate intake only. No successful process is automatically an adapter validation receipt.')


def stage_result(workspace, agent_task):
    """Do not confuse a model's final response with a delivered adapter draft.

    Host summary only. It neither executes candidate code nor provides any
    route from self-reported process success to admission/registration.
    """
    rows=status(workspace)['candidates']
    unresolved=workspace.running()
    complete=agent_task.get('status')=='AGENT_TASK_COMPLETE'
    state=('UNRESOLVED_JOBS' if unresolved else 'AGENT_STAGE_INCOMPLETE' if not complete else
           'DRAFT_RETAINED_NOT_VALIDATED' if rows else 'NO_ADAPTER_SUBMITTED')
    return dict(schema_version='repository-onboarding-stage-result-v1',status=state,
        environment_identity=workspace.authority['repository_environment']['identity'],
        candidate_digests=[r['bundle_digest'] for r in rows],unresolved_jobs=unresolved,
        model_stage_status=agent_task.get('status'),
        scope='Repository investigation/candidate intake ONLY; not base validation or autonomous full-flow acceptance.',
        independent_validation='NATIVE_VALIDATION_NOT_CONNECTED',target_child_handoff='NOT_CONNECTED',
        protocol_probes=[dict(job=p.parent.name,status=strict_io.load(p)['status'],
                             input_correspondence=strict_io.load(p)['input_correspondence']['status'])
                         for p in sorted((workspace.owner/'jobs').glob('*/adapter_validation.json'))],
        adapter_registered=False,scene_accepted=False,
        next_action='Implement independent validation and an immutable trial-child handoff before target execution; review task-specific assumptions in each draft.')
