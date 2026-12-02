"""Data contracts for generated adapters, not a repository/scene dispatcher."""
import math
import re

from .contracts import strict_io
from .contracts.scene_package import file_digest
from .contracts.tool_feedback import ToolContractError

PROTOCOL = 'adapter-session-v1'
OBSERVATION_PROTOCOL = 'adapter-session-v2'
STAGED_PROTOCOL = 'adapter-session-v3'
TASK = 'adapter-task-v1'
SCHEMA_KEYWORDS = {'type','properties','required','additionalProperties','items',
    'minItems','maxItems','uniqueItems','minProperties','maxProperties','minLength','maxLength',
    'minimum','maximum','exclusiveMinimum','exclusiveMaximum','enum',
    'description','title','$schema','default'}


def configuration_schema_contract():
    return dict(dialect='http://json-schema.org/draft-04/schema#',
        keywords=sorted(SCHEMA_KEYWORDS), schema_max_bytes=256*1024,
        configuration_max_array_items=4096, configuration_max_nodes=16384,
        unsupported='References, regex and branching combinators are rejected explicitly, never ignored.')


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_.-]{0,99}', value):
        raise ValueError('bounded lower-case identifier required')


def execution_contract(value, files, entries, payload):
    strict_io.exact_fields(value, {'protocol', 'entrypoint', 'input_schema'}, {'observations'})
    if value['protocol'] not in (PROTOCOL, OBSERVATION_PROTOCOL, STAGED_PROTOCOL):
        raise ValueError('unsupported executable adapter protocol; do not invent continuity for a batch-only solver')
    if value['protocol']==PROTOCOL and 'observations' in value:
        raise ValueError('native readback sidecars require explicit adapter-session-v2')
    if value['protocol'] in (OBSERVATION_PROTOCOL,STAGED_PROTOCOL):
        observations=value.get('observations')
        if not isinstance(observations,dict) or not 1<=len(observations)<=8:
            raise ValueError('session v2 declares 1..8 observation IDs mapped to explicit format IDs')
        for name,fmt in observations.items(): identifier(name);identifier(fmt)
    if value['entrypoint'] not in entries or value['input_schema'] not in files:
        raise ValueError('execution must bind an inventoried entrypoint and input schema')
    if not entries[value['entrypoint']].endswith('.py'):
        raise ValueError('session protocol requires a Python launcher; it may invoke granted native tools')
    data = payload[value['input_schema']]
    if len(data) > 256*1024:
        raise ValueError('configuration schema exceeds 256 KiB')
    schema = strict_io.loads(data.decode())
    check_schema(schema)
    return schema


def check_schema(schema):
    # Generated schemas never fetch network resources or execute validators.
    # References are deliberately not resolved in this first bounded protocol.
    strict_io.validate_data(schema)
    if not isinstance(schema, dict) or schema.get('type') != 'object':
        raise ValueError('configuration schema must describe an object')
    visited = [0]
    def visit(value, depth=0, path='configuration_schema'):
        visited[0] += 1
        if depth > 16 or visited[0] > 4096:
            raise ValueError('configuration schema complexity limit')
        if isinstance(value, bool): return
        if not isinstance(value, dict):
            raise ValueError('configuration schema must be an object or boolean at '+path)
        unsupported = set(value) - SCHEMA_KEYWORDS
        if unsupported:
            raise ValueError('unsupported configuration schema keywords at '+path+': '+
                             ', '.join(sorted(unsupported))+'; see tool_help(operation="adapter_submit").configuration_schema')
        properties = value.get('properties', {})
        if not isinstance(properties, dict): raise ValueError('schema properties must be an object')
        for key,child in properties.items(): visit(child, depth+1, path+'/properties/'+key)
        for key in ('additionalProperties', 'items'):
            if key in value:
                child = value[key]
                if isinstance(child, list):
                    for i,item in enumerate(child): visit(item, depth+1, path+'/'+key+'/'+str(i))
                else: visit(child, depth+1, path+'/'+key)
    visit(schema)
    import jsonschema
    if schema.get('$schema', 'http://json-schema.org/draft-04/schema#') != 'http://json-schema.org/draft-04/schema#':
        raise ValueError('executable protocol uses the explicit Draft 4 subset; no silent dialect fallback')
    try:
        jsonschema.Draft4Validator.check_schema(schema)
    except jsonschema.SchemaError as exc:
        # Schema errors are candidate input feedback, not an exception that
        # leaves the tool journal unsettled and interrupts the model session.
        raise ValueError('invalid configuration schema at '+
                         '/'.join(str(p) for p in exc.path)+': '+exc.message[:1000])


def task_contract():
    from .workspace_submission_schema import adapter_task
    return adapter_task()


def object_assets(task):
    """Loaded geometry only; auxiliary pose/table assets stay fully frozen.

    Mapping notes describe object loading, not every auxiliary data sample.
    All task assets still contribute to the execution identity and hash checks.
    """
    assets=task['assets']
    return {assets[obj['asset']]['path']:assets[obj['asset']] for obj in task['objects']}


