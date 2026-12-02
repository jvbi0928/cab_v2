"""Repository-reference continuity only; no model or physics success claims."""
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_investigation import parameter_workspace,citation
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.repository_knowledge_transfer import snapshot,retained,validate
from clothbenchagent.workspace_knowledge import remember,import_note,search
from clothbenchagent.workspace_briefing import prepare


def note(w,claim='Source-linked units claim, not an independent validation.'):
    return remember(w,dict(topic='units',claim=claim,scope='Only the cited source version.',
        limitations='Other initialization/parameter meanings still require investigation.',sources=[citation(w)]))


def child(parent,path,value=None):
    return create(path,'Synthetic next stage',mainline=True,
        sources={'native':str(parent.root/'source/native')},
        knowledge_mode=parent.authority['knowledge_mode'],
        repository_knowledge=snapshot(parent) if value is None else value)


def test_same_lineage_notes_reach_startup_and_resume_without_assets_or_answers(tmp_path):
    w=parameter_workspace(tmp_path);note(w)
    (w.work/'old_driver.py').write_text('raise RuntimeError("must not inherit")')
    immutable_json(w.owner/'engineering.json',{'accepted_choice':'must not inherit'})
    before=file_digest(w.owner/'authority.json')
    c=child(w,tmp_path/'child');c.verify()
    first=prepare(c);resumed=prepare(c,restored=True)
    assert first['references']==resumed['references'] and len(first['references'])==1
    assert first['repository_knowledge_transfer']['inherited']
    assert first['repository_semantics']['recorded_topics']==['units']
    assert first['repository_semantics']['validated_profile_facts']==0
    assert 'interfaces' in first['repository_semantics']['topics_without_notes']
    assert first['references'][0]['card']['status']=='observed' and not first['task_accepted']
    assert not list(c.work.iterdir()) and not c.jobs()
    assert not (c.owner/'engineering.json').exists()
    assert file_digest(w.owner/'authority.json')==before


def test_repeated_transfers_keep_original_origin_and_do_not_multiply_references(tmp_path):
    w=parameter_workspace(tmp_path);note(w)
    c=child(w,tmp_path/'c');d=child(c,tmp_path/'d')
    original=snapshot(w)['records']
    assert retained(c)['records']==retained(d)['records']==original
    assert len(search(d,'units')['matches'])==1
    assert retained(d)['parent_authority_digest']==digest(c.authority)


def test_explicitly_imported_notes_survive_without_reimporting_history(tmp_path):
    w=parameter_workspace(tmp_path);note(w)
    imported=create(tmp_path/'imported','Synthetic explicit reference import',
        sources={'native':str(w.root/'source/native')})
    import_note(imported,next((w.owner/'repository_notes').glob('*.json')))
    c=child(imported,tmp_path/'child')
    assert len(search(c,'units')['matches'])==1
    assert retained(c)['records'][0]['kind']=='knowledge_imports'


@pytest.mark.parametrize('fault',['runtime','source','missing_source','changed_build','transfer'])
def test_stale_references_become_gaps_not_physics_failures(tmp_path,fault):
    w=parameter_workspace(tmp_path);note(w);c=child(w,tmp_path/'child')
    if fault=='runtime':c.authority['native']={'identity':'changed'}
    if fault=='source':(c.root/'source/native/material.py').write_text('changed')
    if fault=='missing_source':(c.root/'source/native/material.py').unlink()
    if fault=='changed_build':
        dependency=tmp_path/'binary';dependency.write_text('changed')
        c.authority['native']=dict(files={str(dependency):'a'*64})
    if fault=='transfer':(c.owner/'repository_knowledge.json').write_text('{}')
    result=prepare(c)
    assert result['unavailable_repository_references'] and not result['repository_reuse_available']
    assert not result['task_accepted'] and result['current_mainline']['stage']=='PREPARING'
    assert not c.jobs()


def test_one_corrupt_optional_note_does_not_hide_other_valid_knowledge(tmp_path):
    w=parameter_workspace(tmp_path);note(w)
    (w.owner/'repository_notes/bad.json').write_text('{not json')
    value=snapshot(w)
    assert len(value['records'])==1 and value['unavailable']
    c=child(w,tmp_path/'child',value)
    result=prepare(c)
    assert result['repository_reuse_available'] and result['unavailable_repository_references']


