"""Read-only repository provenance, not a solver adapter or scene answer.

A reference is owner-supplied upstream text plus a pinned Git tree. It never
imports or executes that text. Missing references mean unknown provenance.
"""
import hashlib
from pathlib import Path

from .contracts.scene_package import digest, file_digest
from .contracts.strict_io import load


def git_blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()


def reference_manifest(root):
    from .agent_workspace import canonical_directory, safe_path
    root=canonical_directory(Path(root))
    manifest=load(root/'reference.json')
    if manifest.get('schema_version')!='repository-reference-v1':
        raise ValueError('unknown repository reference schema')
    if not manifest.get('commit') or not manifest.get('upstream'):
        raise ValueError('reference needs pinned revision and upstream attribution')
    for relative,sha in manifest['downloaded'].items():
        p=safe_path(root,relative)
        if not p.is_file() or file_digest(p)!=sha:
            raise ValueError('reference file changed: '+relative)
        if git_blob(p.read_bytes())!=manifest['tree'][relative]:
            raise ValueError('reference file does not match pinned Git blob: '+relative)
    for relative in manifest['examples']:
        if relative not in manifest['downloaded']:
            raise ValueError('reference example not downloaded')
    return manifest


def investigate(repository, reference=None):
    """Compare registered source trees, not arbitrary host paths or assets."""
    from .repository_investigation import TEXT_SUFFIXES, PRUNED
    import os
    repository=Path(repository)
    current={}
    for scope in ('Library','Python/Drivers','Projects/FEMShell'):
        for folder,dirs,files in os.walk(str(repository/scope),followlinks=False):
            dirs[:]=sorted(d for d in dirs if not d.startswith('.') and d not in PRUNED)
            for d in dirs:
                if (Path(folder)/d).is_symlink():raise ValueError('redirected repository source')
            for name in sorted(files):
                p=Path(folder)/name
                if p.suffix.lower() not in TEXT_SUFFIXES or name.startswith('.'):continue
                if p.is_symlink() or not p.is_file():raise ValueError('redirected repository source')
                if p.stat().st_size>2*1024**2:raise ValueError('oversized repository source')
                current[p.relative_to(repository).as_posix()]=git_blob(p.read_bytes())
    row=dict(schema_version='repository-investigation-v1',source_digest=digest(current),
        scope=['Library','Python/Drivers','Projects/FEMShell (text only; no inputs/outputs)'],
        reference_status='UNAVAILABLE',modified=[],local_only=[],missing=[],
        limitations=['Text identity is not compilation provenance or a physics validation.',
            'Local-only scene programs are not automatically authorized examples.'])
    if reference is None:
        row['limitations'].append('No pinned upstream reference: local modifications cannot be classified.')
        return row
    manifest=reference_manifest(reference);tree=manifest['tree']
    row.update(reference_status='PINNED_TEXT_COMPARISON',upstream=manifest['upstream'],commit=manifest['commit'],
        reference_manifest_sha256=file_digest(Path(reference)/'reference.json'),
        modified=sorted(p for p,h in current.items() if p in tree and h!=tree[p]),
        local_only=sorted(p for p in current if p not in tree),
        missing=sorted(p for p in manifest['examples'] if not (repository/p).is_file()))
    return row


def example_sources(repository,reference):
    """Explicit files: never expose nearby local gallery answers or mesh data."""
    m=reference_manifest(reference);repo=Path(repository);ref=Path(reference)
    return dict(upstream_examples=[str(ref/p) for p in m['examples']],
        local_examples=[str(repo/p) for p in m['examples'] if (repo/p).is_file()],
        upstream_comparison=[str(ref/p) for p in m['downloaded'] if p not in m['examples']])
