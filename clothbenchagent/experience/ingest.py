"""Conservative import of explicit historical runs, preserving original status."""
from pathlib import Path
from ..contracts.strict_io import load
from ..contracts.scene_package import file_digest
from .records import validate

RESULT_PATHS=('result.json','simulation/dynamics_audit.json','continuous/dynamics_audit.json',
    'dynamics_audit.json','workspace/owner/scene_result.json','scene_result.json',
    'summary.json','audit.json','delivery.json','workspace/owner/workflow.json','final_report.json','metrics.json')


def historical_metadata(path,maximum_bytes=2*1024**2):
    """Read legacy JSON without rounding nanosecond timestamps to IEEE numbers.

    Out-of-interchange-range integers become their exact decimal strings in
    this derived view only. Original bytes/digests remain the evidence. New
    task/knowledge interchange validators retain their original integer bound.
    """
    import json
    from ..contracts.strict_io import unique_pairs,validate_data,MAX_INTEGER
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>maximum_bytes:raise ValueError('bounded regular historical metadata required')
    with path.open('rb') as stream:data=stream.read(maximum_bytes+1)
    if len(data)>maximum_bytes:raise ValueError('historical record grew beyond limit')
    def integer(s):
        if len(s)>16:return s
        value=int(s);return s if abs(value)>MAX_INTEGER else value
    def constant(value):raise ValueError('nonfinite historical constant: '+value)
    return validate_data(json.loads(data.decode('utf-8'),object_pairs_hook=unique_pairs,parse_int=integer,parse_constant=constant))


def import_run(dataset_id, dataset_root, relative_run, author, group, modules, tags):
    from ..agent_workspace import canonical_directory,safe_path
    root=canonical_directory(Path(dataset_root).absolute());run=safe_path(root,relative_run)
    if not run.is_dir():raise ValueError('explicit run directory required')
    candidates=RESULT_PATHS
    records={};refs=[]
    for name in candidates:
        path=safe_path(run,name,False)
        if path.is_file():
            records[name]=historical_metadata(path)
            refs.append(dict(dataset_id=dataset_id,path=path.relative_to(root).as_posix(),sha256=file_digest(path)))
    if not records:raise ValueError('no supported historical result/audit found; original remains untouched')
    result=next((records[n] for n in ('result.json','workspace/owner/scene_result.json','scene_result.json','summary.json','audit.json','final_report.json','metrics.json') if n in records),{})
    audits=[v for k,v in records.items() if k.endswith('dynamics_audit.json')]
    if len(audits)>1:raise ValueError('multiple stage audits require explicit lineage review; refusing to merge')
    audit=audits[0] if audits else {}
    case=dict(raw_status=result.get('status'),initialization_gate_passed=audit.get('initialization_gate_passed'),
        dynamics_gate_passed=audit.get('dynamics_gate_passed'),errors=audit.get('errors',result.get('errors')),
        source_schema=result.get('schema_version',result.get('schema','legacy_or_unspecified')),
        evidence_scope='Recorded results only; no full trajectory re-audit or inferred cause. Legacy integers outside exact interchange range retain exact decimal strings in this derived view; original bytes stay unchanged.')
    statement='Recorded status: {}. Initialization gate: {}. Dynamics gate: {}. Empty errors do not imply passing.'.format(
        case['raw_status'],case['initialization_gate_passed'],case['dynamics_gate_passed'])
    card=dict(schema_version='engineering-experience-v1',kind='case',title=relative_run,
        statement=statement,modules=modules,tags=tags,
        conditions='Historical run under its original assets, build and check policy; consult linked records before transfer.',
        limitations='Not a universal parameter recommendation or proof of root cause. Author classification supplied by the importer.',
        status='observed',origin=dict(author=author,description='Explicit historical import; original status and gates retained.'),
        evidence=refs,applicability=dict(stages=['PREPARING','EVALUATING','REPAIRING'],
            source_groups=[group],runtime_identity_digest=None),case_record=case)
    return validate(card)


