"""Repository-independent natural-language authoring, with no self-approval.

Providers propose data using the existing requirement/recipe/check vocabulary.
A blind second reading checks the original text, not a candidate's coverage
claim. Agreement is a review aid, NOT independent ground truth. Publication
still requires the existing separately supplied owner intent/confirmation.
"""
import copy
import re
import time
from pathlib import Path

from .contracts.scene_package import digest, file_digest, immutable_json, number
from .contracts.strict_io import exact_fields, validate_data
from .scene_production import SEMANTIC_FIELDS, TOOL_VERSIONS, validate_proposal


def source_units(text):
    """Deterministic offsets; linguistic interpretation stays with the reader."""
    if not isinstance(text, str) or not text.strip() or len(text) > 100000:
        raise ValueError('bounded nonempty original text required')
    units = []
    for match in re.finditer(r'[^。！？!?;；\n]+[。！？!?;；\n]*', text):
        if match.group().strip():
            units.append({'unit_id': 'text_'+str(len(units)), 'span': [match.start(), match.end()], 'text': match.group()})
    return units


def extraction_contract(request):
    # Deliver the actual response shape, not merely a list of field names.
    # Without enums/types a real model can reasonably invent its own ontology.
    schema = {'type':'object','additionalProperties':False,
        'required':['schema_version','request_digest','requirements','coverage','unresolved'],
        'properties':{
            'schema_version':{'enum':['intent-extraction-v1']},
            'request_digest':{'enum':[digest(request)]},
            'requirements':{'type':'array','maxItems':512,'items':{'type':'object','additionalProperties':False,
                'required':sorted(SEMANTIC_FIELDS),'properties':{
                    'requirement_id':{'type':'string','minLength':1},
                    'source_span':{'type':'array','minItems':2,'maxItems':2,'items':{'type':'integer','minimum':0}},
                    'kind':{'enum':['object','spatial','physics','boundary','motion','interaction','evidence']},
                    'subjects':{'type':'array','minItems':1,'items':{'type':'string','minLength':1}},
                    'value':{},'unit':{'type':['string','null']},'frame':{'type':['string','object','null']},
                    'phase':{'enum':['loaded','probe','formal',None]},
                    'mandatory':{'type':'boolean'},'override_allowed':{'type':'boolean'},'allowed_deviation':{},
                    'source_refs':{'type':'array','minItems':1,'items':{'enum':request['source_refs']}}}}},
            'coverage':{'type':'array','items':{'type':'object','additionalProperties':False,
                'required':['unit_id','classification','requirement_ids','reason'],'properties':{
                    'unit_id':{'type':'string'},'classification':{'enum':['requirements','context','unresolved']},
                    'requirement_ids':{'type':'array','items':{'type':'string'}},'reason':{'type':'string','minLength':1}}}},
            'unresolved':{'type':'array','items':{'type':'string','minLength':1}}}}
    return {'schema_version': 'intent-extraction-contract-v1', 'request': copy.deepcopy(request),
            'request_digest': digest(request), 'response_schema_version':'intent-extraction-v1',
            'response_json_schema':schema,
            'source_units': source_units(request['original_text']), 'requirement_fields': sorted(SEMANTIC_FIELDS),
            'response_fields': ['schema_version', 'request_digest', 'requirements', 'coverage', 'unresolved'],
            'coverage_fields': ['unit_id', 'classification', 'requirement_ids', 'reason'],
            'coverage_classes': ['requirements', 'context', 'unresolved'],
            'instructions': ['Extract only original or explicitly cited approved conditions; no repository-specific defaults.',
                'Separate scene conditions from implementation choices and workflow policy. Global SI/coordinate conventions, budgets, provenance and approval rules remain covered context; they are not phase-specific simulation measurements. Their original text must remain available, not be discarded.',
                'The user need not name triangle diagonals, file encodings, solver algorithms or mass-matrix schemes. If not explicitly constrained, record these as implementation choices for the appropriate module, not missing user scene conditions. Do NOT apply this exception to dimensions, resolution meaning, physical roles, constraints, motion, material semantics or acceptance thresholds.',
                'First-module generic mesh construction is repository independent. Second-module native algorithm settings require source investigation and effective-value records; a native default is never automatically an equivalent physical material.',
                'For an exact discrete or categorical condition use unit="1", frame="not_applicable" where spatial orientation is irrelevant, and allowed_deviation={"comparison":"exact"}; these express equality, not a guessed numerical tolerance. Numeric uncertain tolerances must still have an explicit source.',
                'Preserve complete windows and continuing obligations. Global policy is context, an initial state is loaded, and a continuing physical condition needs the applicable declared probe/formal stage requirements. Do not convert unspecified timing to a guessed window.',
                'Use exact source character offsets. Preserve units, initial versus continuing conditions and permitted differences.',
                'Prefer the supplied complete source-unit span; one unit may yield several atomic requirements. Requirement IDs are not scientific values.',
                'Return exactly the response schema; no extra type field. Use only registered kind values. Unresolved reasons are strings, not objects.',
                'Map initial-state conditions to loaded; use probe/formal only for specified observation windows. If timing cannot be assigned, use phase=null and retain the gap.',
                'Use null and a specific unresolved item for missing dimensions, discretization meaning, times or tolerances.',
                'A test purpose such as contact response does not by itself specify an event threshold.',
                'Do not set approval, emit code, invent physical responses or turn free dynamics into animation.']}


