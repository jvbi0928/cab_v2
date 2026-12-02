"""Content-addressed JSON store and portable frozen snapshots.

No database is authoritative, no raw data are copied, no candidate can publish
to this owner-side store. References are integrity links, not physical proofs.
"""
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from ..contracts.scene_package import digest, file_digest
from ..contracts.strict_io import load, loads, exact_fields
from .records import validate


@contextmanager
def writer(root):
    import fcntl
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    if any(p.is_symlink() for p in (root,)+tuple(root.parents)):raise ValueError('redirected reference store')
    if (root/'store.lock').is_symlink():raise ValueError('redirected reference store lock')
    with (root/'store.lock').open('a+b') as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def atomic_json(path, value):
    from ..contracts.atomic_publication import write_bytes
    data=json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
    def same(p):
        # Pending names deliberately do not end in .json, so an index rebuild
        # cannot mistake an interrupted publication for a committed record.
        # The format is known here; keep strict parsing and bounded reads.
        limit=8*1024**2
        if p.is_symlink() or not p.is_file() or p.stat().st_size>limit:
            raise ValueError('missing, redirected or oversized store record')
        with p.open('rb') as stream:raw=stream.read(limit+1)
        if len(raw)>limit:raise ValueError('store record grew beyond size limit')
        return loads(raw.decode('utf-8'),format='json')==value
    write_bytes(path,data,equivalent=same,retain_failed=False)


def put(root, card):
    card=validate(card);key=digest(card)
    with writer(root):
        revision=card.get('revision')
        if revision:
            for parent in revision['supersedes']+revision['conflicts_with']:
                p=Path(root)/'cards'/(parent+'.json');old=validate(load(p,max_bytes=64*1024))
                if digest(old)!=parent:raise ValueError('revision parent content changed')
                if parent in revision['supersedes']:
                    previous=old.get('revision',{})
                    if previous.get('entry_id')!=revision['entry_id'] or previous.get('number',10000)>=revision['number']:
                        raise ValueError('superseded card must be an older revision of the same entry')
                if not set(old['applicability']['source_groups']).issubset(card['applicability']['source_groups']):
                    raise ValueError('derived revision/conflict cannot drop predecessor source groups')
        if len(json.dumps(card,ensure_ascii=False).encode())>64*1024:raise ValueError('card byte limit exceeded')
        atomic_json(Path(root)/'cards'/(key+'.json'),card)
    return key


def revision_view(cards):
    """No stale fallback; competing heads remain unavailable until resolved."""
    heads={};superseded=set();conflicted=set()
    for key,card in cards.items():
        r=card.get('revision')
        if not r:continue
        heads.setdefault(r['entry_id'],set()).add(key)
        superseded.update(r['supersedes'])
    for key,card in cards.items():
        if key not in superseded and card['status']=='conflicted' and card.get('revision'):
            conflicted.update(card['revision']['conflicts_with']+[key])
    for rows in heads.values():
        active=rows-superseded
        if len(active)>1:conflicted.update(active)
    return dict(superseded=sorted(superseded & set(cards)),conflicted=sorted(conflicted & set(cards)))


def validate_graph(cards):
    for key,card in cards.items():
        revision=card.get('revision')
        if not revision:continue
        for parent in revision['supersedes']+revision['conflicts_with']:
            if parent==key or parent not in cards:raise ValueError('missing or self-referential revision parent')
            previous=cards[parent];old=previous.get('revision',{})
            if parent in revision['supersedes'] and (old.get('entry_id')!=revision['entry_id'] or old.get('number',10000)>=revision['number']):
                raise ValueError('invalid revision ancestry')
            if not set(previous['applicability']['source_groups']).issubset(card['applicability']['source_groups']):
                raise ValueError('revision source groups do not cover ancestry')


def rebuild_index(root):
    """Rebuild a small immutable index from authoritative JSON, ignoring temp tails."""
    from .retrieve import terms
    with writer(root):
        cards={}
        for p in sorted((Path(root)/'cards').glob('*.json')):
            card=validate(load(p,max_bytes=64*1024))
            if digest(card)!=p.stem:raise ValueError('experience card identity changed')
            cards[p.stem]=card
        validate_graph(cards)
        result=dict(schema_version='engineering-reference-index-v1',
            cards={key:dict(title=c['title'],kind=c['kind'],status=c['status'],revision=c.get('revision'),
                groups=c['applicability']['source_groups'],terms=sorted(terms(' '.join([c['title'],c['statement']]+c['tags']+c['modules'])))) for key,c in cards.items()},
            revision_view=revision_view(cards))
        key=digest(result);result['index_id']=key
        atomic_json(Path(root)/'indexes'/(key+'.json'),result)
        return result


