"""Owner-declared stage allocations inside an unchanged cumulative token cap.

Reserves protect downstream work, not a renewed grant per retry. Historical
campaigns without this optional policy retain their original behavior.
"""
import copy

from .contracts.strict_io import exact_fields
from .workflow_budget import WorkflowBudgetExceeded

STAGES = ('production', 'construction', 'repair', 'author_extract', 'author_review', 'author_compile',
          'repository_investigation', 'repository_probe', 'native_composition')


def validate(policy, total):
    if policy is None:
        return None
    exact_fields(policy, {'schema_version', 'stages'})
    if policy['schema_version'] != 'stage-token-allocation-v1' or not isinstance(policy['stages'], dict) or not policy['stages']:
        raise ValueError('explicit nonempty stage token allocation required')
    for stage, rule in policy['stages'].items():
        if stage not in STAGES:
            raise ValueError('unknown token allocation stage')
        exact_fields(rule, {'max_tokens_per_call', 'minimum_tokens_per_call', 'reserve_after_tokens'})
        if any(type(v) is not int for v in rule.values()):
            raise ValueError('integer token allocations required')
        maximum, minimum, reserve = (rule[k] for k in ('max_tokens_per_call', 'minimum_tokens_per_call', 'reserve_after_tokens'))
        if not 0 < minimum <= maximum <= total or not 0 <= reserve <= total-minimum:
            raise ValueError('stage allocation exceeds unchanged campaign cap')
    return copy.deepcopy(policy)


def rule_for(campaign, stage):
    policy = validate(campaign.get('token_allocation'), campaign['limits']['max_tokens'])
    if policy is None:
        return None
    if stage not in policy['stages']:
        raise ValueError('enrolled stage lacks frozen token allocation')
    return policy['stages'][stage]


def allowance(rule, remaining, requested):
    if rule is None:
        return min(remaining, requested)
    granted = min(requested, rule['max_tokens_per_call'], remaining-rule['reserve_after_tokens'])
    if granted < rule['minimum_tokens_per_call']:
        raise WorkflowBudgetExceeded('stage token allocation exhausted; downstream reserve retained')
    return granted


def development_policy(total):
    """Engineering allocation, not an empirically optimal universal budget."""
    if type(total) is not int or total < 100000:
        raise ValueError('development allocation needs at least 100000 authorized total tokens')
    minimum = min(40000, total//10)
    def rule(maximum, reserve):
        return {'max_tokens_per_call': maximum, 'minimum_tokens_per_call': minimum, 'reserve_after_tokens': reserve}
    policy = {'schema_version': 'stage-token-allocation-v1', 'stages': {
        'production': rule(total//5, total*3//5),
        'construction': rule(total*4//5, total//5),
        'repair': rule(total//3, 0)}}
    return validate(policy, total)


def planned_policy(total, stage_plan, stage_limits):
    """Freeze reserves from actual future stages, never from a scene name.

    Each stage occurs once in the plan; its reserved floor covers its expected
    later work, not unlimited retries. Retries still share the unchanged cap.
    Excluded stages receive neither a grant nor a phantom downstream reserve.
    """
    if (not isinstance(stage_plan, list) or not stage_plan or
            any(s not in STAGES for s in stage_plan) or len(set(stage_plan)) != len(stage_plan)):
        raise ValueError('explicit unique known stage plan required')
    rules = {}
    reserve = 0
    for stage in reversed(stage_plan):
        item = stage_limits[stage]
        exact_fields(item, {'max_tokens_per_call','minimum_tokens_per_call','reserved_tokens'})
        if (any(type(v) is not int for v in item.values()) or
                not 0 < item['minimum_tokens_per_call'] <= item['reserved_tokens'] <= item['max_tokens_per_call']):
            raise ValueError('invalid planned stage reserve')
        rules[stage] = dict(max_tokens_per_call=item['max_tokens_per_call'],
            minimum_tokens_per_call=item['minimum_tokens_per_call'], reserve_after_tokens=reserve)
        reserve += item['reserved_tokens']
    if reserve > total:
        raise ValueError('planned stage reserves exceed authorized total')
    return validate(dict(schema_version='stage-token-allocation-v1', stages=rules), total)
