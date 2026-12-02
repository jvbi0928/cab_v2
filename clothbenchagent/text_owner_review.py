"""Independent prospective annotations gate a specific text engineering trial.

This is not a universal natural-language oracle or scientific sign-off. Labels
must be frozen before model authoring and withheld from all candidate processes.
No value is repaired here: missing, extra or weakened conditions reject review.
"""
import copy

from .contracts.scene_package import digest
from .contracts.strict_io import validate_data
from .intent_authoring import source_units


def _equal(a, b):
    # JSON true must never masquerade as numeric 1.
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_equal(a[k], b[k]) for k in a)
    return a == b


def review_facts(request, intent, labels):
    """Compare obligations independently of the readers' agreement algorithm."""
    for value in (request, intent, labels):
        validate_data(value)
    if 'semantic_source_v3' in intent:
        from .intent_semantics import validate_lowering
        validate_lowering(request,intent)
    if labels.get('schema_version') != 'independent-text-review-labels-v1':
        raise ValueError('unsupported prospective annotation schema')
    if labels['columns'] != ['subject', 'field', 'value', 'unit', 'frame', 'phases']:
        raise ValueError('annotation column mismatch')
    issues = []
    equivalences = []
    if (intent.get('schema_version') != 'canonical-intent-v2'
            or intent.get('request_digest') != digest(request)
            or intent.get('approval') is not False or intent.get('issues')):
        issues.append({'code': 'unresolved_or_wrong_canonical_identity'})
    expected = {}
    for row in labels['facts']:
        if len(row) != 6:
            raise ValueError('invalid prospective annotation row')
        subject, field, value, unit, frame, phases = row
        for phase in phases or [None]:
            key = (subject, field, phase)
            if key in expected:
                raise ValueError('duplicate prospective annotation atom')
            expected[key] = dict(value=value, unit=unit, frame=frame)
    actual = {}
    valid_sources = {u['unit_id'] for u in source_units(request['original_text'])}
    fact_ids = set()
    for f in intent.get('facts', []):
        fid = f.get('fact_id')
        if not fid or fid in fact_ids:
            issues.append({'code': 'duplicate_or_missing_fact_id', 'fact_id': fid})
        fact_ids.add(fid)
        if (not f.get('source_units') or not set(f['source_units']).issubset(valid_sources)):
            issues.append({'code': 'invalid_original_citation', 'fact_id': fid})
        if f.get('mandatory') is not True or f.get('override_allowed') is not False:
            issues.append({'code': 'weakened_obligation', 'fact_id': fid})
        subjects = ([f['subject']] if f['subject'] != 'scene' or
                    f['field'] not in labels['global_physical_fields'] else labels['physical_roles'])
        for subject in subjects:
            for phase in f['phases'] or [None]:
                key = (subject, f['field'], phase)
                value = {k: f[k] for k in ('value', 'unit', 'frame')}
                if key in actual and not _equal(actual[key], value):
                    issues.append({'code': 'contradictory_obligation', 'key': list(key)})
                actual[key] = value
    for key in sorted(set(expected) | set(actual), key=str):
        a, e = actual.get(key), expected.get(key)
        # The registered stage-policy consumer checks complete coverage whenever
        # export_every_step is true. Accept only this proved redundancy, using
        # an export obligation shared by the independent labels and the model.
        if key[1]=='evidence.complete_sampling' and (a is None or e is None):
            present=a if a is not None else e
            export_key=(key[0],'time.export_every_step',key[2])
            actual_export,expected_export=actual.get(export_key),expected.get(export_key)
            if (present is not None and present['value'] is True and present['unit']=='1' and
                    present['frame']=='none' and actual_export is not None and expected_export is not None and
                    actual_export['value'] is True and expected_export['value'] is True and
                    actual_export['unit']==expected_export['unit']=='1' and
                    actual_export['frame']=='none' and expected_export['frame'] in (None,'none')):
                equivalences.append(dict(key=list(key),actual=a,expected=e,proof=dict(
                    rule='per_step_export_entails_complete_coverage_v1',export_key=list(export_key),
                    consumer='execution.stage_policy@1.0',
                    meaning='Mandatory per-step export invokes the same complete-coverage check, plus step-sequence checks.')))
                continue
        if a is None and e is not None and key[0]=='scene':
            from .intent_scope import point_phase_proof, initial_anchor_proof
            proof=None
            if (key[1]=='time.max_sample_gap' and type(e['value']) in (int,float) and
                    e['value']>0 and e['unit']=='s' and e['frame'] in (None,'none')):
                proof=point_phase_proof(intent,key[2])
            if (key[1] in ('time.export_every_step','time.restart_from_initial') and key[2]=='loaded' and
                    e['value'] is True and e['unit']=='1' and e['frame'] in (None,'none')):
                proof=initial_anchor_proof(intent)
            if proof is not None:
                equivalences.append(dict(key=list(key),proof=proof,actual='entailed by retained obligations',expected=e))
                continue
        if a is None or e is None:
            issues.append({'code': 'missing_condition' if a is None else 'added_condition', 'key': list(key)})
            continue
        values_match = _equal(a['value'], e['value'])
        if key[1] in labels.get('set_equivalence_fields', []):
            av, ev = a['value'], e['value']
            if isinstance(av, list) and isinstance(ev, list):
                aset, eset = {digest(x) for x in av}, {digest(x) for x in ev}
                allowed = {digest(x) for x in labels.get('allowed_set_supersets', {}).get(key[1], [])}
                values_match = (len(aset) == len(av) and eset.issubset(aset) and aset - eset <= allowed)
        frames_match = e['frame'] is None or a['frame'] == e['frame']
        if (not frames_match and values_match and key[1]=='transform.rotation_axis'
                and {a['frame'],e['frame']}=={'world','local'}):
            from .intent_scope import rotation_frame_equivalence
            proof = rotation_frame_equivalence(intent,key[0])
            if proof is not None:
                frames_match = True
                equivalences.append(dict(key=list(key),proof=proof,actual_frame=a['frame'],expected_frame=e['frame']))
        if not values_match or a['unit'] != e['unit'] or not frames_match:
            issues.append({'code': 'condition_mismatch', 'key': list(key), 'expected': e, 'actual': a})
    return dict(status='FAIL' if issues else 'PASS', issues=issues,
                proved_equivalences=equivalences,
                request_digest=digest(request), canonical_digest=digest(intent), labels_digest=digest(labels),
                expected_atoms=len(expected), actual_atoms=len(actual), scientific_signoff=False,
                scope='Prospective engineering annotations; no arbitrary-text semantic guarantee.')


