"""One argument inventory for dispatch validation and read-only introspection."""
from .contracts.tool_feedback import ToolContractError
from .workspace_tool_execution import LAUNCH_OPERATIONS

FIELDS = {
    'repository_environment': set(), 'adapter_submit': {'path'}, 'adapter_status': set(),
    'adapter_probe': {'path','seconds'},
    'adapter_exec': {'path','seconds','short_run'},
    'list': {'path','offset'}, 'read': {'path','start','count','column','expected_sha256'},
    'json_read': {'path','pointer','offset','count'}, 'tool_help': {'operation'},
    'search': {'path','query','offset'}, 'write': {'path','content','expected_sha256'},
    'exec': {'argv','seconds','runtime'},
    'native_exec': {'argv','seconds','assets','probe','objects','auxiliary_assets','method_plan','short_run'},
    'poll': {'job','offset','wait_seconds','until'},
    'observe': {'job','frames','include_raw','diagnostic_prefix'},
    'diagnose': {'job','diagnostic_prefix'}, 'diagnostic_capabilities': set(), 'native_api': set(), 'image': {'path'},
    'commit_parameters': {'path'}, 'plan_parameter_probe': {'path'},
    'review_parameter_probe': {'job'}, 'record_decision': {'path'}, 'remember_repository': {'path'},
    'cancel_job': {'job','reason','category','evidence'}, 'plan_short_run': {'path'},
    'components': {'component'}, 'component_exec': {'component','request','seconds'},
    'observation_query': {'job','metrics','object_ids','frames','time_range','offset','limit','diagnostic_prefix'},
    'analysis_exec': {'job','program','purpose','question','exit_condition','obligation_ids','seconds'},
    'workflow_status': set(), 'workflow_plan': {'path'}, 'workflow_return': {'path'},
    'knowledge_search': {'query','stage'}, 'knowledge_get': {'card_id'}, 'knowledge_use': {'path'},
    'checks': {'job','retry'}, 'await_job': {'job'}, 'input_snapshot': {'job','paths'},
}
REQUIRED = {op:{'path'} for op in ('list','read','json_read','image','commit_parameters',
    'plan_parameter_probe','record_decision','remember_repository','plan_short_run',
    'workflow_plan','workflow_return','knowledge_use')}
REQUIRED.update({op:{'job'} for op in ('poll','observe','diagnose','review_parameter_probe','checks','await_job')})
REQUIRED.update(search={'path','query'},write={'path','content','expected_sha256'},exec={'argv'},
    native_exec={'argv','assets'},cancel_job={'job','reason','category','evidence'},
    component_exec={'component','request'},observation_query={'job','metrics'},
    analysis_exec={'job','program','purpose','question','exit_condition','obligation_ids'},
    knowledge_search={'query'},knowledge_get={'card_id'},input_snapshot={'job','paths'})

# Both routes reach the SAME domain validators; inline documents are recorded
# by the ordinary immutable tool journal, not materialized as candidate files.
DOCUMENT_OPS = frozenset(('commit_parameters','plan_parameter_probe','record_decision',
    'remember_repository','plan_short_run','workflow_plan','workflow_return','knowledge_use','adapter_submit','adapter_probe','adapter_exec'))
for _op in DOCUMENT_OPS:
    FIELDS[_op].add('document')
    REQUIRED[_op] = set()
for _op in LAUNCH_OPERATIONS:
    FIELDS[_op].add('wait')


def document_input(arguments):
    return arguments['document'] if 'document' in arguments else arguments['path']


def argument_schema(operation):
    from .agent_workspace import WORKSPACE_TOOL
    from .workspace_proposal_contract import obj
    props=WORKSPACE_TOOL['inputSchema']['properties']
    fields={k:props[k] for k in sorted(FIELDS[operation])}
    if operation=='search':fields['query']=dict(fields['query'],minLength=1,maxLength=256)
    if operation=='json_read':
        from .workspace_json import MAX_COUNT
        fields['count']=dict(fields['count'],maximum=MAX_COUNT)
    fields['op']=dict(type='string',enum=[operation])
    schema=obj(fields,['op']+sorted(REQUIRED.get(operation,set())))
    if operation in DOCUMENT_OPS:
        schema['oneOf']=[dict(required=['document']),dict(required=['path'])]
    return schema


