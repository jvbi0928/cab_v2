"""Scripted provider contract tests; no claim of natural-language model quality."""
import copy
import json

import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.intent_authoring import author_from_text, compile_draft, semantic_targets, source_units, validate_extraction
from clothbenchagent.scene_production import SEMANTIC_FIELDS
from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_production import authoring_fixture


def fixtures():
    old_request, proposal, _, _ = authoring_fixture()
    request = dict(old_request, source_refs=['original_text'])
    requirements = [{key: r[key] for key in SEMANTIC_FIELDS} for r in proposal['requirements']]
    for req in requirements:
        req['source_refs'] = ['original_text']
    coverage = [{'unit_id': u['unit_id'], 'classification': 'requirements',
                 'requirement_ids': [r['requirement_id'] for r in requirements], 'reason': 'Synthetic protocol units.'}
                for u in source_units(request['original_text'])]
    reading = {'schema_version': 'intent-extraction-v1', 'request_digest': digest(request),
               'requirements': requirements, 'coverage': coverage, 'unresolved': []}
    package = copy.deepcopy(proposal['scene_package'])
    package['definition_status'] = 'draft'
    package['sources']['original_text'] = {'visibility':'construction', 'kind':'original_text', 'description':request['original_text']}
    for req in package['requirements']:
        req['source_refs'] = ['original_text']
    compilation = {'schema_version':'intent-compilation-v1', 'request_digest':digest(request),
                   'recipe':proposal['recipe'], 'scene_package':package, 'semantic_bindings':[]}
    # The fixture is an explicitly authored synthetic protocol, not an NLP
    # inference. Its values are independent of any tested simulation output.
    for index, (target, value) in enumerate(semantic_targets(package)):
        rid = package['checks'][target[1]]['requirement_refs'][0] if target[0] == 'checks' else 'objects'
        req = next(r for r in requirements if r['requirement_id'] == rid)
        req['value']['fixture_field_'+str(index)] = copy.deepcopy(value)
        compilation['semantic_bindings'].append({'target':list(target), 'requirement_id':rid,
                                                  'source':['value','fixture_field_'+str(index)]})
    return request, reading, compilation


def invoke(tmp_path, extract=None, blind=None, compile_response=None, max_calls=4):
    request, reading, compilation = fixtures()
    def compiled(context):
        assert context['extraction']['requirements'] == reading['requirements']
        assert 'repository' not in context and 'tool_versions' in context
        return copy.deepcopy(compile_response or compilation)
    return author_from_text(request['original_text'], request['request_id'],
                            extract or (lambda _: copy.deepcopy(reading)), compiled,
                            blind or (lambda _: copy.deepcopy(reading)), tmp_path/'authoring', max_calls=max_calls)


def test_plain_text_entry_creates_draft_but_never_self_approves(tmp_path):
    result = invoke(tmp_path)
    assert result['status'] == 'DRAFT_REQUIRES_OWNER_REVIEW', result
    assert result['agent_calls'] == 3 and not result['execution_ready']
    assert result['solver_executions'] == result['asset_generation_calls'] == 0
    assert not result['owner_intent_audit_generated'] and result['agent_tokens'] is None
    proposal = json.loads((tmp_path/'authoring/production_proposal.draft.json').read_text())
    assert proposal['scene_package']['definition_status'] == 'draft'
    assert all(r['implementation_refs'] and r['verification_refs'] for r in proposal['requirements'])


def test_independent_reader_sees_original_not_candidate_answer(tmp_path):
    _, reading, _ = fixtures()
    def blind(context):
        assert 'requirements' not in context and 'recipe' not in context
        assert 'prior_extraction' not in context and context['request']['original_text']
        assert context['source_units']
        return reading
    assert invoke(tmp_path, blind=blind)['status'] == 'DRAFT_REQUIRES_OWNER_REVIEW'


def test_omitted_original_condition_triggers_one_bounded_reread(tmp_path):
    _, reading, _ = fixtures()
    calls = []
    def extract(context):
        calls.append(context)
        result = copy.deepcopy(reading)
        if len(calls) == 1:
            omitted = result['requirements'].pop()['requirement_id']
            for row in result['coverage']:
                row['requirement_ids'].remove(omitted)
        else:
            assert context['issues'] and context['prior_extraction']
        return result
    result = invoke(tmp_path, extract=extract)
    assert result['status'] == 'DRAFT_REQUIRES_OWNER_REVIEW'
    assert result['agent_calls'] == 4
    assert [c['kind'] for c in result['calls']][2] == 'targeted_original_text_reread'


def test_genuine_missing_value_is_not_filled_by_a_default(tmp_path):
    _, reading, _ = fixtures()
    reading['requirements'][0]['value'] = None
    reading['unresolved'] = ['Object dimensions and resolution not specified.']
    result = invoke(tmp_path, extract=lambda _: reading, blind=lambda _: reading)
    assert result['status'] == 'UNRESOLVED' and result['agent_calls'] == 3
    assert any(i['code'] == 'unresolved_requirement_value_or_domain' for i in result['issues'])
    assert not (tmp_path/'authoring/production_proposal.draft.json').exists()


