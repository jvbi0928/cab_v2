"""Data-reference compiler for canonical intent, with no scientific defaults.

Models choose registered operations/checks and refer to immutable facts. Only
enumerated, tested derivations run here; no eval, user code or generic arithmetic
language. The resulting proposal is still an owner-review draft.
"""
import copy
import math
import re

from .contracts.scene_package import digest
from .contracts.strict_io import exact_fields, validate_data
from .intent_ir import FIELDS, PHASES


def projection(request, intent):
    from .intent_authoring import source_units
    units={u['unit_id']:u for u in source_units(request['original_text'])}
    subjects=sorted({f['subject'] for f in intent['facts'] if f['field']=='object.count' and f['subject']!='scene'})
    result=[]
    for subject in subjects+(['scene'] if any(f['subject']=='scene' for f in intent['facts']) else []):
        facts=[f for f in intent['facts'] if f['subject']==subject]
        spans=[units[s]['span'] for f in facts for s in f['source_units']]
        result.append({'requirement_id':'intent_'+subject,'source_span':[min(s[0] for s in spans),max(s[1] for s in spans)],
            'kind':'object' if subject!='scene' else 'evidence','subjects':[subject] if subject!='scene' else subjects,
            'value':{'canonical_facts':copy.deepcopy(facts)},'unit':'mixed_declared_per_fact','frame':'per_fact',
            'phase':sorted({p for f in facts for p in f['phases']},key=PHASES.index),
            'mandatory':any(f['mandatory'] for f in facts),'override_allowed':False,
            'allowed_deviation':{'declaration':'exact','measurement_tolerances':'separate_sourced_facts'},'source_refs':['original_text']})
    return result


def _by_field(facts, required):
    result={}
    for f in facts:
        if f['field'] in result and result[f['field']]['value']!=f['value']:
            raise ValueError('derivation inputs contain conflicting field values')
        result[f['field']]=f
    if not set(required).issubset(result):raise ValueError('registered derivation lacks required facts: '+str(sorted(set(required)-set(result))))
    return result


def rotation(facts):
    values=_by_field(facts,('transform.rotation_axis','transform.rotation_angle'))
    axis=values['transform.rotation_axis']['value']; angle=math.radians(values['transform.rotation_angle']['value'])
    if abs(sum(v*v for v in axis)-1)>1e-12:raise ValueError('rotation axis must be a unit vector')
    x,y,z=axis;c,s=math.cos(angle),math.sin(angle);t=1-c
    return [[t*x*x+c,t*x*y-s*z,t*x*z+s*y],
            [t*x*y+s*z,t*y*y+c,t*y*z-s*x],
            [t*x*z-s*y,t*y*z+s*x,t*z*z+c]]


