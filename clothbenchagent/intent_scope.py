"""Bounded source rereading for frontend scope gaps, never numerical repair.

The old interpretation is retained. A model may add phase coverage to a named
pair, not change an existing atom. Only a provably redundant scene-wide count
can be retracted, with its original citations and the proof kept in the IR.
"""
import copy

from .contracts.scene_package import digest
from .contracts.strict_io import exact_fields
from .intent_ir import COLUMNS, FIELDS, PHASES, atoms, normalize, _sources


def point_phase_proof(intent, phase):
    """Sourced point window plus no advance, not merely a short duration."""
    chosen = {}
    for field in ('time.start','time.end','time.step','time.advance_physics'):
        rows=[f for f in intent['facts'] if f['subject']=='scene' and f['field']==field and phase in f['phases']]
        if len(rows)!=1 or rows[0]['mandatory'] is not True or rows[0]['override_allowed'] is not False:
            return None
        chosen[field]=rows[0]
    if (chosen['time.start']['value']!=chosen['time.end']['value'] or
            chosen['time.advance_physics']['value'] is not False or
            type(chosen['time.step']['value']) not in (int,float) or chosen['time.step']['value']<=0 or
            any(chosen[k]['unit']!='s' for k in ('time.start','time.end','time.step'))):
        return None
    return dict(rule='no_advance_point_window_v1',phase=phase,
        facts=[chosen[k]['fact_id'] for k in ('time.start','time.end','time.step','time.advance_physics')],
        time=chosen['time.start']['value'],
        meaning='Exactly one native completed-step state in the point window; no adjacent sampling interval. A positive serialized gap does not constrain this singleton.')


def initial_anchor_proof(intent):
    proof=point_phase_proof(intent,'loaded')
    if proof is None or proof['time']!=0:return None
    anchors=[]
    for phase in ('probe','formal'):
        rows={field:[f for f in intent['facts'] if f['subject']=='scene' and f['field']==field and phase in f['phases']]
              for field in ('time.start','time.restart_from_initial','time.export_every_step')}
        if any(len(v)!=1 for v in rows.values()):continue
        chosen={k:v[0] for k,v in rows.items()}
        if any(f['mandatory'] is not True or f['override_allowed'] is not False for f in chosen.values()):continue
        if (chosen['time.start']['value']!=0 or chosen['time.restart_from_initial']['value'] is not True or
                chosen['time.export_every_step']['value'] is not True):continue
        anchors.append(dict(phase=phase,facts=[chosen[k]['fact_id'] for k in sorted(chosen)]))
    if not anchors:return None
    return dict(rule='loaded_singleton_restart_anchor_v1',point_window=proof,dependent_phases=anchors,
        meaning='A mandatory subsequent restart check requires the loaded t=0 sequence-zero complete-state export as its reference. Together with the singleton loaded clock it implies loaded export and the self-reference restart check.')


def redundant_count_proof(intent, fact):
    if (fact['subject'] != 'scene' or fact['field'] != 'object.count'
            or fact['mandatory'] is not True or fact['override_allowed'] is not False):
        return None
    roles = sorted({f['subject'] for f in intent['facts']
                    if f['field'].startswith('object.') and f['subject'] != 'scene'})
    if not roles or not fact['phases']:
        return None
    rows = []
    for phase in fact['phases']:
        selected = []
        for role in roles:
            matches = [f for f in intent['facts'] if f['subject'] == role and
                       f['field'] == 'object.count' and phase in f['phases']]
            if (len(matches) != 1 or matches[0]['mandatory'] is not True or
                    matches[0]['override_allowed'] is not False or
                    not set(matches[0]['source_units']).intersection(fact['source_units'])):
                return None
            selected.append(matches[0])
        if sum(f['value'] for f in selected) != fact['value']:
            return None
        rows.append(dict(phase=phase, role_count_facts=[f['fact_id'] for f in selected],
                         total=fact['value']))
    return dict(rule='declared_role_count_sum_v1', roles=roles, phases=rows,
        scope='Closed declared role inventory only. Runtime absence of hidden objects still requires native inventory evidence.')


