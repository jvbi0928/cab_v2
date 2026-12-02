"""Versioned, repository-independent scene facts and bounded reconciliation.

This module normalizes declared values, not arbitrary natural-language meaning.
Readers still cite the original text. Agreement and reconciliation produce a
draft, never scientific approval or an assertion about a running solver.
"""
import copy
import re
from decimal import Decimal

from .contracts.scene_package import digest, number
from .contracts.strict_io import exact_fields, validate_data

PHASES = ('loaded', 'probe', 'formal')
COLUMNS = ['subject', 'field', 'value', 'unit', 'frame', 'phases', 'mandatory', 'override_allowed', 'source_units']
DOMAINS = ('scene', 'production', 'workflow', 'native_adapter')


def _field(kind, unit='1', domain='scene', values=None, note=''):
    return dict(type=kind, unit=unit, domain=domain, values=values, note=note)


# A vocabulary of measurements/conditions, not a catalogue of accepted scenes.
# Unsupported expressions remain explicit gaps rather than silently becoming
# free-form parameter names or code supplied by the model.
FIELDS = {
    'object.count': _field('positive_integer'),
    'object.kind': _field('enum', values=['cloth','garment','elastic_body','rigid_body','ground','obstacle']),
    'object.representation': _field('enum', values=['shell','tet','rigid_surface','kinematic_surface']),
    'object.mode': _field('enum', values=['static','prescribed','free_dynamics','dynamic_constraint']),
    'geometry.shape': _field('enum', values=['rectangle','disk','annulus','sphere','box','rounded_box','cylinder','skirt','tshirt','hoodie','custom']),
    'geometry.size': _field('lengths', 'm'),
    'geometry.radius': _field('positive_number', 'm'),
    'geometry.radii': _field('pair', 'm'),
    'geometry.center': _field('vector3', 'm'),
    'geometry.bounds_min': _field('vector3', 'm'),
    'geometry.bounds_max': _field('vector3', 'm'),
    'geometry.plane': _field('enum', values=['xy','xz','yz']),
    'geometry.grid_cells': _field('integer_pair', note='Cell counts, never vertex counts.'),
    'geometry.edge_spacing': _field('positive_number', 'm'),
    'geometry.vertex_count': _field('positive_integer'),
    'geometry.triangle_count': _field('positive_integer'),
    'geometry.tetrahedron_count': _field('positive_integer'),
    'geometry.full_reference': _field('boolean'),
    'geometry.valid_topology': _field('boolean'),
    'geometry.max_error': _field('nonnegative_number', 'm'),
    'geometry.row_axis': _field('enum', values=['x','y','z']),
    'geometry.column_axis': _field('enum', values=['x','y','z']),
    'geometry.row_width': _field('positive_integer'),
    'transform.rotation_axis': _field('vector3', domain='production'),
    'transform.rotation_angle': _field('number', 'deg', 'production'),
    'transform.translation': _field('vector3', 'm', 'production'),
    'transform.order': _field('string_set_ordered', domain='production', note='Ordered operations, e.g. rotate then translate; never sorted.'),
    'production.local_plane': _field('enum', domain='production', values=['xy','xz','yz'], note='Producer local rest plane; geometry.plane instead describes the world observation plane.'),
    'boundary.vertex_ids': _field('integer_set_ordered', note='Order is retained for correspondence with boundary.positions; never sort IDs independently of target positions.'),
    'boundary.positions': _field('points', 'm'),
    'boundary.fixed_axes': _field('axis_set'),
    'boundary.other_vertices_free': _field('boolean'),
    'boundary.constraint_type': _field('enum', values=['fixed','prescribed']),
    'boundary.drift_tolerance': _field('nonnegative_number', 'm'),
    'motion.initial_velocity': _field('vector3', 'm/s'),
    'physics.gravity': _field('vector3', 'm/s2'),
    'material.density': _field('positive_number', 'kg/m3'),
    'material.thickness': _field('positive_number', 'm'),
    'material.youngs_modulus': _field('positive_number', 'Pa'),
    'material.poisson_ratio': _field('number'),
    'material.bending_multiplier': _field('nonnegative_number'),
    'material.strain_limit': _field('positive_number'),
    'collision.enabled': _field('boolean'),
    'collision.friction': _field('nonnegative_number'),
    'collision.scope': _field('enum', values=['self','external','self_and_external'],
        note='Required collision capability scope, not a required contact event. Scopes not listed are unconstrained, not implicitly disabled.'),
    'native.ipc_thickness': _field('nonnegative_number', 'm', 'native_adapter'),
    'native.ipc_offset': _field('nonnegative_number', 'm', 'native_adapter', note='IPC minimum-separation offset is a length, not a dimensionless multiplier. Its solver mapping still requires source review.'),
    'physics.parameter_absolute_tolerance': _field('nonnegative_number', 'parameter_unit', note='Explicit tolerance in each parameter own unit; not an SI conversion of mixed quantities.'),
    'physics.dimensionless_absolute_tolerance': _field('nonnegative_number'),
    'evidence.runtime_effective': _field('enum_set', values=['time.step','physics.gravity','motion.initial_velocity',
        'material.density','material.thickness','material.youngs_modulus','material.poisson_ratio',
        'material.bending_multiplier','material.strain_limit','collision.enabled','collision.friction',
        'native.ipc_thickness','native.ipc_offset'], note='Names of quantities requiring actual effective-state evidence.'),
    'evidence.finite_fields': _field('enum_set', values=['positions','velocities','masses','body_forces']),
    'evidence.complete_sampling': _field('boolean'),
    'time.start': _field('nonnegative_number', 's'),
    'time.end': _field('nonnegative_number', 's'),
    'time.step': _field('positive_number', 's'),
    'time.max_sample_gap': _field('positive_number', 's'),
    'time.tolerance': _field('nonnegative_number', 's'),
    'time.restart_from_initial': _field('boolean'),
    'time.export_every_step': _field('boolean'),
    'time.advance_physics': _field('boolean'),
    'witness.axis': _field('enum', values=['x','y','z']),
    'witness.sign': _field('sign'),
    'witness.minimum': _field('number', 'm'),
    'witness.maximum': _field('number', 'm'),
    'witness.center': _field('enum', values=['bbox_center','center_of_mass','specified_point']),
    'witness.reduction': _field('enum', values=['max_excursion','net_displacement']),
    'witness.inclusive': _field('boolean'),
    'production.from_zero': _field('boolean', domain='production'),
    'production.forbidden_inputs': _field('enum_set', domain='production', values=['external_mesh','historical_mesh','arcsim_pattern','successful_config','baked_animation']),
    'workflow.max_agent_calls': _field('positive_integer', domain='workflow'),
    'workflow.max_repair_attempts': _field('nonnegative_integer', domain='workflow'),
    'workflow.max_solver_executions': _field('positive_integer', domain='workflow'),
    'workflow.max_agent_seconds': _field('positive_number', 's', 'workflow'),
    'workflow.max_solver_seconds': _field('positive_number', 's', 'workflow'),
    'workflow.draft_only': _field('boolean', domain='workflow'),
    'workflow.independent_review_required': _field('boolean', domain='workflow'),
    'workflow.no_added_criteria': _field('enum_set', domain='workflow', values=['contact_event','equilibrium_time','visual_target']),
}
for _name in ('waist_radius','hem_radius','length','body_width','body_length','body_depth','sleeve_length',
              'sleeve_width','neck_width','neck_drop','hood_width','hood_height','hood_depth'):
    FIELDS['garment.'+_name] = _field('positive_number', 'm')

