"""Versioned paper-sewing workflow, distinct from assembled 3D shell garments.

Only registered body/drafting/native adapters are executable. Unsupported intent
is not approximated. A check is an executable obligation, not a model verdict.
"""
import copy

from .contracts.scene_package import digest, number
from .contracts.strict_io import exact_fields, validate_data
from .garment_placement import INITIAL_PLACEMENT_POLICY
from .garment_dynamics import motion_accuracy_policy

WORKFLOW = 'paper_garment_cipc_v1'
BODY = 'cipc_wm2_tpose_v1'
BODY_SHA = '367747a91d3479d254f62ea5db1889f8ea38f9967d83ffb0bb608abb458ca181'
BODY_PROFILE = dict(id=BODY, sha256=BODY_SHA,
    native_relative_path='Projects/FEMShell/input/wm2_15k.obj',
    section_levels_m=dict(hips=.795314159, waist=.975314159, bust=1.145314159, neck=1.295314159),
    shoulder_neck_y_m=1.275,
    declared_measurements_cm=dict(shoulder_w=32., armscye_depth=12., arm_length=43.),
    declared_angles_deg=dict(shoulder_incl=10., arm_pose_angle=0.),
    coordinate_convention='GarmentCode metres = [native_x, native_z+0.75, -native_y]',
    preliminary_panel_translation_m=dict(bilateral_separation=.004, raise_y=.04),
    support_clearance_m=.008,
    limitations=['declared landmarks, not automatic anatomy detection',
        'unmeasured fields use height-scaled upstream preset and are labelled estimates',
        'open body surface: intersections checked, not closed-solid containment'])

CHECKS = {
    'fresh_paper': ('production', 'production_receipt'),
    'body_measurement_provenance': ('production', 'body_profile_receipt'),
    'paper_resolution': ('production', 'mesh_receipt'),
    'rest_topology_seams_preserved': ('placement', 'placement_receipt'),
    'initial_geometry_clear': ('placement', 'placement_receipt'),
    'initial_seam_paths_clear': ('placement', 'placement_receipt'),
    'native_rest_seams_constraints': ('simulation', 'initial_binding'),
    'initialization_ready': ('audit', 'initialization_gate_passed'),
    'continuous_state_material': ('audit', 'replay_without_errors'),
    'static_window': ('audit', 'static_window_passed'),
    'motion_targets': ('audit', 'dynamics_gate_passed'),
    'complete_schedule': ('audit', 'complete_schedule'),
    'actual_cloth_and_body_response': ('audit', 'actual_body_and_cloth_response'),
    'source_and_artifact_identity': ('audit', 'source_inputs_unchanged'),
}
FIELDS = {'style','body_profile','nominal_spacing','shirt_width_factor','shirt_length_factor',
    'sleeve_length_factor','static_seconds','motion_sequence','motion_frames','dt',
    'gravity','initial_velocity','allow_registered_defaults','allow_native_body_motion',
    'fresh_paper_only','closed_world'}
STYLE_FIELDS = {'tshirt': set(), 'hooded_shirt': {'hood_length_factor','hood_depth_factor'}}


def static_acceptance(plan):
    from .stability_window import window_policy
    return window_policy(plan['dt'],int(round(plan['static_seconds']/plan['dt'])))


def fields_for(style):
    if not isinstance(style,str) or style not in STYLE_FIELDS:
        raise ValueError('unregistered garment style')
    return FIELDS | STYLE_FIELDS[style]


