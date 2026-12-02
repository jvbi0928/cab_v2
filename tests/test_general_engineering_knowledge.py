"""Knowledge delivery/neutrality tests, not model learning or simulation proof."""
import copy
import json
import re

import pytest

from clothbenchagent.contracts.scene_package import canonical_bytes, digest
from clothbenchagent.general_engineering_knowledge import general_engineering_knowledge
from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from clothbenchagent.model_context import compact_context
from clothbenchagent.natural_workflows import contract as natural_context
from clothbenchagent.repository_investigation import investigation_context
from clothbenchagent.repository_probe_workflow import context as probe_context
from clothbenchagent.native_target_composition import context as target_context


def contexts(request):
    # No solver files or preset mapping needed to deliver the general layer.
    catalogue=dict(source_inventory={}, scope=dict(
        authority=dict(repository_root='/synthetic/authorized/source'),
        scope_digest='synthetic-source-identity', identity_coverage='approved_text_only',
        checkout_authorship='unclassified'))
    return [
        natural_context(request),
        investigation_context(request, catalogue),
        probe_context(request, catalogue, {}, [], {}),
        target_context(request, catalogue, {}, dict(fixture={}), {})
    ]


def test_versioned_guidance_is_fresh_bounded_data_and_not_verified_capability():
    first = general_engineering_knowledge()
    second = general_engineering_knowledge()
    content = dict(first)
    assert content.pop('content_digest') == digest(content)
    assert len(canonical_bytes(first)) < 16 * 1024
    assert first['role'] == 'guidance_not_task_answer_permission_or_acceptance_policy'
    assert 'not_measured_success' in first['evidence_status']
    assert 'externally_curated' in first['origin']
    assert len({x['id'] for x in first['lessons']}) == len(first['lessons']) == 16
    assert 'initialization_dissipation_and_release' in {x['id'] for x in first['lessons']}
    assert 'parameter_transfer_and_controls' in {x['id'] for x in first['lessons']}
    for lesson in first['lessons']:
        assert set(lesson) == {'id', 'when', 'guidance', 'evidence', 'avoid'}
        assert all(isinstance(value, str) and value.strip() for value in lesson.values())
    first['lessons'][0]['guidance'] = 'mutated caller data'
    first['usage'].append('not a shared authority change')
    assert general_engineering_knowledge() == second


def test_pack_contains_no_known_target_names_presets_paths_or_driver_payloads():
    pack = general_engineering_knowledge()
    content = json.dumps(pack, ensure_ascii=False).lower()
    # A finite regression tripwire, NOT a semantic proof of universality.
    for forbidden in ('cipc', 'c-ipc', 'jgsl', 'arcsim', 'garmentcode', 'pncg',
                      'stiffgipc', 'projectivefriction', '/home/', '/media/',
                      'femdiscreteshellbase', 'advance_one_time_step', 'initialize_oipc'):
        assert forbidden not in content
    assert not re.search(r'\b(?:b|s)\d{2}\b|\bmsc\b', content)
    assert not re.search(r'\d', json.dumps(pack['lessons']))
    assert not {'program', 'fixture', 'expected', 'adapter', 'registered_parameters',
                'source_refs', 'supports_requirements', 'scene_accepted'} & set(pack)


def test_same_general_pack_for_unrelated_requests_and_all_connected_contexts():
    requests = [dict(original_text=text) for text in (
        'A freely falling sheet with specified mesh spacing.',
        'A loose garment assembled from panels around a moving body.',
        'An unfamiliar material interacting with multiple moving objects.')]
    expected = general_engineering_knowledge()
    for request in requests:
        before = copy.deepcopy(request)
        for context in contexts(request):
            assert context['general_engineering_knowledge'] == expected
            assert context['request'] == request
        assert request == before


@pytest.mark.parametrize('index', range(4))
def test_exact_knowledge_survives_projection_and_initial_delivery(index):
    owner = contexts(dict(original_text='Synthetic protocol input, not an experiment.'))[index]
    before = copy.deepcopy(owner)
    reader = BoundedReader(compact_context(owner), dict(documentation_paths=[]))
    briefing = json.loads(initial_briefing(reader))
    delivered = briefing['context']['general_engineering_knowledge']
    assert delivered == general_engineering_knowledge()
    assert owner == before
    # It is not merely registered in a catalog but actually delivered in full.
    row = reader.read_one(dict(kind='context', path='/general_engineering_knowledge'))
    assert row['delivery_status'] == 'already_delivered'
    assert not briefing['files'] and not reader.delivered_lines


def test_knowledge_does_not_change_schemas_permissions_policies_or_checks():
    from clothbenchagent.text_scene_plan import contract as old_natural_contract
    request = dict(original_text='Synthetic exact task.')
    execution = dict(dt=.037)
    old = old_natural_contract(request, execution)
    new = natural_context(request, execution_policy=execution)
    new.pop('general_engineering_knowledge')
    assert new == old
    owner = contexts(request)[3]
    policy = dict(allowed_operations=['synthetic_read_only'])
    owner['execution_policy'] = policy
    owner['checks'] = [dict(mandatory=True, parameters=dict(tolerance=.00017))]
    before = copy.deepcopy(owner)
    reader = BoundedReader(compact_context(owner), dict(documentation_paths=[]))
    delivered = json.loads(initial_briefing(reader))['context']
    assert delivered['execution_policy'] == before['execution_policy']
    assert delivered['checks'] == before['checks'] and owner == before


def test_general_guidance_is_distinct_from_skill_treatment_and_repository_memory():
    owner = contexts(dict(original_text='Synthetic task.'))[3]
    assert owner['skill_mode'] == 'off'
    assert owner['verified_repository_knowledge'] == {}
    assert owner['general_engineering_knowledge']['content_digest']
    assert 'native solver lacks' in ' '.join(owner['general_engineering_knowledge']['usage'])
    assert 'only permits proposals' in ' '.join(owner['general_engineering_knowledge']['usage'])


def test_modified_lesson_changes_identity_without_changing_task_identity():
    owner = contexts(dict(original_text='Synthetic fixed task.'))[3]
    before_task = digest(owner['request'])
    before_context = digest(owner)
    changed = owner['general_engineering_knowledge']
    changed['lessons'][0]['guidance'] += ' New editorial revision.'
    prior = changed.pop('content_digest')
    assert digest(changed) != prior
    assert digest(owner) != before_context and digest(owner['request']) == before_task
