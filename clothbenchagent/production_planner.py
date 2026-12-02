"""Initial model-authored recipe, with owner semantics kept outside authorship.

The model authors only the recipe. Immutable owner requirements/checks are
attached mechanically, never generated or relaxed by the proposal agent.
"""
import copy

from .contracts.scene_package import digest
from .contracts.strict_io import exact_fields
from .scene_production import validate_proposal


def assemble_initial_recipe(request, package, intent_audit, response):
    exact_fields(response, {'type', 'request_digest', 'recipe'})
    if response['type'] != 'production_recipe' or response['request_digest'] != digest(request):
        raise ValueError('initial recipe response belongs to a different request/type')
    if intent_audit['request_digest'] != digest(request) or intent_audit['checks'] != package['checks']:
        raise ValueError('owner intent does not match the frozen request/package')
    recipe = copy.deepcopy(response['recipe'])
    if not isinstance(recipe, list):
        raise ValueError('recipe must be a list of registered tool operations')
    # Link the operations the model actually says consume this requirement.
    # An export is not necessarily labelled with every upstream requirement;
    # inventing a universal export link would reject otherwise valid recipes.
    requirements = []
    for requirement in intent_audit['requirements']:
        outlets = [c['check_id'] for c in package['checks']
                   if requirement['requirement_id'] in c['requirement_refs']]
        consumers = [op['operation_id'] for op in recipe
                     if requirement['requirement_id'] in op.get('requirement_refs', [])]
        requirements.append(dict(copy.deepcopy(requirement), implementation_refs=consumers,
            verification_refs=outlets))
    proposal = {'schema_version': 'production-proposal-v1', 'request_digest': digest(request),
        'requirements': requirements, 'recipe': recipe, 'scene_package': copy.deepcopy(package)}
    validate_proposal(request, proposal)
    return proposal