def reviewed_proposal(request, intent, labels, raw_compilation, submitted_proposal):
    """Approve only model-authored checks traceable to independently reviewed facts.

The compiler is replayed, not trusted via its saved success flag. The returned
owner record binds the reviewed checks, not a separately fabricated scene. Asset
assertions come exclusively from the prospective annotations.
"""
    from .intent_compiler_v2 import compile_draft, projection
    report = review_facts(request, intent, labels)
    if report['status'] != 'PASS':
        raise ValueError('prospective semantic review failed: ' + str(report['issues'][:6]))
    regenerated, validation = compile_draft(request, intent, copy.deepcopy(raw_compilation))
    if regenerated != submitted_proposal:
        raise ValueError('saved proposal differs from replayed model compilation')
    if not validation['canonical_outlets_complete'] or validation['definition_review']['issues']:
        raise ValueError('compiled obligations not fully implemented')
    asset_assertions,asset_bindings=bind_asset_assertions(labels,regenerated)
    approved = dict(request_digest=digest(request),
        reviewer='Prospective annotation review plus registered fact-to-check replay; engineering scope only',
        requirements=projection(request, intent), checks=copy.deepcopy(regenerated['scene_package']['checks']),
        asset_assertions=asset_assertions, approval='confirmed')
    report.update(compilation_digest=digest(raw_compilation), proposal_digest=digest(regenerated),
                  check_count=len(approved['checks']), independent_asset_assertions=len(approved['asset_assertions']),
                  prospective_role_to_asset_bindings=asset_bindings)
    return approved, report


def bind_asset_assertions(labels, proposal):
    """Bind prospective single-role selectors to generated artifact identities.

    Prospective labels name physical roles before any producer chooses an
    internal object_id. This binding copies neither candidate geometry nor
    tolerances: only the unique, already reviewed role-to-artifact identity.
    Ambiguous/multiple-component selections are not guessed.
    """
    bound=[];bindings=[]
    for assertion in labels['asset_assertions']:
        item=copy.deepcopy(assertion);role=item['object_id']
        if role in labels['physical_roles']:
            producers=[op for op in proposal['recipe'] if op['parameters'].get('task_role')==role and
                       'object_id' in op['parameters']]
            if len(producers)!=1 or proposal['scene_package']['roles'][role]['count']!=1:
                raise ValueError('prospective role assertion requires one unambiguous generated object')
            oid=producers[0]['parameters']['object_id']
            item['object_id']=oid
            bindings.append(dict(role=role,object_id=oid,operation_id=producers[0]['operation_id'],
                field=item['field'],rule='prospective_single_role_asset_identity_v1'))
        bound.append(item)
    return bound,bindings