def test_cold_integration_keeps_its_own_investigation_not_external_library(tmp_path):
    w=parameter_workspace(tmp_path)
    cold=create(tmp_path/'cold','Synthetic cold integration',knowledge_mode='cold',
        sources={'native':str(w.root/'source/native')})
    note(cold);c=child(cold,tmp_path/'child')
    assert c.authority['knowledge_mode']=='cold' and len(search(c,'units')['matches'])==1
    assert c.authority['reference_library'] is None and c.authority['knowledge_snapshot'] is None
    with pytest.raises(ValueError,match='original mode'):
        create(tmp_path/'wrong','No implicit ablation change',repository_knowledge=snapshot(cold))


def test_inherited_profile_facts_still_require_original_source_build_evidence(tmp_path):
    from tests.test_repository_profile import _fixture
    from clothbenchagent.contracts.repository_profile import register_repository_profile
    from clothbenchagent.experience.repository import import_profile
    profile,roots,source=_fixture(tmp_path)
    registry=tmp_path/'registry';register_repository_profile(profile,registry,roots)
    w=create(tmp_path/'w','Synthetic profile import')
    cfg=dict(identity=dict(binary_sha256=profile['builds']['cpu']['binary']['sha256']),
        files={str(roots[a['root']]/a['path']):a['sha256'] for a in profile['artifacts'].values() if a['basis']=='build'})
    w.authority['native']=cfg
    spec=immutable_json(tmp_path/'selection.json',dict(registry_root=str(registry),profile_id=profile['profile_id'],
        profile_version=profile['profile_version'],roots={k:str(v) for k,v in roots.items()}))
    import_profile(w,spec)
    c=create(tmp_path/'c','Synthetic inherited profile',mainline=True,repository_knowledge=snapshot(w))
    c.authority['native']=cfg
    assert len(search(c,'Fixture')['matches'])==2
    assert prepare(c)['repository_semantics']['validated_profile_facts']==2
    source.write_text('changed source')
    assert not search(c,'Fixture')['matches']
    assert prepare(c)['unavailable_repository_references']


def test_transfer_contains_only_declared_reference_record_kinds(tmp_path):
    w=parameter_workspace(tmp_path);note(w);value=snapshot(w)
    value['records'][0]['kind']='target_driver'
    with pytest.raises(ValueError,match='not task state'):validate(value)


def test_empty_investigation_is_reported_as_empty_not_knowledge_complete(tmp_path):
    w=parameter_workspace(tmp_path);c=child(w,tmp_path/'child')
    result=prepare(c)
    assert result['repository_knowledge_transfer']['reference_records']==0
    assert not result['repository_reuse_available']
    assert len(result['repository_semantics']['topics_without_notes'])==7
    assert not result['task_accepted']


def test_optional_library_gaps_survive_recovery_without_duplicating(tmp_path):
    w=parameter_workspace(tmp_path);note(w)
    gap=dict(reference='original_library_entry',reason='source unavailable')
    immutable_json(w.owner/'library_preparation.json',dict(unavailable=[gap]))
    c=child(w,tmp_path/'child');d=child(c,tmp_path/'second')
    assert prepare(d)['unavailable_repository_references']==[gap]
    assert prepare(d)['repository_reuse_available']


def test_brief_search_get_each_revalidate_once_and_do_not_cache_dependencies_across_calls(tmp_path,monkeypatch):
    from clothbenchagent import workspace_knowledge
    w=parameter_workspace(tmp_path);note(w);c=child(w,tmp_path/'child');calls=[]
    original=workspace_knowledge.dependency_state
    def checked(workspace):
        calls.append(workspace)
        return original(workspace)
    monkeypatch.setattr(workspace_knowledge,'dependency_state',checked)
    key=prepare(c)['references'][0]['card_id'];assert len(calls)==1
    search(c,'units');assert len(calls)==2
    workspace_knowledge.get(c,key);assert len(calls)==3
    (c.root/'source/native/material.py').write_text('changed')
    assert not search(c,'units')['matches'] and len(calls)==4


