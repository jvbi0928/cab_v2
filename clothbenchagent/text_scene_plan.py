"""Small declarative text front end, not an MSC template or a mesh generator.

Readers choose semantics. This module normalizes units, expands repeated
placements and compiles registered production/checking operations. Unsupported
intent remains unresolved. No old package, asset or accepted answer is read.
"""
import copy
import math

from .contracts.scene_package import digest, number
from .contracts.strict_io import exact_fields, validate_data


CAPABILITIES = {
    'cylinder': dict(producer='create_contact_body',version='1.0',representation='rigid_surface',
        check='geometry.cylinder',native='shell',workspace_only=True),
    'rectangle': dict(producer='create_cloth_patch', version='1.0', representation='cloth',
                      check='geometry.rectangular_grid', native='shell'),
    'solid_sphere': dict(producer='create_contact_body', version='1.2', representation='deformable',
                         check='geometry.solid_sphere', native='volume'),
    'rounded_box': dict(producer='create_contact_body',version='1.3',representation='rigid_surface',check='geometry.parametric_surface',native='shell'),
}
for _shape in ('skirt','tshirt','hoodie'):
    CAPABILITIES[_shape]=dict(producer='create_garment',version='1.0',representation='cloth',check='geometry.parametric_surface',native='shell')
LENGTHS = {'m': 1., 'cm': .01, 'mm': .001}
TIMES = {'s': 1., 'ms': .001}