UNIT_ALIASES = {'米':'m','meter':'m','meters':'m','厘米':'cm','毫米':'mm','秒':'s','seconds':'s',
                '毫秒':'ms','千克':'kg','帕':'Pa','kg/m^3':'kg/m3','m/s^2':'m/s2',
                'degrees':'deg','度':'deg','dimensionless':'1','cells':'1','vertices':'1','triangles':'1'}
UNIT_SCALE = {'m':('m','1'),'cm':('m','0.01'),'mm':('m','0.001'),
              's':('s','1'),'ms':('s','0.001'),'Pa':('Pa','1'),'kPa':('Pa','1000'),
              'kg/m3':('kg/m3','1'),'m/s':('m/s','1'),'cm/s':('m/s','0.01'),
              'm/s2':('m/s2','1'),'cm/s2':('m/s2','0.01'),'kg':('kg','1'),
              'deg':('deg','1'),'1':('1','1'),'parameter_unit':('parameter_unit','1')}
INVESTIGATIONS = {'native_material_mapping','native_algorithm_settings','native_effective_observation',
                  'native_format_mapping','native_constraint_mapping','native_motion_mapping'}
CHOICES = {'triangle_diagonals','file_encoding','mesh_tessellation','object_identifiers'}
CONTEXTS = {'purpose','provenance','coordinate_convention','explanatory_limit'}


