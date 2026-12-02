"""Historical inspection cannot relax live workspace execution integrity."""
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create
from clothbenchagent.workspace_archive import ArchivedReadOnlyWorkspace
from clothbenchagent.contracts.scene_package import file_digest


def test_archive_validates_original_bytes_and_forbids_execution(tmp_path):
    w=create(tmp_path/'w','Synthetic archive')
    archived=ArchivedReadOnlyWorkspace(w.root);archived.verify()
    for method,args in ((archived.dispatch,('call',{'op':'list','path':'work'})),
        (archived.start_job,(['python3'],1)),(archived._perform,({'op':'write'},))):
        with pytest.raises(ValueError,match='read-only'):method(*args)
    assert not w.jobs() and not list((w.owner/'tools').iterdir())
    with (w.owner/'frozen_implementation.zip').open('ab') as stream:stream.write(b'harmless zip trailer')
    # An append-only zip trailer is not a changed executable file; content
    # verification is by exact entry inventory+bytes. External review binding
    # additionally protects the archive's entire bytes.
    archived.verify()


def test_archive_rejects_changed_source(tmp_path):
    source=tmp_path/'src';source.mkdir();(source/'example.py').write_text('value = 1\n')
    w=create(tmp_path/'w','Synthetic source',sources={'example':str(source)})
    (w.root/'source/example/example.py').write_text('value = 2\n')
    with pytest.raises(ValueError,match='source snapshot changed'):ArchivedReadOnlyWorkspace(w.root).verify()


def component_archive(tmp_path):
    import json
    from clothbenchagent.agent_workspace import ROOT
    w=create(tmp_path/'w','Synthetic historical component observation')
    dep=tmp_path/'external.txt';dep.write_text('external data')
    name='clothbenchagent/workspace_failure_playback.py';framework=ROOT/name
    # Explicit synthetic registration; no old experiment authority is edited.
    w.authority['components']=dict(schema_version='workspace-components-v1',files={
        str(framework):w.authority['implementation'][name],str(dep):file_digest(dep)})
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    return w,framework,dep


def test_archive_component_observation_uses_verified_archive_but_live_stays_strict(tmp_path,monkeypatch):
    from clothbenchagent import workspace_components
    w,framework,dep=component_archive(tmp_path)
    real=workspace_components.file_digest
    monkeypatch.setattr(workspace_components,'file_digest',lambda p:'0'*64 if str(p)==str(framework) else real(p))
    with pytest.raises(ValueError,match='dependency changed'):w.verify_component_observations()
    archived=ArchivedReadOnlyWorkspace(w.root);archived.verify_component_observations()
    with pytest.raises(ValueError,match='read-only'):archived.dispatch('x',dict(op='component_exec'))
    dep.write_text('changed external runtime or asset')
    with pytest.raises(ValueError,match='unarchived component dependency'):archived.verify_component_observations()


def test_archive_component_hash_must_match_actual_verified_implementation(tmp_path):
    import json
    w,framework,dep=component_archive(tmp_path)
    w.authority['components']['files'][str(framework)]='0'*64
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    with pytest.raises(ValueError,match='identities disagree'):
        ArchivedReadOnlyWorkspace(w.root).verify_component_observations()
