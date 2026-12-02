"""Source-contract/routing tests; synthetic fixtures, not physics evidence."""
import copy
import json

import pytest

from clothbenchagent.capability_graph.operations import (CONTRACT, MODE_OPERATION,
    contract_context, validate_operations, repair_capability_check_ids)
from clothbenchagent.capability_graph.adapter_check import validate_mapping_bindings
from clothbenchagent.scene_verifier.skill_handoff import select_procedures
from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_construction import build_fixture, construction_proposal
from tests.test_inventory_mode_routing import mode_failure, inventory_issue
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import MODES
from tests.test_scene_package_pipeline import session_fixture, proposal_fixture


def declare(proposal):
    proposal['mapping']['capability_contract_version'] = CONTRACT
    proposal['capabilities']['capability_contract_version'] = CONTRACT
    for node in proposal['capabilities']['capabilities']:
        node['operations'] = {MODE_OPERATION: {'field_path': node['field_path'],
            'modes': node['modes'], 'source_refs': copy.deepcopy(node['source_refs']),
            'argument': 'Synthetic observation fixture; not native solver evidence.'}}
    for binding in proposal['mapping']['roles'].values():
        binding['verified_operations'] = [MODE_OPERATION]
    return proposal


@pytest.mark.parametrize('mode', ['on', 'off'])
def test_operations_are_validated_identically_with_skill_on_and_off(tmp_path, mode):
    owner = build_fixture(tmp_path, skill_mode=mode)
    seen = []
    def provider(c):
        seen.append(c)
        return declare(construction_proposal(owner, c))
    result = owner.run(provider)
    assert result['status'] == 'BUILT', result
    assert seen[0]['capability_contract'] == contract_context()


@pytest.mark.parametrize('native_mode', MODES)
def test_operation_vocabulary_matches_frozen_task_modes(tmp_path, native_mode):
    owner = build_fixture(tmp_path)
    candidate = owner.namespace/'mode_contract_test'
    proposal = declare(construction_proposal(owner, owner.context(candidate)))
    candidate.mkdir()
    for name, text in proposal['files'].items():
        (candidate/owner.policy['files'][name]['path']).write_text(text)
    instance = copy.deepcopy(owner.instance)
    for role in instance['roles'].values():
        role['mode'] = native_mode
    for node in proposal['capabilities']['capabilities']:
        node['modes'] = [native_mode]
        node['operations'][MODE_OPERATION]['modes'] = [native_mode]
    validate_operations(instance, proposal['mapping'], proposal['capabilities'], owner.repository,
                        {r: [MODE_OPERATION] for r in instance['roles']})
    for node in proposal['capabilities']['capabilities']:
        node['operations'][MODE_OPERATION]['modes'] = ['invented_mode']
    with pytest.raises(ValueError):
        validate_operations(instance, proposal['mapping'], proposal['capabilities'], owner.repository)


@pytest.mark.parametrize('bad', ['missing_version', 'different_version', 'tag_only',
    'no_argument', 'no_refs', 'wrong_line', 'wrong_hash', 'wrong_field', 'wrong_mode', 'unknown_operation'])
def test_operation_claim_without_matching_source_contract_is_rejected(tmp_path, bad):
    owner = build_fixture(tmp_path, calls=1)
    def provider(c):
        p = declare(construction_proposal(owner, c))
        b = next(iter(p['mapping']['roles'].values()))
        node = p['capabilities']['capabilities'][0]
        op = node['operations'][MODE_OPERATION]
        if bad == 'missing_version': p['mapping'].pop('capability_contract_version')
        elif bad == 'different_version': p['capabilities']['capability_contract_version'] = 'unknown'
        elif bad == 'tag_only':
            node['operations'] = {}
            node['features'].append(MODE_OPERATION)
        elif bad == 'no_argument': op['argument'] = ''
        elif bad == 'no_refs': op['source_refs'] = []
        elif bad == 'wrong_line': op['source_refs'][0]['line'] = 999999
        elif bad == 'wrong_hash': op['source_refs'][0]['sha256'] = 'stale'
        elif bad == 'wrong_field': op['field_path'] = 'unrelated'
        elif bad == 'wrong_mode': op['modes'] = ['static']
        else: node['operations']['invented@9'] = copy.deepcopy(op)
        return p
    result = owner.run(provider, True)
    assert result['status'] == 'BUDGET_EXHAUSTED', result
    assert result['solver_executions'] == 0