def contract(request):
    from .intent_authoring import source_units
    return {'schema_version':'intent-extraction-contract-v2','request':copy.deepcopy(request),
        'request_digest':digest(request),'response_schema_version':'intent-extraction-v2',
        'response_fields':['schema_version','request_digest','facts','context','choices','investigations','gaps'],
        'fact_columns':COLUMNS,'field_catalog':FIELDS,'source_units':source_units(request['original_text']),
        'vocabulary_revision':'20261104-length-valued-ipc-offset',
        'other_rows':{
            'context':'[kind, source_unit_ids] with kind one of '+','.join(sorted(CONTEXTS)),
            'choices':'[topic, source_unit_ids] from '+','.join(sorted(CHOICES))+'; only unconstrained generic production choices, no physical defaults',
            'investigations':'[topic, subject, source_unit_ids] from '+','.join(sorted(INVESTIGATIONS))+'; downstream obligation, not a missing scene dimension',
            'gaps':'[code, subject, field_or_expression, source_unit_ids, reason]; codes missing_scene_condition, source_conflict, unsupported_expression'},
        'instructions':[
            'Return only the seven required fields. facts is an array of rows in fact_columns order, NOT a list of objects. Other sections also use the exact row layouts.',
            'Use the registered field names/types/units; do not invent field aliases. A scalar material quantity has frame=none. World/local geometry vectors use frame=world/local. Unit 1 means a dimensionless or categorical declaration, not missing data.',
            'Combine identical conditions across applicable phases in one row. phases is a distinct subset of loaded/probe/formal. Production/workflow conditions have phases=[]; scene/native conditions need their actual observation phases. Do not expand a continuing rule into three repeated rows.',
            'Use stable explicit object/role names in the text as subjects. If unnamed, use entity_<first_source_unit_number>_<ordinal_in_unit>. Global time, budget and policy facts use subject=scene. Do not treat scene as a physical object.',
            'object.count belongs to a named physical role. Do not duplicate a closed named-role count as a second scene object. A genuinely separate total across roles must remain explicit and may need a new consumer; never discard a conflicting total.',
            'Read global time and restart/export scope carefully, including the loaded stage at a single instant. Zero duration alone neither supplies a missing flag nor removes a globally stated policy. Do not silently exclude a phase from an unqualified source condition.',
            'Nominal values and measurement tolerances are separate facts. Never demand a numerical tolerance for an exact categorical condition or for the declaration itself. Do not infer an omitted acceptance threshold.',
            'Mixed quantities such as finite positions/velocities/masses/forces are one dimensionless field-name set, not a single dimensional physical value. Rotation axis, angle and translation are separate facts.',
            'Use geometry.plane for the world plane and production.local_plane for the producer rest plane. Grid row_axis/column_axis refer to the local producer numbering, not rotated world axes. Never merge local and world directions.',
            'Every source unit must be cited by facts or one of the other sections. Context retains its full original text; do not hide physical or workflow conditions under explanatory context.',
            'Native solver, constitutive/parameter mapping and observation investigations belong in investigations. Their absence at the first module is not a user scene-input gap. An investigation is not evidence that the mapping is implemented.',
            'Unspecified diagonal choices/encoding are generic production choices. Missing dimensions, resolution meaning, object mode, fixed region, loading/time or specified physical values cannot be reclassified as choices.',
            'mandatory and override_allowed must follow the text, not model preference. Preserve source conflicts and genuine gaps explicitly. No scientific approval, native PASS, mesh arrays, executable code or historical accepted answers.']}


def _sources(ids, units):
    if not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)) or not set(ids).issubset(units):
        raise ValueError('distinct actual original source-unit IDs required')
    return sorted(ids, key=lambda k:units[k]['span'][0])


def _numeric(value, factor):
    if isinstance(value,list):return [_numeric(v,factor) for v in value]
    number(value)
    converted=Decimal(str(value))*Decimal(factor)
    result=int(converted) if converted==converted.to_integral_value() else float(converted)
    number(result)
    return result


