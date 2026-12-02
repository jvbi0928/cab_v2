"""Explicit source scopes and evidence-bound lowering, independent of a solver.

V3 keeps the full source IR. Only registered equivalences may lower to the
existing V2 check compiler. No arbitrary-text entailment or approval is claimed.
"""
import copy
import json

from . import intent_ir as legacy
from .contracts.scene_package import digest
from .contracts.strict_io import exact_fields, validate_data

COLUMNS = legacy.COLUMNS + ['scope', 'origin']
SCOPES = ('production', 'workflow', 'initial', 'throughout', 'stage', 'window')
GLOBAL_OBJECT_FIELDS = set(k for k in legacy.FIELDS if k.startswith(('material.', 'native.')))
GLOBAL_OBJECT_FIELDS.update(('physics.gravity', 'motion.initial_velocity', 'collision.enabled',
    'collision.scope', 'collision.friction', 'evidence.runtime_effective', 'evidence.finite_fields'))
GLOBAL_POLICIES = {'production.from_zero', 'production.forbidden_inputs', 'evidence.complete_sampling'}
INITIAL_GEOMETRY = {k for k in legacy.FIELDS if k.startswith(('geometry.', 'garment.'))}
LOCAL_GRID = {'geometry.center', 'geometry.row_axis', 'geometry.column_axis', 'geometry.row_width'}
AUXILIARY = ('context', 'choices', 'investigations', 'gaps')


def required_scope(field):
    if field=='motion.initial_velocity':return 'initial'
    if field.startswith('time.') or field in ('evidence.runtime_effective','evidence.complete_sampling'):return 'stage'
    if field.startswith('witness.') or field=='boundary.drift_tolerance':return 'window'
    if field=='evidence.finite_fields' or field.startswith(('material.','native.','collision.')) or field=='physics.gravity':return 'throughout'
    return None


def key(f):
    return (f['subject'], f['field'], f['frame'])


def allowed_scopes(field):
    domain=legacy.FIELDS[field]['domain']
    if domain in ('workflow','production'):
        return [domain]
    fixed=required_scope(field)
    if fixed is not None:
        return [fixed]
    scopes=['throughout','stage','window']
    if field in INITIAL_GEOMETRY:
        scopes.insert(0,'initial')
    if field in LOCAL_GRID:
        scopes.insert(0,'production')
    return scopes


def row_protocol_issues(request, rows):
    """Report the complete row error set, not one failure per paid model call."""
    errors={}
    def add(index,code,reason):
        group=errors.setdefault((code,reason),dict(code=code,reason=reason,rows=[]))
        group['rows'].append(index)
    for index,row in enumerate(rows):
        if not isinstance(row,list) or len(row)!=len(COLUMNS):
            add(index,'row_layout','v3 fact row must include scope and origin'); continue
        subject,field,value,unit,frame,phases,mandatory,override,sources,scope,origin=row
        valid_field=isinstance(field,str) and field in legacy.FIELDS
        before=sum(len(e['rows']) for e in errors.values())
        if not valid_field:
            add(index,'field','unregistered semantic field: '+str(field))
        if frame not in ('world','local','none'):
            add(index,'frame','frame is exactly the string world, local or none; null is invalid')
        valid_phases=(isinstance(phases,list) and all(isinstance(p,str) and p in legacy.PHASES for p in phases)
                      and len(phases)==len(set(phases)))
        if not valid_phases:
            add(index,'phases','phases is a distinct list drawn from loaded, probe, formal')
        if scope not in SCOPES or valid_field and scope not in allowed_scopes(field):
            add(index,'scope','unsupported scope for '+str(field)+'; allowed '+str(allowed_scopes(field) if valid_field else []))
        if valid_phases and ((scope in ('production','workflow') and phases) or
                             (scope not in ('production','workflow') and not phases)):
            add(index,'scope_phases','production/workflow require phases=[]; runtime scopes require explicit phases')
        if origin not in ('explicit','derived_grid_spacing'):
            add(index,'origin','origin is exactly explicit or derived_grid_spacing')
        elif origin=='derived_grid_spacing' and (field!='geometry.edge_spacing' or scope!='initial' or frame!='none'):
            add(index,'derived_scope','derived grid spacing is only an initial scalar pitch, never a trajectory constraint')
        if sum(len(e['rows']) for e in errors.values())!=before:
            continue
        # Value/unit/source validation can also fail independently across rows.
        single=copy.deepcopy(row[:len(legacy.COLUMNS)])
        if scope=='production' and legacy.FIELDS[field]['domain']=='scene':single[5]=['loaded']
        raw=dict(schema_version='intent-extraction-v2',request_digest=digest(request),facts=[single],
                 **{k:[] for k in AUXILIARY})
        try:
            legacy.normalize(request,raw)
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            add(index,'value_unit_source',str(exc))
    return sorted(errors.values(),key=lambda e:(e['rows'][0],e['code']))