def contract(request):
    return dict(request=request, instructions=[
        'Return JSON only. Interpret ONLY the original text; do not fill missing intent from this schema.',
        'This is a separate registered flat-paper -> native sewing -> static -> body-motion workflow, NOT an assembled-shell approximation.',
        'One tshirt OR hooded_shirt, registered CIPC wm2 T-pose body only. No other objects, pinning, other styles, tailoring guarantee, arbitrary motions or unregistered bodies. Hooded shirt uses an actual two-panel hood, not a tshirt renamed as a hoodie.',
        'Nominal spacing is a paper meshing target, not a maximum triangle-edge bound.',
        'GarmentCode shirt.width is a bust-based drafting factor; shirt.length multiplies waist_line.',
        'GarmentCode sleeve.length multiplies (arm_length minus sleeve-opening depth), with upstream minimum length. It is NOT simply a fraction of the entire arm.',
        'For hooded_shirt only, also provide hood_length_factor and hood_depth_factor with verbatim sources. They map to collar.component.hood_length and hood_depth: head_l * length factor and collar width / 2 * depth factor. These two fields MUST be omitted for tshirt. Hood placement starts around the head; no hood-down or hood-up fit guarantee is registered.',
        'The body profile has explicit engineering landmarks and provisional unmeasured defaults. All registered defaults and reuse of native body/motion must be expressly permitted.',
        'Native material/initialization/placement settings are disclosed registered policy, never inferred real-world measurements.',
        'Initial placement may jointly translate obstructed parallel panel pairs without changing paper metric, seams or body. Direct-pull initialization requires initially unobstructed straight seam segments; unresolved paths are a bounded adapter limitation, NOT proof that a garment is impossible to sew.',
        'Fixed native dt is 0.04 seconds. Motion frames are integrated steps; source pose span is (frames-1)*dt.',
        'Body-motion precision is a disclosed engineering acceptance policy: absolute-5mm-v3 allows maximum absolute coordinate-component error <= 5 mm, independent of body mesh resolution, retaining relative aggregate L2 error <= 0.01. This is not a Euclidean-distance or penetration-depth tolerance. It does not change target poses, seam forces, collision checks or static body fixation. Explicitly requested stricter accuracy is not silently relaxed; retain incompatible precision requirements in unresolved.',
        'static_seconds is the final CONTINUOUS stable acceptance window, not total waiting time. Registered policy first requires 0.2 s of quiet qualification and permits at most 10 s additional total settling/requalification time. A quietness violation invalidates the current window, never erases the failed sample, and does not reset the total budget. All safety gates remain active; any safety failure stops immediately. If the text forbids this extra waiting or requires exact total dwell time, retain that incompatibility in unresolved.',
        'sources must map all listed physical/permission fields to exact nonempty original-text quotes. Unit-source keys length_unit and time_unit are also allowed and checked if provided. Do not include schema_version, sources or unresolved as source keys.',
        'unresolved must retain all unsupported/missing/conflicting requirements.',
        'Fresh paper only; no existing cloth, draped outputs or historical model answers. Other native resources may be reused only with permission.',
    ], response_schema=dict(schema_version='sewn-garment-plan-v2', length_unit='m|cm|mm', time_unit='s|ms',
        style='tshirt|hooded_shirt', body_profile=BODY, nominal_spacing='positive length',
        shirt_width_factor='number', shirt_length_factor='number', sleeve_length_factor='number',
        static_seconds='positive time', motion_sequence='Kick|Rumba_Dancing', motion_frames='integer',
        dt='time', gravity=['x','y','z in m/s^2'], initial_velocity=['x','y','z in m/s'],
        allow_registered_defaults='boolean', allow_native_body_motion='boolean', fresh_paper_only='boolean',
        closed_world='boolean', sources={k:'exact original quote' for k in sorted(FIELDS|{'length_unit','time_unit'})}, unresolved=[]),
        conditional_style_fields={'hooded_shirt':dict(hood_length_factor='number in [1,1.5], required with source',
            hood_depth_factor='number in [1,2], required with source'),'tshirt':{}},
        body_profile=copy.deepcopy(BODY_PROFILE),initial_placement_policy=copy.deepcopy(INITIAL_PLACEMENT_POLICY),
        static_acceptance_defaults=dict(policy='bounded-v1',qualification_seconds=.2,extra_total_seconds=10.),
        motion_accuracy_defaults=motion_accuracy_policy(),workflow=WORKFLOW)


