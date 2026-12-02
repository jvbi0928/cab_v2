"""Retain full stream verification; rehash sealed bytes before every reuse.

This is source validation, never a physics check or a new acceptance path.
Only complete owner-native streams qualify. Failed/torn prefixes retain their
separate journal verification and cannot be promoted by this cache.
"""
from .contracts.scene_package import digest,file_digest
from .contracts.strict_io import load,canonical
from .contracts.atomic_publication import write_bytes

VERSION='retained-native-stream-validation-v1'


def verify(workspace,job):
    from .native_workspace import observation_source
    from .workspace_progress import job_folder
    from .agent_workspace import safe_path
    from .native_target_observation import verify_stream_files
    folder=job_folder(workspace,job)
    for name in ('spec.json','job_result.json','native/stream_manifest.json'):
        safe_path(folder,name)
    rows,binding=observation_source(workspace,job)
    try:
        if binding.get('source_manifest_kind') not in ('native-target-state-stream-v1','native-target-state-stream-v2'):
            raise ValueError('retained validation requires a complete sealed native stream')
        expected=dict(schema_version=VERSION,job=job,source=binding,
            authority_digest=digest(workspace.authority),
            implementation_digest=digest(workspace.authority['implementation']),
            spec_sha256=file_digest(folder/'spec.json'),result_sha256=file_digest(folder/'job_result.json'))
        path=safe_path(workspace.owner,'native_stream_validation/'+job+'.json',exists=False)
        cached=path.exists()
        if cached and load(path)!=expected:
            raise ValueError('retained stream validation identity changed')
        count=None
        if not cached:
            count=0
            for _ in rows:count+=1
        # Even a cache hit verifies ALL sealed state/raw/journal bytes. It
        # skips JSON decoding only, never source identity or row provenance.
        manifest=verify_stream_files(folder/'native',binding['source_identity'])
        if (file_digest(folder/'native/stream_manifest.json')!=binding['source_manifest_sha256'] or
                count is not None and count!=manifest['state_count']):
            raise ValueError('native stream changed during retained validation')
        if not cached:write_bytes(path,canonical(expected)+b'\n')
        return dict(cache_hit=cached,states=manifest['state_count'],
            state_stream_sha256=manifest['files']['states.jsonl']['sha256'],
            source=binding,scene_accepted=False,
            scope='Full traversal retained; every sealed source byte rehashed on reuse. No new physical check or acceptance.')
    finally:
        if hasattr(rows,'close'):rows.close()