def discover(datasets,depth=2,maximum_directories=10000,selected_runs=None):
    """Bounded metadata inventory. Roots are explicit; mesh trees are not read.

    Physical aliases are merged by result-file inode identity. Equal JSON bytes
    alone only suggest duplicate review, never prove two runs are one experiment.
    Dataset IDs/relative paths remain portable; roots are private mount mappings.
    """
    import os
    from ..agent_workspace import canonical_directory,safe_path
    from ..contracts.scene_package import digest
    if not isinstance(datasets,dict) or not datasets or len(datasets)>32:raise ValueError('explicit bounded dataset map required')
    if type(depth) is not int or not 0<=depth<=4 or type(maximum_directories) is not int or not 1<=maximum_directories<=10000:
        raise ValueError('bounded discovery depth/directory grant required')
    entities={};physical={};content={};missing=[];unreadable=[];visited=0;truncated=False
    skipped={'work','owner','workspace','native','source','evidence','assets','meshes','poses','preview','render','frames','build','.git','__pycache__'}
    for dataset_id,value in sorted(datasets.items()):
        roots=value if isinstance(value,list) else [value]
        if not isinstance(dataset_id,str) or not dataset_id or not roots or len(roots)>8 or any(not isinstance(r,str) for r in roots):
            raise ValueError('dataset IDs map to one root or up to eight aliases')
        for raw in roots:
            try:root=canonical_directory(Path(raw).absolute())
            except (ValueError,OSError) as exc:
                missing.append(dict(dataset_id=dataset_id,root=raw,reason=str(exc)));continue
            if not root.is_dir():missing.append(dict(dataset_id=dataset_id,root=raw,reason='not mounted or missing'));continue
            runs=(selected_runs or {}).get(dataset_id,['.'])
            if not isinstance(runs,list) or len(runs)>10000:raise ValueError('bounded explicit run selection required')
            queue=[(safe_path(root,r,False),0) for r in runs]
            while queue:
                run,level=queue.pop(0);visited+=1
                if visited>maximum_directories:truncated=True;break
                if not run.is_dir():
                    missing.append(dict(dataset_id=dataset_id,root=str(run),reason='selected run missing'));continue
                refs={};inodes=[];schemas={}
                for name in RESULT_PATHS:
                    try:
                        p=safe_path(run,name,False)
                        if not p.is_file():continue
                        row=historical_metadata(p)
                        if not isinstance(row,dict):raise ValueError('record must be an object')
                        stat=p.stat();refs[name]=file_digest(p);inodes.append((name,stat.st_dev,stat.st_ino))
                        schemas[name]=row.get('schema_version',row.get('schema','legacy_or_unspecified'))
                    except (OSError,ValueError) as exc:
                        unreadable.append(dict(dataset_id=dataset_id,run=run.relative_to(root).as_posix(),path=name,reason=str(exc)))
                if refs:
                    relative=run.relative_to(root).as_posix();alias=dict(dataset_id=dataset_id,run=relative,root=str(root))
                    inode_key=digest(inodes);content_key=digest(refs)
                    if inode_key in physical:
                        entities[physical[inode_key]]['aliases'].append(alias)
                    else:
                        key=digest(dict(dataset_id=dataset_id,run=relative,records=refs));physical[inode_key]=key
                        family='workspace' if 'workspace/owner/scene_result.json' in refs or 'scene_result.json' in refs else 'legacy_garment' if any(n.endswith('dynamics_audit.json') for n in refs) else 'result_or_summary_requires_review'
                        entities[key]=dict(entity_id=key,aliases=[alias],records=refs,source_schemas=schemas,record_family=family,
                            status='DISCOVERED_METADATA_ONLY',coverage='Listed JSON records hashed; trajectories/assets/source archives NOT re-audited',
                            equal_content_review=content.get(content_key,[]).copy())
                        content.setdefault(content_key,[]).append(key)
                if level<depth:
                    for item in sorted(os.scandir(str(run)),key=lambda x:x.name):
                        if item.name not in skipped and not item.is_symlink() and item.is_dir(follow_symlinks=False):queue.append((Path(item.path),level+1))
            if truncated:break
        if truncated:break
    return dict(schema_version='historical-metadata-inventory-v1',entities=entities,missing_roots=missing,
        unreadable_records=unreadable,directories_visited=min(visited,maximum_directories),truncated=truncated,
        distinct_entities=len(entities),physical_aliases=sum(len(r['aliases'])-1 for r in entities.values()),
        scope='Read-only bounded metadata discovery; equal bytes alone are not deduplicated experiments. Unknown formats need explicit review.')


