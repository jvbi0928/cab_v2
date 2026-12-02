"""Owner-controlled adapter dispatch. Candidate declarations do not register code."""


def adapter_for(config):
    from .cipc_diagnostic_adapter import CipcDiagnostics, PORT
    from .native_workspace import verify_registration
    if not isinstance(config, dict) or config.get('port') not in (PORT,'cipc-sewn-shell-rpc-v1'):
        raise ValueError('no reviewed diagnostic adapter for this native runtime')
    verify_registration(config)
    if config['port']=='cipc-sewn-shell-rpc-v1':
        from .cipc_garment_diagnostics import GarmentDiagnostics
        return GarmentDiagnostics(binding=dict(port=config['port'],identity=config['identity']))
    return CipcDiagnostics(binding=dict(port=config['port'], identity=config['identity']))


def capabilities(workspace):
    workspace.verify()
    if workspace.authority.get('adapter_target'):
        from .repository_execution import diagnostics
        return diagnostics(workspace).capabilities()
    config = workspace.authority.get('native')
    if not config:
        return dict(status='UNAVAILABLE', reason='No native runtime registered; no solver metrics inferred.', scene_accepted=False)
    return adapter_for(config).capabilities()
