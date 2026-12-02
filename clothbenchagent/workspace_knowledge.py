"""Explicit, version-bound repository notes; never invisible target solutions."""
from pathlib import Path
from .contracts.strict_io import exact_fields,load
from .contracts.scene_package import digest,file_digest,immutable_json
from .workspace_decisions import bounded_text,source_reference,proposal
from .repository_environment import identity as runtime_identity

TOPICS=('units','interfaces','initialization','parameter_coupling','numerics','observability','environment')


def validate(workspace,row):
    exact_fields(row,{'topic','claim','scope','limitations','sources'})
    if row['topic'] not in TOPICS:raise ValueError('repository fact topic required; no task/asset/driver cache')
    for k in ('claim','scope','limitations'):bounded_text(row[k],k,1500)
    if not isinstance(row['sources'],list) or not 1<=len(row['sources'])<=8:raise ValueError('repository notes need source references')
    return dict(row,sources=[source_reference(workspace,r) for r in row['sources']])


def remember(workspace,path):
    from .workspace_proposal_contract import validate_document
    row=validate(workspace,validate_document(workspace,'remember_repository',proposal(workspace,path)))
    result=dict(schema_version='repository-note-v1',note=row,
        runtime_identity_digest=runtime_identity(workspace),
        source_workspace_digest=digest(workspace.authority),
        evidence_status='SOURCE_REFERENCED_AGENT_CLAIM_NOT_VERIFIED_GENERAL_RULE',
        policy='Explicit opt-in reuse only. Source/build change invalidates. No target programs, meshes or trajectories.')
    key=digest(result);folder=workspace.owner/'repository_notes';folder.mkdir(exist_ok=True)
    if len(list(folder.glob('*.json')))>=128:raise ValueError('repository note grant exceeded')
    p=folder/(key+'.json')
    if not p.exists():immutable_json(p,result)
    dest=workspace.root/'evidence/repository_notes';dest.mkdir(exist_ok=True)
    if not (dest/p.name).exists():immutable_json(dest/p.name,result)
    return dict(note_digest=key,path='evidence/repository_notes/'+p.name,evidence_status=result['evidence_status'])


def import_note(workspace,path):
    if workspace.authority.get('knowledge_mode')=='cold':raise ValueError('cold mode excludes historical repository notes')
    path=Path(path)
    if path.is_symlink():raise ValueError('redirected knowledge file')
    row=load(path,max_bytes=64*1024)
    if row.get('schema_version')!='repository-note-v1':raise ValueError('unknown repository note')
    if row['runtime_identity_digest']!=runtime_identity(workspace):
        raise ValueError('repository knowledge stale: runtime/source identity changed')
    note=validate(workspace,row['note'])
    key=file_digest(path)
    retained=dict(note=note,source_file_sha256=key,origin=str(path),
        runtime_identity_digest=row['runtime_identity_digest'],
        source_workspace_digest=row['source_workspace_digest'],
        evidence_status='CITATIONS_REVALIDATED_CLAIM_STILL_REQUIRES_JUDGMENT',
        target_program_or_asset_files_imported=False,semantic_neutrality_certified=False,
        content_scope='repository fact claim requested; free-text neutrality is not mechanically proven')
    folder=workspace.root/'evidence/knowledge';folder.mkdir(exist_ok=True)
    if not (folder/(key+'.json')).exists():immutable_json(folder/(key+'.json'),retained)
    owner=workspace.owner/'knowledge_imports';owner.mkdir(exist_ok=True)
    if not (owner/(key+'.json')).exists():immutable_json(owner/(key+'.json'),retained)
    return dict(path='evidence/knowledge/'+key+'.json',origin_sha256=key)


