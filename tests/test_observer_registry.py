"""Registry/control-plane tests do not claim any additional native support."""
import copy
from pathlib import Path

import pytest

from clothbenchagent.scene_verifier.observer_registry import (
    observer_manifest, observer_environment, validate_observer_plan, session_observer_identity,
)
from tests.test_scene_package_pipeline import tmp_path, session_fixture


CONFIG = {'adapter': 'cipc-native-v1', 'length_unit': 'm', 'center_definition': 'centroid'}


def test_fresh_shell_dispatch_is_explicit_and_old_environment_is_cleared(tmp_path):
    config=dict(adapter='cipc-shell-state-v1',length_unit='m',center_definition='bbox_center',effective_port='cipc-ie-fresh-shell-state-v1')
    manifest=validate_observer_plan(config)
    assert manifest['artifacts'][0]['path']=='observations/observations.jsonl'
    assert manifest['profile_observer_id']=='cipc_shell_state_v1'
    env=observer_environment(config,{'CBA_NATIVE_OBSERVATIONS':'1','CBA_EFFECTIVE_PORT':'bad'},tmp_path)
    assert env=={'CBA_EFFECTIVE_PORT':'cipc-ie-fresh-shell-state-v1'}
    assert observer_environment(None,env,tmp_path)=={}
    for replacement in [dict(effective_port='cipc-ie-gravity-only-v1'),dict(center_definition='centroid'),dict(length_unit='cm')]:
        with pytest.raises(ValueError):validate_observer_plan(dict(config,**replacement))


@pytest.mark.parametrize('config', [[], {}, {'adapter': 'unknown'},
    dict(CONFIG, env={'LD_PRELOAD': '/bad'}), dict(CONFIG, shell='echo bad'),
    dict(CONFIG, reader='arbitrary.module'), dict(CONFIG, length_unit='cm'),
    dict(CONFIG, center_definition='guess'), dict(CONFIG, adapter=[])])
def test_unknown_or_injected_configuration_fails_closed(config):
    with pytest.raises(ValueError):
        validate_observer_plan(config)


def test_legacy_cipc_contract_is_stable_and_manifest_copy_is_not_authority():
    manifest = validate_observer_plan(CONFIG)
    assert manifest['observer_id'] == 'cipc-native-v1'
    assert manifest['reader_id'] == 'cipc-native-jsonl-v1'
    assert manifest['execution_modes'] == ['cpu']
    manifest['execution_modes'].append('gpu')
    assert observer_manifest('cipc-native-v1')['execution_modes'] == ['cpu']


def test_no_inherited_observer_or_output_environment_and_no_arbitrary_delta(tmp_path):
    env = {'OTHER': 'keep', 'CBA_NATIVE_OBSERVATIONS': '1', 'CBA_LENGTH_UNIT': 'km',
           'CBA_CENTER_DEFINITION': 'guess', 'CIPC_OUTPUT_FOLDER': '/bad'}
    clean = observer_environment(None, env, tmp_path)
    assert clean == {'OTHER': 'keep'}
    on = observer_environment(CONFIG, env, tmp_path)
    assert on == dict(OTHER='keep', CBA_NATIVE_OBSERVATIONS='1', CBA_LENGTH_UNIT='m',
                     CBA_CENTER_DEFINITION='centroid', CIPC_OUTPUT_FOLDER=str(tmp_path.resolve()))
    assert env['CBA_LENGTH_UNIT'] == 'km'


def test_registry_identity_is_archived_by_real_session_path(tmp_path):
    from clothbenchagent.scene_verifier.session import SceneSession
    prior = session_fixture(tmp_path)
    plan = copy.deepcopy(prior.plan)
    plan['native_observer'] = CONFIG
    session = SceneSession(tmp_path/'registered', prior.instance, prior.files,
                           prior.mapping_definition, prior.capabilities, plan,
                           prior.repository_root, skill_mode='off')
    result = session.run()
    assert result['status'] == 'ACCEPTED', result
    for execution in session.executions:
        assert execution['observer_identity']['observer_id'] == 'cipc-native-v1'
        assert execution['observer_identity']['profile_binding'] == 'legacy_unprofiled'
    assert result['observer_identity'] == session.executions[-1]['observer_identity']
    assert (session.root/'native_observer_manifest.json').is_file()


