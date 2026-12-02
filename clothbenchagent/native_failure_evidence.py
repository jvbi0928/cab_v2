"""Owner provenance gate for new-format failed-run diagnostic prefixes."""
from .contracts.scene_package import digest,file_digest
from .contracts.strict_io import load
from .native_state_journal import PROTOCOL,checkpoint,verified_prefix


def supported(folder):
    path=folder/'native_config.json'
    return path.exists() and load(path).get('observation_protocol')==PROTOCOL


def source(workspace,folder,spec,result):
    from .native_workspace import verify_registration
    from .process_receipt import read_process_receipt
    from .python_runtime import verified_readiness
    if result['status'] not in ('PROCESS_FAILED','CANCELLED','SUPERVISOR_ERROR','SUPERVISOR_INTERRUPTED'):
        raise ValueError('diagnostic prefix requires a terminal failed/cancelled native job')
    cfg=workspace.authority['native'];config=load(folder/'native_config.json');native=folder/'native'
    expected=dict(run_id=folder.name,workspace_authority_digest=digest(workspace.authority),
        candidate_inventory_digest=digest(spec['input_inventory']),assets_digest=digest(spec['native_assets']),
        binary_sha256=cfg['identity']['binary_sha256'],native_config_digest=digest(cfg))
    if 'auxiliary_assets' in spec:expected['auxiliary_assets_digest']=digest(spec['auxiliary_assets'])
    if (spec.get('authority_digest')!=digest(workspace.authority) or config.get('observation_protocol')!=PROTOCOL or
            config.get('identity')!=expected or config.get('output')!=str(native) or
            config.get('assets')!=spec['native_assets'] or config.get('auxiliary_assets',{})!=spec.get('auxiliary_assets',{}) or
            config.get('port')!=cfg['port'] or config.get('limits')!=cfg['limits']):
        raise ValueError('checkpoint worker configuration differs from frozen job')
    verify_registration(cfg)
    # A dead or failed model client alone is not proof the writer has stopped.
    # The private process receipt also binds all outputs, including torn tails.
    invocation=load(native/'process_invocation.json')
    process=read_process_receipt(native,invocation['argv'],native,invocation['environment_digest'])
    if type(process.get('returncode')) is not int:raise ValueError('native worker exit not established')
    runtime=load(native/'python_runtime_manifest.json')
    ready=verified_readiness(native,runtime['profile'])
    if ready['status']!='READY' or load(native/'worker_ready.json').get('identity')!=expected:
        raise ValueError('native worker readiness/provenance unavailable')
    if result.get('native_process',{}).get('process') is not None and result['native_process']['process']!=process:
        raise ValueError('native process receipt differs from job result')
    terminal=native/'native_result.json'
    if terminal.exists():
        value=load(terminal)
        if value.get('identity')!=expected or result.get('native',value)!=value:
            raise ValueError('failed native terminal identity differs')
    elif result.get('native',{}).get('status') not in (None,'MISSING_NATIVE_TERMINAL'):
        raise ValueError('claimed native terminal record is missing')
    head,binding=checkpoint(native,expected)
    binding.update(job_result_sha256=file_digest(folder/'job_result.json'),
        native_process_receipt_sha256=file_digest(native/'process_result.json'),
        native_config_sha256=file_digest(folder/'native_config.json'))
    binding['source_coverage'].update(candidate_status=result['status'],native_returncode=process['returncode'],
        native_timed_out=process['timed_out'],native_terminal_present=terminal.exists())
    return verified_prefix(native,expected,head),binding