def derive(rule, facts):
    """Every supplied fact must have a role in the registered derivation."""
    fields={f['field'] for f in facts}
    if not facts:raise ValueError('derived values require original facts')
    physical=[f for f in facts if f['field'] not in ('physics.parameter_absolute_tolerance','physics.dimensionless_absolute_tolerance')]
    if not physical:raise ValueError('derivation requires a physical nominal fact')
    if len({f['subject'] for f in physical})>1:raise ValueError('cross-object derivation not registered')
    if any(f['subject'] not in ('scene',physical[0]['subject']) for f in facts):
        raise ValueError('tolerance cannot come from another object')
    if rule=='point_window_gap':
        required={'time.start','time.end','time.step','time.advance_physics'}
        values=_by_field(facts,required)
        if (fields!=required or any(f['subject']!='scene' for f in facts) or
                values['time.start']['value']!=values['time.end']['value'] or
                values['time.advance_physics']['value'] is not False or
                type(values['time.step']['value']) not in (int,float) or values['time.step']['value']<=0):
            raise ValueError('gap serialization only applies to a sourced non-advancing singleton')
        return values['time.step']['value']
    if rule=='rigid_matrix':
        allowed={'transform.rotation_axis','transform.rotation_angle','transform.translation','transform.order'}
        values=_by_field(facts,allowed)
        if fields!=allowed or values['transform.order']['value']!=['rotate','translate']:
            raise ValueError('only sourced rotate-then-translate rigid composition is registered')
        r=rotation(facts);position=values['transform.translation']['value']
        if values['transform.translation']['frame']!='world':raise ValueError('rigid translation must be world-space')
        return [row+[position[i]] for i,row in enumerate(r)]+[[0,0,0,1]]
    if rule in ('grid_vertex_count','grid_triangle_count'):
        if fields!={'geometry.grid_cells'}:raise ValueError('grid count derives only from cell counts')
        nu,nv=facts[0]['value']
        return (nu+1)*(nv+1) if rule=='grid_vertex_count' else 2*nu*nv
    if rule=='displacement_reduction':
        if fields!={'witness.reduction'} or len(facts)!=1:raise ValueError('reduction mapping requires one declared witness reduction')
        return {'max_excursion':'excursion','net_displacement':'net'}[facts[0]['value']]
    if rule=='finite_field_names':
        if fields!={'evidence.finite_fields'} or len(facts)!=1:raise ValueError('finite-field conversion needs exactly the requested field set')
        aliases=[('positions','position'),('velocities','velocity'),('masses','mass'),('body_forces','body_force')]
        if not set(facts[0]['value']).issubset(a for a,b in aliases):raise ValueError('unregistered numeric field')
        return [b for a,b in aliases if a in facts[0]['value']]
    if rule=='fixed_position_dofs':
        required={'object.count','boundary.vertex_ids','boundary.positions','boundary.fixed_axes',
                  'boundary.constraint_type','boundary.other_vertices_free'}
        values=_by_field(facts,required)
        if fields!=required or values['object.count']['value']!=1:
            raise ValueError('fixed DOF derivation requires one explicitly identified component')
        if values['boundary.constraint_type']['value']!='fixed' or values['boundary.other_vertices_free']['value'] is not True:
            raise ValueError('fixed DOF derivation requires fixed targets and an explicit other-vertices-free condition')
        positions=values['boundary.positions'];axes=values['boundary.fixed_axes']
        if positions['frame']!='world' or axes['frame']!='world':raise ValueError('fixed DOFs require world positions and axes')
        ids=values['boundary.vertex_ids']['value']
        if len(ids)!=len(positions['value']):raise ValueError('each ordered vertex ID needs its own target position')
        return [dict(role=physical[0]['subject'],index=0,vertex_id=vid,axis=axis,kind='position',target=point['xyz'.index(axis)])
                for vid,point in zip(ids,positions['value']) for axis in axes['value']]
    if rule=='dimensional_tolerance':
        tolerances=[f for f in facts if f['field']=='physics.parameter_absolute_tolerance']
        nominal=[f for f in facts if f not in tolerances]
        if len(tolerances)!=1 or len(nominal)!=1 or nominal[0]['field'] not in ('boundary.positions','physics.gravity','motion.initial_velocity'):
            raise ValueError('dimensional tolerance needs a registered dimensional quantity and its explicit tolerance')
        return tolerances[0]['value']
    if rule=='grid_reference':
        required={'geometry.size','geometry.grid_cells','geometry.center','transform.rotation_axis','transform.rotation_angle',
                  'geometry.row_axis','geometry.column_axis','object.count','production.local_plane'}
        allowed=required|{'geometry.vertex_count','geometry.triangle_count','geometry.row_width','geometry.shape',
                         'geometry.plane','geometry.bounds_min','geometry.bounds_max','geometry.full_reference',
                         'transform.translation','transform.order'}
        if not fields.issubset(allowed):raise ValueError('grid reference contains unrelated facts')
        values=_by_field(facts,required);size=values['geometry.size']['value'];cells=values['geometry.grid_cells']['value']
        if values['object.count']['value']!=1:raise ValueError('single-component grid reference requires object.count=1')
        if (values['production.local_plane']['value']!='xz' or values['geometry.row_axis']['value']!='z' or
                values['geometry.column_axis']['value']!='x'):
            raise ValueError('registered rectangular producer uses local X columns and Z rows')
        if values['geometry.center']['frame']!='world':raise ValueError('grid center must be world-space')
        if any(values[k]['frame']!='local' for k in ('geometry.row_axis','geometry.column_axis','production.local_plane')):
            raise ValueError('producer grid axes must use the local rest frame')
        if len(size)!=2:raise ValueError('rectangular grid needs two lengths')
        r=rotation(facts);u='xyz'.index(values['geometry.column_axis']['value']);v='xyz'.index(values['geometry.row_axis']['value'])
        placement={'transform.translation','transform.order'}
        if fields & placement:
            if not placement.issubset(fields):raise ValueError('redundant grid placement requires both order and translation')
            matrix=derive('rigid_matrix',[values[k] for k in ('transform.rotation_axis','transform.rotation_angle',
                                                             'transform.translation','transform.order')])
            # The registered rectangular patch is centered at its local origin.
            # Rotation leaves that origin unchanged; world translation must
            # therefore equal its declared world center. Do not ignore extra
            # transform inputs just because another derivation already uses them.
            if [row[3] for row in matrix[:3]]!=values['geometry.center']['value']:
                raise ValueError('grid placement contradicts declared center')
        if u==v:raise ValueError('grid row and column axes must be distinct')
        basis_u=[row[u] for row in r];basis_v=[row[v] for row in r];center=values['geometry.center']['value']
        counts={'geometry.vertex_count':(cells[0]+1)*(cells[1]+1),'geometry.triangle_count':2*cells[0]*cells[1],
                'geometry.row_width':cells[0]+1,'geometry.shape':'rectangle','geometry.full_reference':True}
        for field,value in counts.items():
            if field in values and values[field]['value']!=value:raise ValueError('contradictory redundant grid fact: '+field)
        for field,sign in (('geometry.bounds_min',-1),('geometry.bounds_max',1)):
            expected=[center[j]+sign*(abs(basis_u[j])*size[0]+abs(basis_v[j])*size[1])/2 for j in range(3)]
            if field in values and any(abs(a-b)>1e-12 for a,b in zip(expected,values[field]['value'])):
                raise ValueError('grid dimensions/transform contradict declared bounds')
        if 'geometry.plane' in values:
            normal=next(k for k in 'xyz' if k not in values['geometry.plane']['value']);j='xyz'.index(normal)
            if abs(basis_u[j])+abs(basis_v[j])>1e-12:raise ValueError('grid rotation contradicts declared plane')
        return {'selector':{'role':facts[0]['subject'],'index':0},'size':size,'segments':cells,'center':center,
                'basis_u':basis_u,'basis_v':basis_v,'triangulation':'either_per_cell'}
    if rule in ('parameter_minimum','parameter_maximum'):
        values=_by_field(facts,())
        tolerances=[f for f in facts if f['field'] in ('physics.parameter_absolute_tolerance','physics.dimensionless_absolute_tolerance')]
        nominal=[f for f in facts if f not in tolerances]
        if len(tolerances)!=1 or len(nominal)!=1 or type(nominal[0]['value']) not in (int,float):
            raise ValueError('parameter bounds need one scalar nominal and one explicit tolerance')
        n,t=nominal[0],tolerances[0]
        if n['unit']=='1' and t['field']!='physics.dimensionless_absolute_tolerance' or n['unit']!='1' and t['field']!='physics.parameter_absolute_tolerance':
            raise ValueError('tolerance dimension does not match nominal')
        return n['value']+(-1 if rule=='parameter_minimum' else 1)*t['value']
    raise ValueError('unregistered scientific derivation: '+str(rule))


DERIVATIONS={
    'point_window_gap':'scene time.start=end, time.advance_physics=false and positive time.step, all at the SAME phase -> serialize step as the required positive max_sample_gap. Exactly one completed-step state is enforced by execution.stage_policy; this is not a new sampling threshold and cannot be used on an advancing window.',
    'finite_field_names':'evidence.finite_fields canonical plural names -> registered finite-state exporter field names, position/velocity/mass/body_force in exporter order',
    'fixed_position_dofs':'object.count=1, ordered boundary.vertex_ids + world positions, world fixed_axes, constraint_type=fixed, other_vertices_free=true -> full required/allowed position DOFs; use the SAME derivation for expected and allowed',
    'dimensional_tolerance':'boundary.positions or physics.gravity or motion.initial_velocity + physics.parameter_absolute_tolerance; no drift-tolerance substitution',
    'displacement_reduction':'witness.reduction: max_excursion -> excursion, net_displacement -> net; registered predicate enum only',
    'rigid_matrix':'transform.rotation_axis, rotation_angle, translation, order; rotate then translate only; outputs 4x4 matrix',
    'grid_vertex_count':'geometry.grid_cells -> (nu+1)*(nv+1)',
    'grid_triangle_count':'geometry.grid_cells -> 2*nu*nv',
    'grid_reference':'geometry.size, grid_cells, center, row_axis, column_axis, object.count=1, production.local_plane=xz and transform.rotation_axis/angle; optional redundant counts/shape/bounds/plane/full_reference are all checked. Optional translation/order must be supplied together, rotate then translate, world translation exactly equals center for the origin-centered producer. Returns one compact rectangular-grid reference',
    'parameter_minimum':'one scalar nominal + explicit physics parameter/dimensionless absolute tolerance, nominal minus tolerance',
    'parameter_maximum':'one scalar nominal + explicit physics parameter/dimensionless absolute tolerance, nominal plus tolerance'}


def _at(value,path):
    if not isinstance(path,list) or len(path)>16:raise ValueError('bounded explicit fact value path required')
    for key in path:
        if type(key) not in (int,str) or type(key) is int and key<0:raise ValueError('invalid fact path')
        value=value[key]
    return copy.deepcopy(value)