def reference_snapshot(workspace):
    from .experience.store import read_snapshot
    from .experience.repository import references
    config=workspace.authority.get('knowledge_snapshot')
    if config:
        path=workspace.owner/'knowledge_snapshot.json'
        if file_digest(path)!=config['sha256']:raise ValueError('frozen knowledge snapshot changed')
        snapshot=read_snapshot(path)
    else:snapshot=dict(schema_version='engineering-reference-snapshot-v1',allowed_groups=[],cards={},snapshot_id=None)
    repository=references(workspace)
    if repository['cards']:
        body=dict(schema_version='engineering-reference-snapshot-v1',
            allowed_groups=sorted(set(snapshot['allowed_groups'])|{g for c in repository['cards'].values() for g in c['applicability']['source_groups']}),
            cards=dict(snapshot['cards'],**repository['cards']))
        snapshot=dict(body,snapshot_id=digest(body))
    return snapshot,repository


def search(workspace,query,stage=None,card_id=None,general_guidance=True,focus=None,prefer_methods=False,_prepared=None):
    """Only owner-selected, frozen reference material enters this task."""
    from .experience.store import read_snapshot
    from .experience.retrieve import search as retrieve
    from .workflow_state import enabled,state
    if _prepared is None:
        snapshot,repository=reference_snapshot(workspace)
        dependencies,runtime_current=set(repository['dependencies']),repository['runtime_current']
    else:
        # Call-local identity checks from context(), never a persistent cache
        # or a candidate-supplied tool argument. Avoid hashing native libraries
        # twice during the same reference delivery.
        snapshot,repository,dependencies,runtime_current=_prepared
    if not snapshot['cards']:
        return dict(matches=[],snapshot_id=snapshot['snapshot_id'],unavailable_repository_references=repository['unavailable'],
            reason='No authorized reference currently available; no capability or physics conclusion follows.')
    if stage is None:stage=state(workspace)['stage'] if enabled(workspace) else 'PREPARING'
    from .workflow_state import STAGES
    if stage not in STAGES:raise ValueError('known mainline stage required')
    runtime_key=runtime_identity(workspace) if runtime_current else 'CURRENT_NATIVE_DEPENDENCY_CHANGED'
    key=digest(dict(snapshot=snapshot['snapshot_id'],repository=repository['bindings'],query=query,stage=stage,runtime=runtime_key,
        dependencies=sorted(dependencies),card_id=card_id,general_guidance=general_guidance,
        focus=focus,prefer_methods=prefer_methods))
    cache=workspace.owner/'knowledge_cache';cache.mkdir(exist_ok=True);cached=cache/(key+'.json')
    if cached.exists():
        entry=load(cached,max_bytes=64*1024)
        if entry.get('key')!=key or entry.get('result_sha256')!=digest(entry.get('result')):raise ValueError('knowledge cache integrity mismatch')
        result=entry['result'];hit=True
    else:
        result=retrieve(snapshot,query,stage,runtime_key,dependencies=dependencies,card_id=card_id,
            general_guidance=general_guidance,focus=focus,prefer_methods=prefer_methods)
        result['unavailable_repository_references']=repository['unavailable']
        result['runtime_identity_current']=runtime_current
        immutable_json(cached,dict(key=key,result_sha256=digest(result),result=result));hit=False
    folder=workspace.owner/'knowledge_queries';folder.mkdir(exist_ok=True)
    index=len(list(folder.glob('query_*.json')))+1
    if index>512:raise ValueError('knowledge query grant exhausted; reuse the retained reference')
    immutable_json(folder/('query_%04d.json'%index),dict(query=query,focus=focus,prefer_methods=prefer_methods,
        result=result,cache_hit=hit,cache_key=key,
        policy='Engineering reference retrieval, not online learning or proof of relevance.'))
    return result


def get(workspace,card_id):
    import json
    from .experience.store import read_snapshot
    snapshot,repository=reference_snapshot(workspace)
    card=snapshot['cards'].get(card_id)
    if card is None:raise ValueError('unknown reference card')
    result=search(workspace,card['title'],card_id=card_id,
        _prepared=(snapshot,repository,set(repository['dependencies']),repository['runtime_current']))
    match=next((m for m in result['matches'] if m['card_id']==card_id),None)
    if match is None:raise ValueError('reference unavailable in current stage/version/scope or exceeds context grant')
    if len(json.dumps(match,ensure_ascii=False).encode())>12288:raise ValueError('card exceeds context grant')
    return match