def scope_issues(intent):
    from .intent_compiler_v2 import compilation_gaps
    result = compilation_gaps(intent)
    # A zero-step stage still has an initial export and a restart identity.
    # Absence here is a question for the reader, NOT an inferred true flag.
    for phase in PHASES:
        if phase=='loaded' and initial_anchor_proof(intent) is not None:
            continue
        fields = {f['field']: f for f in intent['facts']
                  if f['subject'] == 'scene' and phase in f['phases']}
        if ('time.start' not in fields or 'time.end' not in fields or
                fields['time.start']['value'] != fields['time.end']['value']):
            continue
        for field in ('time.export_every_step', 'time.restart_from_initial'):
            if field not in fields and any(f['subject']=='scene' and f['field']==field for f in intent['facts']):
                result.append(dict(code='zero_duration_phase_scope_review', subject='scene', field=field,
                    phases=[phase], responsibility='Reread original scope; do not infer a flag from zero duration.'))
    return result


def scope_contract(request, intent):
    from .intent_authoring import source_units
    issues = scope_issues(intent)
    pairs = {(i['subject'], i['field']) for i in issues if 'subject' in i and 'field' in i}
    selected = [f for f in intent['facts'] if (f['subject'],f['field']) in pairs]
    # Count proofs are structural, not an owner answer. The model still has to
    # justify a retraction from original text, or leave it unresolved.
    counts = [f for f in intent['facts'] if f['field']=='object.count']
    return dict(schema_version='intent-scope-review-contract-v1', request=request, request_digest=digest(request),
        response_schema_version='intent-scope-review-v1',
        response_fields=['schema_version','request_digest','replacements','rejections','unresolved'],
        canonical_digest=digest(intent), issues=issues, fact_columns=COLUMNS,
        field_catalog={field:FIELDS[field] for _,field in sorted(pairs)},
        disputed_facts=selected, declared_counts=counts, source_units=source_units(request['original_text']),
        registered_point_phase_proofs=[p for p in (point_phase_proof(intent,phase) for phase in PHASES) if p],
        registered_initial_anchor_proof=initial_anchor_proof(intent),
        instructions=[
            'Reread the original text for ONLY the subject/field pairs named in issues. Return full fact rows for each replaced pair in fact_columns order. All existing atoms must remain exactly unchanged; you may add missing phase coverage only if sourced.',
            'Use replacements=[] when no phase correction is justified. An absent flag on a zero-duration loaded stage is not automatically true or false: decide its actual scope from the original words. Do not invent missing values or copy a value across phases without textual support.',
            'The registered point-stage rules distinguish a single initial inspection from an advancing run. When a supplied proof applies, missing point-stage sampling-gap/export/restart declarations are not missing physics: the compiler and native checks enforce the singleton state and complete restart anchor. Do not add these facts or list this covered representation issue as unresolved. Genuine source conflicts still remain unresolved.',
            'A scene-wide object.count is not a new object. If it merely repeats the named closed role inventory, use a rejection row [subject, field, source_unit_ids, reason]. The host requires exact phase-wise count sums and shared citations; conflicting totals cannot be removed.',
            'All rejections and old facts are retained. Unlisted facts, numbers, tolerances, auxiliary obligations and scientific approval cannot be modified. Emit unresolved reason strings when the original text or current consumer cannot justify a correction.',
            'No recipe, scene package, mesh, native configuration, expected answer or approval.'])