def contract(request, execution_policy=None, workspace=False):
    result=dict(request=request, task_type='extract_declarative_scene_plan',
        instructions=[
            'Return JSON only, following the schema below. Read ONLY the original natural language and the disclosed registration policy; do not infer missing task conditions.',
            'Do not author code, vertex arrays, check thresholds, recipes or solver configuration.',
            'geometry accepts either the flat payload for the chosen shape or exactly {chosen_shape: payload}. Do not include both branches or additional wrapper fields.',
            'Unsupported or ambiguous mandatory intent goes in unresolved; never silently discard it.',
            'Groups select registered rectangle, solid_sphere, skirt, tshirt, hoodie, or static rounded_box. No arbitrary garment substitution.',
            'Garments are assembled engineering paper templates, not tailored garments, simulated sewing or avatar fitting. Require explicit user permission for assembled-reference native material behavior; no claim of paper-UV material initialization.',
            'Garment local X is width, +Y runs from hem to shoulders, front is +Z; local origin is hem center (skirt hem center). placement.center is the transformed local origin, NOT garment bounding-box center. Rectangle/sphere/rounded_box local origins are their centers.',
            'placement.pitch rotates about local +X first, then placement.yaw about world +Y; both right-handed degrees. Use zero if the text specifies no rotation. No scale or inferred pose.',
            'Group labels are arbitrary; placement is first center plus index times step; yaw similarly.',
            'Units apply to all lengths/times. Angles are right-handed degrees around +Y.',
            'segments are CELLS, not vertices. sphere spacing is nominal diameter/subdivision, not a maximum edge bound.',
            'Use a group even for one object, with zero repetition step/yaw_step. No invented objects.',
            'Grouping is an implementation choice: split repeated groups into smaller groups/singletons when a relation selects one member, preserving every original count, placement and mode.',
            'closed_world is true ONLY if the text explicitly excludes other objects, not merely because it mentions one.',
            'Free fall is free_dynamics with initial velocity zero, NEVER an animation or a monotone trajectory.',
            'Relations initial_alignment/contact name two or more groups. contact must name exactly two singleton groups.',
            'A relation to one member must identify that member as a singleton group, not silently broaden the target to the whole group. If the target is genuinely ambiguous in the text, put unresolved.',
            'sources MUST include shape,count,geometry,placement,mode and each NONEMPTY fixed_regions or fixed_boxes field, with exact nonempty original-text quotes. Empty [] selection fields are structural schema values, not user requirements: their sources may be omitted. Never invent a quote for an unused field.',
            'If the original text explicitly specifies a time step or output interval, record it in optional requested_execution.dt or requested_execution.output_interval, in time_unit, with exact quotes in requested_execution.sources. Omit unmentioned clock fields. The compiler verifies explicit values against the disclosed ordinary-scene clock; conflicting clocks remain unresolved or are rejected, never silently ignored. This clock policy does NOT apply to alternative wearable workflows.',
            'Local stationary constraints use mode=dynamic_constraint and fixed_regions, in normalized initial rectangle coordinates: u follows local +X, v follows local +Z BEFORE yaw; each coordinate spans 0..1. Each region has minimum=[u,v], maximum=[u,v]. Equal bounds select an exact corner/point or edge, not a finite-width patch. Regions must be disjoint; no hardcoded vertex IDs. Other vertices stay free. World directions must be transformed into this material frame.',
            'For partial garment supports use fixed_boxes=[{minimum:[x,y,z],maximum:[x,y,z]}] in initial WORLD coordinates in length_unit; select all mesh vertices in each closed box once and hold their initial positions. fixed_regions=[] for garments. For rectangles use fixed_regions only and fixed_boxes=[]. Every unused selection field must be [].',
            'static and free_dynamics must have fixed_regions=[] and fixed_boxes=[]. rounded_box must be static. Moving/releasing supports, dynamic sewing, avatar fitting, and partial sphere constraints are unsupported; put unresolved rather than approximating.',
            'Garment resolution is nominal paper grid edge spacing, not a guaranteed maximum triangle edge or exact vertex count. Garment dimensions: skirt waist_radius,hem_radius,length; tshirt body_width,body_length,body_depth,sleeve_length,sleeve_width,neck_width,neck_drop; hoodie adds hood_width,hood_height,hood_depth. All are lengths. Rounded box uses full size, rounding_radius, integer rounding_segments (2..16).',
            'global_sources maps duration,gravity,initial_velocity,closed_world (if true) to exact quotes.',
            'Use material_policy="native_engineering_defaults" ONLY when the text explicitly permits native/default material parameters.',
            'Material defaults are a disclosed engineering policy, not inferred measured physical truth.',
        ], capabilities={k:v for k,v in CAPABILITIES.items() if workspace or not v.get('workspace_only')}, response_schema=dict(
            schema_version='text-scene-plan-v3', length_unit='m|cm|mm', time_unit='s|ms',
            groups=[dict(label='arbitrary_unique_label', shape='rectangle|solid_sphere|skirt|tshirt|hoodie|rounded_box', count='positive integer',
                geometry={'rectangle': {'size': ['length','width'], 'segments': ['cells_u','cells_v']},
                          'solid_sphere': {'radius': 'positive length', 'nominal_spacing': 'positive length'},
                          'skirt': {'dimensions':'waist_radius,hem_radius,length','resolution':'nominal edge spacing'},
                          'tshirt': {'dimensions':'body_width,body_length,body_depth,sleeve_length,sleeve_width,neck_width,neck_drop','resolution':'nominal edge spacing'},
                          'hoodie': {'dimensions':'tshirt fields plus hood_width,hood_height,hood_depth','resolution':'nominal edge spacing'},
                          'rounded_box': {'size':['x','y','z'],'rounding_radius':'positive length','rounding_segments':'integer'}},
                placement=dict(center=['x','y','z'], step=['dx','dy','dz'], yaw=0, yaw_step=0,pitch=0),
                mode='static|free_dynamics|dynamic_constraint',
                fixed_regions=[dict(minimum=['u','v'],maximum=['u','v'])],fixed_boxes=[dict(minimum=['x','y','z'],maximum=['x','y','z'])],sources={k:'exact original-text quote' for k in ('shape','count','geometry','placement','mode')})],
            duration='positive time', gravity=['x','y','z in m/s^2'], initial_velocity=['x','y','z in m/s'],
            closed_world='boolean', material_policy='native_engineering_defaults',
            material_source='verbatim permission for native/default materials',
            global_sources={'each_field': 'verbatim quote'},
            relations=[dict(kind='initial_alignment|contact', groups=['label','label'], source='verbatim quote')],
            unresolved=['missing/unsupported/conflicting user requirements; [] only if none']),
        optional_fields=dict(requested_execution=dict(dt='explicit nominal step in time_unit, otherwise omit',
            output_interval='explicit output interval in time_unit, otherwise omit',
            sources={'each supplied clock field':'exact original-text quote'})),
        conditional_group_source_fields={'fixed_regions':'required when nonempty; optional when []',
            'fixed_boxes':'required when nonempty; optional when []'},
        ordinary_scene_execution_policy=(dict(dt_seconds=execution_policy['dt'],output_interval_seconds=execution_policy['dt'],
            origin='frozen registration policy, not a fabricated original-text quote') if execution_policy else None),
        warning='The schema is a vocabulary, not a filled scene answer. Do not echo alternatives or placeholder values.')
    if workspace:
        group=result['response_schema']['groups'][0];group['shape']+='|cylinder'
        group['geometry']['cylinder']=dict(radius='positive length',length='full axial length',axis='x|y|z',segments='explicit integer from text, or null if unspecified')
        result['instructions'].append('The programming workspace also supports fully fixed closed cylinder surfaces: shape=cylinder, geometry={radius,length,axis,segments}. Axis is world x/y/z; placement yaw/pitch must be zero because axis already specifies orientation. segments is only an explicit circumferential count from the text; null leaves tessellation to the agent (checker requires 16..512 uniform samples). No invented resolution quote. Moving, rotating or deformable cylinders remain unsupported. Cylinder local origin is its center.')
    return result