def resolve(value,facts,trace,path=()):
    if isinstance(value,dict):
        if 'fact' in value:
            exact_fields(value,{'fact'},{'path','part'})
            if value['fact'] not in facts:raise ValueError('unknown canonical fact reference')
            f=facts[value['fact']];part=value.get('part','value')
            if part not in ('value','unit','frame','subject','mandatory','override_allowed'):raise ValueError('unregistered fact projection')
            result=_at(f[part],value.get('path',[]))
            trace.append({'target':list(path),'facts':[f['fact_id']],'rule':'fact.'+part,'source_path':value.get('path',[])})
            return result
        if 'derive' in value:
            exact_fields(value,{'derive','facts'})
            if not isinstance(value['facts'],list) or len(value['facts'])!=len(set(value['facts'])) or not set(value['facts']).issubset(facts):
                raise ValueError('distinct known derivation fact IDs required')
            result=derive(value['derive'],[facts[k] for k in value['facts']])
            trace.append({'target':list(path),'facts':value['facts'],'rule':value['derive']})
            return result
        return {k:resolve(v,facts,trace,path+(k,)) for k,v in value.items()}
    if isinstance(value,list):return [resolve(v,facts,trace,path+(i,)) for i,v in enumerate(value)]
    return value


def lower_global_check_subjects(resolved, facts, trace):
    """A sourced global obligation quantifies over ALL declared physical roles.

    Literal 'scene' is not a runtime object or an implicit wildcard. Only a
    complete fact.subject reference to a global runtime condition can expand.
    The retained trace records the expansion; it never counts as a numerical
    verification outlet by itself.
    """
    package=resolved['scene_package']
    for index,check in enumerate(package['checks']):
        if 'scene' not in check['subjects']:continue
        if check['subjects']!=['scene'] or 'scene' in package['roles']:
            raise ValueError('global check scope must be exclusive and scene is not a physical role')
        path=['scene_package','checks',index,'subjects',0]
        rows=[r for r in trace if r['target']==path]
        if len(rows)!=1 or rows[0]['rule']!='fact.subject' or rows[0].get('source_path') or len(rows[0]['facts'])!=1:
            raise ValueError('global scope requires an explicit complete fact.subject reference')
        fact=facts[rows[0]['facts'][0]]
        if (fact['subject']!='scene' or fact['domain'] not in ('scene','native_adapter') or
                fact['field'].startswith('object.') or check['stage'] not in fact['phases']):
            raise ValueError('global check scope is not a same-phase runtime condition')
        check['subjects']=sorted(package['roles'])
        if not check['subjects']:raise ValueError('global check needs declared physical roles')
        rows[0].update(target=path[:-1],rule='scene_subjects',expanded_roles=list(check['subjects']))


def lower_evidence_dependencies(package):
    """Infer registered consumer input types, never observations or verdicts.

    Models select predicates and sourced conditions. A host compiler must wire
    the inputs those predicates actually read: e.g. a vector is not a scalar,
    and mesh validity needs both connectivity and synchronized coordinates.
    Only additions are allowed; the original model response remains immutable.
    """
    from .scene_verifier.predicates import PREDICATES
    changes=[]
    for check in package['checks']:
        pid=check['predicate_id'];card=PREDICATES[pid]
        existing=check['evidence_requirements']
        if (not isinstance(existing,list) or not existing or
                any(not isinstance(v,str) or not v for v in existing) or len(set(existing))!=len(existing)):
            raise ValueError('distinct evidence dependency names required')
        required={card['kind']} if card['kind'] else set()
        if pid in ('geometry.rectangular_grid','geometry.mesh_validity'):
            required.update(('vertex_positions','mesh_topology'))
        if pid=='evidence.effective_quantities':
            from .scene_verifier.effective_quantities import required_kinds,validate_parameters
            validate_parameters(check['parameters'])
            required.update(required_kinds(check['parameters']))
        missing=sorted(required-set(existing))
        if missing:
            changes.append(dict(check_id=check['check_id'],predicate_id=pid,rule='registered_consumer_input_types_v1',
                                model_declared=list(existing),added=missing))
            check['evidence_requirements']=existing+missing
    return changes


def lower_package_version(package):
    """Local draft shorthand X.Y means X.Y.0; never a scientific value."""
    value=package.get('package_version')
    if isinstance(value,str) and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)',value):
        package['package_version']=value+'.0'
        return [dict(field='package_version',rule='draft_major_minor_patch_zero_v1',
                     model_declared=value,compiled=package['package_version'])]
    return []


def bind_locked_parameter_values(package, intent, trace):
    """Bind declared immutable constants from unique original facts, not defaults.

    The package runtime calls this slot 'default', but its value is an explicit
    user nominal and override_allowed remains false. Missing/conflicting source
    values stay unresolved; no physical quantity is selected by the host.
    """
    bindings=[]
    for name,definition in package['parameters'].items():
        if ('default' in definition or definition.get('required') is not True or
                definition.get('override_allowed') is not False):continue
        facts=[f for f in intent['facts'] if f['field']==name]
        if (not facts or len({digest(dict(value=f['value'],unit=f['unit'])) for f in facts})!=1 or
                any(f['unit']!=definition['unit'] or f['mandatory'] is not True or f['override_allowed'] is not False for f in facts)):
            raise ValueError('locked parameter lacks one unambiguous mandatory source value: '+name)
        definition['default']=copy.deepcopy(facts[0]['value'])
        definition['default_source_refs']=list(definition['source_refs'])
        trace.append(dict(target=['scene_package','parameters',name,'default'],facts=[facts[0]['fact_id']],
                          rule='fact.value',source_path=[]))
        bindings.append(dict(parameter=name,rule='unique_locked_original_nominal_v1',
                             fact_ids=[f['fact_id'] for f in facts],value_digest=digest(facts[0]['value'])))
    return bindings


def _leaves(value,path=()):
    if isinstance(value,dict):return [p for k,v in value.items() for p in _leaves(v,path+(k,))]
    if isinstance(value,list):return [p for i,v in enumerate(value) for p in _leaves(v,path+(i,))]
    return [path]


