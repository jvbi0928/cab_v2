"""Capability dispatch; scene choice is made by the text readers, not keywords."""
from . import text_scene_plan as shell
from . import sewn_garment_plan as sewn
from . import sewn_catalog_plan as catalog
from . import garment_public_entry as public
from .general_engineering_knowledge import general_engineering_knowledge


def contract(request, enabled=False, public_defaults=False, execution_policy=None):
    base=shell.contract(request,execution_policy)
    base['general_engineering_knowledge']=general_engineering_knowledge()
    if enabled and public_defaults:
        # Expose one actual garment production route, not a competing shell
        # approximation. Generic flat-cloth/solid scenes keep their own route.
        clothing={'skirt','tshirt','hoodie'}
        base['capabilities']={k:v for k,v in base['capabilities'].items() if k not in clothing}
        group=base['response_schema']['groups'][0]
        group['shape']='rectangle|solid_sphere|rounded_box'
        group['geometry']={k:v for k,v in group['geometry'].items() if k not in clothing}
        base['instructions']=[s for s in base['instructions'] if not any(
            word in s for word in ('garment','Garment','sewing','avatar fitting'))]
        base['alternative_registered_workflows']=[public.contract(request)]
        base['instructions']=base['instructions']+[
            'text-scene-plan-v3 supports rectangle, solid_sphere and static rounded_box in this installation. '
            'Unused fixed_regions/fixed_boxes must be []; moving/releasing supports and partial sphere constraints are unsupported.',
            'Complete wearable garments automatically use the registered parametric_sewn_garment component. '
            'No generator, solver or body-asset keywords are required in original_text. '
            'Select by semantic intent, not keyword matching; do not approximate unsupported clothes with a shell.',
            'Choose exactly ONE complete response schema; no invented hybrid.']
    elif enabled:
        base['alternative_registered_workflows']=[sewn.contract(request)]
        base['alternative_registered_workflows'][0]['catalog_extension']=catalog.contract(request)
        base['instructions']=base['instructions']+[
            'The unsupported-sewing/avatar statements above apply ONLY to text-scene-plan-v3.',
            'For flat-paper sewing use sewn-garment-plan-v2 for the original single upper garment, or its sewn-garment-plan-v3 catalog_extension for registered variants, no-hair body or independent garment composition. Never approximate sewing with an assembled shell.',
            'Choose exactly ONE complete response schema; no union wrapper or invented hybrid.']
    return base


def normalize(request, raw, enabled=False, public_defaults=False):
    if raw.get('schema_version')==public.SCHEMA:
        if not enabled or not public_defaults:raise ValueError('public garment defaults are not configured')
        return public.normalize(request,raw)
    if raw.get('schema_version') in ('sewn-garment-plan-v1','sewn-garment-plan-v2',catalog.SCHEMA):
        if not enabled: raise ValueError('paper garment workflow runtime is not configured')
        if raw.get('schema_version')==catalog.SCHEMA:return catalog.normalize(request,raw)
        return sewn.normalize(request,raw)
    plan,provenance=shell.normalize(request,raw)
    if public_defaults and any(g.get('shape') in ('skirt','tshirt','hoodie') for g in plan['groups']):
        raise ValueError('complete garments require the registered paper component, not an assembled-shell fallback')
    return plan,provenance


def compiler(plan):
    return sewn if plan.get('workflow')==sewn.WORKFLOW else shell


def compile_plan(request,plan,policy):
    return compiler(plan).compile_plan(request,plan,policy)


def independent_audit(request,proposal,scope):
    module=sewn if proposal.get('workflow')==sewn.WORKFLOW else shell
    return module.independent_audit(request,proposal,scope)
