"""Versioned NL catalog composition; recipes are defaults, never fitted assets.

Variants are scoped engineering starting points, not universal safe intervals or
an anatomical classifier. Old v1/v2 requests retain their original contracts.
"""
import copy
import json

from .contracts.scene_package import number
from .contracts.strict_io import exact_fields, validate_data

SCHEMA = 'sewn-garment-plan-v3'
NO_HAIR_BODY = 'cipc_wm2_no_hair_v1'
NO_HAIR_SHA = '25abd3e150a20f6232805e79d09e336b6c4472452268bcda4575c98ad0c5c399'
PROFILE_VERSION = 'wm2-engineering-designs-v1'
TOP = {'shirt.width': 1.1, 'shirt.length': 1.05, 'sleeve.length': .3}
BOTTOM = {'pants.length': .68, 'pants.width': 1.2, 'pants.flare': 1.,
          'waistband.waist': 1.02, 'waistband.width': .2}
SKIRT = {'skirt.length': .4, 'skirt.ruffle': 1.1, 'skirt.flare': 10,
         'waistband.waist': 1.02, 'waistband.width': .2}
PROFILES = {
    'tshirt': {'short_sleeve': TOP, 'long_sleeve': dict(TOP, **{'sleeve.length': .9})},
    'straight_pants': {'ankle': BOTTOM, 'shorts': dict(BOTTOM, **{'pants.length': .35})},
    'skirt': {'short': SKIRT},
    'dress': {'short': dict(TOP, **dict(SKIRT, **{'shirt.length': 1.}))},
    'hooded_shirt': {'standard': dict(TOP, **{'sleeve.length': .9,
        'collar.component.hood_length': 1.15, 'collar.component.hood_depth': 1.8})},
}
FIELDS = {'items', 'body_profile', 'nominal_spacing', 'static_seconds', 'motion_sequence',
          'motion_frames', 'dt', 'gravity', 'initial_velocity', 'allow_registered_defaults',
          'allow_native_body_motion', 'fresh_paper_only', 'closed_world', 'seam_quality'}


def profile_disclosure():
    return dict(version=PROFILE_VERSION, body=NO_HAIR_BODY, recipes=copy.deepcopy(PROFILES),
        tested_scope='These recipes are unvalidated for any new request until its own hash-bound trial passes. '
        'Historical trial receipts, not this registry, record successful samples. '
        'No continuous size range, arbitrary combination or anatomical fit is certified.',
        semantics='pants.width changes crotch extension, not whole-pants circumference. '
        'shirt.length multiplies waist_line; sleeve.length uses arm length minus opening depth; '
        'pants.length multiplies _leg_length. Names describe design intent; rendered/physical lengths must be reported.',
        fit_definition='reasonable parameters and successful declared simulation checks, not aesthetic or comfort quality')


def body_motion_capabilities():
    from .sewn_garment_plan import BODY
    # The projected body has only these checked, materialized pose assets.
    # A motion available for the original topology is not automatically
    # available for another body. Production still verifies every pose hash.
    return {BODY:{'Kick':121,'Rumba_Dancing':121}, NO_HAIR_BODY:{'Rumba_Dancing':80}}