def task_query(workspace):
    """Use owner-snapshotted task text, not the surrounding tool instructions.

    Older workspaces retain their original request semantics. No heuristic
    splitting of user text, candidate-selected source, or domain-specific query.
    """
    name='task/knowledge_task.json'
    entry=workspace.authority.get('source_inventory',{}).get(name)
    if entry is None:return workspace.authority['request']
    path=workspace.file('source/'+name)
    if file_digest(path)!=entry['sha256']:raise ValueError('knowledge task source changed')
    row=load(path,max_bytes=128*1024)
    exact_fields(row,{'schema_version','query'})
    if row['schema_version']!='knowledge-task-v1':raise ValueError('unknown knowledge task schema')
    bounded_text(row['query'],'knowledge task query',32768)
    return row['query']


def context_query(workspace,workflow=None):
    query=task_query(workspace)
    intent=(workflow or {}).get('active_intent') or {}
    # The existing mainline plan already identifies the bounded question. Use
    # it without another model call, mandatory form, or inferred failure cause.
    for key in ('purpose','question'):
        value=intent.get(key)
        if isinstance(value,str) and value.strip():
            candidate=query+'\n'+value
            if len(candidate.encode())<=32768:query=candidate
    return query


def feedback_focus(feedback,workflow=None):
    """Rank by actual observations/question, never transport/advisory boilerplate."""
    import json
    from .workspace_reference_feedback import meaningful_facts
    facts=list(feedback.get('facts') or [])
    facts.extend((feedback.get('earlier_job_feedback') or {}).get('facts') or [])
    facts=meaningful_facts(facts)
    intent=(workflow or {}).get('active_intent') or {}
    question='\n'.join(intent[k] for k in ('purpose','question') if isinstance(intent.get(k),str))
    preparation=feedback.get('preparation_focus') or ''
    focus='\n'.join(v for v in (preparation,json.dumps(facts,ensure_ascii=False) if facts else question) if v)
    return focus or None


def context(workspace,feedback=None,incremental=False):
    """Refresh delivery when task/question, stage, evidence or dependencies change."""
    from .workflow_state import enabled,state
    workflow=state(workspace) if enabled(workspace) else None
    stage=workflow['stage'] if workflow else 'PREPARING'
    query=context_query(workspace,workflow)
    # Startup keeps the original retrieval contract. Event-triggered guidance
    # carries the bounded actual feedback, not only a hash of a failed job.
    focus=None
    if feedback is not None:
        import json
        if len(json.dumps(feedback,ensure_ascii=False).encode())>8192:
            raise ValueError('knowledge feedback exceeds 8 KiB')
        focus=feedback_focus(feedback,workflow)
    evidence=[dict(job=p.name,sha256=file_digest(p/'job_result.json')) for p in workspace.jobs() if (p/'job_result.json').exists()]
    checks=[dict(path=p.relative_to(workspace.owner).as_posix(),sha256=file_digest(p))
        for p in sorted((workspace.owner/'scene_checks').glob('*/scene_check.json'))]
    snapshot,repository=reference_snapshot(workspace)
    dependencies,runtime_current=set(repository['dependencies']),repository['runtime_current']
    key=digest(dict(stage=stage,query=query,evidence=evidence,checks=checks,snapshot=snapshot['snapshot_id'],repository=repository['bindings'],
        dependencies=sorted(dependencies),runtime_current=runtime_current,
        unavailable_repository_references=repository['unavailable'],feedback=feedback,incremental=incremental))
    folder=workspace.owner/'knowledge_contexts';folder.mkdir(exist_ok=True);path=folder/(key+'.json')
    if path.exists():
        previous=load(path,max_bytes=64*1024)
        return dict(snapshot_id=previous['snapshot_id'],context_key=key,unchanged=True,
            card_ids=previous['card_ids'],scope='Same retained task/question/stage/evidence. References were already delivered; use knowledge_get if their full text is needed again.')
    # Existing full guidance already has its own first-turn delivery channel.
    # Index migration must not duplicate it or repurpose a separate skill switch.
    result=search(workspace,query,stage,general_guidance=False,focus=focus,prefer_methods=feedback is not None,
        _prepared=(snapshot,repository,dependencies,runtime_current))
    selected=[r['card_id'] for r in result['matches']]
    # Existing stage contexts are delivery receipts, not claims of adoption.
    # Re-highlight IDs/titles when relevant, without resending full card text.
    reused=[]
    if incremental:
        delivered=set()
        for previous_path in sorted(folder.glob('*.json')):
            previous=load(previous_path,max_bytes=64*1024)
            delivered.update(previous.get('delivered_card_ids',previous['card_ids']))
        reused=[dict(card_id=r['card_id'],title=r['card']['title'])
            for r in result['matches'] if r['card_id'] in delivered]
        result=dict(result,matches=[r for r in result['matches'] if r['card_id'] not in delivered],
            previously_delivered=reused,
            reuse_scope='Relevant references already delivered; knowledge_get retrieves exact text if needed. Delivery is not adoption or proof of relevance.')
    immutable_json(path,dict(snapshot_id=result.get('snapshot_id'),stage=stage,context_key=key,
        card_ids=selected,delivered_card_ids=[r['card_id'] for r in result['matches']],result_sha256=digest(result)))
    return dict(result,context_key=key,unchanged=False)