def apply_scope_review(request, intent, response):
    from .intent_authoring import source_units
    exact_fields(response, {'schema_version','request_digest','replacements','rejections','unresolved'})
    if (response['schema_version'] != 'intent-scope-review-v1' or
            response['request_digest'] != digest(request) or intent['request_digest'] != digest(request) or
            intent.get('issues') or intent.get('approval') is not False):
        raise ValueError('scope review requires the same resolved, unapproved input')
    contract = scope_contract(request, intent)
    allowed = {(i['subject'],i['field']) for i in contract['issues'] if 'subject' in i and 'field' in i}
    rows = response['replacements']
    if (not isinstance(rows,list) or len(rows)>256 or
            any(not isinstance(r,list) or len(r)!=len(COLUMNS) or (r[0],r[1]) not in allowed for r in rows)):
        raise ValueError('scope review cannot alter an unrelated pair')
    supplied = {(r[0],r[1]) for r in rows}
    rejections = response['rejections']
    if not isinstance(rejections,list) or len(rejections)>1:
        raise ValueError('only the redundant global inventory retraction is registered')
    units = {u['unit_id']:u for u in source_units(request['original_text'])}
    removed = set(); proofs = []
    for row in rejections:
        if not isinstance(row,list) or len(row)!=4:
            raise ValueError('rejection must cite original text and give a reason')
        subject,field,ids,reason = row; pair = (subject,field)
        if pair != ('scene','object.count') or pair not in allowed or pair in supplied:
            raise ValueError('only an identified redundant scene count can be retracted')
        _sources(ids, units)
        if not isinstance(reason,str) or not reason.strip() or len(reason)>2048:
            raise ValueError('source-based reason required')
        for fact in intent['facts']:
            if (fact['subject'],fact['field']) == pair:
                proof = redundant_count_proof(intent,fact)
                if proof is None or not set(ids).intersection(fact['source_units']):
                    raise ValueError('scene count is not a proven duplicate of the declared role inventory')
                proofs.append(dict(original_fact=copy.deepcopy(fact), proof=proof, rejection=copy.deepcopy(row)))
        removed.add(pair)
    retained = [[f[k] for k in COLUMNS] for f in intent['facts'] if (f['subject'],f['field']) not in supplied|removed]
    raw = {k:copy.deepcopy(intent[k]) for k in ('context','choices','investigations','gaps')}
    raw.update(schema_version='intent-extraction-v2',request_digest=digest(request),facts=retained+rows)
    result = normalize(request,raw)
    before,after = atoms(intent),atoms(result)
    if any(after.get(key)!=value for key,value in before.items() if key[:2] not in removed):
        raise ValueError('scope review changed or removed an existing obligation')
    unresolved = response['unresolved']
    if (not isinstance(unresolved,list) or len(unresolved)>64 or
            any(not isinstance(v,str) or not v.strip() or len(v)>2048 for v in unresolved)):
        raise ValueError('bounded unresolved reason strings required')
    result['issues'] += [dict(code='scope_review_unresolved', reason=v) for v in unresolved]
    result['scope_resolution'] = dict(version='1', prior_canonical_digest=digest(intent),
        response_digest=digest(response), retained_retractions=proofs,
        independent_review_required=True, original_approval=False)
    return result


def rotation_frame_equivalence(intent, subject):
    """Single first rotation on a fresh registered patch has aligned bases.

    This is not an alias for arbitrary world/local vectors or transform chains.
    It only certifies axis coordinates, not angles, translations or geometry.
    """
    facts = [f for f in intent['facts'] if f['subject']==subject]
    def unique(field, value=None):
        found = [f for f in facts if f['field']==field]
        if not found or any(f['value']!=found[0]['value'] for f in found):return None
        if any(f['mandatory'] is not True or f['override_allowed'] is not False for f in found):return None
        if value is not None and found[0]['value'] != value:return None
        return found[0]
    proof_facts = [unique('geometry.shape','rectangle'),unique('production.local_plane','xz'),
                   unique('transform.order',['rotate','translate']),unique('transform.rotation_axis'),
                   unique('transform.rotation_angle'),unique('transform.translation')]
    fresh = [f for f in intent['facts'] if f['subject'] in (subject,'scene') and
             f['field']=='production.from_zero' and f['value'] is True and
             f['mandatory'] is True and f['override_allowed'] is False]
    if (not all(proof_facts) or not fresh or proof_facts[1]['frame']!='local' or
            proof_facts[-1]['frame']!='world' or proof_facts[3]['frame'] not in ('world','local')):
        return None
    return dict(rule='fresh_patch_first_rotation_aligned_bases_v1',
        facts=sorted({f['fact_id'] for f in proof_facts+fresh}),
        meaning='Before the only rotation, the registered fresh XZ patch basis is the world basis. R_world(a) I = I R_local(a).')