def _real(value):
    if type(value) not in (int, float):
        raise ValueError('finite real number required; booleans are not quantities')
    return round(float(number(value)), 12)


def _vector(value, scale=1.):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError('explicit three-vector required')
    return [round(_real(v)*scale, 12) for v in value]


def _quote(text, value):
    if not isinstance(value, str) or not value.strip() or value not in text:
        raise ValueError('source must quote the actual original text')
    start = text.index(value)
    return [start, start+len(value)]


def normalize(request, raw, workspace=False):
    validate_data(raw)
    exact_fields(raw, {'schema_version','length_unit','time_unit','groups','duration','gravity',
        'initial_velocity','closed_world','material_policy','material_source','global_sources','relations','unresolved'},
        {'requested_execution'},context='scene')
    v3=raw['schema_version']=='text-scene-plan-v3'
    v2=raw['schema_version']=='text-scene-plan-v2' or v3
    if raw['schema_version'] not in ('text-scene-plan-v1','text-scene-plan-v2','text-scene-plan-v3') or raw['unresolved'] != []:
        raise ValueError('unresolved semantic intent: '+str(raw.get('unresolved')))
    text = request['original_text']
    ls, ts = LENGTHS[raw['length_unit']], TIMES[raw['time_unit']]
    if raw['material_policy'] != 'native_engineering_defaults':
        raise ValueError('unregistered material policy')
    _quote(text, raw['material_source'])
    if type(raw['closed_world']) is not bool:
        raise ValueError('closed_world must be an explicit boolean')
    required = {'duration','gravity','initial_velocity'} | ({'closed_world'} if raw['closed_world'] else set())
    exact_fields(raw['global_sources'], required)
    for q in raw['global_sources'].values(): _quote(text, q)
    if not isinstance(raw['groups'], list) or not 1 <= len(raw['groups']) <= 32:
        raise ValueError('one through 32 groups required')
    groups, labels, spans = [], {}, {}
    for index,g in enumerate(raw['groups']):
        exact_fields(g, {'label','shape','count','geometry','placement','mode','sources'} | ({'fixed_regions'} if v2 else set()) | ({'fixed_boxes'} if v3 else set()))
        if not isinstance(g['label'],str) or not g['label'] or g['label'] in labels:
            raise ValueError('unique group labels required')
        if g['shape'] not in CAPABILITIES or g['mode'] not in (('static','free_dynamics','dynamic_constraint') if v2 else ('static','free_dynamics')):
            raise ValueError('shape or motion capability unsupported; no substitution')
        if CAPABILITIES[g['shape']].get('workspace_only') and not workspace:raise ValueError('shape requires the autonomous programming workspace')
        if not v3 and g['shape'] not in ('rectangle','solid_sphere'): raise ValueError('surface extension requires explicit v3 semantics')
        if type(g['count']) is not int or not 1 <= g['count'] <= 32:
            raise ValueError('bounded positive group count required')
        selection_fields=({'fixed_regions'} if v2 else set())|({'fixed_boxes'} if v3 else set())
        active={k for k in selection_fields if g[k]!=[]}
        exact_fields(g['sources'], {'shape','count','geometry','placement','mode'}|active,
            selection_fields-active,context='groups[{}].sources'.format(index))
        provenance = {k:_quote(text,q) for k,q in g['sources'].items()}
        p = g['placement']; exact_fields(p, {'center','step','yaw','yaw_step'} | ({'pitch'} if v3 else set()))
        placement = dict(center=_vector(p['center'],ls), step=_vector(p['step'],ls),
                         yaw=_real(p['yaw']) % 360, yaw_step=_real(p['yaw_step']) % 360)
        if v3 and _real(p['pitch'])%360: placement['pitch']=_real(p['pitch'])%360
        if g['count']==1 and (any(placement['step']) or placement['yaw_step']):
            raise ValueError('singleton repetition must be zero, not an unused ambiguous instruction')
        geom = geometry_payload(g['shape'],g['geometry'])
        if g['shape']=='rectangle':
            exact_fields(geom, {'size','segments'})
            if not all(isinstance(geom[k],list) and len(geom[k])==2 for k in ('size','segments')):
                raise ValueError('two rectangle sizes and cell counts required')
            if any(type(n) is not int or not 1 <= n <= 256 for n in geom['segments']):
                raise ValueError('bounded integer cell counts required')
            geometry = dict(size=[round(_real(v)*ls,12) for v in geom['size']], segments=list(geom['segments']))
            if min(geometry['size'])<=0: raise ValueError('positive rectangle size required')
        elif g['shape']=='solid_sphere':
            exact_fields(geom, {'radius','nominal_spacing'})
            radius, spacing = [round(_real(geom[k])*ls,12) for k in ('radius','nominal_spacing')]
            if min(radius,spacing)<=0: raise ValueError('positive sphere radius and nominal spacing required')
            n = max(2, int(math.ceil(radius/spacing-1e-10))*2)
            from .tet_sphere import validate_parameters
            validate_parameters(radius,n)
            geometry = dict(radius=radius, nominal_spacing=spacing, subdivisions=n)
            if placement['yaw'] or placement['yaw_step'] or placement.get('pitch'):
                raise ValueError('sphere material-frame rotation is not implemented; do not erase requested orientation')
        elif g['shape']=='cylinder':
            exact_fields(geom,{'radius','length','axis','segments'})
            geometry=dict(radius=round(_real(geom['radius'])*ls,12),length=round(_real(geom['length'])*ls,12),axis=geom['axis'],segments=geom['segments'])
            if min(geometry['radius'],geometry['length'])<=0 or geometry['axis'] not in ('x','y','z'):
                raise ValueError('positive cylinder dimensions and explicit principal axis required')
            if geometry['segments'] is not None and (type(geometry['segments']) is not int or not 16<=geometry['segments']<=512):
                raise ValueError('cylinder circumference count must be null or 16..512')
            if g['mode']!='static' or placement['yaw'] or placement['yaw_step'] or placement.get('pitch'):
                raise ValueError('fixed cylinder axis must be expressed without duplicate rotation')
        elif g['shape']=='rounded_box':
            exact_fields(geom,{'size','rounding_radius','rounding_segments'})
            geometry=dict(size=_vector(geom['size'],ls),rounding_radius=round(_real(geom['rounding_radius'])*ls,12),rounding_segments=geom['rounding_segments'])
            from .rounded_box import validate_parameters
            validate_parameters(geometry['size'],geometry['rounding_radius'],geometry['rounding_segments'])
            if g['mode']!='static': raise ValueError('rounded obstacle must be fully static in this profile')
        else:
            exact_fields(geom,{'dimensions','resolution'})
            geometry=dict(dimensions={k:round(_real(v)*ls,12) for k,v in geom['dimensions'].items()},resolution=round(_real(geom['resolution'])*ls,12))
            from .garment_patterns import validate_parameters
            validate_parameters(g['shape'],geometry['dimensions'],geometry['resolution'])
        value=dict(shape=g['shape'],count=g['count'],geometry=geometry,placement=placement,mode=g['mode'])
        if g['mode']=='dynamic_constraint':
            if g['shape']=='rectangle':
                from .geometric_regions import regions
                value['fixed_regions']=regions(g['fixed_regions'])
                if v3 and g['fixed_boxes']: raise ValueError('rectangle supports use material-plane regions')
            elif v3 and g['shape'] in ('skirt','tshirt','hoodie'):
                from .surface_regions import boxes
                value['fixed_boxes']=boxes([{k:_vector(v,ls) for k,v in b.items()} for b in g['fixed_boxes']])
                if g['fixed_regions']: raise ValueError('nonplanar garments require spatial supports, not a planar rectangle selector')
            else: raise ValueError('partial pins require a registered surface capability')
        elif v2 and g['fixed_regions']!=[]:
            raise ValueError('whole-object static/free modes must not contain partial constraints')
        if v3 and g['mode']!='dynamic_constraint' and g['fixed_boxes']!=[]:
            raise ValueError('whole-object mode must not contain partial spatial supports')
        key='group_'+digest(value)[:16]
        if key in spans: raise ValueError('duplicate overlapping groups; resolve the original intent')
        labels[g['label']]=key; spans[key]=provenance
        groups.append(dict(value,role=key))
    if sum(g['count'] for g in groups)>32: raise ValueError('object resource bound exceeded')
    # Canonicalize actual objects, not the reader's arbitrary grouping. A stack
    # expressed as five singletons is equivalent to one repeated group.
    expanded=[]; members={}; expanded_spans={}
    for g in groups:
        members[g['role']]=[]
        for i in range(g['count']):
            p=g['placement']
            placement=dict(center=[round(x+i*d,12) for x,d in zip(p['center'],p['step'])],
                step=[0.,0.,0.],yaw=round(float((p['yaw']+i*p['yaw_step'])%360),12),yaw_step=0.)
            if p.get('pitch'): placement['pitch']=p['pitch']
            value=dict(shape=g['shape'],count=1,geometry=g['geometry'],placement=placement,mode=g['mode'])
            if 'fixed_regions' in g: value['fixed_regions']=g['fixed_regions']
            if 'fixed_boxes' in g: value['fixed_boxes']=g['fixed_boxes']
            key='group_'+digest(value)[:16]
            if key in expanded_spans: raise ValueError('duplicate overlapping objects')
            expanded_spans[key]=spans[g['role']]; members[g['role']].append(key)
            expanded.append(dict(value,role=key))
    groups=sorted(expanded,key=lambda g:g['role']); spans=expanded_spans
    relations=[]
    for r in raw['relations']:
        exact_fields(r, {'kind','groups','source'}); _quote(text,r['source'])
        if r['kind'] not in ('initial_alignment','contact') or len(set(r['groups']))!=len(r['groups']) or len(r['groups'])<2:
            raise ValueError('unsupported or duplicate relational subjects')
        ids=sorted(oid for k in r['groups'] for oid in members[labels[k]])
        if r['kind']=='contact' and len(ids)!=2:
            raise ValueError('contact relation requires two singleton groups; no ambiguous any/all expansion')
        relations.append(dict(kind=r['kind'],groups=ids))
    if len({digest(r) for r in relations})!=len(relations): raise ValueError('duplicate relations')
    duration=round(_real(raw['duration'])*ts,12)
    if not 0 < duration <= 8: raise ValueError('duration outside bounded development profile')
    plan=dict(schema_version='normalized-text-scene-v1',groups=groups,duration=duration,
        gravity=_vector(raw['gravity']),initial_velocity=_vector(raw['initial_velocity']),
        closed_world=raw['closed_world'],material_policy=raw['material_policy'],relations=sorted(relations,key=digest))
    # This bridge can initialize volumes but has no audited common nonzero
    # shell/volume initial velocity setter. Refuse instead of half applying it.
    if any(plan['initial_velocity']): raise ValueError('nonzero mixed initial velocity unsupported')
    execution_spans={}
    if 'requested_execution' in raw:
        clock=raw['requested_execution']
        exact_fields(clock,{'sources'},{'dt','output_interval'},context='requested_execution')
        supplied=set(clock)-{'sources'}
        if not supplied:raise ValueError('requested_execution needs at least one explicit clock field')
        exact_fields(clock['sources'],supplied,context='requested_execution.sources')
        requested={k:round(_real(clock[k])*ts,12) for k in supplied}
        if any(value<=0 for value in requested.values()):raise ValueError('positive requested clock values required')
        execution_spans={k:_quote(text,clock['sources'][k]) for k in supplied}
        plan['requested_execution']=requested
    empty={g['role']:{k:dict(origin='schema_structural_empty',value=[]) for k in selection_fields if k not in g}
        for g in groups}
    return plan, dict(group_spans=spans, global_spans={k:_quote(text,v) for k,v in raw['global_sources'].items()},
        execution_spans=execution_spans,structural_empty_selectors=empty)