def snapshot(root, allowed_groups):
    if not isinstance(allowed_groups,list) or not allowed_groups or not all(isinstance(g,str) and g for g in allowed_groups):
        raise ValueError('explicit allowed source groups required')
    with writer(root):
        cards={}
        for path in sorted((Path(root)/'cards').glob('*.json')):
            card=validate(load(path,max_bytes=64*1024));key=digest(card)
            if path.stem!=key:raise ValueError('experience card identity changed')
            if set(card['applicability']['source_groups']).issubset(allowed_groups):cards[key]=card
        validate_graph(cards)
        if len(cards)>2048:raise ValueError('bounded card snapshot required')
        body=dict(schema_version='engineering-reference-snapshot-v1',allowed_groups=sorted(set(allowed_groups)),cards=cards)
        if len(json.dumps(body).encode())>8*1024**2:raise ValueError('reference snapshot grant exceeded')
        key=digest(body);result=dict(body,snapshot_id=key)
        atomic_json(Path(root)/'snapshots'/(key+'.json'),result)
        return result


def read_snapshot(path):
    path=Path(path)
    if any(p.is_symlink() for p in (path,)+tuple(path.parents)):
        raise ValueError('redirected knowledge snapshot rejected')
    row=load(path,max_bytes=8*1024**2)
    exact_fields(row, {'schema_version','allowed_groups','cards','snapshot_id'})
    if row['schema_version']!='engineering-reference-snapshot-v1' or row['snapshot_id']!=digest({k:v for k,v in row.items() if k!='snapshot_id'}):
        raise ValueError('knowledge snapshot identity changed')
    if not isinstance(row['cards'],dict) or len(row['cards'])>2048:
        raise ValueError('bounded card snapshot required')
    for key,card in row['cards'].items():
        validate(card)
        if key!=digest(card) or not set(card['applicability']['source_groups']).issubset(row['allowed_groups']):
            raise ValueError('snapshot card identity or source-group scope changed')
    validate_graph(row['cards'])
    return row


def verify_references(card, datasets):
    """Explicit owner roots only; absence never becomes invented evidence."""
    from ..agent_workspace import safe_path,canonical_directory
    for ref in card['evidence']:
        if ref['dataset_id'] not in datasets:raise ValueError('missing dataset mount: '+ref['dataset_id'])
        raw=datasets[ref['dataset_id']];roots=raw if isinstance(raw,list) else [raw];matched=False
        for candidate in roots:
            try:
                root=canonical_directory(Path(candidate).absolute());path=safe_path(root,ref['path'])
                if path.is_file() and file_digest(path)==ref['sha256']:matched=True;break
            except (ValueError,OSError):continue
        if not matched:raise ValueError('experience source changed or missing: '+ref['path'])
    return dict(references_checked=len(card['evidence']),semantic_claim_verified=False)


def import_snapshot(root,snapshot,datasets,kinds):
    """Validate a selected revision graph before publishing its members.

    A digest-sorted child need not follow its parent. Validate all selected
    ancestor and conflict references as a group before publication. Publication
    is immutable per file, not a claimed multi-file filesystem transaction; an
    interrupted batch must be resumed before a complete snapshot can be frozen.
    """
    validate_graph(snapshot['cards'])
    if not kinds or not set(kinds).issubset({'case','method','repository_fact','operation'}):
        raise ValueError('explicit known snapshot kinds required')
    eligible={};unavailable={}
    for key,card in snapshot['cards'].items():
        if key!=digest(validate(card)):raise ValueError('imported snapshot card identity changed')
        if card['kind'] not in kinds:continue
        try:verify_references(card,datasets);eligible[key]=card
        except (ValueError,OSError) as exc:unavailable[key]=dict(card_id=key,reason=str(exc),stage='reference_validation')
    with writer(root):
        existing={}
        for path in (Path(root)/'cards').glob('*.json'):
            card=validate(load(path,max_bytes=64*1024))
            if digest(card)!=path.stem:raise ValueError('existing experience card identity changed')
            existing[path.stem]=card
        changed=True
        while changed:
            changed=False
            for key,card in list(eligible.items()):
                revision=card.get('revision') or {}
                missing=set(revision.get('supersedes',[])+revision.get('conflicts_with',[]))-set(eligible)-set(existing)
                if missing:
                    unavailable[key]=dict(card_id=key,reason='required revision ancestry not selected or available',
                        stage='revision_ancestry',missing_card_ids=sorted(missing))
                    del eligible[key];changed=True
        validate_graph(dict(existing,**eligible))
        for key,card in sorted(eligible.items()):atomic_json(Path(root)/'cards'/(key+'.json'),card)
    return dict(imported=sorted(eligible),unavailable=[unavailable[k] for k in sorted(unavailable)],
        original_snapshot_unchanged=True,scope='Reference bytes and revision ancestry, not semantic or native revalidation.')