def contract(request):
    from . import sewn_garment_plan as legacy
    base=legacy.contract(request)
    # Do not carry contradictory legacy style restrictions into the v3 schema.
    base['instructions']=[
        'Return one JSON object only; interpret ONLY original_text. This is the v3 fresh flat-paper sewing workflow, not assembled cloth shells.',
        'Provide an explicit items list, 1..8 independent garments. Each item has style, variant, overrides, sources. '
        'Use the disclosed recipe matching the text. Long sleeves are tshirt/long_sleeve; shorts are straight_pants/shorts. '
        'Never sew independent items into a jumpsuit. dress is a single internally sewn garment.',
        'sources at top level cover every field (including items) with nonempty verbatim quotes. Item sources cover style and variant, '
        'and each explicit override as overrides.<parameter>. overrides must be {} unless the text explicitly gives numeric generator parameters. '
        'Schema units may also have source quotes. Do not invent measurements from words such as loose or comfortable.',
        'Only registered wm2 original or no-hair projected bodies and their body_motion_capabilities are supported. '
        'The original body supports Kick/Rumba_Dancing up to121 steps; the no-hair projection supports ONLY Rumba_Dancing up to80 steps. '
        'Native reuse and registered defaults must be explicitly permitted. No other objects, pins, unsupported tailoring or arbitrary motion.',
        'Select nominal mesh spacing from the text, in m/cm/mm. Motion steps start at2 and must not exceed the selected body/sequence capability; native dt exactly 0.04 s. '
        'Gravity [0,-9.81,0] in m/s^2, initial velocity [0,0,0] in m/s. Source pose span is (steps-1)*dt.',
        'static_seconds means a final continuous stable window, preceded by 0.2 s qualification, with at most 10 s extra total settling. '
        'Stages continue the SAME native state, never reload clothing or zero velocity between stages.',
        'All defaults are explicit engineering policies, not measured physical truth. Body tracking uses absolute-5mm-v3 '
        '(max coordinate-component error <=5mm plus relative L2 <=0.01), not penetration tolerance.',
        'seam_quality is strict-2mm-v1 or dynamic-3mm-v1, as explicitly requested. Dynamic 3mm is registered only at nominal 10mm: '
        'initialization/static max2mm; motion warning above2mm, stop above3mm. Geometry adjacency remains2mm. No collision exemptions.',
        'Initial placement uses bounded rigid panel translations; ramp sewing uses native springs from1 to100. '
        'These cannot repair all styles. Keep unsupported, missing or conflicting requirements in unresolved; never silently drop them.',
        'Reuse recipes/default values only. Freshly measure, draft and mesh ALL requested garments. No historical garment assets or answers.',
        'Variant defaults are starting points. Absolute requested lengths or precision not represented by this schema must remain unresolved; '
        'do not mislabel an estimated default as a measured anatomical guarantee.',
    ]
    base.update(response_schema=dict(schema_version=SCHEMA,length_unit='m|cm|mm',time_unit='s|ms',
        items=[dict(style='registered style',variant='registered variant',overrides={},
            sources=dict(style='exact quote',variant='exact quote'))],
        body_profile=legacy.BODY+'|'+NO_HAIR_BODY,nominal_spacing='positive length',static_seconds='positive time',
        motion_sequence='Kick|Rumba_Dancing',motion_frames='integer',dt='time',gravity=[0,-9.81,0],initial_velocity=[0,0,0],
        allow_registered_defaults=True,allow_native_body_motion=True,fresh_paper_only=True,closed_world=True,
        seam_quality='strict-2mm-v1|dynamic-3mm-v1',sources={k:'exact quote' for k in sorted(FIELDS)},unresolved=[]),
        design_profiles=profile_disclosure(),body_profiles=[legacy.BODY,NO_HAIR_BODY],
        body_motion_capabilities=body_motion_capabilities())
    base.pop('conditional_style_fields',None)
    return base


def _sources(request, sources, fields, optional=()):
    exact_fields(sources,fields,set(optional));result={}
    for key,quote in sources.items():
        if not isinstance(quote,str) or not quote.strip() or quote not in request['original_text']:
            raise ValueError('missing verbatim original source for '+key)
        start=request['original_text'].index(quote)
        result[key]=dict(quote=quote,span=[start,start+len(quote)])
    return result


def normalize(request, raw):
    from . import sewn_garment_plan as legacy
    validate_data(raw)
    exact_fields(raw,FIELDS|{'schema_version','length_unit','time_unit','sources','unresolved'})
    if raw['schema_version']!=SCHEMA or raw['unresolved']!=[]:
        raise ValueError('unresolved or unsupported catalog intent: '+str(raw.get('unresolved')))
    provenance=_sources(request,raw['sources'],FIELDS,('length_unit','time_unit'))
    return normalize_values(request,raw,provenance)