def scientific_paths(response):
    p=response['scene_package'];paths=[]
    for i,c in enumerate(p['checks']):
        # A registered quantity name is an observer dispatch key. Its relation
        # to the source fact is checked separately, not treated as a number.
        parameters={k:v for k,v in c['parameters'].items() if not (c['predicate_id'] in ('physics.parameter_range','physics.vector_parameter') and k=='parameter')}
        paths+=_leaves(parameters,('scene_package','checks',i,'parameters'))
    for role,r in p['roles'].items():
        for key in ('count','mode','representations'):paths+=_leaves(r[key],('scene_package','roles',role,key))
    for name,phase in p['phases'].items():
        for key in ('start','end','max_sample_gap','time_tolerance','time_unit'):
            paths+=_leaves(phase[key],('scene_package','phases',name,key))
    for name,param in p['parameters'].items():
        for key in ('default','minimum','maximum','unit','required','override_allowed'):
            if key in param:paths+=_leaves(param[key],('scene_package','parameters',name,key))
    paths+=_leaves(p['budgets'],('scene_package','budgets'))
    for i,op in enumerate(response['recipe']):
        # These fields are identities or registered producer dispatch choices;
        # old tool validation still checks roles, object counts and signatures.
        params={k:v for k,v in op['parameters'].items() if k not in ('object_id','task_role','profile','mesh_profile','object_ids')}
        for path in _leaves(params,('recipe',i,'parameters')):
            if path[-1]=='object_id' and op['tool_id']=='compose_scene':continue
            if len(path)==6 and path[3]=='regions' and path[-1]=='kind':continue
            paths.append(path)
    return paths


# Only registered source-to-consumer relationships count as implementation.
# This deliberately has explicit unsupported outlets; arbitrary matching numbers
# or facts copied to documentation never establish coverage.
ROLE_FIELDS={'count':'object.count','mode':'object.mode','representations':'object.representation'}
TIME_FIELDS={'start':'time.start','end':'time.end','max_sample_gap':'time.max_sample_gap','time_tolerance':'time.tolerance'}
PRODUCER_FIELDS={'mechanical_role':'object.kind','representation':'object.representation','motion_mode':'object.mode',
                 'shape':'geometry.shape','size':'geometry.size','segments':'geometry.grid_cells','radius':'geometry.radius',
                 'garment_type':'geometry.shape','resolution':'geometry.edge_spacing'}
CHECK_FIELDS={
    'execution.stage_policy':{'advance_physics':'time.advance_physics','export_every_step':'time.export_every_step',
        'restart_from_initial':'time.restart_from_initial','complete_sampling':'evidence.complete_sampling','dt':'time.step'},
    'evidence.effective_quantities':{'quantities':'evidence.runtime_effective'},
    'physics.collision_policy':{'enabled':'collision.enabled','required_scope':'collision.scope'},
    'geometry.rectangular_grid':{'tolerance':'geometry.max_error'},
    'boundary.selection':{'vertex_ids':'boundary.vertex_ids','constraint_type':'boundary.constraint_type'},
    'boundary.stationary':{'vertex_ids':'boundary.vertex_ids','tolerance':'boundary.drift_tolerance'},
    'geometry.mesh_validity':{'representation':'object.representation'},
    'numerical.finite_state':{'fields':'evidence.finite_fields'},
    'motion.displacement':{'axis':'witness.axis','sign':'witness.sign','minimum':'witness.minimum',
        'maximum':'witness.maximum','center_definition':'witness.center','reduction':'witness.reduction'}}


def compilation_gaps(intent):
    """Do not spend a model call on a consumer the host does not implement.

    This is a necessary vocabulary check, not sufficient compilation validation.
    It separates code limitations from missing natural-language information.
    """
    supported=set(ROLE_FIELDS.values())|set(TIME_FIELDS.values())|set(PRODUCER_FIELDS.values())
    supported.update(v for mapping in CHECK_FIELDS.values() for v in mapping.values())
    supported.update('workflow.'+k for k in ('max_agent_calls','max_repair_attempts','max_solver_executions','max_agent_seconds','max_solver_seconds'))
    supported.update(('geometry.center','geometry.row_axis','geometry.column_axis','geometry.vertex_count','geometry.triangle_count',
        'geometry.row_width','geometry.plane','geometry.bounds_min','geometry.bounds_max','geometry.full_reference','geometry.valid_topology',
        'transform.rotation_axis','transform.rotation_angle','transform.translation','transform.order','production.local_plane',
        'production.from_zero','production.forbidden_inputs','workflow.draft_only','workflow.independent_review_required',
        'workflow.no_added_criteria','witness.inclusive','physics.parameter_absolute_tolerance','physics.dimensionless_absolute_tolerance'))
    supported.update(k for k in FIELDS if k.startswith(('garment.','material.','native.')))
    supported.update(('collision.friction','time.step'))
    supported.update(('boundary.fixed_axes','boundary.positions','boundary.other_vertices_free','physics.gravity','motion.initial_velocity'))
    issues = [{'code':'canonical_consumer_not_implemented','fact_id':f['fact_id'],'field':f['field'],'subject':f['subject'],
             'phases':f['phases'],'responsibility':'framework implementation; not a missing user scene condition'}
            for f in intent['facts'] if f['mandatory'] and f['field'] not in supported]
    # A scene-wide total is not a new physical role. The current role compiler
    # has no sum-of-role-counts consumer; do not waste a compilation call or
    # silently reinterpret such an extraction as a second object.
    for f in intent['facts']:
        if f['mandatory'] and f['subject']=='scene' and f['field'].startswith('object.'):
            issues.append(dict(code='canonical_subject_consumer_not_implemented',fact_id=f['fact_id'],
                field=f['field'],subject=f['subject'],phases=f['phases'],
                responsibility='Resolve extraction scope against original text, or implement an explicit global inventory consumer; do not fabricate a role.'))
    # The package schema requires all four time-window fields per declared
    # stage. A value scoped only to probe/formal cannot be borrowed for loaded,
    # even when loaded has zero duration. This is a representation gap, not
    # evidence that the user omitted the numerical condition.
    stages={p for f in intent['facts'] if f['mandatory'] for p in f['phases']}
    for stage in sorted(stages):
        for field in sorted(set(TIME_FIELDS.values())):
            if not any(f['subject']=='scene' and f['field']==field and stage in f['phases'] for f in intent['facts']):
                from .intent_scope import point_phase_proof
                if field=='time.max_sample_gap' and point_phase_proof(intent,stage) is not None:
                    continue
                issues.append(dict(code='canonical_phase_input_missing',field=field,subject='scene',phases=[stage],
                    responsibility='Re-read original phase scope before compilation; no default or cross-phase substitution.'))
    return issues