def validate_extraction(request, value):
    validate_data(value)
    from jsonschema import ValidationError, validate
    try:
        validate(value, extraction_contract(request)['response_json_schema'])
    except ValidationError as exc:
        raise ValueError('extraction response schema: '+exc.message[:512]) from exc
    exact_fields(value, {'schema_version', 'request_digest', 'requirements', 'coverage', 'unresolved'})
    if value['schema_version'] != 'intent-extraction-v1' or value['request_digest'] != digest(request):
        raise ValueError('extraction belongs to another text or protocol')
    if not isinstance(value['requirements'], list) or len(value['requirements']) > 512:
        raise ValueError('bounded atomic requirements required')
    requirements, issues = {}, []
    for req in value['requirements']:
        exact_fields(req, SEMANTIC_FIELDS)
        rid, span = req['requirement_id'], req['source_span']
        if not isinstance(rid, str) or not rid or rid in requirements:
            raise ValueError('distinct extracted requirement IDs required')
        if (not isinstance(span, list) or len(span) != 2 or any(type(v) is not int for v in span) or
                not 0 <= span[0] < span[1] <= len(request['original_text'])):
            raise ValueError('extraction source span is not in the original text')
        if (req['kind'] not in ('object', 'spatial', 'physics', 'boundary', 'motion', 'interaction', 'evidence') or
                type(req['mandatory']) is not bool or type(req['override_allowed']) is not bool or
                not isinstance(req['subjects'], list) or not req['subjects'] or
                not all(isinstance(s, str) and s for s in req['subjects']) or
                not isinstance(req['source_refs'], list) or not req['source_refs'] or
                not set(req['source_refs']).issubset(request['source_refs'])):
            raise ValueError('invalid extraction role/source/obligation')
        if req['phase'] not in ('loaded', 'probe', 'formal'):
            issues.append({'requirement_id': rid, 'code': 'unresolved_phase'})
        if req['mandatory'] and any(req[k] is None for k in ('value', 'unit', 'frame', 'allowed_deviation')):
            issues.append({'requirement_id': rid, 'code': 'unresolved_requirement_value_or_domain'})
        requirements[rid] = req
    units = {u['unit_id']: u for u in source_units(request['original_text'])}
    seen, linked = set(), set()
    if not isinstance(value['coverage'], list):
        raise ValueError('original-text coverage records required')
    for record in value['coverage']:
        exact_fields(record, {'unit_id', 'classification', 'requirement_ids', 'reason'})
        uid = record['unit_id']
        if uid not in units or uid in seen:
            raise ValueError('invalid or duplicate original-text coverage unit')
        seen.add(uid)
        if (record['classification'] not in ('requirements', 'context', 'unresolved') or
                not isinstance(record['reason'], str) or not record['reason'].strip() or
                not isinstance(record['requirement_ids'], list) or not set(record['requirement_ids']).issubset(requirements)):
            raise ValueError('invalid original-text coverage declaration')
        if (record['classification'] == 'requirements') != bool(record['requirement_ids']):
            raise ValueError('text coverage classification/outlet mismatch')
        for rid in record['requirement_ids']:
            start, end = requirements[rid]['source_span']
            lo, hi = units[uid]['span']
            if max(start, lo) >= min(end, hi):
                raise ValueError('requirement does not intersect its cited original-text unit')
            linked.add(rid)
        if record['classification'] == 'unresolved':
            issues.append({'unit_id': uid, 'code': 'unresolved_original_text', 'reason': record['reason']})
    issues += [{'unit_id': u, 'code': 'original_text_unit_omitted'} for u in sorted(set(units)-seen)]
    issues += [{'requirement_id': r, 'code': 'requirement_without_text_coverage'} for r in sorted(set(requirements)-linked)]
    if not requirements:
        issues.append({'code': 'no_atomic_requirements'})
    if not isinstance(value['unresolved'], list) or any(not isinstance(s, str) or not s.strip() for s in value['unresolved']):
        raise ValueError('explicit unresolved reasons required')
    issues += [{'code': 'reader_reported_gap', 'reason': s} for s in value['unresolved']]
    return issues