def geometry_payload(shape,value):
    """Two explicitly declared, losslessly equivalent union encodings.

    The published vocabulary showed tagged branches while the original parser
    accepted only flattened fields. Unwrap ONLY a sole matching registered tag;
    never drop extra fields, infer a tag, or change dimensions/representation.
    """
    if not isinstance(value,dict): raise ValueError('geometry must be an object')
    if set(value)=={shape}:
        if shape not in CAPABILITIES or not isinstance(value[shape],dict):
            raise ValueError('registered geometry tag with object payload required')
        return value[shape]
    return value


def objects(plan):
    result=[]
    for g in plan['groups']:
        for i in range(g['count']):
            p=g['placement']; a=math.radians((p['yaw']+i*p['yaw_step']) % 360)
            c,s=math.cos(a),math.sin(a)
            center=[round(x+i*d,12) for x,d in zip(p['center'],p['step'])]
            matrix=[[c,0,s,center[0]],[0,1,0,center[1]],[-s,0,c,center[2]],[0,0,0,1]]
            if p.get('pitch'):
                pitch=math.radians(p['pitch']); cp,sp=math.cos(pitch),math.sin(pitch)
                matrix=[[c,s*sp,s*cp,center[0]],[0,cp,-sp,center[1]],[-s,c*sp,c*cp,center[2]],[0,0,0,1]]
            result.append(dict(object_id=g['role']+'_'+str(i),role=g['role'],index=i,
                shape=g['shape'],mode=g['mode'],geometry=g['geometry'],center=center,
                matrix=matrix))
    # Stable loading order independent of reader labels and JSON group order.
    return sorted(result,key=lambda o:(CAPABILITIES[o['shape']]['native']=='volume',o['object_id']))


