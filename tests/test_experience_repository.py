"""Existing profile/notes are references, never target programs or new proofs."""
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_profile import _fixture
from tests.test_workspace_investigation import parameter_workspace,citation
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.repository_profile import register_repository_profile
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.experience.repository import import_profile
from clothbenchagent.workspace_knowledge import search,get,remember


def test_repository_notes_participate_in_unified_lookup_without_historical_snapshot(tmp_path):
    w=parameter_workspace(tmp_path)
    immutable_json(w.work/'note.json',dict(topic='units',claim='Synthetic units reference',scope='Source quotation only.',
        limitations='Not physics evidence.',sources=[citation(w)]))
    remember(w,'work/note.json')
    result=search(w,'units');assert len(result['matches'])==1
    item=result['matches'][0]
    assert item['card']['kind']=='repository_fact' and item['card']['status']=='observed'
    assert get(w,item['card_id'])==item
    w.authority['native']={'different_identity':True}
    result=search(w,'units');assert not result['matches'] and result['unavailable_repository_references']


def test_existing_registry_facts_reused_only_on_matching_build_and_unchanged_evidence(tmp_path):
    profile,roots,source=_fixture(tmp_path)
    registry=tmp_path/'registry';register_repository_profile(profile,registry,roots)
    w=create(tmp_path/'workspace','Synthetic reference query, no simulation.')
    w.authority['native']=dict(identity=dict(binary_sha256=profile['builds']['cpu']['binary']['sha256']),
        files={str(roots[a['root']]/a['path']):a['sha256'] for a in profile['artifacts'].values() if a['basis']=='build'})
    spec=immutable_json(tmp_path/'selection.json',dict(registry_root=str(registry),profile_id=profile['profile_id'],
        profile_version=profile['profile_version'],roots={k:str(v) for k,v in roots.items()}))
    r=import_profile(w,spec)
    assert r['cards']==2
    result=search(w,'Fixture');assert len(result['matches'])==2
    assert all(m['card']['status']=='validated_within_scope' for m in result['matches'])
    assert not list(w.work.iterdir()) and not w.jobs()
    # A relevant source change does not trigger another probe or silently use old meaning.
    source.write_text('def anchor():\n    return 2\n')
    result=search(w,'Fixture')
    assert not result['matches'] and result['unavailable_repository_references']
    assert not w.jobs()


def test_profile_cannot_be_bound_to_unrelated_native_binary(tmp_path):
    profile,roots,_=_fixture(tmp_path);registry=tmp_path/'registry';register_repository_profile(profile,registry,roots)
    w=create(tmp_path/'workspace','Synthetic profile mismatch.')
    w.authority['native']=dict(identity=dict(binary_sha256='a'*64))
    spec=immutable_json(tmp_path/'selection.json',dict(registry_root=str(registry),profile_id=profile['profile_id'],
        profile_version=profile['profile_version'],roots={k:str(v) for k,v in roots.items()}))
    with pytest.raises(ValueError,match='current native binary'):import_profile(w,spec)
    assert not (w.owner/'repository_profiles').exists()
