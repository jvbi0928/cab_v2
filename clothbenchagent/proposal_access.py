"""Owner-inventoried, bounded, per-call read-only source snapshots.

This is file delivery, not permission discovery. The proposal cannot nominate
paths: IDs/categories/root are authorized independently in the provider policy.
"""
import copy
import hashlib
from pathlib import Path
import re

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import exact_fields, confined, load


def source_inventory(files):
    """Bind current bytes in the owner context before any provider is invoked."""
    result = {}
    for key, entry in files.items():
        if entry['category'] not in ('config', 'source'):
            continue
        path = Path(entry['path']).absolute()
        if any(p.is_symlink() for p in (path,) + tuple(path.parents)) or not path.is_file():
            raise ValueError('redirected or missing proposal source')
        result[key] = {'path': str(path), 'category': entry['category'], 'sha256': file_digest(path),
                       'bytes': path.stat().st_size}
    return result


def validate_source_policy(policy):
    exact_fields(policy, {'repository_root', 'file_ids', 'max_file_bytes', 'max_total_bytes'})
    root = Path(policy['repository_root'])
    if not root.is_absolute() or not root.is_dir() or root != root.resolve() or any(p.is_symlink() for p in (root,) + tuple(root.parents)):
        raise ValueError('explicit nonredirected source repository required')
    if not isinstance(policy['file_ids'], dict) or not policy['file_ids']:
        raise ValueError('explicit source IDs and categories required')
    for key, category in policy['file_ids'].items():
        if not isinstance(key, str) or key == 'manifest.json' or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', key) is None or category not in ('config', 'source'):
            raise ValueError('safe source ID and source/config category required')
    if any(type(policy[k]) is not int or policy[k] <= 0 for k in ('max_file_bytes', 'max_total_bytes')):
        raise ValueError('positive finite source size budgets required')
    if policy['max_file_bytes'] > policy['max_total_bytes']:
        raise ValueError('per-file source allowance exceeds total')


def materialize_source_view(folder, context, policy, forbidden_roots=()):
    validate_source_policy(policy)
    if 'source_view' in context:
        raise ValueError('source view is harness-owned, not caller-supplied')
    if context.get('repository_root') != policy['repository_root']:
        raise ValueError('source repository differs from owner policy')
    inventory = context.get('source_inventory')
    if not isinstance(inventory, dict):
        raise ValueError('current owner source inventory required')
    from .skill_runtime import SKILL_ROOT
    forbidden = [SKILL_ROOT.resolve()] + [Path(p).resolve() for p in forbidden_roots]
    root, total, snapshots, entries = Path(policy['repository_root']), 0, {}, {}
    for key in sorted(set(inventory).intersection(policy['file_ids'])):
        item = inventory[key]
        exact_fields(item, {'path', 'category', 'sha256', 'bytes'})
        if item['category'] != policy['file_ids'][key]:
            raise ValueError('source category not authorized for '+key)
        if type(item['bytes']) is not int or item['bytes'] < 0 or item['bytes'] > policy['max_file_bytes']:
            raise ValueError('source file exceeds frozen size budget')
        total += item['bytes']
        if total > policy['max_total_bytes']:
            raise ValueError('source view exceeds total size budget')
        path = Path(item['path'])
        if not path.is_absolute():
            raise ValueError('absolute owner-inventoried source required')
        relative = path.relative_to(root).as_posix()
        path = confined(root, relative)
        if any(path == denied or denied in path.parents for denied in forbidden):
            raise ValueError('source view exposes authority or Skill material')
        with path.open('rb') as stream:
            payload = stream.read(policy['max_file_bytes'] + 1)
        if len(payload) != item['bytes'] or hashlib.sha256(payload).hexdigest() != item['sha256']:
            raise ValueError('source bytes changed after owner inventory: '+key)
        payload.decode('utf-8')  # code/config view, not arbitrary binary upload
        entries[key] = dict(item, repository_relative=relative, view_path='/inputs/'+key)
        snapshots[key] = payload
    folder = Path(folder)
    folder.mkdir(exist_ok=False)
    for key, payload in snapshots.items():
        with (folder/key).open('xb') as stream:
            stream.write(payload)
    manifest = {'schema_version': 'proposal-source-view-v1', 'files': entries, 'total_bytes': total,
                'owner_context_digest': digest(context), 'policy_digest': digest(policy),
                'candidate_digest': context.get('feedback', {}).get('candidate_digest') if isinstance(context.get('feedback'), dict) else None}
    immutable_json(folder/'manifest.json', manifest)
    delivered = copy.deepcopy(context)
    delivered['source_view'] = {'manifest_path': '/inputs/manifest.json', 'manifest_digest': digest(manifest), 'files': entries}
    return delivered, manifest


def verify_source_view(folder, manifest):
    folder = Path(folder)
    if digest(load(folder/'manifest.json')) != digest(manifest):
        raise ValueError('source snapshot manifest changed')
    for key, item in manifest['files'].items():
        path = confined(folder, key)
        if path.stat().st_size != item['bytes'] or file_digest(path) != item['sha256']:
            raise ValueError('source snapshot changed: '+key)