def validate_trace(resolved, facts, trace):
    """Validate purpose as well as provenance. Not a native execution claim."""
    package=resolved['scene_package']
    for row in trace:
        path=row['target'];used=[facts[k] for k in row['facts']];expected=None;subject=None;phase=None
        rule=row['rule'];whole=rule=='fact.value' and row.get('source_path')==[]
        if path[:2]==['scene_package','roles']:
            if not whole:raise ValueError('role declarations require the complete original fact value')
            subject=path[2];expected=ROLE_FIELDS.get(path[3])
        elif path[:2]==['scene_package','phases']:
            subject='scene';phase=package['phases'][path[2]]['stage'];expected=TIME_FIELDS.get(path[3])
            if path[3]=='max_sample_gap' and rule=='point_window_gap':
                expected={'time.start','time.end','time.step','time.advance_physics'}
                from .intent_scope import point_phase_proof
                if point_phase_proof({'facts':used},phase) is None:
                    raise ValueError('point-stage gap requires same-phase mandatory singleton proof')
            elif path[3]=='time_unit':
                if rule!='fact.unit' or used[0]['unit']!='s':raise ValueError('time unit needs an original seconds fact')
                expected=used[0]['field']
            elif not whole:raise ValueError('phase bounds require the complete original fact value')
        elif path[:2]==['scene_package','budgets']:
            if not whole:raise ValueError('budgets require the complete original fact value')
            subject='scene';expected='workflow.'+path[2]
        elif path[:2]==['scene_package','parameters']:
            # Names are canonical semantic names, never arbitrary native aliases.
            expected=path[2]
            part={'unit':'unit','required':'mandatory','override_allowed':'override_allowed'}.get(path[3],'value')
            if rule!='fact.'+part or row['source_path']:raise ValueError('parameter declaration must preserve complete original fact')
        elif path and path[0]=='recipe':
            op=resolved['recipe'][path[1]];params=op['parameters'];subject=params.get('task_role')
            if len(path)==4 and path[3]=='task_role':
                if (rule!='fact.subject' or row.get('source_path') or len(used)!=1 or subject=='scene' or
                        used[0]['field'] not in set(ROLE_FIELDS.values())|{'object.kind'}):
                    raise ValueError('producer role identity requires a complete physical object subject')
                expected=used[0]['field']
            elif op['tool_id']=='compose_scene' and path[3]=='objects' and path[-1]=='matrix':
                if rule!='rigid_matrix':raise ValueError('world transform needs registered rigid derivation')
                oid=params['objects'][path[4]]['object_id']
                subject=next(o['parameters']['task_role'] for o in resolved['recipe'] if o['parameters'].get('object_id')==oid)
                expected=set(f['field'] for f in used)
            else:
                if not whole:raise ValueError('producer arguments require the complete original fact value')
                if path[3]=='regions' and path[-1]=='indices':expected='boundary.vertex_ids'
                elif path[3]=='dimensions' and len(path)==5:expected='garment.'+path[4]
                else:expected=PRODUCER_FIELDS.get(path[3])
            if any(f['domain']=='scene' and 'loaded' not in f['phases'] for f in used):
                raise ValueError('initial producer cannot substitute later-phase facts')
        elif path[:2]==['scene_package','checks']:
            check=package['checks'][path[2]];pid=check['predicate_id'];phase=check['stage']
            if any(f['subject']!='scene' and f['subject'] not in check['subjects'] for f in used):
                raise ValueError('check substituted facts from another object')
            if any(f['mandatory'] for f in used) and not check['mandatory']:
                raise ValueError('mandatory fact cannot be implemented only by a diagnostic check')
            if path[3]!='parameters':
                if len(used)!=1 or row.get('source_path') or any(f['phases'] and phase not in f['phases'] for f in used):
                    raise ValueError('check identity/obligation reference must preserve complete same-phase scope')
                if path[3]=='mandatory' and len(path)==4:
                    if rule!='fact.mandatory':raise ValueError('check mandatory flag must preserve the source obligation')
                elif path[3]=='subjects' and rule=='scene_subjects':
                    if (len(path)!=4 or used[0]['subject']!='scene' or
                            row.get('expanded_roles')!=sorted(package['roles']) or check['subjects']!=sorted(package['roles'])):
                        raise ValueError('global check must cover every declared physical role')
                elif path[3]=='subjects' and len(path)==5:
                    if rule!='fact.subject' or used[0]['subject']=='scene' or check['subjects'][path[4]]!=used[0]['subject']:
                        raise ValueError('check object identity must preserve its physical source subject')
                else:raise ValueError('unregistered check metadata reference')
                continue
            key=path[4]
            if key=='unit':
                if rule!='fact.unit':raise ValueError('check unit must be the original fact unit')
                expected=used[0]['field']
            elif pid=='geometry.rectangular_grid' and key=='references':
                if rule!='grid_reference':raise ValueError('grid reference needs registered derivation')
                expected=set(f['field'] for f in used)
            elif pid=='boundary.effective_dofs':
                if key in ('expected','allowed'):
                    if rule!='fixed_position_dofs':raise ValueError('fixed inventory requires registered paired DOF derivation')
                elif key=='target_tolerance':
                    if rule!='dimensional_tolerance' or 'boundary.positions' not in {f['field'] for f in used}:
                        raise ValueError('DOF target tolerance must come from the explicit dimensional parameter tolerance')
                else:raise ValueError('unregistered DOF argument')
                if check['parameters']['unit']!='m':raise ValueError('fixed position DOFs use canonical meters')
                expected=set(f['field'] for f in used)
            elif pid=='physics.vector_parameter':
                parameter=check['parameters']['parameter']
                if parameter not in ('physics.gravity','motion.initial_velocity'):raise ValueError('unregistered vector quantity')
                if key=='expected':
                    if not whole:raise ValueError('all vector components must be preserved')
                    expected=parameter
                elif key=='frame':
                    if rule!='fact.frame' or row['source_path']:raise ValueError('vector frame must be sourced as a complete frame')
                    expected=parameter
                elif key=='tolerance':
                    if rule!='dimensional_tolerance' or parameter not in {f['field'] for f in used}:
                        raise ValueError('vector tolerance requires the matching vector quantity')
                    expected=set(f['field'] for f in used)
                else:raise ValueError('unregistered vector argument')
                nominal=next(f for f in used if f['field']==parameter)
                if check['parameters']['unit']!=nominal['unit'] or check['parameters']['frame']!=nominal['frame']:
                    raise ValueError('vector measurement frame/unit differs from source')
            elif pid=='physics.parameter_range':
                nominal=[f for f in used if not f['field'].endswith('absolute_tolerance')]
                if (key not in ('minimum','maximum') or len(nominal)!=1 or
                        check['parameters']['parameter']!=nominal[0]['field'] or
                        not nominal[0]['field'].startswith(('material.','collision.','native.','physics.','time.','motion.'))):
                    raise ValueError('runtime range must identify the sourced physical quantity')
                if check['parameters']['unit']!=nominal[0]['unit']:raise ValueError('runtime range unit differs from nominal')
                if rule!='parameter_'+key:raise ValueError('runtime bounds require an explicit sourced tolerance')
                expected=set(f['field'] for f in used)
            else:
                if not whole and not (pid=='motion.displacement' and key=='reduction' and rule=='displacement_reduction') and not (pid=='numerical.finite_state' and key=='fields' and rule=='finite_field_names'):
                    raise ValueError('check argument lacks a registered value conversion')
                expected=CHECK_FIELDS.get(pid,{}).get(key)
                if len(used)==1 and used[0]['unit'] not in ('1','parameter_unit') and check['parameters'].get('unit')!=used[0]['unit'] and not (pid=='execution.stage_policy' and key=='dt' and used[0]['unit']=='s'):
                    raise ValueError('check measurement unit differs from the source quantity')
        else:
            raise ValueError('fact references in metadata do not implement conditions: '+str(path))
        if expected is None:raise ValueError('unregistered semantic consumer: '+str(path))
        allowed=expected if isinstance(expected,set) else {expected}
        if {f['field'] for f in used}!=allowed:raise ValueError('source fact substituted for unrelated consumer: '+str(path))
        if subject is not None and any(f['subject']!=subject for f in used):
            raise ValueError('consumer substituted facts from another subject')
        if phase is not None and any(f['phases'] and phase not in f['phases'] for f in used):
            raise ValueError('consumer substituted an unauthorized phase')
        if rule=='fact.value' and not whole:raise ValueError('partial fact projection has no registered semantic consumer')
    prerequisites={'object.inventory':{'object.count','object.mode','object.representation'},
        'motion.mode':{'object.mode'},'geometry.mesh_validity':{'geometry.valid_topology'},
        'motion.displacement':{'witness.inclusive'},'numerical.finite_state':{'evidence.finite_fields'}}
    for c in package['checks']:
        if c['predicate_id']=='boundary.effective_dofs':
            # A required inventory without an equally bounded allowed inventory
            # could otherwise conceal additional pins on supposedly free nodes.
            if c['parameters']['expected']!=c['parameters']['allowed']:
                raise ValueError('other-vertices-free requires identical required and allowed DOFs')
        for subject in c['subjects']:
            for field in prerequisites.get(c['predicate_id'],()):
                declared=[f for f in facts.values() if (f['subject']==subject or
                    f['subject']=='scene' and field=='evidence.finite_fields') and
                    f['field']==field and c['stage'] in f['phases']]
                if not declared or any(f['value'] is False for f in declared):
                    raise ValueError('check adds an unsourced condition: '+c['predicate_id']+'/'+field+'/'+subject)