def model_tool():
    """Expose executable per-operation rules, not just a permissive op selector.

    Common property types stay at the root. Each compact branch restricts the
    allowed/required fields and supplies any operation-specific constraints.
    This is generated from argument_schema, not a second handwritten contract.
    Proposal semantics still use the task-specific tool_help document schema.
    """
    import copy
    from .agent_workspace import WORKSPACE_TOOL
    result = copy.deepcopy(WORKSPACE_TOOL)
    root = result['inputSchema']
    root['oneOf'] = []
    for operation in sorted(FIELDS):
        schema = argument_schema(operation)
        branch = dict(schema)
        branch['properties'] = {key: ({} if value == root['properties'].get(key) else value)
                                for key, value in schema['properties'].items()}
        root['oneOf'].append(branch)
    return result


def validate(arguments):
    from .workspace_proposal_contract import validate_value
    try:
        _validate(arguments)
        validate_value(arguments,argument_schema(arguments['op']),arguments['op'],root='arguments',
            label='Invalid tool arguments')
    except ToolContractError as exc:
        exc.tool_help.setdefault('failure_scope','interface_input')
        exc.tool_help.setdefault('attempted_operation_executed',False)
        raise


def _validate(arguments):
    op=arguments.get('op')
    if not isinstance(op,str) or op not in FIELDS:
        raise ToolContractError('unknown operation',field='op',expected=sorted(FIELDS),
            next_action='Use tool_help() to inspect available operations.')
    missing=REQUIRED.get(op,set())-set(arguments)
    extra=set(arguments)-FIELDS[op]-{'op'}
    if missing or extra:
        raise ToolContractError('missing or unknown operation arguments',operation=op,
            missing=sorted(missing),unexpected=sorted(extra),required=sorted(REQUIRED.get(op,set())),
            allowed=sorted(FIELDS[op]),next_action='Use tool_help(operation="'+op+'") for the actual contract.')
    if op=='search':
        query=arguments['query'];offset=arguments.get('offset',0)
        if not isinstance(query,str) or not 1<=len(query)<=256:
            raise ToolContractError('search.query must be one literal string, 1..256 characters',
                field='query',code='INVALID_LITERAL_QUERY',observed_type=type(query).__name__,
                expected=dict(type='string',minLength=1,maxLength=256),
                next_action='Submit one literal string, not an array or regex; issue separate searches if needed.')
        if type(offset) is not int or offset<0:
            raise ToolContractError('search.offset must be a nonnegative integer',field='offset',
                code='INVALID_OFFSET',expected=dict(type='integer',minimum=0),
                next_action='Omit offset for the first page; otherwise use the returned next_offset.')
    if op in DOCUMENT_OPS:
        if ('path' in arguments) == ('document' in arguments):
            raise ToolContractError('provide exactly one of document or path', operation=op,
                code='DOCUMENT_SOURCE_REQUIRED', alternatives=['document','path'],
                next_action='Use an inline JSON object, or the existing work/ JSON file; not both.')
        if 'document' in arguments and not isinstance(arguments['document'],dict):
            raise ToolContractError('document must be a JSON object', field='document', code='INVALID_DOCUMENT')


def execution_paths():
    return dict(cwd='/work',tool_file='work/example.py',process_file='/work/example.py',
        valid_script_arguments=['example.py','/work/example.py'],
        relative_work_prefix='work/example.py in argv would address /work/work/example.py; it is not the tool namespace.',
        native_asset_keys='Client.asset and native_exec assets use the tool key work/example.obj, not the process filesystem path.')


