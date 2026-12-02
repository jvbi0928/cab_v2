"""Working-context preparation and real session wiring; no simulation claims."""
import copy
import json

from tests.test_scene_package_pipeline import tmp_path
from tests.test_engineering_experience import card
from tests.test_workspace_reference_feedback import workspace
from tests.test_agent_workspace import invoke
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.workspace_briefing import prepare,POLICY,required_topics
from clothbenchagent.experience import store


def test_briefing_provides_guidance_and_explicit_gaps_without_any_history(tmp_path):
    w=create(tmp_path/'w','Build cloth from the given dimensions',mainline=True)
    r=prepare(w)
    assert len(r['general_guidance']['lessons'])==16 and not r['references']
    assert all(t['status']=='INVESTIGATE_NO_ELIGIBLE_REFERENCE' for t in r['topics'])
    assert (w.root/r['evidence_path']).is_file() and not w.jobs()
    assert not list(w.work.iterdir()) and not r['task_accepted']


def test_single_cloth_self_contact_is_a_required_topic_without_other_objects(tmp_path):
    source=tmp_path/'task';source.mkdir()
    immutable_json(source/'requirements.json',dict(schema_version='workspace-shell-requirements-v2',collision=True))
    w=create(tmp_path/'w','One cloth',sources={'task':str(source)},mainline=True)
    assert 'contact_friction' in required_topics(w)


def test_one_source_bound_fact_does_not_discharge_repository_investigation(tmp_path,monkeypatch):
    from tests.test_workspace_investigation import parameter_workspace,citation
    from clothbenchagent.workspace_knowledge import remember
    source_workspace=parameter_workspace(tmp_path)
    cfg=dict(port='cipc-fresh-shell-rpc-v1',identity={},files={},limits=dict(max_steps=3))
    monkeypatch.setattr('clothbenchagent.native_workspace.registration',lambda spec:cfg)
    monkeypatch.setattr('clothbenchagent.native_workspace.verify_registration',lambda spec:None)
    w=create(tmp_path/'brief','Synthetic units reference',sources={'native':str(source_workspace.root/'source/native')},
        native=cfg,mainline=True)
    remember(w,dict(topic='units',claim='Synthetic source-bound units fact',
        scope='Source text only.',limitations='Does not describe initialization or output.',sources=[citation(w)]))
    r=prepare(w)
    assert r['repository_reuse_available'] and r['repository_investigation_required']
    assert len(r['repository_facts'])==1
    assert r['references'][0]['card']['kind']=='repository_fact'
    assert not w.jobs() and not r['task_accepted']


def test_resume_delivers_actual_reference_bodies_after_incremental_dedup(tmp_path):
    from clothbenchagent.workspace_knowledge import context
    w,_,keys=workspace(tmp_path)
    context(w,incremental=True)
    context(w,feedback=dict(operation='resume'),incremental=True)
    first=prepare(w);second=prepare(w,restored=True)
    assert keys[0] in [r['card_id'] for r in first['references']]
    assert first['references']==second['references'] and second['restored']
    assert second['general_guidance']['content_digest']
    assert not w.jobs()
    # Attribution accepts delivered briefing knowledge without a new search.
    r,row=invoke(w,'use',op='knowledge_use',document=dict(card_id=keys[0],decision='considered',
        parts='coordinate method',rationale='Compare measured coordinate frames',jobs=[]))
    assert r['success'] and not row['truth_promoted']


def test_briefing_filters_invalid_versions_stages_and_case_answers(tmp_path):
    c=card();valid=store.put(tmp_path/'kb',c)
    for change in ('stale','wrong_runtime','stage'):
        other=copy.deepcopy(c)
        if change=='stale':other['status']='stale'
        elif change=='wrong_runtime':other['applicability']['runtime_identity_digest']='b'*64
        else:other['applicability']['stages']=['PACKAGING']
        store.put(tmp_path/'kb',other)
    s=store.snapshot(tmp_path/'kb',['dev'])
    w=create(tmp_path/'w','cloth coordinates',mainline=True,knowledge_snapshot=tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'))
    r=prepare(w)
    assert [m['card_id'] for m in r['references']]==[valid]
    assert r['reference_bytes']<=POLICY['max_reference_bytes']


def test_garment_topics_come_from_frozen_task_not_scene_name_keywords(tmp_path):
    source=tmp_path/'task';source.mkdir()
    immutable_json(source/'requirements.json',dict(schema_version='workspace-garment-requirements-v2'))
    w=create(tmp_path/'w','no garment keyword',mainline=True,sources={'task':str(source)})
    assert {'seams_and_fit','numerics','contact_friction'}.issubset(required_topics(w))


def test_failed_knowledge_preparation_retains_mainline_and_explicit_unavailability(tmp_path,monkeypatch):
    from clothbenchagent import workspace_knowledge
    w,_,_=workspace(tmp_path)
    def broken(*args):raise OSError('missing evidence volume')
    monkeypatch.setattr(workspace_knowledge,'reference_snapshot',broken)
    r=prepare(w,restored=True)
    assert r['knowledge_status']=='UNAVAILABLE' and not r['references']
    assert r['current_mainline']['stage']=='PREPARING'
    assert r['general_guidance']['lessons'] and not w.jobs()


def test_context_budget_lists_deferred_topics_instead_of_claiming_coverage(tmp_path):
    from clothbenchagent.experience.records import MODULES
    for module in MODULES:
        c=card();c.update(title=module,modules=[module],statement='z'*2900,conditions='c'*2900,limitations='l'*2900)
        store.put(tmp_path/'kb',c)
    s=store.snapshot(tmp_path/'kb',['dev'])
    w=create(tmp_path/'w','construct cloth',mainline=True,knowledge_snapshot=tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'))
    r=prepare(w)
    assert r['reference_bytes']<=POLICY['max_reference_bytes']
    assert any(t['status']=='DEFERRED_FOR_CONTEXT' and t['deferred_reference_ids'] for t in r['topics'])
    assert len(json.dumps(r,ensure_ascii=False).encode())<65536