def point_sampling_coverage(intent,resolved,trace):
    """A singleton has no adjacent gap, but only with real all-role checks."""
    from .intent_scope import point_phase_proof
    package=resolved['scene_package']; proofs=[]
    for fact in intent['facts']:
        if (fact['field']!='time.max_sample_gap' or fact['subject']!='scene' or
                fact['unit']!='s' or type(fact['value']) not in (int,float) or fact['value']<=0 or
                fact['mandatory'] is not True or fact['override_allowed'] is not False):
            continue
        for phase in fact['phases']:
            point=point_phase_proof(intent,phase)
            if point is None:continue
            for name,window in package['phases'].items():
                if (window['stage']!=phase or window['start']!=window['end'] or window['start']!=point['time'] or
                        window['time_unit']!='s' or window['max_sample_gap']<=0 or not any(
                            r['target']==['scene_package','phases',name,'max_sample_gap'] and
                            r['rule']=='point_window_gap' for r in trace)):
                    continue
                checks=[c for c in package['checks'] if c['mandatory'] and c['stage']==phase and
                        c['phase_ref']==name and c['predicate_id']=='execution.stage_policy' and
                        c['parameters'].get('advance_physics') is False]
                if not set(package['roles']).issubset({s for c in checks for s in c['subjects']}):continue
                proofs.append(dict(rule='positive_gap_on_verified_singleton_v1',fact_id=fact['fact_id'],
                    phase=phase,point_proof=point,consumer_checks=sorted(c['check_id'] for c in checks),
                    meaning='The mandatory native check requires exactly one sequence-zero state for every role; no adjacent interval exists. The original positive gap remains in the canonical facts.'))
    return proofs


def coverage_issues(intent, resolved, trace):
    """Per-fact/per-phase outlet audit; unsupported requirements stay blocking."""
    package=resolved['scene_package'];issues=[]
    checks=package['checks']
    point_proofs=point_sampling_coverage(intent,resolved,trace)
    for f in intent['facts']:
        if not f['mandatory']:continue
        field=f['field'];fid=f['fact_id']
        uses=[r for r in trace if fid in r['facts'] and r['rule']!='scene_subjects' and
              (not r['rule'].startswith('fact.') or r['rule']=='fact.value')]
        verified=set();implemented=False
        for row in uses:
            p=row['target']
            if p[0]=='recipe':implemented=True
            if p[:2]==['scene_package','checks'] and checks[p[2]]['mandatory']:verified.add(checks[p[2]]['stage'])
            if p[:2]==['scene_package','phases']:
                stage=package['phases'][p[2]]['stage']
                if any(c['mandatory'] and c['phase_ref']==p[2] for c in checks):verified.add(stage)
            if p[:2]==['scene_package','budgets']:implemented=True
        if field in ('boundary.positions','boundary.fixed_axes','boundary.other_vertices_free'):
            verified={c['stage'] for i,c in enumerate(checks) if c['mandatory'] and c['predicate_id']=='boundary.effective_dofs'
                and all(any(r['target']==['scene_package','checks',i,'parameters',key] and r['rule']=='fixed_position_dofs' for r in uses)
                    for key in ('expected','allowed'))}
        if field in ('physics.gravity','motion.initial_velocity'):
            verified={c['stage'] for i,c in enumerate(checks) if c['mandatory'] and c['predicate_id']=='physics.vector_parameter'
                and any(r['target']==['scene_package','checks',i,'parameters','expected'] and r['rule']=='fact.value' for r in uses)}
        # A global condition must cover every declared physical role, not just
        # the first cloth in a multi-object scene.
        if f['subject']=='scene' and field in ('physics.gravity','motion.initial_velocity','evidence.runtime_effective',
                'evidence.finite_fields','evidence.complete_sampling','time.advance_physics','time.export_every_step','time.restart_from_initial','time.step'):
            coverage={phase:set() for phase in f['phases']}
            for r in uses:
                p=r['target']
                if p[:2]!=['scene_package','checks']:continue
                c=checks[p[2]]
                if c['mandatory'] and c['stage'] in coverage:
                    if field in ('physics.gravity','motion.initial_velocity') and not (c['predicate_id']=='physics.vector_parameter' and p[-1]=='expected'):continue
                    coverage[c['stage']].update(c['subjects'])
            verified={phase for phase,subjects in coverage.items() if set(package['roles']).issubset(subjects)}
        # Zero-parameter predicates consume role declarations, not fake numbers.
        matching=[c for c in checks if f['subject'] in c['subjects'] and c['mandatory']]
        if field in ('object.count','object.mode','object.representation'):
            if any(r['target'][:2]==['scene_package','roles'] for r in uses):
                verified.update(c['stage'] for c in matching if c['predicate_id']=='object.inventory')
        if field=='object.kind' and implemented:verified.update(f['phases'])
        if field=='geometry.valid_topology' and f['value'] is True:
            verified.update(c['stage'] for c in matching if c['predicate_id']=='geometry.mesh_validity')
        if field=='witness.inclusive' and f['value'] is True:
            verified.update(c['stage'] for c in matching if c['predicate_id']=='motion.displacement')
        if field in ('production.from_zero','production.forbidden_inputs'):
            imported=any(o['tool_id']=='instantiate_garment' or 'asset_ref' in o['parameters'] for o in resolved['recipe'])
            imported=imported or bool(package['assets']) or bool(package['references'])
            implemented=not imported and (f['value'] is True or field.endswith('forbidden_inputs'))
        if field=='production.local_plane':
            implemented=f['value']=='xz' and any(o['tool_id']=='create_cloth_patch' and o['parameters'].get('shape')=='rectangle'
                and o['parameters'].get('task_role')==f['subject'] for o in resolved['recipe'])
        if field in ('workflow.draft_only','workflow.independent_review_required'):
            implemented=f['value'] is True and package['definition_status']=='draft'
        if field=='workflow.no_added_criteria':
            forbidden={'contact_event':('interaction.contact_occurrence','interaction.contact_fraction'),
                       'equilibrium_time':('metric.range',),'visual_target':('metric.range',)}
            implemented=not any(c['predicate_id'] in forbidden[v] for v in f['value'] for c in checks)
        verified.update(p['phase'] for p in point_proofs if p['fact_id']==fid)
        if f['domain'] in ('production','workflow'):
            if not implemented:issues.append({'code':'mandatory_implementation_outlet_missing','fact_id':fid,'field':field})
        else:
            for phase in f['phases']:
                if phase not in verified:issues.append({'code':'mandatory_verification_outlet_missing','fact_id':fid,'field':field,'phase':phase})
    return issues