def help_for(workspace,operation=None):
    if operation is None:
        return dict(operations=sorted(FIELDS),next_action='Select operation to inspect its arguments and document contract.')
    if operation not in FIELDS:raise ValueError('unknown operation for tool_help')
    schema=argument_schema(operation)
    props=schema['properties']
    result=dict(operation=operation,required=sorted(REQUIRED.get(operation,set())),
        optional=sorted(FIELDS[operation]-REQUIRED.get(operation,set())),
        arguments={k:props[k] for k in sorted(FIELDS[operation])},
        argument_schema=schema,
        scope='Interface guidance only; not an execution grant, recipe, or evidence of correctness.')
    if operation in DOCUMENT_OPS:
        result['input_alternatives']=['document: inline JSON object (preferred)','path: existing work/ JSON file']
        result['document_max_bytes']=256*1024 if operation=='adapter_submit' else 64*1024
    if operation=='read':
        result.update(pagination='Follow next exactly, including column and expected_sha256. Oversized lines are split without dropping characters.',
            limits=dict(input_bytes=2*1024**2,text_json_bytes=12000,lines_per_call=200))
    if operation=='json_read':
        from .workspace_json import MAX_BYTES,MAX_COUNT
        result.update(defaults=dict(pointer='',offset=0,count=16),limits=dict(input_bytes=MAX_BYTES,count_max=MAX_COUNT),
            navigation='Empty pointer inspects root; /panels/0 addresses array element. Escape ~ as ~0 and / as ~1. Child containers are summaries, not recursive arrays.')
    if operation=='search':
        result['query_contract']=dict(props['query'],semantics='One literal substring; not an array or regular expression.')
    if operation=='commit_parameters':
        from .workspace_decisions import parameter_schema
        result['parameters']=parameter_schema()
    from .workspace_proposal_contract import document_schema
    schema=document_schema(workspace,operation)
    if schema is not None:
        result['document']=schema
        result['document_contract']='Shared executable shape contract (Draft 4 + x-maxUtf8Bytes); domain evidence/authority checks remain separate.'
    if operation=='adapter_submit':
        from .repository_adapter_protocol import configuration_schema_contract
        result['configuration_schema']=configuration_schema_contract()
        result['legacy_document']=document_schema(workspace,operation,version='repository-adapter-bundle-v1')
    if operation in ('adapter_probe','adapter_exec'):
        result['protocol_document']='source/adaptation/PROTOCOL.md'
        if operation=='adapter_exec':
            authority=workspace.authority.get('adapter_target')
            result['admission']=({k:authority[k] for k in ('bundle_digest','environment_identity','coverage','scope')} if authority else None)
            result['configuration_schema']='source/qualified_adapter/configuration.schema.json'
            result['short_run']='plan_short_run ID. Owner checks prefix then continues the same native process automatically.'
    if operation=='exec':
        result['runtimes']=dict(system='ordinary tools',native='legacy registered runtime exploration',
            environment='explicit repository grant; no prewritten adapter needed; still exploration, not acceptance')
    if operation=='cancel_job':
        result['execution_continuity_policy']=workspace.authority.get('execution_continuity_policy')
        result['behavior']='For protected targets, retain a cited concern and await the same job; no cancel signal. Owner safety/short-check decisions remain independent. Non-target exploration and historical workspaces keep their original cancellation policy.'
    if operation in ('workflow_plan','workflow_return'):
        from .workflow_state import document_contract,summary
        from .workflow_state import enabled
        result['available']=enabled(workspace)
        result['availability_scope']='Only workspaces with an owner-selected mainline policy use plans/returns; when unavailable, no plan/return is required and no policy may be invented.'
        result['inline_document']=document_schema(workspace,operation,inline=True)
        result['document_usage']=document_contract(operation,workspace)
        result['current_mainline']=summary(workspace)
    if operation=='component_exec':
        result['request_contract']='components(component=...) returns the installed operation schema; read source/components/README.md. request accepts an inline JSON object (preferred, max 64 KiB) or the existing work/ JSON file. Both reach identical component validators.'
    if operation in LAUNCH_OPERATIONS:
        result['execution_sequence']=dict(wait_true='Launch once, retain its receipt, then join that exact job without holding the workspace lock.',
            wait_false='Return STARTED with next_call={op: await_job, job: actual_job_id}. Follow it before dependent work.',
            default=False, recovery='An interrupted joined call can resume waiting only after a definite launch receipt; never replay an unknown launch.',
            success_scope='Tool success is not process success or scene acceptance; inspect result/checks. OWNER_TOOL_PENDING requires yielding the turn.')
    if operation in ('exec','native_exec'):result['execution_paths']=execution_paths()
    if 'seconds' in FIELDS[operation]:
        result['execution_time_contract']=dict(unit='wall_seconds_not_simulated_time',minimum=1,
            per_job_maximum=workspace.limits['max_job_seconds'],
            cumulative_limit=workspace.limits['max_total_job_seconds'],
            scope='Explicit workspace execution grant; cumulative remaining time is checked again at admission.')
    if operation in ('native_exec','commit_parameters','record_decision','plan_short_run','plan_parameter_probe'):
        result['document_source']=('This tool_help response and source/task/requirements.json; the qualified execution contract is in source/qualified_adapter. No source/runtime directory is installed.'
            if workspace.authority.get('adapter_target') else
            'source/runtime/README.md; registered runtime contracts and source/task/requirements.json remain authoritative.')
    return result