def canonical_value(field, value, unit):
    card=FIELDS[field];kind=card['type'];unit=UNIT_ALIASES.get(unit,unit)
    if unit not in UNIT_SCALE or UNIT_SCALE[unit][0]!=card['unit']:
        raise ValueError('incompatible unit for '+field)
    if kind in ('enum','boolean','enum_set','axis_set','string_set','string_set_ordered','integer_set','integer_set_ordered'):
        if unit!='1':raise ValueError('categorical facts require unit 1')
        if kind=='enum':good=value in card['values'] and isinstance(value,str)
        elif kind=='boolean':good=type(value) is bool
        else:
            good=isinstance(value,list) and bool(value) and len(value)<=4096
            if good:
                if kind in ('integer_set','integer_set_ordered'):good=all(type(v) is int and v>=0 for v in value)
                else:good=all(isinstance(v,str) and 0<len(v)<=128 for v in value)
            if good and kind=='enum_set':good=set(value).issubset(card['values'])
            if good and kind=='axis_set':good=set(value).issubset(('x','y','z'))
            if good and field=='transform.order':good=set(value).issubset(('rotate','translate','scale'))
            if good:good=len(value)==len(set(value))
        if not good:raise ValueError('invalid categorical value for '+field)
        return (sorted(value) if kind.endswith('_set') else copy.deepcopy(value)), unit
    numeric=kind in ('number','positive_number','nonnegative_number','positive_integer','nonnegative_integer','sign')
    if numeric:
        number(value)
        if kind.endswith('integer') and type(value) is not int:raise ValueError('integer required for '+field)
        if kind.startswith('positive') and value<=0 or kind.startswith('nonnegative') and value<0:
            raise ValueError('value outside field domain: '+field)
        if kind=='sign' and value not in (-1,1):raise ValueError('axis sign must be -1 or +1')
    else:
        if not isinstance(value,list):raise ValueError('vector/list required for '+field)
        n={'vector3':3,'pair':2,'integer_pair':2}.get(kind)
        if n is not None and len(value)!=n:raise ValueError('wrong vector dimension for '+field)
        if kind=='lengths' and (len(value) not in (2,3) or any(number(v)<=0 for v in value)):
            raise ValueError('two/three positive lengths required')
        if kind=='integer_pair' and any(type(v) is not int or not 1<=v<=4096 for v in value):
            raise ValueError('bounded positive cell counts required')
        if kind=='points' and (not value or len(value)>4096 or any(not isinstance(v,list) or len(v)!=3 for v in value)):
            raise ValueError('bounded list of 3D points required')
    return _numeric(value,UNIT_SCALE[unit][1]),card['unit']


def fact_key(fact, phase=None):
    return (fact['subject'],fact['field'],phase)


