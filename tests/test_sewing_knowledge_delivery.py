"""Actual frozen retrieval/briefing wiring; no model adoption/success claim."""
import json
from pathlib import Path
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.experience import store,retrieve
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json
from clothbenchagent.workspace_briefing import prepare,required_topics

ROOT=Path(__file__).resolve().parents[1]


def library(tmp_path):
    files=list((ROOT/'knowledge/garments').rglob('*.json'))+list((ROOT/'knowledge/sewing_adaptation').glob('*.json'))
    cards=sorted([json.loads(p.read_text()) for p in files],key=lambda c:c['revision']['number'])
    for c in cards:store.put(tmp_path/'kb',c)
    groups=sorted({g for c in cards for g in c['applicability']['source_groups']})
    snapshot=store.snapshot(tmp_path/'kb',groups)
    return snapshot,tmp_path/'kb/snapshots'/(snapshot['snapshot_id']+'.json')


@pytest.mark.parametrize('query,entry',[
    ('initialization staged paper garment gravity ramp same native session','garment.adaptive_sewing'),
    ('seams_and_fit weighted stitches paper garment native cloth fit','garment.seam_contact_validation'),
    ('服装初始化反馈逐步重力缝合','garment.adaptive_sewing')])
def test_real_queries_retrieve_bilingual_methods_not_just_case_metadata(tmp_path,query,entry):
    s,_=library(tmp_path)
    r=retrieve.search(s,query,'PREPARING',None,general_guidance=False)
    assert entry in [m['card']['revision']['entry_id'] for m in r['matches']]
    assert all(m['card_id']!='cc77102074c7f6b9d3f6bf1b5d30ca5560e3180f560317cd61d8781715507ca3' for m in r['matches'])


def test_startup_and_resume_deliver_feedback_reference_bodies(tmp_path):
    _,p=library(tmp_path);src=tmp_path/'task';src.mkdir()
    immutable_json(src/'requirements.json',dict(schema_version='workspace-garment-requirements-v2'))
    w=create(tmp_path/'w','garment feedback sewing initialization gravity',mainline=True,
        sources={'task':src},knowledge_snapshot=p)
    for restored in (False,True):
        brief=prepare(w,restored=restored)
        rows=[m['card'] for m in brief['references']]
        assert any(c['revision']['entry_id']=='garment.adaptive_sewing' and c['revision']['number']==4 for c in rows)
        assert not any(c['revision']['entry_id']=='garment.adaptive_sewing' and c['revision']['number']<4 for c in rows)
        assert brief['reference_bytes']<=32768 and not w.jobs()


def test_repository_phase_without_parsed_scene_exposes_topics_and_pure_helpers(tmp_path):
    from tests.test_repository_environment import workspace
    w=workspace(tmp_path)
    assert {'seams_and_fit','contact_friction','initialization'}.issubset(required_topics(w))
    for name in ('initialization_methods.py','seam_loading.py','coordinated_seam_loading.py','seam_semantics.py'):
        assert (w.root/'source/adaptation'/name).is_file()
    assert not w.jobs()


def test_new_source_fact_is_never_used_for_other_solver_bytes(tmp_path):
    card=json.loads((ROOT/'knowledge/repositories/cipc_upstream_seam_collision.json').read_text())
    k=store.put(tmp_path/'facts',card);s=store.snapshot(tmp_path/'facts',card['applicability']['source_groups'])
    assert not retrieve.search(s,'weighted seam collision','PREPARING',None,dependencies=[])['matches']
    deps=[d['identity'] for d in card['details']['dependencies']]
    r=retrieve.search(s,'weighted seam collision','PREPARING',None,dependencies=deps)
    assert [x['card_id'] for x in r['matches']]==[k]


def test_historical_success_keeps_result_but_discloses_modified_build(tmp_path):
    s,_=library(tmp_path)
    row=json.loads((ROOT/'knowledge/sewing_adaptation/03_modified_build_case_scope.json').read_text())
    parent=s['cards'][row['revision']['supersedes'][0]]
    assert row['case_record']==parent['case_record'] and row['origin']==parent['origin']
    assert 'bc25e52d' in row['conditions'] and '官方版' in row['limitations']
    assert row['revision']['number']==3
    r=retrieve.search(s,row['title'],'PREPARING',None,general_guidance=False)
    assert row['revision']['supersedes'][0] not in [x['card_id'] for x in r['matches']]