def contract(request):
    result = legacy.contract(request)
    result.update(schema_version='intent-extraction-contract-v3', response_schema_version='intent-extraction-v3',
        fact_columns=COLUMNS, vocabulary_revision='explicit-scopes-20261105-v3',
        scope_values=list(SCOPES), origin_values=['explicit', 'derived_grid_spacing'],
        phase_values=list(legacy.PHASES),frame_values=['world','local','none'])
    result['field_catalog']={k:dict(v,required_scope=required_scope(k),allowed_scopes=allowed_scopes(k)) for k,v in legacy.FIELDS.items()}
    result['instructions'] = [
        'Return the seven named fields; facts are rows in fact_columns order. No scene package, recipe, approval or native configuration.',
        'All enum values are exact strings: frame is world/local/none (not JSON null); phases is a distinct subset of loaded/probe/formal (not load/smoke/full). Every field has allowed_scopes in the catalogue; do not use an unregistered field/scope combination.',
        'Every row explicitly states scope and origin. explicit means directly stated, not an inferred extra condition. derived_grid_spacing is ONLY a rectangular cell pitch derived from size/cell counts, not a constraint on deformed triangle edges. Do not infer other facts or missing thresholds.',
        'scope=production: registered manufacturing declarations, phases=[]; only use fields that explicitly permit this scope. Rest shape/size/cell counts belong in initial geometry facts at the supported simulation initialization, not duplicate production-scoped shape/size/count rows. Local center, row/column axes and row width have a separate registered production scope. scope=workflow: workflow policy, phases=[]. scope=initial: only the initial instant of EACH listed simulation phase, not the entire trajectory. scope=throughout: every observation in the listed phases. scope=stage: stage configuration/evidence policy. scope=window: a metric over the declared time window.',
        'A statement about an initial square, plane, center or bounds is initial, not throughout, even when every phase restarts. Include the relevant phases explicitly. Never require the cloth to remain an undeformed square during motion.',
        'Local manufacturing center and placed world center are DISTINCT facts with their own frames and scopes. Keep both if stated. Local grid row/column axes and row width are production facts, not moving-world directions.',
        'Keep geometry.plane for world geometry and production.local_plane for the local rest plane. A direction/position retains its coordinate frame; scalar quantities use none.',
        'Use subject=scene for globally stated policies/time/budgets and explicit physical role names for object conditions. The host can expand a global physical condition to ALL declared roles; never apply a condition on one role to other roles.',
        'Units, values, mandatory and override_allowed follow the original source, not preference. Initial velocity is initial; time windows and restart/export flags are stage policies. Material/gravity/collision settings must cover all phases explicitly required by the text.',
        'Source IDs cite the original sentence units. Cite every unit in facts/context/choices/investigations/gaps, but a citation is not proof that the interpretation is true. Do not hide requirements under context.',
        'Use the registered field catalogue and auxiliary layouts. Native mapping/observation investigations belong in investigations, not invented missing-user-information gaps. No historical answers or fabricated tolerances.']
    return result


def _id(f):
    return 'fact_' + digest({k:v for k,v in f.items() if k not in ('fact_id', 'source_units')})[:20]


