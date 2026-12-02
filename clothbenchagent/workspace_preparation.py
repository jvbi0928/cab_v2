"""Exact task-preparation transfer across an explicit implementation revision.

No target/job replay, no imported owner acceptance and no zero-cost new trial.
Working files stay editable in the child. The original files, component origins
and failed operations stay hash-bound in the immutable predecessor lineage.
"""
import shutil
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json

SCHEMA = 'workspace-preparation-transfer-v1'
GUIDANCE = (
    'This is an explicit continuation of the SAME parsed task after an implementation revision, '
    'not a cold run. Exact previous internal-Agent working files are already in work/. '
    'Read the bounded source/preparation/summary.json and retained work/notes.md if present. '
    'The full manifest is an audit index, not mandatory context; read linked records only as needed. Reuse these '
    'same-task assets instead of regenerating them. Original component/analysis results and '
    'failed tool calls are retained as historical evidence, not new jobs or accepted mappings. '
    'Revalidate retained parameter/mapping proposals against current contracts before execution; '
    'do not invent their acceptance. Previous native execution is outside this recovery path. '
    'Any retained failed prelaunch target submissions still consume their original candidate/infrastructure counts. '
    'No outside Agent supplied a new driver, and no cost, unknown tail or repair count is reset.')


def verify_bindings(value):
    if value.get('schema_version') != SCHEMA:raise ValueError('unknown preparation transfer')
    for name, sha in value['bindings'].items():
        path=Path(name)
        if not path.is_absolute() or path.resolve()!=path or not path.is_file() or file_digest(path)!=sha:
            raise ValueError('preparation evidence changed: '+name)
    from .workspace_prelaunch import verify_attempt
    for row in value.get('prelaunch_target_attempts',[]):verify_attempt(row)


def retained(workspace):
    receipt=workspace.owner/'preparation.json'
    if not receipt.exists():return None
    row=strict_io.load(receipt)
    path=workspace.file('source/preparation/manifest.json')
    if file_digest(path)!=row['manifest_sha256']:raise ValueError('preparation manifest changed')
    value=strict_io.load(path)
    if value['parent']!=row['parent']:raise ValueError('preparation parent changed')
    task=workspace.root/'source/task/requirements.json'
    if task.exists() and digest(strict_io.load(task))!=value['requirements_digest']:
        raise ValueError('inherited preparation is not from this original task')
    verify_bindings(value)
    return value


def snapshot(parent, requirements_digest):
    """Read only. Called under the parent's session/workspace leases to reserve.

    A stopped target (even failed) needs native checkpoint/repair semantics, not
    this preparation transfer. Terminal failed *preparation* jobs are retained.
    """
    from .agent_workspace import inventory
    if parent.running():raise ValueError('settle parent jobs before preparation transfer')
    task=parent.root/'source/task/requirements.json'
    if task.exists() and digest(strict_io.load(task))!=requirements_digest:
        raise ValueError('preparation transfer must retain the original requirements')
    prior=retained(parent)
    if prior and prior['requirements_digest']!=requirements_digest:
        raise ValueError('preparation belongs to a different original task')
    records=dict(prior['records']) if prior else {}
    origins=list(prior['component_origins']) if prior else []
    bindings=dict(prior['bindings']) if prior else {}
    jobs=[];attempts=list(prior.get('prelaunch_target_attempts',[])) if prior else []
    for folder in parent.jobs():
        spec=strict_io.load(folder/'spec.json');result=strict_io.load(folder/'job_result.json')
        if (spec.get('kind') not in ('component','exploratory','analysis') or
                (spec.get('mainline') or {}).get('role')=='target' or spec.get('short_run')):
            from .workspace_prelaunch import retained_submission
            attempts.append(retained_submission(folder))
        jobs.append(dict(job=folder.name,kind=spec['kind'],status=result['status']))
        receipt=folder/'component_receipt.json'
        if spec['kind']=='component' and result['status']=='COMPLETE':
            row=strict_io.load(receipt)
            if (row['request']!=spec['component_call'] or row['component']!=spec['component_call']['component'] or
                    row.get('simulated') is not False or row.get('scene_accepted') is not False):
                raise ValueError('component preparation origin differs from retained request')
            origins.append(str(receipt))
    # Keep receipts/failed calls and previous engineering work as evidence, NOT
    # active choices or workflow state in the new authority.
    patterns=('jobs/*/spec.json','jobs/*/job_result.json','jobs/*/component_receipt.json',
        'jobs/*/component_input_snapshot.json','engineering/*.json','decisions/*.json',
        'repository_notes/*.json','knowledge_imports/*.json','workflow/*.json',
        'tools/*/request.json','tools/*/result.json','scene_result.json')
    prefix=digest(str(parent.root))[:16]
    for pattern in patterns:
        for path in sorted(parent.owner.glob(pattern)):
            name=path.relative_to(parent.owner).as_posix()
            strict_io.confined(parent.owner,name)
            size=path.stat().st_size
            records[str(path)]=dict(sha256=file_digest(path),bytes=size,
                public_path='records/'+prefix+'/'+name if size<=2*1024**2 else None)
    work=inventory(parent.work,parent.limits)
    for name,row in work.items():bindings[str(parent.file('work/'+name))]=row['sha256']
    for name,row in records.items():bindings[name]=row['sha256']
    # Validate the OLD source snapshot without requiring old framework code to
    # equal the new implementation (which is exactly why a revision is needed).
    for name,row in parent.authority['source_inventory'].items():
        path=parent.file('source/'+name)
        if file_digest(path)!=row['sha256']:raise ValueError('parent source snapshot changed')
        bindings[str(path)]=row['sha256']
    for name in ('authority.json','preparation.json','revision.json'):
        path=parent.owner/name
        if path.exists():bindings[str(path)]=file_digest(path)
    # Older parser/ancestor evidence remains pinned, including repeated recovery.
    if (parent.owner/'revision.json').exists():
        bindings.update(strict_io.load(parent.owner/'revision.json').get('external_bindings',{}))
    value=dict(schema_version=SCHEMA,parent=str(parent.root),requirements_digest=requirements_digest,
        work_inventory=work,records=records,component_origins=sorted(set(origins)),
        settled_jobs=jobs,bindings=bindings,prelaunch_target_attempts=attempts,
        copied_as_new_jobs=False,scene_accepted=False,same_model_thread=False,
        scope='Same-task exact preparation reuse; source-linked evidence only. No native continuation, new generation claim, accepted parameter/mapping import or budget reset.')
    verify_bindings(value)
    if len(strict_io.canonical(value))>2*1024**2:raise ValueError('preparation manifest exceeds source-file grant')
    if sum(r['bytes'] for r in records.values() if r['public_path'])>32*1024**2:
        raise ValueError('preparation evidence exceeds bounded source transfer')
    return value


