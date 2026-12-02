"""Common retained evidence access, without laundering reader provenance."""
from .contracts.strict_io import load
from .contracts.scene_package import file_digest

TARGET_KINDS=('native','adapter_target')


def specification(workspace,job):
    from .workspace_progress import job_folder
    folder=job_folder(workspace,job)
    return folder,load(folder/'spec.json')


def stream_root(workspace,job):
    folder,spec=specification(workspace,job)
    return folder/('adapter' if spec.get('kind')=='adapter_target' else 'native')


def observations(workspace,job):
    _,spec=specification(workspace,job)
    if spec.get('kind')=='adapter_target':
        from .adapter_target import observations as read
    else:
        from .native_workspace import observations as read
    yield from read(workspace,job)


def verify(workspace,job,check=None):
    _,spec=specification(workspace,job)
    if spec.get('kind')=='adapter_target':
        if check and 'stream_manifest_sha256' in check:
            from .adapter_target import verify_checked_identity
            return verify_checked_identity(workspace,job,check)
        for _ in observations(workspace,job):pass
        return dict(state_stream_sha256=file_digest(stream_root(workspace,job)/'states.jsonl'))
    from .native_stream_validation import verify as legacy
    return legacy(workspace,job)


def observation_source(workspace,job,diagnostic_prefix=False):
    folder,spec=specification(workspace,job)
    if spec.get('kind')!='adapter_target':
        from .native_workspace import observation_source as legacy
        return legacy(workspace,job,diagnostic_prefix)
    from .adapter_target import observations as read
    from .adapter_schedule import coverage
    root=stream_root(workspace,job);manifest=load(root/'stream_manifest.json')
    return read(workspace,job,diagnostic_prefix),dict(source_manifest_kind=manifest['schema_version'],
        source_manifest_sha256=file_digest(root/'stream_manifest.json'),source_identity=manifest['identity'],
        observation_origin=manifest['observer_origin'],source_coverage=dict(
            available_states=manifest['state_count'],diagnostic_prefix=diagnostic_prefix,
            protocol_completed=manifest['protocol_completed'],
            **coverage(spec['adapter_target'],manifest['state_count'],manifest['protocol_completed'])))


def diagnostics(workspace):
    if workspace.authority.get('adapter_target'):
        from .adapter_validation_registry import target_provider
        return target_provider(workspace.authority['adapter_target']['manifest']).diagnostics(workspace)
    from .diagnostic_adapters import adapter_for
    return adapter_for(workspace.authority.get('native'))