def normalize(request, raw):
    validate_data(raw)
    fields=fields_for(raw.get('style'))
    exact_fields(raw, fields|{'schema_version','length_unit','time_unit','sources','unresolved'})
    if raw['schema_version'] not in ('sewn-garment-plan-v1','sewn-garment-plan-v2') or raw['unresolved']!=[]:
        raise ValueError('unresolved or unsupported sewn garment intent: '+str(raw.get('unresolved')))
    if raw['schema_version']=='sewn-garment-plan-v1' and raw['style']!='tshirt':
        raise ValueError('new garment styles require the versioned v2 contract')
    exact_fields(raw['sources'], fields, {'length_unit','time_unit'})
    provenance={}
    for key,quote in raw['sources'].items():
        if not isinstance(quote,str) or not quote.strip() or quote not in request['original_text']:
            raise ValueError('missing verbatim original source for '+key)
        start=request['original_text'].index(quote)
        provenance[key]=dict(quote=quote,span=[start,start+len(quote)])
    if raw['length_unit'] not in ('m','cm','mm') or raw['time_unit'] not in ('s','ms'):
        raise ValueError('unsupported units')
    plan={k:copy.deepcopy(raw[k]) for k in fields}
    length={'m':1.,'cm':.01,'mm':.001}[raw['length_unit']]
    time={'s':1.,'ms':.001}[raw['time_unit']]
    quantities=[('nominal_spacing',.0025,.01,length),('shirt_width_factor',1.,1.3,1.),
            ('shirt_length_factor',.5,2.,1.),('sleeve_length_factor',.1,1.,1.),
            ('static_seconds',.2,10.,time),('dt',.04,.04,time)]
    if plan['style']=='hooded_shirt':
        quantities += [('hood_length_factor',1.,1.5,1.),('hood_depth_factor',1.,2.,1.)]
    for k,lo,hi,scale in quantities:
        if type(plan[k]) not in (float,int): raise ValueError('numeric quantity required: '+k)
        plan[k]=round(number(plan[k])*scale,12)
        if not lo<=plan[k]<=hi: raise ValueError('outside registered capability: '+k)
    if type(plan['motion_frames']) is not int or not 2<=plan['motion_frames']<=121:
        raise ValueError('motion frames outside registered native sequence')
    if plan['body_profile']!=BODY or plan['motion_sequence'] not in ('Kick','Rumba_Dancing'):
        raise ValueError('unregistered garment/body/motion capability')
    for k in ('allow_registered_defaults','allow_native_body_motion','fresh_paper_only','closed_world'):
        if plan[k] is not True: raise ValueError('explicit permission/closed scope required: '+k)
    for k,expected in [('gravity',[0.,-9.81,0.]),('initial_velocity',[0.,0.,0.])]:
        if not isinstance(plan[k],list) or len(plan[k])!=3 or any(type(v) not in (int,float) for v in plan[k]):
            raise ValueError('explicit vector required: '+k)
        plan[k]=[float(number(v)) for v in plan[k]]
        if plan[k]!=expected: raise ValueError('unregistered actuator policy: '+k)
    if abs(plan['static_seconds']/plan['dt']-round(plan['static_seconds']/plan['dt']))>1e-9:
        raise ValueError('static duration must contain an exact integer number of native steps')
    plan['workflow']=WORKFLOW
    return plan,provenance


def compile_plan(request, plan, policy):
    from .sewn_catalog_plan import is_catalog,placement_policy,profile_disclosure
    result=dict(schema_version='registered-workflow-proposal-v1',workflow=WORKFLOW,
        request_digest=digest(request),plan_digest=digest(plan),plan=copy.deepcopy(plan),
        operations=['read_native_sources','measure_registered_body','generate_parametric_patterns',
            'mesh_unwelded_paper','load_native_initial_state','place_rigid_panels',
            'initialize_then_static_then_motion','independent_native_replay'],
        checks=[dict(id=k,stage=v[0],outlet=v[1]) for k,v in sorted(CHECKS.items())],
        defaults=copy.deepcopy(BODY_PROFILE),initial_placement_policy=copy.deepcopy(INITIAL_PLACEMENT_POLICY),
        static_acceptance_policy=static_acceptance(plan),motion_accuracy_policy=motion_accuracy_policy(),semantic_truth_certified=False)
    if is_catalog(plan):
        from .garment_seam_quality import seam_quality_policy
        result.update(design_profile_policy=profile_disclosure(),initial_placement_policy=placement_policy(plan),
            seam_quality_policy=seam_quality_policy(plan['seam_quality']))
        result['checks'] += [dict(id='independent_garment_composition',stage='production',outlet='production_receipt'),
            dict(id='registered_body_projection',stage='production',outlet='measurement_body_binding'),
            dict(id='seam_quality_policy_bound',stage='audit',outlet='executed_policy')]
    return result


def independent_audit(request, proposal, scope):
    return dict(schema_version='registered-workflow-intent-audit-v1',scope=scope,
        request_digest=digest(request),proposal_digest=digest(proposal),
        independently_read_plan_digest=proposal['plan_digest'],semantic_truth_certified=False)


def validate_compilation(request,plan,proposal,audit,policy):
    if proposal!=compile_plan(request,plan,policy) or audit['proposal_digest']!=digest(proposal) or audit['request_digest']!=digest(request):
        raise ValueError('workflow/check coverage differs from independently read intent')