def discover_archives(manifest_root,dataset_id,dataset_root):
    """Use existing archive inventories first; rehash only selected small records."""
    from ..agent_workspace import canonical_directory,relative_path
    base=canonical_directory(Path(manifest_root).absolute());root=canonical_directory(Path(dataset_root).absolute())
    paths=sorted(base.glob('*.manifest.json'))
    if len(paths)>512:raise ValueError('archive manifest count exceeds bounded inventory')
    selected=set();expected={};manifests=[]
    for p in paths:
        row=historical_metadata(p,16*1024**2);items=row.get('inventory')
        if not isinstance(items,dict):raise ValueError('archive manifest lacks inventory')
        archive_name=p.name[:-len('.manifest.json')];relative_path(archive_name)
        manifests.append(dict(path=str(p),sha256=file_digest(p),listed_entries=len(items)))
        for name,item in items.items():
            if item.get('type')!='file':continue
            path=relative_path(name)
            # Prefer the longest known suffix: a nested stage audit belongs to
            # its run, not a newly invented independent simulation directory.
            suffix=next((s for s in sorted(RESULT_PATHS,key=len,reverse=True) if name==s or name.endswith('/'+s)),None)
            if suffix is None:continue
            prefix=name[:-len(suffix)].rstrip('/')
            run=(Path(archive_name)/prefix).as_posix();selected.add(run)
            expected[(Path(archive_name)/path).as_posix()]=item['sha256']
    result=discover({dataset_id:str(root)},depth=0,selected_runs={dataset_id:sorted(selected)})
    for entity in result['entities'].values():
        alias=entity['aliases'][0];issues=[];verified=0
        for name,sha in entity['records'].items():
            key=(Path(alias['run'])/name).as_posix();old=expected.get(key)
            if old is None:issues.append(dict(path=key,reason='not listed in archive manifest'))
            elif old!=sha:issues.append(dict(path=key,reason='differs from archived record hash'))
            else:verified+=1
        entity['archive_verification']=dict(records_verified=verified,issues=issues,whole_archive_rehashed=False)
    result['archive_manifests']=manifests
    return result


def import_inventory(root,inventory,author,group,modules,tags):
    """Keep per-entity disposition; partial/missing inputs do not abort all records."""
    from .store import put,atomic_json
    from .records import upgrade
    from ..contracts.scene_package import digest
    if inventory.get('schema_version')!='historical-metadata-inventory-v1':raise ValueError('known inventory required')
    rows=[];existing={}
    for p in sorted((Path(root)/'cards').glob('*.json')):
        previous=validate(load(p,max_bytes=64*1024))
        if digest(previous)!=p.stem:raise ValueError('existing imported card identity changed')
        if previous.get('revision'):existing.setdefault(previous['revision']['entry_id'],[]).append((p.stem,previous))
    for key,entity in sorted(inventory['entities'].items()):
        result=None;errors=[]
        if entity.get('archive_verification',{}).get('issues'):
            rows.append(dict(entity_id=key,status='REVIEW_REQUIRED',reasons=['archive metadata mismatch; inspect retained verification issues']));continue
        for alias in entity['aliases']:
            try:
                card=import_run(alias['dataset_id'],alias['root'],alias['run'],author,group,modules,tags)
                expected={str(Path(alias['run'])/name):sha for name,sha in entity['records'].items()}
                if any(expected.get(ref['path'])!=ref['sha256'] for ref in card['evidence']) or len(expected)!=len(card['evidence']):
                    raise ValueError('inventory records changed before import')
                # The entry identity binds the selected inventory source, not an inferred cause.
                card=upgrade(card,'historical:'+key,'owner historical inventory import')
                prior=existing.get('historical:'+key,[])
                if prior:
                    from .store import revision_view
                    view=revision_view(dict(prior));heads=[k for k,c in prior if k not in view['superseded'] and k not in view['conflicted']]
                    if len(heads)!=1:raise ValueError('imported entity has conflicting revisions; explicit review required')
                    retained=heads[0]
                else:retained=put(root,card)
                result=dict(entity_id=key,card_id=retained,status='IMPORTED_RECORDED_NOT_REVALIDATED');break
            except (ValueError,OSError) as exc:errors.append(str(exc))
        rows.append(result or dict(entity_id=key,status='REVIEW_REQUIRED',reasons=errors))
    report=dict(schema_version='historical-import-report-v1',inventory_sha256=digest(inventory),records=rows,
        readable_entities=len(rows),imported=sum(r['status']=='IMPORTED_RECORDED_NOT_REVALIDATED' for r in rows),
        missing_roots=inventory['missing_roots'],unreadable_records=inventory['unreadable_records'],
        coverage_scope='Imported entity count divided by inventoried readable entities; not all historical experiments or full trajectory coverage')
    atomic_json(Path(root)/'imports'/(digest(report)+'.json'),report)
    return report