def test_unclassified_original_sentence_is_not_counted_as_covered():
    request, reading, _ = fixtures()
    reading['coverage'] = []
    assert any(i['code'] == 'original_text_unit_omitted' for i in validate_extraction(request, reading))


@pytest.mark.parametrize('case', ['weaken', 'tighten', 'unknown_tool', 'stage', 'approval', 'missing_outlet'])
def test_compiler_may_not_change_obligations(case):
    request, reading, compilation = fixtures()
    if case == 'weaken': compilation['scene_package']['requirements'][0]['mandatory'] = False
    if case == 'tighten': compilation['scene_package']['requirements'].append({'requirement_id':'invented', 'mandatory':True, 'source_refs':['original_text']})
    if case == 'unknown_tool': compilation['recipe'][0]['tool_id'] = 'arbitrary_code'
    if case == 'stage': compilation['scene_package']['checks'][1]['stage'] = 'formal'
    if case == 'approval': compilation['scene_package']['definition_status'] = 'confirmed'
    if case == 'missing_outlet':
        for op in compilation['recipe']:
            op['requirement_refs'] = [r for r in op['requirement_refs'] if r != 'alignment']
    with pytest.raises(ValueError):
        compile_draft(request, reading, compilation)


@pytest.mark.parametrize('value', [.00001, .2])
def test_compiler_cannot_tighten_or_relax_a_tolerance(value):
    request, reading, compilation = fixtures()
    compilation['scene_package']['parameters']['tolerance']['default'] = value
    with pytest.raises(ValueError, match='weakened, tightened'):
        compile_draft(request, reading, compilation)


def test_compiler_cannot_shorten_the_formal_window():
    request, reading, compilation = fixtures()
    compilation['scene_package']['phases']['formal']['end'] = .1
    with pytest.raises(ValueError, match='weakened, tightened'):
        compile_draft(request, reading, compilation)


def test_model_exception_and_call_cost_retained(tmp_path):
    def fail(_):
        raise RuntimeError('provider unavailable')
    result = invoke(tmp_path, extract=fail)
    assert result['status'] == 'UNRESOLVED' and result['agent_calls'] == 1
    assert result['calls'][0]['status'] == 'ERROR' and result['agent_seconds'] >= 0
    assert (tmp_path/'authoring/calls/0/receipt.json').exists()


def test_source_units_keep_exact_chinese_offsets():
    text = '一块布，长 1 米。分辨率 64×64 个顶点；初始水平，随后自由下落。'
    assert all(text[u['span'][0]:u['span'][1]] == u['text'] for u in source_units(text))
    assert len(source_units(text)) == 3


@pytest.mark.parametrize('which', ['extract', 'blind'])
def test_invalid_schema_gets_one_charged_correction_without_unblinding(tmp_path, which):
    _, reading, _ = fixtures()
    contexts = []
    def malformed_then_correct(context):
        contexts.append(context)
        if which == 'blind':
            assert 'prior_extraction' not in context and 'independent_interpretation' not in context
        value = copy.deepcopy(reading)
        if len(contexts) == 1:
            value['type'] = 'invented_protocol'
        else:
            assert context['protocol_correction']['validation_error']
            assert 'requirements' not in context
        return value
    result = invoke(tmp_path, **{which:malformed_then_correct})
    assert result['status'] == 'DRAFT_REQUIRES_OWNER_REVIEW', result
    assert result['agent_calls'] == 4
    failed = 0 if which == 'extract' else 1
    folder = tmp_path/'authoring/calls'/str(failed)
    assert json.loads((folder/'response.json').read_text())['type'] == 'invented_protocol'
    assert json.loads((folder/'validation.json').read_text())['status'] == 'INVALID'


def test_repeated_invalid_protocol_is_not_retried_indefinitely(tmp_path):
    _, reading, _ = fixtures()
    reading['requirements'][0]['phase'] = 'simulation'
    result = invoke(tmp_path, extract=lambda _:reading)
    assert result['status'] == 'UNRESOLVED' and result['agent_calls'] == 2
    assert 'schema' in result['issues'][0]['reason']


def test_protocol_correction_and_semantic_reread_share_one_extra_call(tmp_path):
    _, reading, _ = fixtures()
    count = [0]
    def extract(context):
        count[0] += 1
        value = copy.deepcopy(reading)
        if count[0] == 1: value['type'] = 'invented'
        else: value['unresolved'] = ['Original source did not specify the dimensions.']
        return value
    result = invoke(tmp_path, extract=extract)
    assert result['status'] == 'UNRESOLVED' and result['agent_calls'] == 3
    assert not any(c['kind'] == 'targeted_original_text_reread' for c in result['calls'])


def test_three_call_budget_has_no_hidden_format_retry(tmp_path):
    result = invoke(tmp_path, extract=lambda _: {}, max_calls=3)
    assert result['status'] == 'UNRESOLVED' and result['agent_calls'] == 1