def bind_source_citations(request, package, facts):
    """Resolve fact citations to their original-text source, retaining every edge.

    A fact ID is not an independent publication or an approved result. This
    rule changes citation metadata only; value expressions have a separate
    checked trace. Unknown/ambiguous/uncited facts never acquire a source.
    """
    from .intent_authoring import source_units
    units={u['unit_id'] for u in source_units(request['original_text'])}
    sources=package.get('sources',{}); bindings=[]
    def visit(value,path):
        if isinstance(value,list):
            for index,item in enumerate(value):visit(item,path+[index])
        elif isinstance(value,dict):
            for key,item in list(value.items()):
                target=path+[key]
                if key not in ('source_refs','default_source_refs'):
                    visit(item,target); continue
                if not isinstance(item,list):raise ValueError('source references must be a list')
                result=[]
                for ref in item:
                    if not isinstance(ref,str):raise ValueError('typed source reference required')
                    if ref in facts:
                        if ref in sources:raise ValueError('ambiguous fact/source citation namespace')
                        fact=facts[ref]; ids=fact.get('source_units')
                        if (not ids or not set(ids).issubset(units) or
                                sources.get('original_text',{}).get('visibility')!='construction'):
                            raise ValueError('fact citation lacks a verified accessible original-text source')
                        bindings.append(dict(target=target,fact_id=ref,source_units=copy.deepcopy(ids),
                            resolved_source='original_text',request_digest=digest(request)))
                        ref='original_text'
                    elif ref not in sources:
                        raise ValueError('unknown citation source or fact: '+ref)
                    if ref not in result:result.append(ref)
                value[key]=result
    visit(package,['scene_package'])
    return bindings


def compile_draft(request,intent,response):
    from .scene_production import validate_proposal
    exact_fields(response,{'schema_version','request_digest','recipe','scene_package'})
    if response['schema_version']!='intent-compilation-v2' or response['request_digest']!=digest(request):
        raise ValueError('canonical compiler identity mismatch')
    if intent.get('schema_version')!='canonical-intent-v2' or intent.get('request_digest')!=digest(request) or intent.get('approval') is not False:
        raise ValueError('canonical input identity/approval mismatch')
    if intent['issues']:raise ValueError('unresolved canonical input cannot be compiled')
    if 'semantic_source_v3' in intent:
        from .intent_semantics import validate_lowering
        validate_lowering(request,intent)
    for fact in intent['facts']:
        if fact['field'] not in FIELDS or fact['unit']!=FIELDS[fact['field']]['unit']:
            raise ValueError('canonical field/unit belongs to an obsolete or unsupported vocabulary; reread required')
    facts={f['fact_id']:f for f in intent['facts']};trace=[]
    resolved=resolve(response,facts,trace)
    lower_global_check_subjects(resolved,facts,trace)
    validate_data(resolved)
    package=resolved['scene_package']
    citation_bindings=bind_source_citations(request,package,facts)
    input_dependencies=lower_evidence_dependencies(package)
    declaration_lowering=lower_package_version(package)
    nominal_bindings=bind_locked_parameter_values(package,intent,trace)
    if package['definition_status']!='draft':raise ValueError('model cannot approve its own protocol')
    required=projection(request,intent)
    expected=[{k:r[k] for k in ('requirement_id','mandatory','source_refs')} for r in required]
    if package['requirements']!=expected:raise ValueError('compiler changed the owner-generated requirement projection')
    for path in scientific_paths(resolved):
        if not any(tuple(row['target'])==path[:len(row['target'])] for row in trace):
            raise ValueError('literal scientific value lacks a canonical fact/registered derivation at '+str(path))
    validate_trace(resolved,facts,trace)
    if 'semantic_source_v3' in intent:
        from .intent_semantics import validate_compiled_scopes
        validate_compiled_scopes(intent,resolved)
    from .scene_verifier.predicates import validate_check
    for check in package['checks']:
        validate_check(check)
    for row in trace:
        path=row['target']
        if path[:2]==['scene_package','checks']:
            check=package['checks'][path[2]]
            used=[facts[k] for k in row['facts']]
            for f in used:
                if f['subject']!='scene' and f['subject'] not in check['subjects']:
                    raise ValueError('check substituted facts from another object')
                if f['phases'] and check['stage'] not in f['phases']:
                    raise ValueError('check used facts from an unauthorized observation phase')
            if check['predicate_id']=='physics.parameter_range' and path[-1] in ('minimum','maximum'):
                nominal=[f for f in used if f['field'] not in ('physics.parameter_absolute_tolerance','physics.dimensionless_absolute_tolerance')]
                if len(nominal)!=1 or check['parameters']['parameter']!=nominal[0]['field']:
                    raise ValueError('runtime parameter name must match its canonical physical quantity')
    # Retain all facts and pending adapter work in the materialized package.
    # No completed-observation status is inferred from these declarations.
    package['canonical_intent']=copy.deepcopy(intent)
    package['intent_compilation']={'version':'2','trace':trace,'input_dependency_lowering':input_dependencies,
        'declaration_lowering':declaration_lowering,
        'locked_parameter_bindings':nominal_bindings,
        'source_citation_bindings':citation_bindings,
        'point_sampling_coverage':point_sampling_coverage(intent,resolved,trace),
        'pending_native_investigations':copy.deepcopy(intent['investigations']),
        'approval':False,'source_semantics_digest':digest(intent)}
    checks=package['checks'];recipe=resolved['recipe']
    for r in required:
        rid=r['requirement_id']
        r['implementation_refs']=[o['operation_id'] for o in recipe if rid in o['requirement_refs']]
        r['verification_refs']=[c['check_id'] for c in checks if rid in c['requirement_refs']]
    proposal={'schema_version':'production-proposal-v1','request_digest':digest(request),
              'requirements':required,'recipe':recipe,'scene_package':package}
    review=validate_proposal(request,proposal)
    review['canonical_outlet_issues']=coverage_issues(intent,resolved,trace)
    review['definition_review']['issues']+=review['canonical_outlet_issues']
    review['canonical_outlets_complete']=not review['canonical_outlet_issues']
    # Propagate gaps into the existing execution gate, not just a side report.
    # Registration may retain incomplete definitions; instantiation must refuse.
    for req in package['requirements']:
        gaps=[i for i in review['canonical_outlet_issues'] if 'intent_'+facts[i['fact_id']]['subject']==req['requirement_id']]
        if gaps:req['gap']='Unimplemented canonical obligations: '+', '.join(sorted({i['field'] for i in gaps}))
    return proposal,review


