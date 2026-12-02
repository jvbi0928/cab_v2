"""Executable proposal shapes shared by public help and domain entrypoints.

Only structure is validated here. Native meaning, citations, authority, task
binding and physics remain separate checks. No scene values are supplied.
"""
import json
import re
import jsonschema

from .contracts.tool_feedback import ToolContractError

OPERATIONS = ('commit_parameters', 'record_decision', 'plan_short_run', 'remember_repository',
    'workflow_plan','workflow_return','knowledge_use','plan_parameter_probe',
    'adapter_submit','adapter_probe','adapter_exec')


def obj(properties, required=None, **metadata):
    return dict(type='object', properties=properties,
                required=list(properties) if required is None else required,
                additionalProperties=False, **metadata)


def text(limit, byte_limit=False):
    if byte_limit:
        return dict(type='string', minLength=1, pattern=r'\S', **{'x-maxUtf8Bytes': limit})
    return dict(type='string', minLength=1, maxLength=limit, pattern=r'\S')


def array(items, minimum, maximum):
    return dict(type='array', items=items, minItems=minimum, maxItems=maximum)


def source_schema():
    return obj(dict(path=dict(type='string', pattern='^source/',
                             description='Actual authorized repository text, not task/tool/knowledge instructions.'),
                    sha256=dict(type='string', pattern='^[0-9a-f]{64}$',
                                description='Exact file digest returned by source read/search.'),
                    start=dict(type='integer', minimum=1), end=dict(type='integer', minimum=1),
                    quote=text(8000)),
               description='1-based inclusive existing lines, at most 200; quote must occur in them. Identity and content are checked separately.')


def applicability_schema():
    from .parameter_transfer import FACTORS
    from .workspace_decisions import PARAMETERS
    condition=dict(text(1500), type=['string', 'null'])
    comparison=obj(dict(relation=dict(enum=['same', 'different', 'unknown']), reason=text(1500)))
    group=obj(dict(parameters=dict(array(dict(enum=list(PARAMETERS)), 1, len(PARAMETERS)), uniqueItems=True),
                   decision=dict(enum=['reuse', 'convert', 'change', 'user_required']), reason=text(3000)))
    return obj(dict(search_scope=text(3000),
                    references=array(obj(dict(label=text(120), sources=array(source_schema(), 1, 12),
                                              conditions=obj({k: condition for k in FACTORS}))), 1, 6),
                    selected=text(120), comparison=obj({k: comparison for k in FACTORS}),
                    groups=array(group, 1, len(PARAMETERS)),
                    validation=obj(dict(question=text(3000), expected_observation=text(3000),
                                        risks=array(text(1500), 1, 12)))),
               description='Structured source comparison, not a paragraph. Labels are unique; selected names a reference; groups cover every parameter exactly once. Unknown conditions require unknown relation. These are claims, not runtime acceptance.')


def parameter_schema(contract):
    from .workspace_decisions import PARAMETERS, parameter_schema as values
    fields=dict(parameters=values(), sources=obj({k: array(source_schema(), 1, 6) for k in PARAMETERS},
                                                description='Map EACH parameter to references; not a flat path list.'),
                rationale=text(3000))
    if contract.get('transfer_review_required'):
        fields['applicability']=applicability_schema()
    if contract.get('fixed_volume_required') or contract.get('volume_required'):
        names=('density', 'youngs_modulus', 'poisson_ratio')
        fields['volume' if contract.get('volume_required') else 'fixed_volume']=obj(dict(parameters=obj({k: values()['properties'][k] for k in names}),
                                        sources=obj({k: array(source_schema(), 1, 6) for k in names}),
                                        rationale=text(3000)))
    if contract.get('clock_contract'):
        positive=dict(type='number',minimum=0,exclusiveMinimum=True)
        fields['clock']=obj(dict(dt=positive,output_interval=positive,sources=array(source_schema(),1,6),rationale=text(3000)),
            description='Choose from native source, preserving explicit user values and total duration; one output per step, at most 400 steps.')
    return obj(fields, description='Source-linked proposal only. No chosen values or fabricated citations. User values remain immutable.')


def decision_schema():
    fields={k: text(3000) for k in ('question', 'hypothesis', 'next_action', 'expected_observation')}
    fields.update(sources=array(source_schema(), 0, 12), jobs=array(text(120), 0, 20))
    required=list(fields)
    asset={k:text(1500) for k in ('asset','loader','coordinates','constraints')}
    asset['asset']['description']='Exact existing work/ mesh path only, e.g. work/cloth.obj; no hash or prose suffix. Owner computes the hash.'
    fields['mapping']=obj(dict(assets=array(obj(asset), 1, 8),
                              time_and_phases=text(3000)),
                         description='Distinct existing work/ asset paths. Mapping needs at least one repository citation; owner binds asset hashes.')
    return obj(fields, required)


def short_schema(requirements):
    garment=requirements.get('schema_version')=='workspace-garment-requirements-v2'
    maximum=requirements.get('motion_frames' if garment else 'steps')
    count=dict(type='integer', minimum=min(2, maximum) if maximum is not None else 1)
    if maximum is not None:count['maximum']=maximum
    return obj(dict(axis=dict(enum=['motion_steps' if garment else 'integration_steps']), count=count,
                    reason=text(2000, True), expected_checks=array(text(300, True), 1, 12)),
               description='Submit one full-length execution with this prefix. Expected checks are predictions, never pass evidence.')