def normalize(request, response):
    from .intent_authoring import source_units
    validate_data(response)
    exact_fields(response, {'schema_version','request_digest','facts','context','choices','investigations','gaps'})
    if response['schema_version']!='intent-extraction-v2' or response['request_digest']!=digest(request):
        raise ValueError('v2 extraction request identity mismatch')
    units={u['unit_id']:u for u in source_units(request['original_text'])}
    seen=set();facts=[];atoms={};issues=[]
    if not isinstance(response['facts'],list) or not 1<=len(response['facts'])<=256:
        raise ValueError('bounded nonempty fact rows required')
    for i,row in enumerate(response['facts']):
        if not isinstance(row,list) or len(row)!=len(COLUMNS):raise ValueError('fact row must match fixed columns')
        f=dict(zip(COLUMNS,copy.deepcopy(row)));field=f['field']
        if field not in FIELDS:raise ValueError('unregistered semantic field: '+str(field))
        if not isinstance(f['subject'],str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',f['subject']):
            raise ValueError('bounded stable semantic subject required')
        f['value'],f['unit']=canonical_value(field,f['value'],f['unit'])
        if f['frame'] not in ('world','local','none'):raise ValueError('explicit world/local/none frame required')
        oriented={'geometry.center','geometry.bounds_min','geometry.bounds_max','geometry.plane',
                  'geometry.row_axis','geometry.column_axis','boundary.positions','boundary.fixed_axes',
                  'motion.initial_velocity','physics.gravity','transform.rotation_axis','transform.translation',
                  'production.local_plane','witness.axis'}
        # Coordinate labels on scalar/categorical quantities do not rotate them.
        # Directions and coordinates deliberately retain their explicit frames.
        if field not in oriented:f['frame']='none'
        if (not isinstance(f['phases'],list) or len(f['phases'])!=len(set(f['phases'])) or not set(f['phases']).issubset(PHASES)):
            raise ValueError('distinct registered phase set required')
        f['phases']=sorted(f['phases'],key=PHASES.index)
        domain=FIELDS[field]['domain']
        if domain in ('workflow','production'):
            if f['phases']:raise ValueError('workflow/production declaration is not a runtime phase')
        elif not f['phases']:
            issues.append({'code':'missing_fact_phase','row':i,'field':field,'subject':f['subject']})
        if type(f['mandatory']) is not bool or type(f['override_allowed']) is not bool:
            raise ValueError('typed mandatory/override flags required')
        f['source_units']=_sources(f['source_units'],units);seen.update(f['source_units'])
        f['domain']=domain
        for phase in f['phases'] or [None]:
            key=fact_key(f,phase)
            claim={k:f[k] for k in ('value','unit','frame','mandatory','override_allowed')}
            if key in atoms and atoms[key]!=claim:issues.append({'code':'conflicting_facts','subject':f['subject'],'field':field,'phase':phase})
            atoms[key]=claim
        facts.append(f)
    retained={}
    for section,n in (('context',2),('choices',2),('investigations',3),('gaps',5)):
        rows=response[section]
        if not isinstance(rows,list) or len(rows)>256:raise ValueError('bounded auxiliary declarations required')
        retained[section]=[]
        for row in rows:
            if not isinstance(row,list) or len(row)!=n:raise ValueError('invalid '+section+' row layout')
            ids=row[1] if section in ('context','choices') else row[2] if section=='investigations' else row[3]
            ids=_sources(ids,units);seen.update(ids)
            if section=='context' and row[0] not in CONTEXTS:raise ValueError('unknown context classification')
            if section=='choices' and row[0] not in CHOICES:raise ValueError('physical conditions are not unconstrained production choices')
            if section=='investigations' and (row[0] not in INVESTIGATIONS or not isinstance(row[1],str) or not row[1]):
                raise ValueError('registered downstream investigation required')
            if section=='gaps':
                if (row[0] not in ('missing_scene_condition','source_conflict','unsupported_expression') or
                    any(not isinstance(row[k],str) or not row[k] for k in (1,2,4))):raise ValueError('explicit typed source gap required')
                issues.append({'code':row[0],'subject':row[1],'field':row[2],'source_units':ids,'reason':row[4]})
            retained[section].append(copy.deepcopy(row))
    issues.extend({'code':'original_text_unit_omitted','unit_id':k} for k in sorted(set(units)-seen))
    # Same fact stated for separate phases is equivalent to a single phase set.
    grouped={}
    for f in facts:
        key=digest({k:f[k] for k in f if k not in ('phases','source_units')})
        if key not in grouped:grouped[key]=copy.deepcopy(f)
        else:
            grouped[key]['phases']=sorted(set(grouped[key]['phases']+f['phases']),key=PHASES.index)
            grouped[key]['source_units']=_sources(sorted(set(grouped[key]['source_units']+f['source_units'])),units)
    facts=sorted(grouped.values(),key=lambda f:(f['subject'],f['field'],f['phases']))
    for f in facts:f['fact_id']='fact_'+digest({k:v for k,v in f.items() if k!='source_units'})[:20]
    issues.extend(completeness(facts))
    return dict(retained,schema_version='canonical-intent-v2',request_digest=digest(request),facts=facts,issues=issues,
                original_coverage=sorted(seen),approval=False)


def completeness(facts):
    """Minimum structural obligations; not a claim of semantic NLP coverage."""
    issues=[];by_subject={}
    for f in facts:by_subject.setdefault(f['subject'],{}).setdefault(f['field'],[]).append(f)
    for subject,fields in by_subject.items():
        for phase in PHASES:
            start=[f['value'] for f in fields.get('time.start',[]) if phase in f['phases']]
            end=[f['value'] for f in fields.get('time.end',[]) if phase in f['phases']]
            if start and end and start[0]>end[0]:issues.append({'code':'source_conflict','subject':subject,'field':'time.end','phase':phase})
        if subject=='scene':continue
        required={'object.count','object.kind','object.representation','object.mode'}
        shape=fields.get('geometry.shape',[{}])[0].get('value')
        if shape=='rectangle':required.update(('geometry.size','geometry.grid_cells','geometry.center'))
        if shape=='sphere':required.update(('geometry.radius','geometry.center'))
        if shape in ('skirt','tshirt','hoodie'):
            dimensions=({'waist_radius','hem_radius','length'} if shape=='skirt' else
                {'body_width','body_length','body_depth','sleeve_length','sleeve_width','neck_width','neck_drop'})
            if shape=='hoodie':dimensions.update(('hood_width','hood_height','hood_depth'))
            required.update('garment.'+k for k in dimensions)
            required.add('geometry.edge_spacing')
        for name in sorted(required-set(fields)):
            issues.append({'code':'missing_scene_condition','subject':subject,'field':name})
        if 'geometry.grid_cells' in fields:
            nu,nv=fields['geometry.grid_cells'][0]['value']
            for name,expected in (('geometry.vertex_count',(nu+1)*(nv+1)),('geometry.triangle_count',2*nu*nv),
                                  ('geometry.row_width',nu+1)):
                if name in fields and any(f['value']!=expected for f in fields[name]):
                    issues.append({'code':'source_conflict','subject':subject,'field':name,'reason':'declared grid/count identity contradicts cell resolution'})
    if not any(k!='scene' for k in by_subject):issues.append({'code':'no_scene_objects'})
    return issues


def atoms(reading):
    result={}
    for f in reading['facts']:
        for phase in f['phases'] or [None]:
            key=fact_key(f,phase)
            result[key]={k:f[k] for k in ('value','unit','frame','mandatory','override_allowed')}
    return result


def compare(first, second):
    a,b=atoms(first),atoms(second);differences=[]
    for key in sorted(set(a)|set(b),key=str):
        if a.get(key)!=b.get(key):
            differences.append({'key':list(key),'first':a.get(key),'blind':b.get(key),
                'code':'value_or_obligation_disagreement' if key in a and key in b else 'condition_present_in_one_reading'})
    # Nonphysical source explanations can differ without changing the scene;
    # explicit production choices and downstream obligations cannot disappear.
    for section in ('choices','investigations'):
        def signatures(r):return sorted({tuple(row[:-1]) for row in r[section]})
        if signatures(first)!=signatures(second):differences.append({'code':'obligation_classification_disagreement','section':section,
            'first':first[section],'blind':second[section]})
    return differences


def reconciliation_contract(request, first, second):
    """Send only contested facts plus full original text, never two transcripts."""
    from .intent_authoring import source_units
    diff=compare(first,second)
    units={u['unit_id']:u for u in source_units(request['original_text'])}
    relevant={}
    for item in diff:
        if 'key' in item:
            for read in (first,second):
                for f in read['facts']:
                    if list(fact_key(f,item['key'][2]))==item['key'] and (item['key'][2] in f['phases'] or item['key'][2] is None):
                        relevant.update((s,units[s]) for s in f['source_units'])
    return {'schema_version':'intent-reconciliation-contract-v2','request':request,'request_digest':digest(request),
        'response_schema_version':'intent-reconciliation-v2.1','response_fields':['schema_version','request_digest','replacements','rejections','auxiliary','unresolved'],
        'differences':diff,'issues':first['issues']+second['issues'],
        'field_catalog':FIELDS,'fact_columns':COLUMNS,'other_rows':contract(request)['other_rows'],
        'rejection_rows':'[subject, field, source_unit_ids, reason]; only contested pairs absent from one reader, or with no agreed phase claim. Explain why the original text does not support this extra fact. Never delete an agreed physical obligation.',
        'instructions':[
            'Return replacements as complete fact rows for CONTESTED (subject,field) pairs only. Retain all required phases for each replaced pair. Rows may cite any actual source unit in the original text.',
            'For an agreed pair named by an issue, replacement is also permitted. Unmentioned agreed facts are retained by the owner and cannot be overwritten.',
            'Every contested pair needs a replacement OR an explicit rejection. A wrong subject can be corrected by rejecting that subject/field and replacing the correct one. Do not invent a duplicate fact merely to retain a reader mistake. Agreed phase claims within a contested pair must be preserved.',
            'auxiliary has exactly context/choices/investigations/gaps; each is a full replacement of that small section using extraction-v2 row layouts, never model approval.',
            'unresolved is a list of specific reason strings. Do not conceal real source conflicts. Resolving a reader disagreement is NOT independent scientific confirmation.',
            'Do not emit a full repeated reading, recipe or scene package. Original claims and source evidence will be retained.'],
        'relevant_source_units':list(relevant.values()),'source_units':source_units(request['original_text']),
        'auxiliary_readings':[{k:r[k] for k in ('context','choices','investigations','gaps')} for r in (first,second)]}


def reconcile(request, first, second, response):
    version=response.get('schema_version')
    fields={'schema_version','request_digest','replacements','auxiliary','unresolved'}
    exact_fields(response,fields|({'rejections'} if version=='intent-reconciliation-v2.1' else set()))
    if version not in ('intent-reconciliation-v2','intent-reconciliation-v2.1') or response['request_digest']!=digest(request):
        raise ValueError('reconciliation identity mismatch')
    allowed={(d['key'][0],d['key'][1]) for d in compare(first,second) if 'key' in d}
    allowed.update((i['subject'],i['field']) for i in first['issues']+second['issues'] if 'subject' in i and 'field' in i)
    rows=response['replacements']
    if not isinstance(rows,list) or any(not isinstance(r,list) or len(r)!=len(COLUMNS) or (r[0],r[1]) not in allowed for r in rows):
        raise ValueError('reread tried to overwrite an uncontested condition')
    supplied={(r[0],r[1]) for r in rows}
    changed_pairs={(d['key'][0],d['key'][1]) for d in compare(first,second) if 'key' in d}
    a,b=atoms(first),atoms(second)
    agreed={key:claim for key,claim in a.items() if key in b and b[key]==claim}
    from .intent_authoring import source_units
    units={u['unit_id']:u for u in source_units(request['original_text'])}
    rejected=set();rejections=response.get('rejections',[])
    if not isinstance(rejections,list) or len(rejections)>256:raise ValueError('bounded explicit rejection rows required')
    for row in rejections:
        if not isinstance(row,list) or len(row)!=4:raise ValueError('invalid rejection row')
        subject,field,ids,reason=row;pair=(subject,field)
        if pair not in changed_pairs or pair in rejected or pair in supplied:
            raise ValueError('only a distinct contested, unreplaced pair can be rejected')
        if any(key[:2]==pair for key in agreed):raise ValueError('cannot reject an agreed phase obligation')
        _sources(ids,units)
        if not isinstance(reason,str) or not reason.strip() or len(reason)>2048:raise ValueError('rejection needs a bounded original-text reason')
        rejected.add(pair)
    missing=sorted(changed_pairs-(supplied|rejected))
    if missing:
        error=ValueError('contested conditions cannot silently disappear: '+str(missing))
        error.missing_pairs=missing
        raise error
    exact_fields(response['auxiliary'],{'context','choices','investigations','gaps'})
    for section in ('choices','investigations'):
        agreed_auxiliary={tuple(r[:-1]) for r in first[section]} & {tuple(r[:-1]) for r in second[section]}
        offered={tuple(r[:-1]) for r in response['auxiliary'][section]}
        if not agreed_auxiliary.issubset(offered):raise ValueError('reread cannot remove an agreed implementation obligation')
    retained=[[f[k] for k in COLUMNS] for f in first['facts'] if (f['subject'],f['field']) not in supplied|rejected]
    combined=dict(response['auxiliary'],schema_version='intent-extraction-v2',request_digest=digest(request),facts=retained+rows)
    result=normalize(request,combined)
    after=atoms(result)
    issue_pairs={(i['subject'],i['field']) for i in first['issues']+second['issues'] if 'subject' in i and 'field' in i}
    if any(after.get(key)!=claim for key,claim in agreed.items() if key[:2] not in issue_pairs):
        raise ValueError('reread changed an agreed phase obligation within a contested pair')
    if not isinstance(response['unresolved'],list) or any(not isinstance(v,str) or not v for v in response['unresolved']):
        raise ValueError('explicit bounded unresolved reasons required')
    result['issues'] += [{'code':'reconciliation_unresolved','reason':v} for v in response['unresolved']]
    result['reconciliation']={'first_digest':digest(first),'blind_digest':digest(second),
        'response_digest':digest(response),'independent_agreement':False,'owner_review_required':True,
        'explicit_rejections':copy.deepcopy(rejections),
        'removed_reader_gaps':[copy.deepcopy(row) for reading in (first,second) for row in reading['gaps'] if row not in result['gaps']]}
    return result