def normalize(request, response):
    from .intent_authoring import source_units
    validate_data(response)
    exact_fields(response, {'schema_version','request_digest','facts'} | set(AUXILIARY))
    if response['schema_version'] != 'intent-extraction-v3' or response['request_digest'] != digest(request):
        raise ValueError('v3 extraction identity mismatch')
    if not isinstance(response['facts'], list) or not 1 <= len(response['facts']) <= 256:
        raise ValueError('bounded nonempty fact rows required')
    errors=row_protocol_issues(request,response['facts'])
    if errors:
        error=ValueError('fact row protocol errors: '+json.dumps(errors,ensure_ascii=False,sort_keys=True))
        error.field_errors=errors
        raise error
    units = {u['unit_id']:u for u in source_units(request['original_text'])}
    facts = []
    for row in response['facts']:
        if not isinstance(row, list) or len(row) != len(COLUMNS):
            raise ValueError('v3 fact row must include scope and origin')
        f = dict(zip(COLUMNS, copy.deepcopy(row)))
        if f['scope'] not in SCOPES or f['origin'] not in ('explicit','derived_grid_spacing'):
            raise ValueError('unknown scope/origin')
        required=required_scope(f['field'])
        if required is not None and f['scope']!=required:
            raise ValueError('registered quantity requires scope '+required+': '+f['field'])
        if f['origin'] == 'derived_grid_spacing' and (
                f['field'] != 'geometry.edge_spacing' or f['scope'] != 'initial' or f['frame'] != 'none'):
            raise ValueError('derived grid spacing is only an initial scalar pitch, never a trajectory constraint')
        domain = legacy.FIELDS.get(f['field'], {}).get('domain')
        if domain is None:
            raise ValueError('unregistered semantic field: '+str(f['field']))
        if f['scope'] in ('production','workflow'):
            if f['phases']:
                raise ValueError('production/workflow scope has no runtime phase')
            if f['scope'] == 'workflow' and domain != 'workflow':
                raise ValueError('physical conditions cannot hide in workflow scope')
            if f['scope'] == 'production' and not (domain == 'production' or f['field'] in LOCAL_GRID):
                raise ValueError('unregistered production-scoped quantity')
        elif domain in ('workflow','production') or not f['phases']:
            raise ValueError('runtime scope requires phases; policies retain their domain')
        # Reuse value/unit/type/source validation, not its old phase/frame key.
        raw = {k:[] for k in AUXILIARY}
        single = [f[k] for k in legacy.COLUMNS]
        if f['scope'] == 'production' and domain == 'scene':
            single[5] = ['loaded']
        raw.update(schema_version='intent-extraction-v2', request_digest=digest(request), facts=[single])
        checked = legacy.normalize(request, raw)['facts'][0]
        f.update({k:checked[k] for k in ('value','unit','frame','source_units')})
        f['phases'] = sorted(f['phases'], key=legacy.PHASES.index)
        f['domain'] = domain
        facts.append(f)
    # Validate complete auxiliary records and original coverage using old typing.
    raw = {k:copy.deepcopy(response[k]) for k in AUXILIARY}
    raw.update(schema_version='intent-extraction-v2', request_digest=digest(request), facts=[
        [f[k] if k != 'phases' else (['loaded'] if not f['phases'] and f['domain']=='scene' else f['phases'])
         for k in legacy.COLUMNS] for f in facts])
    old = legacy.normalize(request, raw)
    issues = [i for i in old['issues'] if i['code'] not in ('conflicting_facts','missing_fact_phase')]
    roles = sorted({f['subject'] for f in facts if f['field']=='object.count' and f['subject']!='scene'})
    proofs = []
    expanded = []
    for f in facts:
        targets = roles if f['subject']=='scene' and f['field'] in GLOBAL_OBJECT_FIELDS else [f['subject']]
        if not targets:
            issues.append(dict(code='global_scope_without_roles', subject='scene', field=f['field']))
        for subject in targets:
            item = copy.deepcopy(f); item['subject'] = subject
            expanded.append(item)
        if targets != [f['subject']]:
            proofs.append(dict(rule='global_over_declared_roles_v1', original=f, roles=targets))
    facts = expanded
    # Promote a policy only if EVERY declared role has the identical obligation.
    # This is not a one-object special case and cannot erase a differing policy.
    for field in GLOBAL_POLICIES:
        candidates = [f for f in facts if f['field']==field and f['subject']!='scene']
        by_signature = {}
        for f in candidates:
            sig = digest({k:v for k,v in f.items() if k not in ('subject','source_units')})
            by_signature.setdefault(sig, []).append(f)
        for group in by_signature.values():
            if roles and set(f['subject'] for f in group)==set(roles):
                promoted = copy.deepcopy(group[0]); promoted['subject'] = 'scene'
                promoted['source_units'] = legacy._sources(sorted({s for f in group for s in f['source_units']}), units)
                facts = [f for f in facts if f not in group] + [promoted]
                proofs.append(dict(rule='all_declared_roles_policy_v1', originals=group, roles=roles))
    grouped = {}
    for f in facts:
        sig = digest({k:v for k,v in f.items() if k not in ('phases','source_units')})
        if sig not in grouped:
            grouped[sig] = f
        else:
            g = grouped[sig]
            g['phases'] = sorted(set(g['phases']+f['phases']), key=legacy.PHASES.index)
            g['source_units'] = legacy._sources(sorted(set(g['source_units']+f['source_units'])), units)
    facts = sorted(grouped.values(), key=lambda f:(key(f),f['scope'],f['phases'],digest(f['value'])))
    seen = {}
    for f in facts:
        f['fact_id'] = _id(f)
        for phase in f['phases'] or [None]:
            atom = key(f)+(f['scope'],phase)
            claim = {k:f[k] for k in ('value','unit','mandatory','override_allowed')}
            if atom in seen and seen[atom] != claim:
                issues.append(dict(code='conflicting_facts', subject=f['subject'], field=f['field'], frame=f['frame'], scope=f['scope'], phase=phase))
            seen[atom] = claim
    return dict({k:copy.deepcopy(old[k]) for k in AUXILIARY}, schema_version='canonical-intent-v3',
        request_digest=digest(request), facts=facts, issues=issues, original_coverage=old['original_coverage'],
        normalization_proofs=proofs, approval=False)