def document_schema(workspace, operation, inline=False, version=None):
    from . import workspace_submission_schema as submission
    if operation in ('workflow_plan','workflow_return'):return submission.workflow(operation,workspace,inline)
    if operation=='knowledge_use':return submission.knowledge_use()
    if operation=='plan_parameter_probe':return submission.parameter_probe()
    if operation=='adapter_submit':return submission.adapter_bundle(version or 'repository-adapter-bundle-v2')
    if operation in ('adapter_probe','adapter_exec'):
        schema=submission.adapter_run();a=workspace.authority.get('adapter_target') if operation=='adapter_exec' else None
        if a and a.get('manifest',{}).get('execution',{}).get('observations'):
            from .adapter_validation_registry import target_provider
            contract=getattr(target_provider(a['manifest']),'task_contract',None)
            if callable(contract):schema['properties']['task']=contract()
        if a and a.get('initialization_policy'):
            schema['required'].append('initialization_plan')
        return schema
    if operation=='commit_parameters':
        return parameter_schema(workspace.authority.get('parameter_contract') or {})
    if operation=='record_decision':return decision_schema()
    if operation=='remember_repository':
        from .workspace_knowledge import TOPICS
        return obj(dict(topic=dict(enum=list(TOPICS)), claim=text(1500), scope=text(1500),
                        limitations=text(1500), sources=array(source_schema(), 1, 8)),
                   description='Version-bound source-supported repository facts, not cached target programs or assets.')
    if operation=='plan_short_run':
        from .contracts.strict_io import load
        path=workspace.root/'source/task/requirements.json'
        req=load(path) if path.exists() else {}
        if req.get('clock_contract'):
            from .workspace_decisions import choices
            from .workspace_clock import selected_requirements
            if choices(workspace):req=selected_requirements(workspace,req)
        return short_schema(req)
    return None


def _bytes(validator, maximum, instance, schema):
    if isinstance(instance, str) and len(instance.encode('utf-8'))>maximum:
        yield jsonschema.ValidationError('text exceeds %d UTF-8 bytes' % maximum)


VALIDATOR=jsonschema.validators.extend(jsonschema.Draft4Validator, {'x-maxUtf8Bytes': _bytes})


def _path(parts,root='document'):
    return (root+''.join('[%d]' % p if isinstance(p, int) else '.'+str(p)[:96] for p in parts))[:512]


def _bounded(value):
    encoded=json.dumps(value,ensure_ascii=False)
    if len(encoded.encode('utf-8'))<=1024:return value
    return dict(preview=encoded.encode('utf-8')[:768].decode('utf-8','ignore'),truncated=True)


def validate_value(value, schema, operation, root='document', label=None):
    # Bounded input has already passed strict JSON parsing at proposal(). Do
    # not echo the whole input/schema on error or make the model fix one field
    # per round trip. Domain validators still verify semantic cross-relations.
    errors=[]
    for error in VALIDATOR(schema).iter_errors(value):
        expected={k: v for k, v in error.schema.items() if k in
                  ('type', 'required', 'enum', 'minimum', 'maximum', 'minItems', 'maxItems',
                   'minLength', 'maxLength', 'pattern', 'x-maxUtf8Bytes', 'additionalProperties')}
        row=dict(field=_path(error.absolute_path,root), rule=error.validator,
                 observed_type=type(error.instance).__name__, expected=_bounded(expected),
                 message=error.message[:480])
        if error.validator=='required':row['missing']=_bounded([k for k in error.schema['required'] if k not in error.instance])
        if error.validator=='additionalProperties' and isinstance(error.instance, dict):
            names=set(error.instance)-set(error.schema.get('properties', {}))
            names=[k for k in names if not any(re.search(p,k) for p in error.schema.get('patternProperties',{}))]
            row['unexpected']=_bounded(sorted(names))
        if row not in errors:errors.append(row)
        if len(errors)==8:break
    if errors:
        first=errors[0]
        raise ToolContractError((label or 'Invalid '+operation+' proposal')+' at '+first['field']+': '+first['message'],
            operation=operation, code='INVALID_TOOL_ARGUMENT_STRUCTURE' if root=='arguments' else 'INVALID_PROPOSAL_STRUCTURE', field=first['field'], expected=first['expected'],
            errors=errors, errors_limit=8, failure_scope='interface_input', attempted_operation_executed=False,
            next_action='Correct the indicated structure using tool_help(operation="'+operation+'").'+('argument_schema' if root=='arguments' else 'document')+'. '
                        'Reuse the same assets, evidence and physical choices; this is not a failed simulation or a reason to restart a running job.')
    return value


def validate_document(workspace, operation, value, inline=False):
    version=value.get('schema_version') if operation=='adapter_submit' and isinstance(value,dict) else None
    schema=document_schema(workspace, operation, inline=inline,version=version)
    if schema is not None:validate_value(value, schema, operation)
    return value