def compare_readings(first, blind):
    """Exact structured comparison, not an unvalidated semantic-similarity score."""
    def values(reading):
        return sorted(digest({k: r[k] for k in SEMANTIC_FIELDS-{'requirement_id'}}) for r in reading['requirements'])
    result = []
    if values(first) != values(blind):
        result.append({'code': 'independent_reading_disagrees',
                       'reason': 'Original-text interpretations differ; omission, weakening, tightening or merely representation differences require review.'})
    def classification(reading):
        return {r['unit_id']: r['classification'] for r in reading['coverage']}
    if classification(first) != classification(blind):
        result.append({'code': 'original_text_classification_disagrees'})
    return result


def _leaves(value, path=()):
    if isinstance(value, dict):
        return [leaf for k, v in value.items() for leaf in _leaves(v, path+(k,))]
    if isinstance(value, list):
        return [leaf for k, v in enumerate(value) for leaf in _leaves(v, path+(k,))]
    return [(path, value)]


def semantic_targets(package):
    """Scientific/acceptance values may not appear from compiler defaults."""
    targets = []
    for i, check in enumerate(package['checks']):
        targets += _leaves(check['parameters'], ('checks', i, 'parameters'))
    for role, definition in package['roles'].items():
        for field in ('count', 'mode', 'representations'):
            targets += _leaves(definition[field], ('roles', role, field))
    for phase, definition in package['phases'].items():
        for field in ('start', 'end', 'max_sample_gap', 'time_tolerance', 'time_unit'):
            targets += _leaves(definition[field], ('phases', phase, field))
    for key, definition in package['parameters'].items():
        for field in ('default', 'minimum', 'maximum', 'unit', 'override_allowed', 'required', 'type'):
            if field in definition:
                targets += _leaves(definition[field], ('parameters', key, field))
    return targets


def _at(value, path):
    if not isinstance(path, list) or not path or any(type(p) not in (str, int) for p in path):
        raise ValueError('explicit semantic field path required')
    for part in path:
        if isinstance(value, list) and (type(part) is not int or not 0 <= part < len(value)):
            raise ValueError('semantic field index outside declared source')
        value = value[part]
    return value


