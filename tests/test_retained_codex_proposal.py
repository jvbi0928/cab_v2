import copy
import pytest

from tools.continue_codex_msc_proposal import relocate_references


def sample():
    return {'files': {'driver': 'print(1)\n', 'config': '{}'},
            'mapping': {'roles': {'ball': {'mode': 'free_dynamics'}}},
            'capabilities': {'capabilities': [{'source_refs': [
                {'path': 'old/call_1/driver.py', 'sha256': 'unchanged', 'line': 1, 'symbol': 'print'},
                {'path': 'clothbenchagent/cipc_scene_driver.py', 'sha256': 'source'}]}]}}


def test_relocation_only_moves_generated_source_reference():
    original = sample()
    frozen = copy.deepcopy(original)
    answer, changes = relocate_references(original, 'old/call_1', 'new/call_1',
                                         {'driver': {'path': 'driver.py'}, 'config': {'path': 'config.json'}})
    assert original == frozen
    assert answer['files'] == original['files']
    assert answer['mapping'] == original['mapping']
    refs = answer['capabilities']['capabilities'][0]['source_refs']
    assert refs[0] == dict(original['capabilities']['capabilities'][0]['source_refs'][0], path='new/call_1/driver.py')
    assert refs[1] == original['capabilities']['capabilities'][0]['source_refs'][1]
    assert changes == [{'old': 'old/call_1/driver.py', 'new': 'new/call_1/driver.py'}]


def test_relocation_rejects_unapproved_generated_reference():
    original = sample()
    with pytest.raises(ValueError, match='approved generated file'):
        relocate_references(original, 'old/call_1', 'new/call_1', {'config': {'path': 'config.json'}})