def validate_task(workspace, task, schema, operation='adapter_probe'):
    from .agent_workspace import relative_path
    strict_io.validate_data(task)
    from .workspace_proposal_contract import validate_value
    validate_value(task,task_contract(),operation,root='document.task')
    strict_io.exact_fields(task, {'schema_version', 'assets', 'objects', 'configuration'})
    if len(strict_io.canonical(task)) > 256 * 1024:
        raise ValueError('task metadata too large; retain geometry/trajectories as assets')
    if task['schema_version'] != TASK:
        raise ValueError('unknown adapter task schema')
    assets = task['assets']
    if not isinstance(assets, dict) or not 1 <= len(assets) <= 256:
        raise ValueError('bounded explicit task assets required')
    total = 0
    for name, asset in assets.items():
        identifier(name)
        strict_io.exact_fields(asset, {'path', 'sha256', 'format'})
        identifier(asset['format'])
        rel = relative_path(asset['path'])
        if rel.parts[0] != 'work':
            raise ValueError('task assets must be explicit work/ files')
        path = workspace.file(asset['path'])
        if not path.is_file() or path.stat().st_size > workspace.limits['max_file_bytes']:
            raise ValueError('bounded regular task asset required')
        total += path.stat().st_size
        if total > workspace.limits['max_work_bytes'] or file_digest(path) != asset['sha256']:
            raise ValueError('task asset changed or byte grant exceeded')
    objects = task['objects']
    if not isinstance(objects, list) or not 1 <= len(objects) <= 32:
        raise ValueError('1..32 explicit object bindings required')
    seen = set()
    for obj in objects:
        strict_io.exact_fields(obj, {'id', 'asset', 'role'})
        identifier(obj['id']); identifier(obj['role'])
        if obj['id'] in seen or obj['asset'] not in assets:
            raise ValueError('object identity duplicated or asset binding missing')
        seen.add(obj['id'])
    check_schema(schema)
    count = [0]
    def bounded(value, depth=0):
        count[0] += 1
        if depth > 32 or count[0] > 16384:
            raise ValueError('configuration data complexity exceeded; use explicit assets for bulk data')
        if isinstance(value,list):
            if len(value)>4096: raise ValueError('configuration array exceeds 4096 items; use an asset')
            for child in value: bounded(child,depth+1)
        elif isinstance(value,dict):
            for child in value.values(): bounded(child,depth+1)
    bounded(task['configuration'])
    validate_value(task['configuration'],schema,operation,root='document.task.configuration',
        label='adapter configuration does not satisfy its declared schema')


def validate_probe(workspace, value, operation='adapter_probe'):
    from .repository_adapter_bundle import retained
    strict_io.validate_data(value)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,operation,value)
    strict_io.exact_fields(value, {'bundle_digest', 'task'}, {'step_sizes','schedule','initialization_plan'})
    if 'initialization_plan' in value and operation!='adapter_exec':
        raise ValueError('initialization plans require an independent target observer, not an unverified probe')
    manifest, base = retained(workspace, value['bundle_digest'], executable=True)
    if ('step_sizes' in value)==('schedule' in value):raise ValueError('exactly one execution schedule is required')
    if 'schedule' in value:
        from .adapter_schedule import validate
        if manifest['execution']['protocol']!=STAGED_PROTOCOL:raise ValueError('bounded stages require adapter-session-v3')
        validate(value['schedule'],allow_conditions=operation=='adapter_exec')
    schema = strict_io.load(base/'files'/manifest['execution']['input_schema'], max_bytes=256*1024)
    try:validate_task(workspace, value['task'], schema,operation=operation)
    except ToolContractError as exc:
        if exc.tool_help.get('field','').startswith('document.task.configuration'):
            # Exact retained candidate schema, not guessed physical defaults.
            # Investigation workspaces have the inventoried work/ source;
            # qualified targets have a separate immutable source/ copy.
            qualified=workspace.authority.get('adapter_target') or {}
            qualified_here=qualified.get('bundle_digest')==value['bundle_digest']
            source='source/qualified_adapter/configuration.schema.json' if qualified_here else manifest['execution']['input_schema']
            exc.tool_help['configuration_contract']=dict(path=source,
                sha256=manifest['files'][manifest['execution']['input_schema']],
                bundle_digest=value['bundle_digest'],meaning='Exact retained schema; recheck digest before reading a mutable work/ copy.')
            complete=len(strict_io.canonical(schema))<=12288
            exc.tool_help['configuration_contract']['complete']=complete
            if complete:exc.tool_help['configuration_contract']['schema']=schema
            exc.tool_help['next_action']='Correct the indicated fields against the retained configuration schema. '+(
                'native_api().configuration_contract exposes the qualified schema; json_read can page its file. ' if qualified_here else
                'The inventoried input_schema is the schema you submitted with this bundle; if its work/ copy changed, consult the original retained submission, not new defaults. ')+(
                'Reuse the same assets and bundle; no solver was started and this is not a failed simulation.')
        raise
    steps = value.get('step_sizes',[])
    if not isinstance(steps, list) or len(steps) > 512 or any(
            type(dt) not in (float, int) or not math.isfinite(dt) or dt <= 0 for dt in steps):
        raise ValueError('0..512 explicit positive finite diagnostic step sizes required')
    return value