def publish(root,value):
    """Publish readable records; never expose geometry blobs as prompt text."""
    verify_bindings(value)
    root=Path(root);root.mkdir()
    immutable_json(root/'manifest.json',value)
    # A small operational index, not hundreds of historical tool outputs or
    # mesh bytes injected into the model's prompt. Full records remain linked.
    groups={}
    for name,row in value['records'].items():
        public=row['public_path']
        if public:
            group=Path(public).parts[2]
            groups.setdefault(group,[]).append('source/preparation/'+public)
    work=sorted(value['work_inventory'].items())
    summary=dict(schema_version='workspace-preparation-summary-v1',parent=value['parent'],
        requirements_digest=value['requirements_digest'],manifest='source/preparation/manifest.json',
        work_file_count=len(work),work_files=[dict(path='work/'+n,**r) for n,r in work[:48]],
        work_listing_truncated=len(work)>48,settled_job_count=len(value['settled_jobs']),
        recent_settled_jobs=value['settled_jobs'][-12:],component_origin_count=len(value['component_origins']),
        inherited_prelaunch_target_attempts=value.get('prelaunch_target_attempts',[]),
        record_groups={k:dict(count=len(v),sample_paths=v[-3:]) for k,v in sorted(groups.items())},
        scope=value['scope'],scene_accepted=False,generated_again=False)
    immutable_json(root/'summary.json',summary)
    for name,row in value['records'].items():
        if row['public_path'] is None:continue  # Hash/path retained in manifest.
        if value['bindings'].get(name)!=row['sha256']:raise ValueError('unbound preparation record')
        dest=strict_io.confined(root,row['public_path'],must_exist=False)
        if dest.exists():raise ValueError('duplicate preparation record destination')
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(name,str(dest))
        if file_digest(dest)!=row['sha256']:raise ValueError('preparation record changed during copy')


def restore(workspace,value):
    """Copy exact working bytes only, with no owner jobs or grants duplicated."""
    from .agent_workspace import inventory
    verify_bindings(value)
    if any(workspace.work.iterdir()) or workspace.jobs():raise ValueError('fresh preparation destination required')
    parent=Path(value['parent'])
    if inventory(parent/'work',workspace.limits)!=value['work_inventory']:
        raise ValueError('parent working inventory changed or exceeds child grant')
    for name,row in value['work_inventory'].items():
        src=strict_io.confined(parent/'work',name)
        dest=strict_io.confined(workspace.work,name,must_exist=False)
        if value['bindings'].get(str(src))!=row['sha256']:raise ValueError('unbound preparation work file')
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(str(src),str(dest))
        if file_digest(dest)!=row['sha256']:raise ValueError('preparation work changed during copy')
    if inventory(workspace.work,workspace.limits)!=value['work_inventory']:
        raise ValueError('restored preparation inventory differs')
    manifest=workspace.file('source/preparation/manifest.json')
    if strict_io.load(manifest)!=value:raise ValueError('published preparation manifest differs')
    immutable_json(workspace.owner/'preparation.json',dict(parent=value['parent'],
        manifest_sha256=file_digest(manifest),origin='exact_same_task_internal_agent_preparation',
        generated_again=False,copied_as_new_jobs=False,scene_accepted=False))


def inherited_component_receipts(workspace):
    value=retained(workspace)
    if value is None:return []
    result=[]
    for name in value['component_origins']:
        path=Path(name);folder=path.parent
        if any(str(folder/n) not in value['records'] for n in ('component_receipt.json','spec.json','job_result.json')):
            raise ValueError('incomplete inherited component origin')
        row=strict_io.load(path);spec=strict_io.load(folder/'spec.json')
        if (strict_io.load(folder/'job_result.json')['status']!='COMPLETE' or
                spec['kind']!='component' or row['request']!=spec['component_call']):
            raise ValueError('inherited component origin changed')
        result.append((folder,row))
    return result