def normalize_values(request,raw,provenance):
    """Shared physical validation after a versioned reader checks provenance."""
    from . import sewn_garment_plan as legacy
    if raw['length_unit'] not in ('m','cm','mm') or raw['time_unit'] not in ('s','ms'):
        raise ValueError('unsupported units')
    plan={k:copy.deepcopy(raw[k]) for k in FIELDS if k!='items'}
    scales={'nominal_spacing':{'m':1.,'cm':.01,'mm':.001}[raw['length_unit']],
            'dt':{'s':1.,'ms':.001}[raw['time_unit']], 'static_seconds':{'s':1.,'ms':.001}[raw['time_unit']]}
    for key,low,high in [('nominal_spacing',.0025,.01),('dt',.04,.04),('static_seconds',.2,10.)]:
        if type(plan[key]) not in (int,float):raise ValueError('numeric quantity required: '+key)
        plan[key]=round(number(plan[key])*scales[key],12)
        if not low<=plan[key]<=high:raise ValueError('outside registered capability: '+key)
    available=body_motion_capabilities().get(plan['body_profile'],{})
    if plan['motion_sequence'] not in available:
        raise ValueError('unregistered body or motion')
    if type(plan['motion_frames']) is not int or not 2<=plan['motion_frames']<=available[plan['motion_sequence']]:
        raise ValueError('motion frames outside registered native sequence for this body')
    if abs(plan['static_seconds']/plan['dt']-round(plan['static_seconds']/plan['dt']))>1e-9:
        raise ValueError('static duration must contain integer native steps')
    for key in ('allow_registered_defaults','allow_native_body_motion','fresh_paper_only','closed_world'):
        if plan[key] is not True:raise ValueError('explicit permission required: '+key)
    for key,expected in [('gravity',[0.,-9.81,0.]),('initial_velocity',[0.,0.,0.])]:
        value=plan[key]
        if not isinstance(value,list) or len(value)!=3 or any(type(x) not in (float,int) for x in value):
            raise ValueError('explicit vector required: '+key)
        plan[key]=[float(number(x)) for x in value]
        if plan[key]!=expected:raise ValueError('unregistered actuator: '+key)
    from .garment_seam_quality import seam_quality_policy
    seam_quality_policy(plan['seam_quality'])
    if plan['seam_quality']=='dynamic-3mm-v1' and plan['nominal_spacing']!=.01:
        raise ValueError('dynamic 3mm policy is scoped to nominal 10mm')
    if not isinstance(raw['items'],list) or not 1<=len(raw['items'])<=8:
        raise ValueError('explicit 1..8 garment items required')
    parts=[]
    for item in raw['items']:
        exact_fields(item,{'style','variant','overrides','sources'})
        style=item['style'];variant=item['variant'];overrides=item['overrides']
        if not isinstance(style,str) or style not in PROFILES or not isinstance(variant,str) or variant not in PROFILES[style]:
            raise ValueError('unregistered style variant')
        if not isinstance(overrides,dict) or any(k not in PROFILES[style][variant] for k in overrides):
            raise ValueError('unregistered override field')
        for value in overrides.values():
            if type(value) not in (int,float):raise ValueError('numeric design override required')
            number(value)
        evidence=_sources(request,item['sources'],{'style','variant'}|{'overrides.'+k for k in overrides})
        values=copy.deepcopy(PROFILES[style][variant]);values.update(overrides)
        # Actual upstream schema/ranges are checked again by the pinned generator.
        parts.append((style,variant,values,overrides,evidence))
    order={'tshirt':0,'hooded_shirt':1,'dress':2,'straight_pants':3,'skirt':4}
    parts.sort(key=lambda p:(order[p[0]],p[1],json.dumps(p[2],sort_keys=True)))
    items=[];profiles=[]
    for i,(style,variant,values,overrides,evidence) in enumerate(parts):
        role='top' if style in ('tshirt','hooded_shirt') else 'bottom' if style in ('straight_pants','skirt') else 'dress'
        if sum(1 for s,_,_,_,_ in parts if (s in ('tshirt','hooded_shirt') if role=='top' else s in ('straight_pants','skirt') if role=='bottom' else s=='dress'))>1:
            role='garment_%02d'%(i+1)
        items.append(dict(id=role,style=style,design_overrides=values))
        profiles.append(dict(id=role,style=style,variant=variant,version=PROFILE_VERSION,explicit_overrides=overrides))
        provenance['item.'+role]=evidence
    plan.update(workflow=legacy.WORKFLOW,catalog_contract=SCHEMA,items=items,design_profiles=profiles,
        style='outfit' if len(items)>1 else items[0]['style'])
    return plan,provenance


def is_catalog(plan):
    return plan.get('catalog_contract') in (SCHEMA,'sewn-garment-plan-v4')


def placement_policy(plan):
    from .garment_placement import INITIAL_PLACEMENT_POLICY,MULTISCALE_INITIAL_PLACEMENT_POLICY
    return copy.deepcopy(MULTISCALE_INITIAL_PLACEMENT_POLICY if plan['style']=='outfit' else INITIAL_PLACEMENT_POLICY)