def compile_draft(request, extraction, response):
    """Connect actual registered tool consumers and checks; no blanket outlets."""
    exact_fields(response, {'schema_version', 'request_digest', 'recipe', 'scene_package', 'semantic_bindings'})
    if response['schema_version'] != 'intent-compilation-v1' or response['request_digest'] != digest(request):
        raise ValueError('compiler response identity mismatch')
    package = copy.deepcopy(response['scene_package'])
    if package.get('definition_status') != 'draft':
        raise ValueError('compiler cannot confirm or register its own scientific protocol')
    required = {r['requirement_id']: r for r in extraction['requirements']}
    declared = {r['requirement_id']: r for r in package['requirements']}
    if (set(required) != set(declared) or any(declared[r]['mandatory'] != req['mandatory'] or
            declared[r]['source_refs'] != req['source_refs'] for r,req in required.items())):
        raise ValueError('compiler omitted or changed atomic requirement obligations')
    targets = dict(semantic_targets(package))
    if not isinstance(response['semantic_bindings'], list):
        raise ValueError('explicit compiler semantic bindings required')
    seen = set()
    for binding in response['semantic_bindings']:
        exact_fields(binding, {'target', 'requirement_id', 'source'})
        path = tuple(binding['target'])
        rid = binding['requirement_id']
        if path not in targets or path in seen or rid not in required:
            raise ValueError('unknown or duplicate compiler semantic binding')
        if not binding['source'] or binding['source'][0] not in ('value', 'allowed_deviation', 'frame', 'unit'):
            raise ValueError('compiler values must come from extracted task semantics')
        expected = _at(required[rid], binding['source'])
        if expected is None or digest(expected) != digest(targets[path]):
            raise ValueError('compiler weakened, tightened or reinterpreted an extracted value')
        if path[0] == 'checks' and rid not in package['checks'][path[1]]['requirement_refs']:
            raise ValueError('check value cited an unrelated requirement')
        seen.add(path)
    if seen != set(targets):
        raise ValueError('compiler invented scientific values without extracted sources')
    requirements = []
    for rid, req in required.items():
        checks = [c for c in package['checks'] if rid in c['requirement_refs']]
        if any(c['stage'] != req['phase'] or not set(c['subjects']).issubset(req['subjects']) for c in checks):
            raise ValueError('compiler changed the requirement stage or object scope')
        if req['mandatory'] and not any(c['mandatory'] for c in checks):
            raise ValueError('mandatory requirement only has diagnostic checks')
        requirements.append(dict(copy.deepcopy(req),
            implementation_refs=[o['operation_id'] for o in response['recipe'] if rid in o['requirement_refs']],
            verification_refs=[c['check_id'] for c in checks]))
    proposal = {'schema_version': 'production-proposal-v1', 'request_digest': digest(request),
                'requirements': requirements, 'recipe': copy.deepcopy(response['recipe']), 'scene_package': package}
    review = validate_proposal(request, proposal)
    return proposal, review


