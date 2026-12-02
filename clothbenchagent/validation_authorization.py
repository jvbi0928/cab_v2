"""Explicit owner-only development authorization; never supplied by the model.

Metering has no token ceiling. Finite non-token process/tool safety allowances
remain visible, and neither inherited costs nor simulation repairs are reset.
"""
from .contracts import strict_io

FIELDS={'schema_version','reason','token_policy','additional_model_turns','additional_author_seconds',
    'additional_tool_calls','additional_job_count','additional_job_seconds'}


def validate(value):
    strict_io.exact_fields(value,FIELDS)
    if value['schema_version']!='owner-metered-validation-v1' or value['token_policy']!='metered_validation':
        raise ValueError('explicit owner metered-validation authorization required')
    if not isinstance(value['reason'],str) or not value['reason'].strip() or len(value['reason'])>2000:
        raise ValueError('retain the actual owner authorization, not an implicit budget reset')
    for key in FIELDS-{'schema_version','reason','token_policy'}:
        if type(value[key]) is not int or value[key]<0:raise ValueError('nonnegative explicit development allowance required: '+key)
    return value


def model_bounds(config,authorization):
    if authorization is None:return {k:config[k] for k in ('max_tokens','max_turns','max_seconds','tokens_per_turn','token_policy')}
    a=validate(authorization)
    return dict(max_tokens=None,tokens_per_turn=None,token_policy=a['token_policy'],
        max_turns=config['max_turns']+a['additional_model_turns'],
        max_seconds=config['max_seconds']+a['additional_author_seconds'])
