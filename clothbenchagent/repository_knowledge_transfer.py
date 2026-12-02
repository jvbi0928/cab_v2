"""Freeze selected repository references across one integration lineage.

No run-directory discovery, driver extraction or truth promotion. The parent
already selected these notes/profiles; the child rechecks their applicability.
General engineering snapshots continue through their existing separate path.
"""
import re
from .contracts.strict_io import load, exact_fields, canonical
from .contracts.scene_package import digest, file_digest

SCHEMA = 'repository-knowledge-transfer-v1'
MAX_BYTES = 2*1024**2
MAX_RECORDS = 256
KINDS = ('repository_notes', 'knowledge_imports', 'repository_profiles')


def validate(value):
    exact_fields(value, {'schema_version', 'parent_authority_digest', 'knowledge_mode',
                         'runtime_identity_digest', 'records', 'unavailable', 'scope'})
    if value['schema_version'] != SCHEMA or value['knowledge_mode'] not in ('engineering', 'paper', 'cold'):
        raise ValueError('unknown repository knowledge transfer')
    if not isinstance(value['records'], list) or len(value['records']) > MAX_RECORDS:
        raise ValueError('bounded repository reference inventory required')
    if not isinstance(value['unavailable'], list) or len(canonical(value)) > MAX_BYTES:
        raise ValueError('bounded repository transfer required')
    seen = set()
    for record in value['records']:
        exact_fields(record, {'kind', 'row', 'origin', 'source_sha256'})
        if record['kind'] not in KINDS or not isinstance(record['row'], dict):
            raise ValueError('repository notes/profiles only, not task state')
        if (not isinstance(record['origin'], str) or len(record['origin'])>4096 or
                not isinstance(record['source_sha256'], str) or not re.fullmatch('[0-9a-f]{64}',record['source_sha256'])):
            raise ValueError('bounded original repository reference provenance required')
        key = digest(dict(kind=record['kind'], row=record['row']))
        if key in seen:
            raise ValueError('duplicate transferred repository reference')
        seen.add(key)
    return value


def retained(workspace):
    config = workspace.authority.get('repository_knowledge')
    if not config:
        return None
    path = workspace.owner/'repository_knowledge.json'
    if path.is_symlink() or file_digest(path) != config['sha256']:
        raise ValueError('frozen repository knowledge transfer changed')
    value = validate(load(path, max_bytes=MAX_BYTES))
    if value['knowledge_mode'] != workspace.authority.get('knowledge_mode', 'engineering'):
        raise ValueError('repository knowledge mode changed')
    return value


def collect(workspace):
    """Only explicitly retained references; corrupt optional entries are gaps."""
    records = []; unavailable = []
    try:
        previous = retained(workspace)
        if previous:
            records.extend(previous['records'])
            unavailable.extend(previous['unavailable'])
    except (ValueError, OSError, KeyError, TypeError) as exc:
        unavailable.append(dict(reference='repository_knowledge.json', reason=str(exc)))
    for kind in KINDS:
        for path in sorted((workspace.owner/kind).glob('*.json')):
            try:
                if path.is_symlink():
                    raise ValueError('redirected repository reference')
                row = load(path, max_bytes=8*1024**2 if kind=='repository_profiles' else 64*1024)
                records.append(dict(kind=kind, row=row, origin=str(path), source_sha256=file_digest(path)))
            except (ValueError, OSError, KeyError, TypeError) as exc:
                unavailable.append(dict(reference=str(path), reason=str(exc)))
    preparation=workspace.owner/'library_preparation.json'
    if preparation.exists():
        try:
            unavailable.extend(load(preparation,max_bytes=256*1024).get('unavailable',[]))
        except (ValueError,OSError,TypeError) as exc:
            unavailable.append(dict(reference='library_preparation.json',reason=str(exc)))
    unique = {}
    for record in records:
        unique.setdefault(digest(dict(kind=record['kind'], row=record['row'])), record)
    return list(unique.values()), list({digest(r):r for r in unavailable}.values())


def snapshot(workspace):
    from .experience.repository import record_cards
    from .repository_environment import identity
    from .workspace_knowledge import dependency_state
    records, unavailable = collect(workspace)
    _,current=dependency_state(workspace)
    value = dict(schema_version=SCHEMA, parent_authority_digest=digest(workspace.authority),
        knowledge_mode=workspace.authority.get('knowledge_mode', 'engineering'),
        runtime_identity_digest=identity(workspace), records=[], unavailable=unavailable,
        scope='Same integration lineage; original source-linked claims and scoped profile facts only. '
              'No target assets/drivers, accepted choices, experiments or budgets are transferred. '
              'Not external-history import, automatic learning, semantic-neutrality certification or new validation.')
    omitted = 0
    for record in records:
        try:
            if not current:raise ValueError('current native source/build dependency changed')
            record_cards(workspace, record)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            value['unavailable'].append(dict(reference=record['origin'], reason=str(exc)))
            continue
        value['records'].append(record)
        if len(value['records']) > MAX_RECORDS or len(canonical(value)) > MAX_BYTES-32768:
            value['records'].pop(); omitted += 1
    if omitted:
        value['unavailable'].append(dict(reference='transfer_context_limit',
            reason='%d optional references omitted from bounded transfer; not evidence of absent solver capability' % omitted))
    # Error lists must not recursively grow every time a task is resumed.
    value['unavailable'] = list({digest(r):r for r in value['unavailable']}.values())[:256]
    return validate(value)