def _author_v2(request, cited_sources, extractor, compiler, reader, root, invoke, take_extra):
    from . import intent_ir
    from . import intent_compiler_v2
    context=dict(intent_ir.contract(request),cited_sources=cited_sources)
    _,first=invoke('extract',extractor,context,lambda v:intent_ir.normalize(request,v))
    _,blind=invoke('independent_original_text_reading',reader,context,lambda v:intent_ir.normalize(request,v))
    differences=intent_ir.compare(first,blind)
    selected=first
    issues=first['issues']+blind['issues']+differences
    # Archive both independent readings even if the later provider fails.
    immutable_json(root/'interpretations.json',{'first':first,'blind':blind,'differences':differences,
        'issues':issues,'agreement_is_ground_truth':False})
    if issues and take_extra():
        _,selected=invoke('targeted_original_text_reconciliation',extractor,
            dict(intent_ir.reconciliation_contract(request,first,blind),cited_sources=cited_sources),
            lambda v:intent_ir.reconcile(request,first,blind,v))
        issues=selected['issues']
    if not issues:
        from .intent_scope import scope_issues, scope_contract, apply_scope_review
        scope_gaps = scope_issues(selected)
        repairable = all(i['code'] in ('canonical_phase_input_missing','zero_duration_phase_scope_review') or
            i['code']=='canonical_subject_consumer_not_implemented' and i['field']=='object.count'
            for i in scope_gaps)
        if scope_gaps and repairable and take_extra():
            prior = copy.deepcopy(selected)
            immutable_json(root/'canonical_intent.before_scope_review.json',prior)
            _,selected=invoke('targeted_original_scope_review',extractor,
                dict(scope_contract(request,prior),cited_sources=cited_sources),
                lambda v:apply_scope_review(request,prior,v))
            issues=selected['issues']
    # If no reread was available, retain BOTH readers' unresolved findings in
    # the candidate itself, not only in a side result that a later caller may omit.
    selected=dict(copy.deepcopy(selected),issues=copy.deepcopy(issues))
    immutable_json(root/('canonical_intent.unresolved.json' if issues else 'canonical_intent.json'),selected)
    implementation_gaps=intent_compiler_v2.compilation_gaps(selected)
    immutable_json(root/'compilation_readiness.json',{'issues':implementation_gaps,'native_execution_claim':False,
        'scope':'Registered consumer availability only; a supported vocabulary still needs validated compilation and owner review.'})
    issues=issues+implementation_gaps
    if issues:return None,issues,'UNRESOLVED'
    _,(proposal,review)=invoke('compile_registered_outlets',compiler,
        dict(intent_compiler_v2.compilation_contract(request,selected),cited_sources=cited_sources),
        lambda v:intent_compiler_v2.compile_draft(request,selected,v))
    immutable_json(root/'definition_review.json',review)
    issues=review['definition_review']['issues']
    immutable_json(root/('compilation_candidate.unresolved.json' if issues else 'production_proposal.draft.json'),proposal)
    return proposal,issues,'UNRESOLVED' if issues else 'DRAFT_REQUIRES_OWNER_REVIEW'