def compilation_contract(request,intent):
    from .scene_production import TOOL_VERSIONS
    from .scene_verifier.predicates import PREDICATES
    required=projection(request,intent)
    # Present only consumers this compiler can bind semantically. This is a
    # vocabulary slice, not filtering checks by an expected scene answer.
    consumers=set(CHECK_FIELDS)|{'object.inventory','motion.mode','boundary.effective_dofs','physics.parameter_range'}
    visible_intent=copy.deepcopy(intent)
    if 'semantic_source_v3' in visible_intent:
        # The host retains and replays the full source IR; the model compiles
        # its proven lowering and need not receive both copies of every fact.
        visible_intent['scoped_source_digest']=digest(visible_intent.pop('semantic_source_v3'))
        visible_intent['scoped_lowering_digest']=digest(visible_intent.pop('semantic_lowering_v3'))
    return {'request':request,'request_digest':digest(request),'canonical_intent':visible_intent,
        'response_schema_version':'intent-compilation-v2','response_fields':['schema_version','request_digest','recipe','scene_package'],
        'tool_versions':TOOL_VERSIONS,'predicate_cards':{k:PREDICATES[k] for k in sorted(consumers)},'derivations':DERIVATIONS,
        'semantic_consumers':{'roles':ROLE_FIELDS,'phases':TIME_FIELDS,'producer_parameters':PRODUCER_FIELDS,'check_parameters':CHECK_FIELDS},
        'required_package_requirements':[{k:r[k] for k in ('requirement_id','mandatory','source_refs')} for r in required],
        'reference_grammar':{'fact':'{"fact": "fact ID", "part": "value|unit|frame|subject|mandatory|override_allowed", "path": []}; part defaults to value, path is an optional list of source list indices/keys',
            'derive':'{"derive": "registered derivation name", "facts": ["fact IDs"]}; no arbitrary expressions or numeric constants'},
        'instructions':[
            'Return a registered recipe and draft scene_package using data references for ALL scientific values. The owner resolves references; do not copy literal quantities, tolerances, roles/counts/modes or time/budget numbers.',
            'Reuse required_package_requirements exactly. Link operations/checks to the appropriate intent_<subject> IDs, including intent_scene for global obligations. Conditions must retain their actual object and phase scopes.',
            'source_refs/default_source_refs are source catalogue IDs, normally original_text, NOT value expressions. A known canonical fact ID in a citation list is linked by the host to its actual cited original-text units, with a retained provenance edge; unknown or ambiguous IDs are rejected. Scientific values still require the separate fact/derive grammar.',
            'Only IDs, tool/predicate dispatch keys, parameter type names and documentation strings are structural metadata. Native physics parameter-range checks use the canonical fact field as parameter name; native mapping/effective evidence is the SECOND module responsibility.',
            'Check subjects may use complete fact.subject references; a sole global runtime subject=scene reference expands to ALL declared physical roles, with an explicit trace. A literal scene string is not a wildcard. Check mandatory may use fact.mandatory. These identity/obligation references never establish numerical coverage by themselves.',
            'The host adds each selected registered predicate consumer\'s required evidence input types, retaining a lowering receipt. This never generates evidence, changes quantities or removes declared evidence. Grid/mesh checks require topology AND coordinates; vector quantities require effective_vector.',
            'Use compact geometry.rectangular_grid with grid_reference derivation, not a generated array of mesh coordinates. No imported assets when from-zero is specified.',
            'Parameter bounds may only derive from the nominal value and explicit tolerance. Unit conversion is performed by canonicalization; do not invent thresholds.',
            'Use physics.collision_policy for collision.enabled and collision.scope. It requires per-scope runtime-effective flags; a global config flag or a contact count is not scope evidence. Unlisted collision scopes remain unconstrained.',
            'Use physics.vector_parameter with complete expected vector, sourced frame/unit and dimensional_tolerance. Initial velocity is checked at the initial instant of EACH phase; gravity requires full-window evidence, never infer it from observed acceleration.',
            'Use boundary.effective_dofs with identical fixed_position_dofs derivations for expected and allowed. Target-position comparison uses explicit dimensional parameter tolerance, while boundary.stationary separately checks drift.',
            'Use finite_field_names for numerical.finite_state field names. Use execution.stage_policy only with explicitly sourced flags; restart requires complete native integration state, not a picture/position hash. Use evidence.effective_quantities for the requested evidence set.',
            'For an explicitly non-advancing point phase lacking time.max_sample_gap, use point_window_gap with its same-phase start/end/step/advance facts. Do not borrow another phase threshold. Keep advance_physics=false mandatory: the runtime requires exactly one state in this window. Subsequent sourced restart checks verify the loaded complete-state anchor; do not invent missing loaded flags.',
            'Parameter declarations use canonical fact field names. Every required fact and observation phase is audited after compilation; unsupported outlets remain unresolved, never hidden by group-level requirement references.',
            'Required non-overridable parameter declarations without a default are bound to their unique mandatory original nominal fact, with a source trace. This is not a guessed default; conflicting or absent facts block compilation. Optional/overridable parameters are not filled by this rule.',
            'The production API describes operation signatures; its standalone return envelope does not override this intent-compilation-v2 envelope.',
            'Use major.minor.patch for package_version. The local draft shorthand major.minor is recorded and expanded to major.minor.0; other malformed version strings remain invalid.',
            'Do not set approved/confirmed state, claim native investigations complete, shorten windows, add event criteria or omit required observations. If this vocabulary lacks an outlet, return a specific protocol error rather than a fabricated check.']}