def compile_plan(request, plan, policy):
    """Lower a normalized plan; numeric tolerances belong to policy, not LLM."""
    from .scene_production import validate_proposal
    if any(CAPABILITIES[g['shape']].get('workspace_only') for g in plan['groups']):
        raise ValueError('workspace capability must not enter the legacy preset scene compiler')
    for key,value in plan.get('requested_execution',{}).items():
        if key not in ('dt','output_interval') or abs(value-policy['dt'])>1e-12:
            raise ValueError('explicit requested execution clock conflicts with frozen native policy: '+key)
    ospec=objects(plan); roles={g['role']:dict(count=g['count'],mode=g['mode'],
        representations=[CAPABILITIES[g['shape']]['representation']],source_refs=['original_text']) for g in plan['groups']}
    dt=policy['dt']; steps=plan['duration']/dt
    if abs(steps-round(steps))>1e-8: raise ValueError('requested duration is not representable by the registered fixed time step')
    stages={'loaded':0.,'probe':min(plan['duration'],policy['probe_seconds']),'formal':plan['duration']}
    if any(abs(end/dt-round(end/dt))>1e-8 for end in stages.values()):
        raise ValueError('stage horizon is not representable by the native fixed output interval')
    checks=[]; requirements=[]; recipe=[]
    tolerance=policy['geometry_tolerance_m']
    def check(cid,predicate,subjects,stage,params,evidence,refs,version='1.0'):
        from .scene_verifier.predicates import PREDICATES
        evidence=sorted(set(evidence)|set(PREDICATES[predicate].get('required_evidence_kinds',[])))
        checks.append(dict(check_id=cid,requirement_refs=refs,predicate_id=predicate,predicate_version=version,
            subjects=subjects,stage=stage,phase_ref=stage,parameters=params,evidence_requirements=evidence,
            mandatory=True,dependencies=[],source_refs=['original_text','engineering_policy']))
        return cid
    def req(rid,kind,subjects,value,ids):
        requirements.append(dict(requirement_id=rid,source_span=[0,len(request['original_text'])],kind=kind,
            subjects=subjects,value=value,unit='1',frame='world',phase='declared_stages',mandatory=True,
            allowed_deviation={'policy_digest':digest(policy)},override_allowed=False,source_refs=['original_text'],
            implementation_refs=['export'],verification_refs=ids))
    for g in plan['groups']:
        role=g['role']; rid='intent_'+role; ids=[]
        for stage in stages:
            ids.append(check(role+'_inventory_'+stage,'object.inventory',[role],stage,{},['object_state'],[rid]))
            if g['mode']!='dynamic_constraint':
                ids.append(check(role+'_boundary_'+stage,'boundary.component_selection',[role],stage,
                    dict(selection='all' if g['mode']=='static' else 'none',constraint_type='dirichlet'),['constraint'],[rid]))
            ids.append(check(role+'_finite_'+stage,'numerical.finite_state',[role],stage,
                dict(fields=['position','velocity','mass','body_force']),['numerical_state'],[rid]))
            if g['mode']=='static' and stage!='loaded':
                ids.append(check(role+'_stationary_'+stage,'boundary.component_stationary',[role],stage,
                    dict(tolerance=policy['stationary_tolerance_m'],unit='m'),['vertex_positions'],[rid]))
        if g['shape']=='rectangle':
            references=[dict(selector=dict(role=role,index=o['index']),size=o['geometry']['size'],
                segments=o['geometry']['segments'],center=o['center'],
                basis_u=[row[0] for row in o['matrix'][:3]],basis_v=[row[2] for row in o['matrix'][:3]],
                triangulation='backward') for o in ospec if o['role']==role]
            ids.append(check(role+'_geometry','geometry.rectangular_grid',[role],'loaded',
                dict(references=references,tolerance=tolerance,unit='m'),['vertex_positions','mesh_topology'],[rid]))
            if g['mode']=='dynamic_constraint':
                for stage in stages:
                    ids.append(check(role+'_fixed_'+stage,'boundary.rectangular_fixed',[role],stage,
                        dict(references=references,regions=g['fixed_regions'],geometry_tolerance=tolerance,
                            stationary_tolerance=policy['stationary_tolerance_m'],unit='m'),[],[rid]))
        elif g['shape']=='solid_sphere':
            refs=[dict(index=o['index'],center=o['center']) for o in ospec if o['role']==role]
            ids.append(check(role+'_geometry','geometry.solid_sphere',[role],'loaded',
                dict(radius=g['geometry']['radius'],subdivisions=g['geometry']['subdivisions'],
                     centers=refs,tolerance=tolerance,unit='m'),['vertex_positions','mesh_topology'],[rid]))
        else:
            references=[dict(selector=dict(role=role,index=o['index']),shape=o['shape'],geometry=o['geometry'],matrix=o['matrix']) for o in ospec if o['role']==role]
            ids.append(check(role+'_geometry','geometry.parametric_surface',[role],'loaded',
                dict(references=references,tolerance=tolerance,unit='m'),[],[rid]))
            if g['mode']=='dynamic_constraint':
                for stage in stages:
                    ids.append(check(role+'_fixed_'+stage,'boundary.surface_fixed',[role],stage,
                        dict(references=references,boxes=g['fixed_boxes'],geometry_tolerance=tolerance,
                            stationary_tolerance=policy['stationary_tolerance_m'],unit='m'),[],[rid]))
        volume=CAPABILITIES[g['shape']]['native']=='volume'
        ids.append(check(role+'_mesh','geometry.mesh_validity',[role],'loaded',
            dict(representation='tet' if volume else 'rigid_surface' if g['shape']=='rounded_box' else 'shell',unit='m'),['vertex_positions','mesh_topology'],[rid]))
        mat=policy['volume' if volume else 'cloth']
        young,nu=mat['youngs_modulus'],mat['poisson_ratio']
        lam=young*nu/((1+nu)*(1-2*nu)) if volume else young*nu/(1-nu**2)
        shear=young/(2*(1+nu))
        physical=[(name+'_'+bound,value,'Pa') for name,value in (('lame_lambda',lam),('shear_mu',shear)) for bound in ('min','max')]
        if not volume:
            physical += [('shell_thickness',mat['thickness'],'m'),('shell_bending_multiplier',mat['bending_multiplier'],'1')]
        ids.append(check(role+'_material_mass','physics.mesh_mass',[role],'loaded',
            dict(representation='tet' if volume else 'shell',density=mat['density'],
                thickness=0 if volume else mat['thickness'],
                relative_tolerance=1e-8,absolute_tolerance_kg=1e-12),[],[rid]))
        for name,value,unit in physical:
            tol=max(1e-8,abs(value)*1e-8)
            ids.append(check(role+'_material_'+name,'physics.parameter_range',[role],'loaded',
                dict(parameter=name,minimum=value-tol,maximum=value+tol,unit=unit),['effective_parameter'],[rid]))
        req(rid,'object',[role],g,ids)
    gids=list(roles); global_ids=[]; rid='global_intent'
    for stage in stages:
        global_ids.append(check('time_coverage_'+stage,'evidence.coverage',gids,stage,
            dict(kind='position'),['position'],[rid]))
        if plan['closed_world']:
            global_ids.append(check('closed_world_'+stage,'object.scene_inventory',gids,stage,
                dict(count=len(ospec)),['object_state'],[rid]))
    for axis,v in zip('xyz',plan['initial_velocity']):
        for bound in ('min','max'):
            global_ids.append(check('initial_velocity_'+axis+'_'+bound,'physics.parameter_range',gids,'loaded',
                dict(parameter='velocity_'+axis+'_'+bound,minimum=v,maximum=v,unit='m/s'),['effective_parameter'],[rid]))
    # Gravity measured from actual native nodal body forces, never config echo.
    for axis,v in zip('xyz',plan['gravity']):
        global_ids.append(check('gravity_'+axis,'physics.parameter_range',gids,'loaded',
            dict(parameter='body_force_per_mass_'+axis,minimum=v-1e-8,maximum=v+1e-8,unit='m/s2'),['effective_parameter'],[rid]))
    req(rid,'physics',gids,{k:v for k,v in plan.items() if k not in ('groups','relations')},global_ids)
    for i,r in enumerate(plan['relations']):
        rid='relation_'+str(i)
        if r['kind']=='initial_alignment':
            cid=check(rid,'spatial.transverse_alignment',r['groups'],'loaded',
                dict(axis='y',center_definition='bbox_center',tolerance=tolerance,unit='m'),['position'],[rid])
        else:
            cid=check(rid,'interaction.contact_occurrence',r['groups'],'formal',
                dict(metric='ipc_final_constraint_count',threshold=0,scope='sampled'),['contact'],[rid],'1.1')
        req(rid,'spatial' if r['kind']=='initial_alignment' else 'interaction',r['groups'],r,[cid])
    rids=[r['requirement_id'] for r in requirements]
    for o in ospec:
        cap=CAPABILITIES[o['shape']]
        p=dict(object_id=o['object_id'],task_role=o['role'],representation='tet' if cap['native']=='volume' else 'rigid_surface' if o['shape']=='rounded_box' else 'shell',
            mechanical_role='elastic_volume' if cap['native']=='volume' else 'obstacle' if o['shape']=='rounded_box' else 'garment' if o['shape']!='rectangle' else 'cloth',motion_mode=o['mode'],regions={'all':{'kind':'all'}})
        if o['shape']=='rectangle': p.update(shape='rectangle',**o['geometry'])
        elif o['shape']=='solid_sphere': p.update(shape='sphere',radius=o['geometry']['radius'],subdivisions=o['geometry']['subdivisions'],mesh_profile='spherified-cube-tet4-v1')
        elif o['shape']=='rounded_box': p.update(shape='rounded_box',mesh_profile='rounded-box-surface-v1',**o['geometry'])
        else: p.update(garment_type=o['shape'],mesh_profile='parametric-sewn-garment-v1',**o['geometry'])
        recipe.append(dict(operation_id='make_'+o['object_id'],tool_id=cap['producer'],tool_version=cap['version'],
            requirement_refs=['intent_'+o['role']],depends_on=[],parameters=p))
    recipe.append(dict(operation_id='place',tool_id='compose_scene',tool_version='1.0',requirement_refs=rids,
        depends_on=[op['operation_id'] for op in recipe],parameters={'objects':[dict(object_id=o['object_id'],matrix=o['matrix']) for o in ospec]}))
    recipe.append(dict(operation_id='export',tool_id='validate_and_export',tool_version='1.0',requirement_refs=rids,
        depends_on=['place'],parameters=dict(object_ids=[o['object_id'] for o in ospec],profile='canonical-mesh-v1')))
    package=dict(schema_version='1.0',package_id='text_'+digest(plan)[:20],package_version='1.0.0',definition_status='draft',
        sources={'original_text':dict(kind='natural_language_request',visibility='construction',description=request['original_text']),
                 'engineering_policy':dict(kind='generic_engineering_policy',visibility='construction',description=str(policy))},
        parameters={},roles=roles,requirements=[{k:r[k] for k in ('requirement_id','mandatory','source_refs')} for r in requirements],
        phases={s:dict(stage=s,time_unit='s',start=0,end=end,max_sample_gap=dt+1e-9,time_tolerance=1e-9,
            dependencies=[],source_refs=['original_text','engineering_policy']) for s,end in stages.items()},
        checks=checks,assets=[],references=[],metrics=[],access=dict(cohort='shared_task',construction_asset_ids=[]),
        budgets=dict(max_repair_attempts=3,max_solver_executions=12,max_solver_seconds=6000,max_agent_calls=8,max_agent_seconds=2700))
    # Native integrator flags are available only after a completed step. Do
    # not fabricate time-zero values or require a false zero-time witness.
    for stage in ('probe','formal'):
        phase=stage+'_completed'
        package['phases'][phase]=dict(package['phases'][stage],start=min(dt,stages[stage]))
        for name,value,unit in (('integrator_collision_enabled',1,'1'),('integrator_uniform_friction_mu',policy['mu'],'1')):
            cid=check(stage+'_'+name,'physics.parameter_range',gids,stage,
                dict(parameter=name,minimum=value-1e-10,maximum=value+1e-10,unit=unit),['effective_parameter'],['global_intent'])
            checks[-1]['phase_ref']=phase
            next(r for r in requirements if r['requirement_id']=='global_intent')['verification_refs'].append(cid)
    proposal=dict(schema_version='production-proposal-v1',request_digest=digest(request),requirements=requirements,recipe=recipe,scene_package=package)
    validate_proposal(request,proposal)
    from .scene_verifier.predicates import validate_check
    for c in checks: validate_check(c)
    return proposal


def independent_audit(request, independently_compiled, reviewer):
    from .scene_production import SEMANTIC_FIELDS
    return dict(request_digest=digest(request),reviewer=reviewer,
        requirements=[{k:r[k] for k in SEMANTIC_FIELDS} for r in independently_compiled['requirements']],
        checks=copy.deepcopy(independently_compiled['scene_package']['checks']),asset_assertions=[],approval='confirmed')
