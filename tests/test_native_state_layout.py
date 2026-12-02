import copy
from pathlib import Path
import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.repository_profile import validate_repository_profile
from clothbenchagent.scene_verifier.native_state import state_layout,validate_state_reference
from clothbenchagent.scene_verifier.observer_registry import observer_manifest


def profile():
    return load(Path(__file__).resolve().parents[1]/'clothbenchagent/repository_profiles/cipc_cpu_state_20261104.json')


def test_typed_cpu_profile_does_not_assert_configuration_is_effective():
    p = profile()
    reference = p['builds']['isolated_cpu_double']['backend']['state_contract']
    layout = validate_state_reference(reference,p,'cpu')
    assert layout['reader_id']=='cipc-native-jsonl-v1'
    assert all(not state['host_configuration_edit_is_effective_proof'] for state in layout['states'])
    assert validate_repository_profile(p)['definition_valid']


@pytest.mark.parametrize('change',['definition','source','unbound_anchor','artifact','backend','unknown','extra'])
def test_state_contract_does_not_accept_invented_buffers_or_unverified_sources(change):
    p = profile()
    reference = p['builds']['isolated_cpu_double']['backend']['state_contract']
    if change=='definition': reference['definition_digest']='0'*64
    elif change=='source': p['source_refs']['runtime_snapshot']['sha256']='0'*64
    elif change=='unbound_anchor': reference['source_refs']=['native_capture']
    elif change=='artifact': reference['validation_artifact_ids']=[]
    elif change=='backend': p['builds']['isolated_cpu_double']['backend']['actual']='gpu'
    elif change=='unknown': reference['registration_id']='self_reported_gpu'
    else: reference['trust_me_synced']=True
    assert not validate_repository_profile(p)['definition_valid']


def test_gpu_mirror_and_effect_contract_are_explicit_and_copy_is_not_authority():
    layout = observer_manifest('stiffgipc-device-v1')['state_contract']
    assert layout['backend']=='gpu'
    assert 'blocking_H2D_before_solver' in layout['effect_order']
    for state in layout['states']:
        assert state['authoritative_owner']=='cuda_device'
        assert state['read_mode']=='fresh_device_readback'
        assert not state['mirrors'][0]['renderer_cache_may_substitute']
        assert state['mirrors'][0]['generation_match_required']
    before = digest(layout)
    layout['states'][0]['mirrors'][0]['generation_match_required']=False
    assert digest(state_layout('stiffgipc-device-state-v1'))==before


def test_legacy_profiles_do_not_gain_typed_state_approval():
    p = profile()
    del p['builds']['isolated_cpu_double']['backend']['state_contract']
    assert validate_repository_profile(p)['definition_valid']
    assert 'state_contract' not in p['builds']['isolated_cpu_double']['backend']
