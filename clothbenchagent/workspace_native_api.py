"""Read the registered execution interface without starting a native process."""
from .contracts.scene_package import digest,file_digest


def adapter_configuration(workspace, adapted):
    """Expose the exact Agent-authored schema, never an owner-authored answer."""
    from .contracts.strict_io import load,canonical
    from .repository_adapter_protocol import check_schema
    name='qualified_adapter/configuration.schema.json'
    path=workspace.file('source/'+name)
    entry=workspace.authority['source_inventory'][name]
    manifest=adapted['manifest'];execution=manifest['execution']
    if (digest(manifest)!=adapted['bundle_digest'] or file_digest(path)!=entry['sha256'] or
            entry['sha256']!=manifest['files'][execution['input_schema']]):
        raise ValueError('qualified configuration schema identity changed')
    schema=load(path,max_bytes=256*1024);check_schema(schema)
    result=dict(path='source/'+name,sha256=entry['sha256'],
        status='EXACT_ADAPTER_INPUT_SCHEMA_NOT_PHYSICAL_DEFAULTS',
        execution_protocol=execution['protocol'],
        scope='Authored by the qualified adapter candidate; scope admission is not target validation. '
              'Schema bounds/types are not recommended parameters or proof of correct physics.')
    if len(canonical(schema))<=12288:
        result.update(schema=schema,complete=True)
    else:
        # Do not silently truncate schemas into apparently complete contracts.
        names=sorted(schema.get('properties',{}))
        required=schema.get('required',[])
        def bounded_names(values):
            chosen=[]
            for value in values[:32]:
                if len(canonical(chosen+[value]))>2048:break
                chosen.append(value)
            return chosen
        properties_preview=bounded_names(names);required_preview=bounded_names(required)
        result.update(complete=False,property_count=len(names),property_names=properties_preview,
            property_names_omitted=len(names)-len(properties_preview),
            required_count=len(required),required_names=required_preview,
            required_names_omitted=len(required)-len(required_preview),
            next_action='Use json_read on the frozen schema to retrieve required fields/nested shapes before submitting configuration.')
    return result


def contract(workspace):
    from .native_workspace import verify_registration
    from .workspace_tool_contract import execution_paths
    adapted=workspace.authority.get('adapter_target')
    if adapted:
        from .contracts.strict_io import canonical
        from .workspace_proposal_contract import document_schema
        limitations=[]
        for entry in adapted['manifest']['limitations']:
            if len(canonical(limitations+[entry]))>4096:break
            limitations.append(entry)
        return dict(status='AUTHORIZED_ADAPTER_VALIDATION_INTERFACE' if adapted.get('unregistered_validation') else 'QUALIFIED_ADAPTER_TARGET_INTERFACE',bundle_digest=adapted['bundle_digest'],
            environment_identity=adapted['environment_identity'],coverage=adapted['coverage'],
            api=dict(execute='adapter_exec',manifest='source/qualified_adapter/manifest.json',
                configuration_schema='source/qualified_adapter/configuration.schema.json',
                implementation='source/qualified_adapter/files/',protocol='source/adaptation/PROTOCOL.md'),
            task_contract=document_schema(workspace,'adapter_exec')['properties']['task'],
            initialization_policy=adapted.get('initialization_policy'),
            initialization_plan_contract=document_schema(workspace,'adapter_exec')['properties'].get('initialization_plan'),
            configuration_contract=adapter_configuration(workspace,adapted),
            qualification_scope='UNREGISTERED_VALIDATION_NOT_QUALIFICATION' if adapted.get('unregistered_validation') else (adapted.get('eligibility') or {}).get('state','SCOPED_TARGET_ADMISSION'),
            deferred_findings=(adapted.get('eligibility') or {}).get('deferred_findings',[]),
            unresolved_limitations=limitations,
            limitations_omitted=len(adapted['manifest']['limitations'])-len(limitations),
            scope='Use exact qualified adapter with fresh assets/configuration. Do not repeat onboarding or invoke a legacy native port.',
            process_started=False,scene_accepted=False)
    config=workspace.authority.get('native')
    if not config:return dict(status='UNAVAILABLE',reason='No registered native execution interface',scene_accepted=False)
    verify_registration(config)
    if config['port']=='cipc-fresh-shell-rpc-v1':
        from .cipc_rpc_port import interface_contract
    elif config['port']=='cipc-sewn-shell-rpc-v1':
        from .cipc_garment_rpc_port import interface_contract
    else:raise ValueError('registered port has no reviewed interface description')
    # These capability bits come from the registered build identity, never a
    # scene-name selector or model-supplied claim. Assets do not yet exist.
    bound=dict(config,fixed_volume_input_witness=config['identity'].get('fixed_volume_input_witness',False),
        geometry=(workspace.authority.get('components') or {}).get('garment'))
    description=interface_contract(bound)
    return dict(status='REGISTERED_INTERFACE_NOT_NATIVE_STATE',runtime_identity_digest=digest(config),api=description,
        execution_paths=execution_paths(),
        asset_scope='Per-job frozen assets are listed by live Client.describe(); an empty preflight asset list does not mean no mesh is allowed.',
        value_conversion='native_client.to_plain converts returned supported vectors/containers to JSON data without native calls.',
        scope='Shared with the live port descriptor. It does not set physical parameters, derive mapping order, execute constructors or prove a target scene.',
        process_started=False,scene_accepted=False)