@pytest.mark.parametrize('change',['none','environment','mode'])
def test_investigation_revision_retains_knowledge_but_rechecks_runtime_and_explicit_mode(tmp_path,monkeypatch,change):
    from tests.test_workspace_revision import parent
    from tests.test_repository_adapter_protocol import executable
    from tests.test_repository_environment import environment
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent import workspace_revision,adapter_reference_validation,workspace_session
    from clothbenchagent.repository_target_handoff import ENV_FIELDS
    from clothbenchagent.contracts.strict_io import load
    w=parent(tmp_path);manifest=executable(w);submit(w,manifest)
    source=w.root/'source/repository/solver_fixture.py'
    remember(w,dict(topic='interfaces',claim='Source-linked fixture conversion.',scope='Synthetic source only.',
        limitations='No physical validation.',sources=[dict(path='source/repository/solver_fixture.py',
            sha256=file_digest(source),start=1,end=2,quote='def convert(x):')]))
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *args:dict(manifest=manifest,identity='synthetic'))
    def config(child,**args):
        original=load(w.owner/'model_config.json')
        immutable_json(child.owner/'model_config.json',dict(original,inherited_accounting=args['inherited_accounting']))
    monkeypatch.setattr(workspace_session,'configure',config)
    env={k:w.authority['repository_environment'][k] for k in ENV_FIELDS}
    if change=='environment':
        folder=tmp_path/'newenv';folder.mkdir();env=environment(folder)
    original_cost=workspace_revision.accounting(w.root)
    c=workspace_revision.prepare(w.root,'fixture',tmp_path/'child','Continue same integration',
        {'repository':env['repository']},env,{},'cold' if change=='mode' else 'engineering')
    result=prepare(c)
    assert workspace_revision.verify(c)==original_cost
    assert result['repository_reuse_available']==(change=='none')
    if change=='environment':assert result['unavailable_repository_references']
    if change=='mode':
        assert c.authority['repository_knowledge'] is None
        assert load(c.owner/'revision.json')['repository_knowledge_continuity']=='EXCLUDED_BY_EXPLICIT_KNOWLEDGE_MODE_CHANGE'


def qualified_fixture(tmp_path,large=False):
    source=tmp_path/'contracts';source.mkdir()
    schema=dict(type='object',required=['density'],additionalProperties=False,
        properties=dict(density=dict(type='number',minimum=0,exclusiveMinimum=True)))
    if large:
        schema['properties'].update({'field_%04d'%i:dict(type='number') for i in range(500)})
    immutable_json(source/'configuration.schema.json',schema)
    w=create(tmp_path/'w','Synthetic qualified schema',mainline=True,sources={'qualified_adapter':str(source)})
    manifest=dict(execution=dict(protocol='adapter-session-v2',input_schema='work/config.json'),
        files={'work/config.json':file_digest(source/'configuration.schema.json')},limitations=['No garment validation'])
    w.authority['adapter_target']=dict(manifest=manifest,bundle_digest=digest(manifest),environment_identity='a'*64,coverage={},scope='Synthetic test only')
    return w,schema


def test_exact_configuration_schema_is_delivered_before_first_submission(tmp_path):
    from clothbenchagent.workspace_native_api import contract
    w,schema=qualified_fixture(tmp_path)
    result=contract(w)
    assert result['configuration_contract']['schema']==schema
    assert result['configuration_contract']['complete'] and not result['scene_accepted']
    assert prepare(w)['native_interface']==result and not w.jobs()
    assert result['unresolved_limitations']==['No garment validation']


def test_large_schema_is_explicitly_incomplete_and_bounded(tmp_path):
    from clothbenchagent.workspace_native_api import contract
    w,_=qualified_fixture(tmp_path,large=True)
    result=contract(w)['configuration_contract']
    assert not result['complete'] and 'schema' not in result
    assert result['property_count']==501 and len(result['property_names'])==32
    assert len(json.dumps(result))<4096


def test_changed_configuration_schema_is_not_supplied_as_verified_contract(tmp_path):
    from clothbenchagent.workspace_native_api import contract
    w,_=qualified_fixture(tmp_path)
    (w.root/'source/qualified_adapter/configuration.schema.json').write_text('{}')
    with pytest.raises(ValueError,match='identity changed'):contract(w)
    assert prepare(w)['native_interface']['status']=='UNAVAILABLE'


def test_schema_preview_and_limitations_cannot_expand_context_unboundedly(tmp_path):
    from clothbenchagent.workspace_native_api import contract
    w,schema=qualified_fixture(tmp_path)
    name='x'*16000;schema['properties'][name]=dict(type='number');schema['required'].append(name)
    path=w.root/'source/qualified_adapter/configuration.schema.json';path.write_text(json.dumps(schema))
    a=w.authority['adapter_target'];a['manifest']['files']['work/config.json']=file_digest(path)
    a['manifest']['limitations']=['q'*4000]*10;a['bundle_digest']=digest(a['manifest'])
    w.authority['source_inventory']['qualified_adapter/configuration.schema.json']['sha256']=file_digest(path)
    result=contract(w)
    assert len(json.dumps(result))<10000
    assert result['configuration_contract']['required_names_omitted']==1
    assert result['limitations_omitted']==9 and not result['configuration_contract']['complete']