def test_mode_route_uses_only_implicated_role_and_never_a_free_text_alias():
    report, mapping = mode_failure()
    mapping['capability_contract_version'] = CONTRACT
    issue = inventory_issue(report)
    binding = mapping['roles']['cloth']
    # Source admission is tested above; this test concerns selector behavior.
    binding['verified_operations'] = [MODE_OPERATION]
    issue['binding_refs'] = [mapping['roles'][r['role']] for r in issue['inventory_expectations']]
    result = select_procedures({'issues': [issue]}, mapping)[0]
    assert result['selected_skill_ids'] == ['mapping.object_mode@1.0']
    assert repair_capability_check_ids({'issues': [issue]}, mapping) == {'objects'}
    binding['verified_operations'] = []
    binding['verified_features'] = [MODE_OPERATION, 'motion_driver']
    assert not select_procedures({'issues': [issue]}, mapping)[0]['eligible']
    assert repair_capability_check_ids({'issues': [issue]}, mapping) == set()


def test_new_operation_does_not_authorize_arbitrary_motion_or_bad_inventory():
    report, mapping = mode_failure()
    mapping['capability_contract_version'] = CONTRACT
    issue = inventory_issue(report)
    for b in mapping['roles'].values(): b['verified_operations'] = [MODE_OPERATION]
    issue['binding_refs'] = list(mapping['roles'].values())
    issue['observed'][0]['state']['present'] = False
    assert not select_procedures({'issues': [issue]}, mapping)[0]['eligible']


@pytest.mark.parametrize('mode', ['on', 'off'])
def test_required_operation_gap_is_reported_before_build_and_can_be_resubmitted(tmp_path, mode):
    template = build_fixture(tmp_path, skill_mode=mode, calls=2)
    policy = copy.deepcopy(template.policy)
    policy['required_operations'] = {r: [MODE_OPERATION] for r in template.instance['roles']}
    owner = SceneConstruction(tmp_path/'required_build', template.instance, template.repository, policy, mode)
    seen = []
    def provider(c):
        seen.append(c)
        p = construction_proposal(owner, c)
        if len(seen) == 1: return p
        assert 'operation contract' in c['construction_feedback']['reason']
        assert not (owner.root/'scene_run').exists()
        return declare(p)
    result = owner.run(provider)
    assert result['status'] == 'BUILT' and result['agent_calls'] == 2
    assert seen[0]['capability_contract']['required_by_role'] == policy['required_operations']
    assert load(owner.root/'admissions/1.json')['status'] == 'REJECTED'


@pytest.mark.parametrize('response', ['investigation', 'unauthorized_patch'])
def test_missing_skill_capability_allows_readonly_investigation_but_no_patch(tmp_path, response):
    template = session_fixture(tmp_path, offset=1)
    mapping = copy.deepcopy(template.mapping_definition)
    for b in mapping['roles'].values(): b['verified_features'] = []
    owner = SceneSession(tmp_path/'gap_run', template.instance, template.files, mapping,
                         template.capabilities, template.plan, template.repository_root, skill_mode='on')
    before = load(owner.files['config']['path'])
    seen = []
    def provider(c):
        seen.append(c)
        assert c['investigation_only'] is True
        if response == 'unauthorized_patch': return proposal_fixture(owner, c, 0)
        return {'type': 'investigation', 'findings': 'synthetic missing capability metadata'}
    result = owner.run(provider)
    assert result['status'] == 'FAIL' and result['agent_calls'] == 1
    assert result['repair_attempts'] == 0 and result['solver_executions'] == 1
    assert load(owner.files['config']['path']) == before
    event = next(e for e in owner.events if e['event'] == 'capability_investigation')
    assert event['details']['accepted_as_investigation'] == (response == 'investigation')