def raw_reading(request, intent):
    return dict({k:copy.deepcopy(intent[k]) for k in AUXILIARY}, schema_version='intent-extraction-v3',
        request_digest=digest(request), facts=[[f[k] for k in COLUMNS] for f in intent['facts']])


def _one(facts, subject, field, phase=None):
    found = [f for f in facts if f['subject']==subject and f['field']==field and
             (phase is None or phase in f['phases'])]
    if len(found)!=1 or not found[0]['mandatory'] or found[0]['override_allowed']:
        raise ValueError('one mandatory source fact required: '+subject+'/'+field)
    return found[0]


def lower(request, intent):
    """Produce replayable V2 facts plus the full V3 input and proof obligations.

    Runtime initial geometry is NOT checked over the full trajectory. A full
    loaded reference plus complete-state restart verification carries it to
    each requested initial instant. Missing restart evidence is never guessed.
    """
    if intent.get('schema_version')!='canonical-intent-v3' or intent['request_digest']!=digest(request) or intent['approval'] is not False:
        raise ValueError('wrong scoped intent identity')
    if intent['issues']:
        raise ValueError('unresolved scoped intent')
    facts = intent['facts']; rows=[]; proofs=[]
    for f in facts:
        row = [copy.deepcopy(f[k]) for k in legacy.COLUMNS]
        field=f['field']; subject=f['subject']; scope=f['scope']
        if scope=='production' and field in LOCAL_GRID:
            if field=='geometry.center':
                if f['frame']!='local' or f['value']!=[0,0,0]:
                    raise ValueError('registered rectangular producer requires origin-centered local geometry')
                shape=_one(facts,subject,'geometry.shape')
                if shape['value']!='rectangle':
                    raise ValueError('local-origin producer proof is registered for rectangles only')
                proofs.append(dict(rule='rectangular_local_origin_v1', fact_id=f['fact_id'], subject=subject))
                continue
            row[5]=['loaded']
            proofs.append(dict(rule='local_grid_numbering_v1', fact_id=f['fact_id'], subject=subject))
        elif scope=='initial' and field in INITIAL_GEOMETRY:
            # Lower only when the requested initial instants have an explicit
            # shared anchor. Else a per-initial consumer must be implemented.
            start=_one(facts,'scene','time.start','loaded'); end=_one(facts,'scene','time.end','loaded')
            advance=_one(facts,'scene','time.advance_physics','loaded')
            if start['value']!=end['value'] or advance['value'] is not False:
                raise ValueError('initial geometry requires a non-advancing loaded anchor')
            refs=[start['fact_id'],end['fact_id'],advance['fact_id']]
            for phase in f['phases']:
                pstart=_one(facts,'scene','time.start',phase)
                restart=_one(facts,'scene','time.restart_from_initial',phase)
                export=_one(facts,'scene','time.export_every_step',phase)
                if pstart['value']!=start['value'] or restart['value'] is not True or export['value'] is not True:
                    raise ValueError('initial geometry lacks sourced complete restart/export for '+phase)
                refs += [pstart['fact_id'],restart['fact_id'],export['fact_id']]
            row[5]=['loaded']
            proofs.append(dict(rule='initial_geometry_complete_restart_v1',fact_id=f['fact_id'],subject=subject,
                phases=f['phases'],supporting_fact_ids=sorted(set(refs))))
        elif scope=='initial' and field!='motion.initial_velocity':
            raise ValueError('initial-instant consumer not registered for '+field)
        elif scope=='production' and f['domain']!='production':
            raise ValueError('unregistered production lowering')
        if f['origin']=='derived_grid_spacing':
            size=_one(facts,subject,'geometry.size'); cells=_one(facts,subject,'geometry.grid_cells')
            shape=_one(facts,subject,'geometry.shape')
            if (shape['value']!='rectangle' or size['scope']!='initial' or cells['scope']!='initial' or
                    len(size['value'])!=2 or any(a/b!=f['value'] for a,b in zip(size['value'],cells['value']))):
                raise ValueError('unproved rectangular cell pitch')
            proofs.append(dict(rule='derived_rectangular_cell_pitch_v1',fact_id=f['fact_id'],subject=subject,
                supporting_fact_ids=[size['fact_id'],cells['fact_id'],shape['fact_id']]))
            continue
        rows.append(row)
    raw = dict({k:copy.deepcopy(intent[k]) for k in AUXILIARY},schema_version='intent-extraction-v2',
               request_digest=digest(request),facts=rows)
    # A source solely describing a proved local/derived fact remains covered
    # by the retained V3 proof, not by a fabricated V2 context explanation.
    lowered=legacy.normalize(request,raw)
    proven_sources={s for f in facts if any(p['fact_id']==f['fact_id'] for p in proofs) for s in f['source_units']}
    lowered['issues']=[i for i in lowered['issues'] if not
        (i['code']=='original_text_unit_omitted' and i['unit_id'] in proven_sources)]
    lowered['original_coverage']=sorted(set(lowered['original_coverage'])|proven_sources)
    lowered['semantic_source_v3']=copy.deepcopy(intent)
    lowered['semantic_lowering_v3']=dict(version='1',proofs=proofs,source_digest=digest(intent))
    return lowered