def dependency_state(workspace):
    dependencies=set();runtime_current=True
    config=workspace.authority.get('repository_environment') or workspace.authority.get('native') or {}
    for path,sha in config.get('files',{}).items():
        try:valid=file_digest(path)==sha
        except OSError:valid=False
        if valid:dependencies.add(sha)
        else:runtime_current=False
    dependencies.update(r['sha256'] for r in workspace.authority.get('source_inventory',{}).values())
    dependencies.update(workspace.authority.get('implementation',{}).values())
    return dependencies,runtime_current


def record_use(workspace,path):
    """Optional author attribution; neither adoption nor repetition validates a claim."""
    row=proposal(workspace,path)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'knowledge_use',row)
    exact_fields(row,{'card_id','decision','parts','rationale','jobs'})
    if row['decision'] not in ('adopted','considered','rejected'):raise ValueError('explicit reference-use decision required')
    for key in ('parts','rationale'):bounded_text(row[key],key,1500)
    matches=[]
    for q in sorted((workspace.owner/'knowledge_queries').glob('query_*.json')):
        if any(c['card_id']==row['card_id'] for c in load(q,max_bytes=64*1024)['result']['matches']):matches.append(file_digest(q))
    if not matches:raise ValueError('usage requires a previously retrieved exact card version')
    if not isinstance(row['jobs'],list) or len(row['jobs'])>16 or any(not isinstance(j,str) for j in row['jobs']):raise ValueError('bounded job references required')
    from .workspace_progress import job_folder
    jobs={}
    for job in row['jobs']:
        folder=job_folder(workspace,job);jobs[job]=dict(spec_sha256=file_digest(folder/'spec.json'),
            result_sha256=file_digest(folder/'job_result.json') if (folder/'job_result.json').exists() else None)
    folder=workspace.owner/'knowledge_uses';folder.mkdir(exist_ok=True)
    result=dict(schema_version='engineering-reference-use-v1',selection=row,query_sha256=matches,
        jobs=jobs,snapshot=workspace.authority.get('knowledge_snapshot'),
        authority='Author-reported use and linked outcomes, not proof of causal benefit, truth or autonomous discovery.')
    key=digest(result);dest=folder/(key+'.json')
    if not dest.exists():immutable_json(dest,result)
    return dict(use_id=key,card_id=row['card_id'],decision=row['decision'],truth_promoted=False)
