import copy

import pytest

from clothbenchagent.capability_graph.native_binding import validate_native_task_binding, enforce_observation_semantics
from clothbenchagent.contracts.strict_io import content_hash
from clothbenchagent.scene_verifier.observer_registry import observer_manifest
from tests.test_scene_package_pipeline import tmp_path, instance_fixture, mapping_fixture, observations_fixture, status
from tests.test_repository_profile import _fixture


def fixture(tmp_path):
    instance = instance_fixture()
    mapping = mapping_fixture(instance)
    profile, roots, _ = _fixture(tmp_path)
    manifest = observer_manifest('cipc-native-v1')
    metric = profile['metrics'].pop('metric')
    metric.update(reader_id=manifest['profile_reader_id'], supported_predicates=['interaction.contact_occurrence@1.0'])
    profile['metrics']['contact_count'] = metric
    for name, category in [('load', 'asset_loader'), ('transform', 'coordinates_units'),
                           ('motion', 'time_motion'), ('contact', 'contact')]:
        profile['interfaces'][name] = dict(profile['interfaces']['state'], category=category, native_binding=name+'.native')
    ops = {'objects': ('asset.load@1', 'load'), 'alignment': ('geometry.transform@1', 'transform'),
           'motion': ('motion.drive@1', 'motion'), 'contact': ('contact.enable@1', 'contact'),
           'final_contact': ('contact.enable@1', 'contact')}
    entries = []
    source = profile['source_refs']['anchor']
    ref = {key: source[key] for key in ('path', 'sha256', 'line', 'symbol')}
    for check in instance['checks']:
        cid = check['check_id']
        op, interface = ops[cid]
        entries.append({'requirement_id': cid, 'gap': None,
            'operations': [{'operation_id': op, 'interface_id': interface,
                'native_binding': profile['interfaces'][interface]['native_binding'], 'call_stage': 'initialize',
                'effect_chain': [{'action': 'native_update', 'source_ref_ids': ['anchor']}],
                'source_refs': [ref], 'effective_check_ids': [cid]}],
            'observations': [{'check_id': cid, 'interface_id': 'state', 'observer_key': 'cipc_native_v1',
                'reader_id': manifest['reader_id'], 'evidence_kinds': check['evidence_requirements'],
                'metric_id': check['parameters'].get('metric')}]})
    mapping['native_binding'] = {'schema_version': 'native-task-binding-v1', 'profile_digest': content_hash(profile),
                                  'requirements': entries}
    return instance, mapping, profile, manifest, roots


def test_source_bound_readiness_is_not_runtime_acceptance(tmp_path):
    instance, mapping, profile, manifest, roots = fixture(tmp_path)
    report = validate_native_task_binding(instance, mapping, profile, manifest, roots['repository'])
    assert report['ready'], report
    assert set(report['check_semantics']) == {c['check_id'] for c in instance['checks']}
    assert all(value['status'] == 'ready' for value in report['axes'].values())
    assert 'runtime checks still mandatory' in report['validation_level']


def test_execution_clock_requires_real_time_operation_not_export_only(tmp_path):
    instance,mapping,profile,manifest,roots=fixture(tmp_path)
    check=instance['checks'][0]
    check.update(predicate_id='execution.stage_policy',parameters={'advance_physics':False},evidence_requirements=['execution_state'])
    entry=mapping['native_binding']['requirements'][0]
    op=entry['operations'][0]
    op.update(operation_id='time.configure@1',interface_id='motion',native_binding=profile['interfaces']['motion']['native_binding'])
    entry['observations'][0]['evidence_kinds']=['execution_state']
    assert validate_native_task_binding(instance,mapping,profile,manifest,roots['repository'])['ready']
    op.update(operation_id='observation.export@1',interface_id='state',native_binding=profile['interfaces']['state']['native_binding'])
    assert not validate_native_task_binding(instance,mapping,profile,manifest,roots['repository'])['ready']


@pytest.mark.parametrize('bad,axis', [('missing', 'adaptation'), ('unverified', 'capability'),
    ('no_operation', 'adaptation'), ('effect', 'adaptation'), ('stage', 'adaptation'),
    ('no_observation', 'observation'), ('reader', 'observation'), ('metric', 'observation'),
    ('export_only', 'adaptation'), ('source', 'adaptation')])