def test_declaring_profile_reference_cannot_silently_fall_back_to_legacy(tmp_path):
    session = session_fixture(tmp_path)
    session.plan['native_observer'] = CONFIG
    session.plan['repository_profile'] = {'profile_id': 'not_registered'}
    result = session.run()
    assert result['status'] == 'ERROR' and result['solver_executions'] == 0


def profiled_fixture(tmp_path):
    from tests.test_repository_profile import _fixture
    from clothbenchagent.contracts.repository_profile import register_repository_profile
    profile, roots, source = _fixture(tmp_path)
    profile['repository']['repository_id'] = 'codim_ipc'
    observer = profile['observers'].pop('observer')
    observer['reader_id'] = 'cipc_native_jsonl'
    observer['configuration_fields'] = {key: {'type': 'string', 'required': True,
        'allowed_values': [value], 'unit': None, 'meaning': 'Synthetic config contract'}
        for key, value in CONFIG.items()}
    profile['observers']['cipc_native_v1'] = observer
    profile['metrics']['metric']['reader_id'] = observer['reader_id']
    receipt = register_repository_profile(profile, tmp_path/'registry', roots)
    reference = {'registry_root': str(tmp_path/'registry'), 'profile_id': profile['profile_id'],
        'profile_version': profile['profile_version'], 'profile_digest': receipt['profile_digest'],
        'roots': {key: str(value) for key, value in roots.items()},
        'observer_key': 'cipc_native_v1', 'build_id': 'cpu'}
    plan = {'native_observer': CONFIG, 'repository_profile': reference,
        'stages': {'loaded': {'sources': [{'adapter_id': 'cipc-native-jsonl-v1',
                    'path': 'native/observations.jsonl', 'origin': 'runtime_export'}]}}}
    files = {'binary': {'category': 'library', 'path': str(roots['framework']/'solver.so')}}
    return plan, roots, source, files


def test_registered_profile_identity_requires_current_evidence_and_binary(tmp_path):
    plan, roots, source, files = profiled_fixture(tmp_path)
    identity = session_observer_identity(plan, roots['repository'], files)
    assert identity['profile_binding'] == 'registered'
    assert identity['supported_backend'] == 'cpu'
    assert 'actual_backend' not in identity  # build compatibility != runtime proof
    with pytest.raises(ValueError, match='binary absent'):
        session_observer_identity(plan, roots['repository'], {})
    source.write_text(source.read_text() + '\n# changed source\n')
    with pytest.raises(ValueError, match='evidence is no longer valid'):
        session_observer_identity(plan, roots['repository'], files)


@pytest.mark.parametrize('bad', ['reader', 'profile_digest', 'repo', 'build', 'observer', 'config', 'extension'])
def test_profile_registry_dispatch_rejects_mismatched_identity(tmp_path, bad):
    plan, roots, _, files = profiled_fixture(tmp_path)
    repository = roots['repository']
    if bad == 'reader': plan['stages']['loaded']['sources'][0]['adapter_id'] = 'runtime-json-v1'
    elif bad == 'profile_digest': plan['repository_profile']['profile_digest'] = '0'*64
    elif bad == 'repo': repository = tmp_path/'other'
    elif bad == 'build': plan['repository_profile']['build_id'] = 'gpu'
    elif bad == 'observer': plan['repository_profile']['observer_key'] = 'arbitrary.module'
    elif bad == 'config': plan['native_observer'] = dict(CONFIG, center_definition='bbox_center')
    else: plan['stages']['loaded']['extensions'] = [{'sources': []}]
    with pytest.raises(ValueError):
        session_observer_identity(plan, repository, files)