def author_from_text(text, request_id, extractor, compiler, independent_reader, output,
                     max_calls=4, max_seconds=120, cited_sources=None, protocol_version='v1', resume=False):
    """Text-only entry; providers are host-supplied read-only data callbacks.

    No repository or prebuilt scene package is required. At most one extra
    call is allowed, shared by format correction and targeted rereading.
    Owner confirmation is a later offline operation.
    Model calls and failures are all archived, even if compilation never occurs.
    """
    if protocol_version=='v3':
        from .intent_authoring_v3 import author
        return author(text,request_id,extractor,compiler,independent_reader,output,
            max_calls,max_seconds,cited_sources,resume)
    if resume:
        raise ValueError('explicit immutable replay is supported by protocol v3 only')
    source_units(text)
    if protocol_version not in ('v1','v2'):raise ValueError('explicit supported authoring protocol required')
    if type(max_calls) is not int or not 3 <= max_calls <= 4 or not 0 < number(max_seconds) <= 3600:
        raise ValueError('bounded three/four-call authoring budget required')
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError('nonempty request identity required')
    cited_sources = cited_sources or {}
    validate_data(cited_sources)
    if not isinstance(cited_sources, dict):
        raise ValueError('explicit named cited source records required')
    if 'original_text' in cited_sources:
        raise ValueError('original text source identity cannot be overridden')
    if protocol_version=='v2' and cited_sources:
        raise ValueError('v2 currently binds original-text units only; external source-unit binding is not implemented')
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    request = {'schema_version': 'production-request-v1', 'request_id': request_id, 'original_text': text,
               'units': 'm-s-kg', 'up_axis': 'y', 'handedness': 'right',
               'source_refs': ['original_text']+sorted(cited_sources)}
    immutable_json(root/'request.json', request)
    immutable_json(root/'sources.json', cited_sources)
    immutable_json(root/'policy.json', {'max_calls': max_calls, 'max_seconds': max_seconds,
        'protocol_version':protocol_version,
        'extra_call_policy': 'at most one shared format-correction or semantic-rereading call; failures retained',
        'coordinate_policy': 'canonical SI right-handed Y-up output; source units must be explicitly converted, never guessed',
        'approval': 'independent owner record still required; reader agreement is not approval'})
    calls, elapsed = [], 0.
    def call(kind, provider, context):
        nonlocal elapsed
        if len(calls) >= max_calls or elapsed >= max_seconds:
            raise ValueError('authoring provider budget exhausted')
        index = len(calls)
        context = copy.deepcopy(dict(context, remaining_seconds=max_seconds-elapsed,
            agent_call_timeout_seconds=max_seconds-elapsed, skill_mode='off', skill=None,
            task_type='repository_independent_text_authoring'))
        access = getattr(provider,'spec',{}).get('candidate_access')
        if access is None:
            access = getattr(getattr(provider,'child',None),'spec',{}).get('candidate_access')
        if access is not None:
            # The existing isolation adapter requires an owner source-view
            # identity even when there are deliberately NO candidate files.
            # A root label does not mount the repository; the empty inventory
            # grants no solver/source/history access to this text-only reader.
            context.update(repository_root=access['repository_root'],source_inventory={},
                           source_access_scope='no_candidate_sources_text_authoring_only')
        immutable_json(root/'calls'/str(index)/'context.json', context)
        record = {'kind': kind, 'context_digest': digest(context), 'status': 'ERROR'}
        calls.append(record)
        start = time.monotonic()
        try:
            response = provider(context)
            validate_data(response)
            immutable_json(root/'calls'/str(index)/'response.json', response)
            record.update(status='RETURNED', response_digest=digest(response))
        except Exception as exc:
            record['error'] = '{}: {}'.format(type(exc).__name__, exc)
            raise
        finally:
            record['wall_seconds'] = time.monotonic()-start
            elapsed += record['wall_seconds']
            receipt = getattr(provider, 'last_receipt', None)
            record['tokens'] = None
            if isinstance(receipt, dict) and receipt.get('context_digest') == digest(context):
                record['provider_receipt'] = copy.deepcopy(receipt)
                usage = receipt.get('usage')
                if (receipt.get('token_usage_complete') is True and isinstance(usage, dict) and
                        all(type(usage.get(k)) is int and usage[k] >= 0 for k in ('input_tokens', 'output_tokens'))):
                    record['tokens'] = usage['input_tokens']+usage['output_tokens']
            immutable_json(root/'calls'/str(index)/'receipt.json', record)
        if elapsed > max_seconds:
            raise ValueError('provider exceeded authoring time; response not admitted')
        return response
    extra_used = False
    def validated_call(kind, provider, context, validator):
        nonlocal extra_used
        while True:
            # Provider/transport/budget failures are not malformed model JSON.
            # They propagate with the existing adapter receipt, without retry.
            response = call(kind, provider, context)
            index = len(calls)-1
            try:
                validated = validator(response)
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                reason = '{}: {}'.format(type(exc).__name__, exc)[:1024]
                immutable_json(root/'calls'/str(index)/'validation.json',
                    {'status':'INVALID','response_digest':digest(response),'error':reason})
                if max_calls != 4 or extra_used or len(calls) >= max_calls:
                    raise
                extra_used = True
                context = dict(context, protocol_correction={
                    'invalid_response_digest':digest(response),'validation_error':reason,
                    'instruction':'Reissue the complete response using the original contract. Do not fill missing scientific values or claim approval. The failed call remains charged.'})
                kind = kind+'_protocol_correction'
            else:
                immutable_json(root/'calls'/str(index)/'validation.json',
                    {'status':'VALID','response_digest':digest(response)})
                return response, validated
    proposal, issues, status = None, [], 'UNRESOLVED'
    def take_extra():
        nonlocal extra_used
        if max_calls!=4 or extra_used:return False
        extra_used=True
        return True
    try:
        if protocol_version=='v2':
            proposal,issues,status=_author_v2(request,cited_sources,extractor,compiler,independent_reader,
                root,validated_call,take_extra)
        else:
            context = dict(extraction_contract(request), cited_sources=cited_sources)
            first, first_issues = validated_call('extract', extractor, context,
                                           lambda value: validate_extraction(request, value))
            # Deliberately no first reading, recipe, generated output or success story.
            blind, blind_issues = validated_call('independent_original_text_reading', independent_reader, context,
                                           lambda value: validate_extraction(request, value))
            issues = first_issues + blind_issues + compare_readings(first, blind)
            if issues and max_calls == 4 and not extra_used:
                # Recall the original text once. No runtime question, no hidden default.
                extra_used = True
                first, first_issues = validated_call('targeted_original_text_reread', extractor,
                dict(context, prior_extraction=first, issues=issues, independent_interpretation=blind),
                lambda value: validate_extraction(request, value))
                issues = first_issues+blind_issues+compare_readings(first, blind)
            immutable_json(root/'interpretations.json', {'first_or_revised': first, 'blind': blind,
            'issues': issues, 'agreement_is_ground_truth': False})
            if not issues:
                from .scene_verifier.predicates import PREDICATES
                response, (proposal, review) = validated_call('compile_registered_outlets', compiler, {'request': request, 'extraction': first,
                'request_digest':digest(request),'response_schema_version':'intent-compilation-v1',
                'tool_versions': TOOL_VERSIONS, 'predicate_cards': PREDICATES, 'cited_sources': cited_sources,
                'semantic_binding_contract': {'fields':['target','requirement_id','source'],
                    'target_roots':['checks[index].parameters','roles[id].count/mode/representations',
                                    'phases[id].start/end/max_sample_gap/time_tolerance/time_unit',
                                    'parameters[id].default/minimum/maximum/unit/override_allowed/required/type'],
                    'rule':'Every scalar leaf needs an exact binding to requirement value/allowed_deviation/frame/unit. Missing scientific values remain unresolved.'},
                'instruction': 'Return intent-compilation-v1 recipe, draft scene_package and semantic_bindings; do not approve, change values, scopes, stages or add scientific thresholds.'},
                lambda value: compile_draft(request, first, value))
                immutable_json(root/'production_proposal.draft.json', proposal)
                immutable_json(root/'definition_review.json', review)
                issues += review['definition_review']['issues']
                status = 'DRAFT_REQUIRES_OWNER_REVIEW'
    except Exception as exc:
        issues.append({'code': 'authoring_error', 'reason': '{}: {}'.format(type(exc).__name__, exc)})
    result = {'schema_version': 'text-authoring-result-v1', 'request_digest': digest(request), 'status': status,
              'protocol_version':protocol_version,'canonical_intent_ready':(root/'canonical_intent.json').is_file(),
              'calls': calls, 'agent_calls': len(calls), 'agent_seconds': elapsed, 'issues': issues,
              'agent_tokens': sum(c['tokens'] for c in calls) if calls and all(c['tokens'] is not None for c in calls) else None,
              'token_accounting': 'context-bound adapter receipts, not independently metered; unknown is not zero',
              'authoring_code_sha256': file_digest(__file__),
              'proposal_digest': digest(proposal) if proposal else None, 'execution_ready': False,
              'owner_intent_audit_generated': False, 'solver_executions': 0, 'asset_generation_calls': 0,
              'scope': 'Authoring only. Blind reader agreement and structural coverage never grant semantic truth or simulation PASS.'}
    immutable_json(root/'result.json', result)
    return result