def test_native_readiness_axes_keep_distinct_gaps(tmp_path, bad, axis):
    instance, mapping, profile, manifest, roots = fixture(tmp_path)
    entries = mapping['native_binding']['requirements']
    if bad == 'missing': entries.pop()
    elif bad == 'unverified':
        profile['interfaces']['load']['status'] = 'partial'
        mapping['native_binding']['profile_digest'] = content_hash(profile)
    elif bad == 'no_operation': entries[0]['operations'] = []
    elif bad == 'effect': entries[0]['operations'][0]['effect_chain'] = []
    elif bad == 'stage': entries[0]['operations'][0]['call_stage'] = 'guess'
    elif bad == 'no_observation': entries[0]['observations'] = []
    elif bad == 'reader': entries[0]['observations'][0]['reader_id'] = 'runtime-json-v1'
    elif bad == 'metric': entries[-1]['observations'][0]['metric_id'] = 'force'
    elif bad == 'export_only': entries[0]['operations'][0].update(operation_id='observation.export@1', interface_id='state', native_binding=profile['interfaces']['state']['native_binding'])
    else: entries[0]['operations'][0]['source_refs'][0]['sha256'] = '0'*64
    report = validate_native_task_binding(instance, mapping, profile, manifest, roots['repository'])
    assert not report['ready']
    assert report['axes'][axis]['gaps']


def test_native_check_cannot_use_generic_json_claiming_native_basis(tmp_path):
    from clothbenchagent.scene_verifier.checks import evaluate_checks
    instance, mapping, profile, manifest, roots = fixture(tmp_path)
    semantics = validate_native_task_binding(instance, mapping, profile, manifest, roots['repository'])['check_semantics']
    bundle = observations_fixture(instance, mapping)
    assert status(evaluate_checks(instance, bundle, mapping, 'formal'), 'objects') == 'UNAVAILABLE'
    for row in bundle['observations']:
        row['raw_refs'][0]['adapter_id'] = 'runtime-json-v1'
    report = evaluate_checks(instance, bundle, mapping, 'formal', semantic_bindings=semantics)
    assert status(report, 'objects') == 'ERROR'
    # Only an owner-verified reader supplies this identity in real extraction.
    for row in bundle['observations']:
        row['raw_refs'][0]['adapter_id'] = manifest['reader_id']
    assert evaluate_checks(instance, bundle, mapping, 'formal', semantic_bindings=semantics)['summary']['stage_pass']


def test_metric_definition_controls_units_and_quantity(tmp_path):
    instance, mapping, profile, manifest, roots = fixture(tmp_path)
    semantic = validate_native_task_binding(instance, mapping, profile, manifest, roots['repository'])['check_semantics']['contact']
    raw = {'kind': 'contact', 'metric': 'force', 'unit': 'N', 'raw_refs': [{'adapter_id': manifest['reader_id']}]}
    with pytest.raises(ValueError, match='metric/unit'):
        enforce_observation_semantics(semantic, [raw])


def test_verified_small_asset_interface_cannot_claim_other_task_scope(tmp_path):
    instance, mapping, profile, manifest, roots = fixture(tmp_path)
    profile['interfaces']['load']['scope_constraints'] = {
        'package_ids': ['independent_other_package'], 'asset_sha256_allowlist': ['0'*64]}
    mapping['native_binding']['profile_digest'] = content_hash(profile)
    result = validate_native_task_binding(instance, mapping, profile, manifest, roots['repository'])
    assert not result['ready']
    assert any('outside verified' in item['reason'] for item in result['issues'])


def test_public_native_context_does_not_export_private_runs_or_examples(tmp_path):
    from clothbenchagent.capability_graph.native_binding import native_binding_contract
    instance, mapping, profile, manifest, roots = fixture(tmp_path)
    profile['native_examples']['secret_target'] = {'private_driver': 'hidden solution'}
    profile['artifacts']['private_answer'] = {'path': 'secret_successful_configuration'}
    context = native_binding_contract(profile, manifest)
    assert 'artifacts' not in context and 'native_examples' not in context
    assert 'hidden solution' not in str(context) and 'secret_successful_configuration' not in str(context)