def validate_lowering(request, lowered):
    if lower(request, lowered['semantic_source_v3']) != lowered:
        raise ValueError('scoped source lowering was altered')


def atoms(reading):
    return {key(f)+(f['scope'],p):{k:f[k] for k in ('value','unit','mandatory','override_allowed')}
            for f in reading['facts'] for p in f['phases'] or [None]}


def validate_compiled_scopes(intent, resolved):
    """Check real producer/check consumers, not merely attached proof names."""
    package=resolved['scene_package']; checks=package['checks']; recipe=resolved['recipe']
    for p in intent.get('semantic_lowering_v3',{}).get('proofs',[]):
        subject=p['subject']
        if p['rule']=='initial_geometry_complete_restart_v1':
            for phase in p['phases']:
                if not any(c['mandatory'] and c['stage']==phase and subject in c['subjects'] and
                    c['predicate_id']=='execution.stage_policy' and
                    c['parameters'].get('restart_from_initial') is True and
                    c['parameters'].get('export_every_step') is True for c in checks):
                    raise ValueError('initial-state scope requires actual restart/export checks for '+subject+'/'+phase)
        if p['rule'] in ('rectangular_local_origin_v1','local_grid_numbering_v1','derived_rectangular_cell_pitch_v1'):
            producers=[o for o in recipe if o['tool_id']=='create_cloth_patch' and
                       o['parameters'].get('task_role')==subject and o['parameters'].get('shape')=='rectangle']
            if len(producers)!=1 or not any(c['mandatory'] and c['stage']=='loaded' and
                    subject in c['subjects'] and c['predicate_id']=='geometry.rectangular_grid' for c in checks):
                raise ValueError('local/derived grid obligation requires the registered producer and full native grid check')
