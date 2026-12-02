import copy

import pytest

from clothbenchagent.contracts.scene_package import instantiate_task, validate_scene_package
from clothbenchagent.scene_verifier.checks import evaluate_checks, build_diagnostic_feedback
from tests.test_scene_package_pipeline import package_fixture, registered, mapping_fixture, observations_fixture, status


def package():
    value = package_fixture()
    value['schema_version'] = '1.1'
    condition = {'rule': 'role_mode_in@1', 'role': 'cloth', 'allowed': ['static'], 'source_refs': ['fixture_protocol']}
    value['requirements'].append({'requirement_id': 'static_only', 'mandatory': True,
        'source_refs': ['fixture_protocol'], 'applicability': condition})
    value['checks'].append({'check_id': 'static_only', 'requirement_refs': ['static_only'],
        'predicate_id': 'boundary.component_stationary', 'predicate_version': '1.0',
        'subjects': ['cloth'], 'stage': 'probe', 'phase_ref': 'probe',
        'parameters': {'tolerance': .001, 'unit': 'm'}, 'evidence_requirements': ['vertex_positions'],
        'mandatory': True, 'dependencies': ['objects'], 'source_refs': ['fixture_protocol'], 'applicability': condition})
    return value


def test_explicit_frozen_conditional_requirement_can_be_na_without_missing_data_pass():
    instance = instantiate_task(registered(package()))
    assert instance['schema_version'] == '1.1'
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    report = evaluate_checks(instance, bundle, mapping, 'formal')
    assert status(report, 'static_only') == 'NOT_APPLICABLE'
    assert report['summary']['stage_pass']
    assert not build_diagnostic_feedback(report)['issues']


def test_applicable_but_missing_observations_stays_unavailable():
    value = package()
    value['roles']['cloth']['mode'] = 'static'
    instance = instantiate_task(registered(value))
    mapping = mapping_fixture(instance)
    mapping['roles']['cloth']['mode'] = 'static'
    bundle = observations_fixture(instance, mapping)
    for row in bundle['observations']:
        if row['kind'] == 'object_state' and row['subjects'] == ['cloth-runtime']:
            row['value']['mode'] = 'static'
    report = evaluate_checks(instance, bundle, mapping, 'probe')
    assert status(report, 'static_only') == 'UNAVAILABLE'
    assert not report['summary']['stage_pass']


@pytest.mark.parametrize('bad', ['legacy', 'no_requirement_condition', 'wrong_predicate', 'no_inventory',
                               'unknown_rule', 'bad_domain', 'source'])
def test_na_cannot_be_used_as_an_unreviewed_escape_hatch(bad):
    value = package()
    if bad == 'legacy': value['schema_version'] = '1.0'
    elif bad == 'no_requirement_condition': del value['requirements'][-1]['applicability']
    elif bad == 'wrong_predicate': value['checks'][-1]['predicate_id'] = 'interaction.contact_occurrence'
    elif bad == 'no_inventory': value['checks'][0]['mandatory'] = False
    elif bad == 'unknown_rule': value['checks'][-1]['applicability']['rule'] = 'missing_evidence_means_na'
    elif bad == 'bad_domain': value['checks'][-1]['applicability']['allowed'] = ['free_dynamics']
    else: value['checks'][-1]['applicability']['source_refs'] = ['invented']
    assert not validate_scene_package(value)['definition_valid']


def test_wrong_actual_mode_is_still_caught_despite_na_conditional_check():
    instance = instantiate_task(registered(package()))
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    for row in bundle['observations']:
        if row['kind'] == 'object_state' and row['subjects'] == ['cloth-runtime']:
            row['value']['mode'] = 'static'
    report = evaluate_checks(instance, bundle, mapping, 'formal')
    assert status(report, 'static_only') == 'NOT_APPLICABLE'
    assert status(report, 'objects') == 'FAIL'
    assert not report['summary']['stage_pass']
