"""Executable metadata contracts; no scene defaults or execution authority."""
from .workspace_proposal_contract import obj,text,array,source_schema

IDENTIFIER=dict(type='string',pattern='^[a-z][a-z0-9_.-]{0,99}$')
SHA=dict(type='string',pattern='^[0-9a-f]{64}$')


def mapping(value,minimum,maximum,pattern=None):
    result=dict(type='object',minProperties=minimum,maxProperties=maximum)
    if pattern:result.update(patternProperties={pattern:value},additionalProperties=False)
    else:result['additionalProperties']=value
    return result


def workflow(operation,workspace,inline=False):
    from .workflow_state import PLAN_FIELDS,RETURN_FIELDS,ROLES
    if operation=='workflow_return':
        return obj({k:text(2000,True) for k in sorted(RETURN_FIELDS)},
            ['outcome','next_action'] if inline else sorted(RETURN_FIELDS),
            description='Evidence is a short text, not an object. Inline omission uses actual retained jobs or explicitly no execution evidence.')
    stages=['PREPARING','READY','EVALUATING','REPAIRING','PACKAGING']
    ids=dict(type='array',minItems=1,uniqueItems=True,items=dict(type='string'))
    if (workspace.authority.get('mainline_policy') or {}).get('obligation_selection')!='all-distinct-known-ids-v1':
        ids['maxItems']=12
    fields={k:text(1000,True) for k in ('purpose','question','expected_result','exit_condition')}
    fields.update(stage=dict(enum=stages),role=dict(enum=list(ROLES)),return_stage=dict(enum=stages),
        obligation_ids=ids,operation_budget=dict(type='integer',minimum=1,maximum=8),
        related_job=dict(type=['string','null']),repeat_reason=dict(text(1000,True),type=['string','null']))
    return obj(fields,['role','purpose'] if inline else sorted(PLAN_FIELDS),
        description='Inline omissions use current mainline bookkeeping, never physical defaults. Existing obligations/job identity, stage-role consistency, running-job and finalization checks remain mandatory.')


def knowledge_use():
    return obj(dict(card_id=dict(type='string'),decision=dict(enum=['adopted','considered','rejected']),
        parts=text(1500),rationale=text(1500),jobs=array(dict(type='string'),0,16)),
        description='Optional attribution of an actually delivered reference; not a truth or relevance certificate.')


def parameter_probe():
    from .workspace_decisions import parameter_schema
    parameters=parameter_schema();parameters.pop('required',None)
    return obj(dict(baseline_job=dict(type='string'),question=text(3000),parameters=parameters,
        numerics=dict(type='object',additionalProperties=dict(type='number')),
        dt=dict(type=['number','null'],minimum=0,exclusiveMinimum=True),
        coupling_reason=text(3000),expected_observation=text(3000),sources=array(source_schema(),1,12)),
        description='Diagnostic-only proposal. Numerical names/bounds come from actual registered baseline readback, not universal tolerances. Same assets, controls and physical duration are checked independently.')


def adapter_bundle(version='repository-adapter-bundle-v2'):
    from .repository_adapter_bundle import SCHEMA,EXECUTABLE_SCHEMA
    strings=array(text(4000,True),0,64)
    ref=obj(dict(path=dict(type='string',pattern='^source/'),sha256=SHA,
        start=dict(type='integer',minimum=1),end=dict(type='integer',minimum=1)))
    fields=dict(schema_version=dict(enum=[version]),adapter_id=IDENTIFIER,
        version=dict(type='string',pattern=r'^\d+\.\d+\.\d+$'),environment_identity=dict(type='string'),
        files=mapping(SHA,1,128),entrypoints=mapping(dict(type='string'),1,16,IDENTIFIER['pattern']),
        capabilities=array(obj(dict(id=IDENTIFIER,
            prerequisites=dict(array(IDENTIFIER,0,64),description='Capability identifiers, including external environmental capabilities. Put prose conditions in limitations, not here.'),
            limitations=strings)),1,64),
        source_refs=array(ref,1,64),
        validation_plan=array(obj(dict(id=IDENTIFIER,capability_ids=array(IDENTIFIER,1,64),
            question=text(4000,True),positive_expectation=text(4000,True),negative_expectation=text(4000,True))),1,64),
        limitations=strings)
    if version==EXECUTABLE_SCHEMA:
        fields['execution']=obj(dict(protocol=dict(enum=['adapter-session-v1','adapter-session-v2','adapter-session-v3']),
            entrypoint=dict(type='string'),input_schema=dict(type='string'),
            observations=mapping(IDENTIFIER,1,8,IDENTIFIER['pattern'])),
            ['protocol','entrypoint','input_schema'],
            description='observations is required for session-v2/v3 and forbidden for session-v1. V3 additionally supports bounded stages. Input schema must be an inventoried file. No self-certified observations.')
    elif version!=SCHEMA:
        # Unknown versions get a precise discriminator error, not a KeyError.
        fields['schema_version']=dict(enum=[SCHEMA,EXECUTABLE_SCHEMA])
    return obj(fields,schema_version=version,
        description='DRAFT intake only. File hashes, source ranges, execution protocol, dependencies and proposed test coverage are separately checked. No model-supplied acceptance fields.')


def adapter_task():
    from .repository_adapter_protocol import TASK
    return obj(dict(schema_version=dict(enum=[TASK]),
        assets=mapping(obj(dict(path=dict(type='string',pattern='^work/'),sha256=SHA,format=IDENTIFIER)),1,256,IDENTIFIER['pattern']),
        objects=array(obj(dict(id=IDENTIFIER,asset=dict(type='string'),role=IDENTIFIER)),1,32),
        configuration=dict(type='object',description='Validated against the exact retained adapter input schema; no implicit parameter values.')),
        schema_version=TASK,description='Explicit external assets and world/metre coordinates; role names are repository-declared. Actual files, object bindings and hashes remain checked.')


def adapter_run():
    from .adapter_schedule import schema
    from .initialization_relaxation import schema as relaxation_schema
    result=obj(dict(bundle_digest=SHA,task=adapter_task(),schedule=schema(),initialization_plan=relaxation_schema(),
        step_sizes=array(dict(type='number',minimum=0,exclusiveMinimum=True),0,512)),['bundle_digest','task'],
        description='Exactly one of step_sizes or schedule. Bounded stages require v3; conditions require an independent owner checker. A target provides its entire requested trajectory, not only a short prefix.')
    result['oneOf']=[dict(required=['step_sizes']),dict(required=['schedule'])]
    return result
