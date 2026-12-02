"""User-facing garment intent, separate from implementation/dependency names.

Only installation choices may be defaulted here. Physical requests still need
verbatim evidence, and unknown styles/bodies/motions remain unsupported.
"""
import copy

from . import sewn_catalog_plan as catalog
from .contracts.strict_io import exact_fields, validate_data

SCHEMA = 'sewn-garment-plan-v4'
POLICY = 'garment-public-defaults-v1'
DEFAULT_BODY = 'default_adult_v1'
MOTIONS = {'dance_v1': 'Rumba_Dancing'}
DEFAULTS = dict(body_profile=DEFAULT_BODY, allow_registered_defaults=True,
                allow_native_body_motion=True, fresh_paper_only=True)
REQUIRED = catalog.FIELDS - set(DEFAULTS)


def policy():
    return dict(id=POLICY, component='parametric_sewn_garment',
        default_body=DEFAULT_BODY, body_description='默认成年人体，无头发',
        motion_aliases={'dance_v1': '伦巴舞，已登记的前80步'},
        defaults=copy.deepcopy(DEFAULTS),
        scope='Installation defaults, not quotes or inferred user measurements. '
              'Explicit contrary intent must remain unresolved, never overridden. '
              'Garments are always freshly generated. No arbitrary body or motion retargeting.')


def contract(request, initialization_controls=False):
    # No upstream project names, native model IDs or paths in this public
    # interpretation contract. Source mapping later retains exact attribution.
    return dict(request=request, workflow='parametric_sewn_garment',
        instructions=[
            'Return one JSON object. Interpret ONLY original_text plus the disclosed installation defaults. '
            'A complete wearable garment (shirt, pants, skirt, dress, hooded shirt, or supported combination) '
            'automatically selects this component. Do not require the user to name a generator, solver, body asset or implementation.',
            'Do not use clothing keywords alone to route. Cloth draped over a sphere or a flat fabric sheet is not a wearable garment. '
            'Negation, comparisons and unsupported objects must be respected. Unsupported clothing is unresolved, not approximated by a shell.',
            'items is 1..8 independent garments with style, variant, overrides and sources. '
            'Long sleeves are tshirt/long_sleeve; shorts are straight_pants/shorts; dress is one garment. '
            'Never join independent garments into a jumpsuit. No invented garments.',
            'Every required field and every supplied optional field needs a nonempty exact original-text quote in sources. '
            'Item sources cover style, variant and overrides.<parameter>. overrides is {} unless numeric generator parameters are explicit. '
            'Do not infer numeric measurements from loose, comfortable or similar words.',
            'Omit optional body_profile, allow_registered_defaults, allow_native_body_motion, fresh_paper_only when absent. '
            'The framework, NOT the model, supplies those defaults with separate policy provenance. '
            'Never pretend a garment-name quote explicitly requested an unmentioned body. Explicit requests that conflict with defaults remain unresolved.',
            'Only default_adult_v1 (default adult without hair) and dance_v1 (伦巴舞/Rumba) are currently available. '
            'The body may be left unspecified. Motion must be requested; arbitrary dancing, walking, running, other bodies or anatomical changes are not silently substituted.',
            'nominal_spacing is a paper meshing target, 2.5..10mm, not a maximum edge bound. '
            'Motion is 2..80 integrated steps, dt exactly0.04s. Gravity [0,-9.81,0]m/s^2, initial_velocity [0,0,0]m/s.',
            'static_seconds is the single continuous stable window, .2..10s; no extra qualification window, and at most10s extra total settling. '
            + ('Same native state throughout; no reload or static/motion velocity reset. '
               'During initialization the internal agent may propose source-supported bounded dissipation, '
               'with actual observations and withdrawal before the physical static window; downstream admission determines support. '
               if initialization_controls else 'Same native state throughout, no reload or velocity reset. ')
            + 'Explicit incompatible timing remains unresolved.',
            'seam_quality strict-2mm-v1 or dynamic-3mm-v1 must match the requested checks. '
            'Dynamic3mm requires nominal10mm, init/static<=2mm and motion warning>2mm/stop>3mm. '
            'Geometry adjacency stays2mm, no collision exemptions. Body following is max-coordinate5mm plus relative L2<=.01, not penetration tolerance.',
            'Use registered style recipes as disclosed engineering starting points, not certified size ranges. '
            'Absolute anatomical lengths and unsupported tailoring guarantees remain unresolved. '
            'All requested objects must be covered; no pins, ground or extra objects in this workflow.',
            'Retain every unsupported, missing or conflicting condition in unresolved. Never discard it to pass validation.'
        ], response_schema=dict(schema_version=SCHEMA,length_unit='m|cm|mm',time_unit='s|ms',
            items=[dict(style='registered style',variant='registered variant',overrides={},
                        sources=dict(style='exact quote',variant='exact quote'))],
            nominal_spacing='positive length',static_seconds='time',motion_sequence='dance_v1',
            motion_frames='integer',dt='time',gravity=[0,-9.81,0],initial_velocity=[0,0,0],
            closed_world=True,seam_quality='strict-2mm-v1|dynamic-3mm-v1',
            sources={key:'exact quote' for key in sorted(REQUIRED)},unresolved=[]),
        optional_fields=dict(body_profile=DEFAULT_BODY,allow_registered_defaults=True,
                             allow_native_body_motion=True,fresh_paper_only=True),
        installation_policy=policy(),
        registered_variants={style:list(rows) for style,rows in catalog.PROFILES.items()},
        design_recipes=copy.deepcopy(catalog.PROFILES))


def normalize(request,raw):
    validate_data(raw)
    exact_fields(raw,REQUIRED|{'schema_version','length_unit','time_unit','sources','unresolved'},set(DEFAULTS))
    if raw['schema_version']!=SCHEMA or raw['unresolved']!=[]:
        raise ValueError('unresolved or unsupported public garment intent: '+str(raw.get('unresolved')))
    present=REQUIRED|(set(DEFAULTS)&set(raw))
    provenance=catalog._sources(request,raw['sources'],present,('length_unit','time_unit'))
    values=copy.deepcopy(raw)
    for field,default in DEFAULTS.items():
        if field not in values:
            values[field]=default
            provenance[field]=dict(origin='framework_default',policy=POLICY,value=default)
    if values['body_profile']!=DEFAULT_BODY:
        raise ValueError('unregistered public body; never replace explicit body intent with default')
    if values['motion_sequence'] not in MOTIONS:
        raise ValueError('unregistered public motion; no implicit motion substitution')
    public_body=values['body_profile'];public_motion=values['motion_sequence']
    values['body_profile']=catalog.NO_HAIR_BODY
    values['motion_sequence']=MOTIONS[public_motion]
    # Physical checks and recipe construction are identical to the old version.
    plan,provenance=catalog.normalize_values(request,values,provenance)
    plan.update(catalog_contract=SCHEMA,component_selection=dict(policy=POLICY,
        component='parametric_sewn_garment',body=public_body,motion=public_motion,
        origin='semantic wearable-garment intent plus registered installation defaults'))
    return plan,provenance
