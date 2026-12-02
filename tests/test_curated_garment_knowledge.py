"""Curated historical references: retrieval coverage, not simulation success."""
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest, immutable_json
from clothbenchagent.experience import records, retrieve, store


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'knowledge/garments'
GROUPS = ['historical_development', 'garment_curated_20261118']
PARENT = '4e4850847d697f45562561b68443adfd9e6ff716670cc2543f5a2480c5a7dd27'
SUCCESS = 'historical:f9912f189aa9e524f20e6400d5e4185816755498dab36e697b85bd909ec12e54'


def pack():
    return [json.loads(p.read_text()) for p in sorted(PACK.rglob('*.json'))]


def snapshot(tmp_path):
    rows = sorted(pack(), key=lambda c: c['revision']['number'])
    for c in rows:
        store.put(tmp_path / 'references', c)
    return store.snapshot(tmp_path / 'references', GROUPS)


def test_pack_retains_parent_and_explicit_source_scope(tmp_path):
    rows = pack()
    assert len(rows) == 9  # Eight curated cards plus the unchanged ancestor.
    for c in rows:
        records.validate(c)
        assert len(json.dumps(c, ensure_ascii=False).encode()) < 12288
        assert c['status'] == 'observed'  # No universal validity from a case.
        assert c['evidence'] and c['conditions'] and c['limitations']
    s = snapshot(tmp_path)
    assert PARENT in s['cards']
    child = next(c for c in rows if c['revision']['number'] == 2)
    assert child['revision']['supersedes'] == [PARENT]
    assert child['case_record'] == dict(
        raw_status='ACCEPTED', initialization_gate_passed=True,
        dynamics_gate_passed=True, errors=[], source_schema='legacy_or_unspecified',
        evidence_scope='原始结果、请求和逐步审计摘要核对；不重新生成轨迹，不将工程门通过提升为物理认证。')
    assert store.revision_view(s['cards'])['superseded'] == [PARENT]


@pytest.mark.parametrize('query,expected', [
    ('人体和衣物坐标对不上怎么摆放', 'garment.body_frames'),
    ('裁片初始摆放接缝路径穿过人体', 'garment.placement'),
    ('短袖袖子接缝边方向怎么对应', 'garment.seam_mapping'),
    ('渐进缝合静止停滞时增加刚度', 'garment.adaptive_sewing'),
    ('增加重力以后接缝又打开', 'garment.reclosure'),
    ('接缝相关相交非零是否需要修复', 'garment.intersection_semantics'),
    ('成功的短袖上衣直筒裤缝合初始化案例', SUCCESS),
    ('短袖失败第二步已经闭合但第一步穿插', 'garment.short_sleeve_failed_diagnostic_20261118'),
])
def test_problem_queries_retrieve_actionable_reference(tmp_path, query, expected):
    s = snapshot(tmp_path)
    result = retrieve.search(s, query, 'PREPARING', None, general_guidance=False)
    assert expected in [m['card']['revision']['entry_id'] for m in result['matches']]
    assert PARENT not in [m['card_id'] for m in result['matches']]
    assert len(result['matches']) <= 8
    assert len(json.dumps(result['matches'], ensure_ascii=False).encode()) <= 12304


def test_historical_values_remain_scoped_and_failure_is_not_success():
    rows = pack()
    success = next(c for c in rows if c['revision']['entry_id'] == SUCCESS and c['revision']['number'] == 2)
    values = {q['name']: q for q in success['details']['observations']}
    assert values['initial_seam_stiffness']['value'] == 1
    assert values['final_seam_stiffness']['value'] == 100
    assert values['final_seam_stiffness']['unit'] == 'native coefficient'
    assert values['seam_max_motion']['value'] == pytest.approx(0.002248258405438906)
    assert values['seam_max_motion']['unit'] == 'm'
    assert values['motion_steps']['value'] == 80
    failed = next(c for c in rows if c['revision']['entry_id'] == 'garment.short_sleeve_failed_diagnostic_20261118')
    assert failed['case_record']['raw_status'] == 'STOPPED'
    assert failed['case_record']['initialization_gate_passed'] is None
    assert failed['case_record']['dynamics_gate_passed'] is None
    assert failed['origin']['author'] == 'internal_agent'


def test_actual_workspace_delivery_and_exact_fetch_without_new_simulation(tmp_path):
    from clothbenchagent.workspace_knowledge import context, get, search
    s = snapshot(tmp_path)
    path = tmp_path / 'references/snapshots' / (s['snapshot_id'] + '.json')
    request = (ROOT / 'docs/development_texts/outfit_unified_cold_20261117.txt').read_text()
    w = create(tmp_path / 'workspace', request, mainline=True, knowledge_snapshot=path)
    delivered = context(w)
    assert SUCCESS in [m['card']['revision']['entry_id'] for m in delivered['matches']]
    key = next(k for k, c in s['cards'].items() if c['revision']['entry_id'] == 'garment.adaptive_sewing')
    assert get(w, key)['card']['revision']['entry_id'] == 'garment.adaptive_sewing'
    assert context(w)['unchanged']
    before = digest(s)
    result = search(w, '接缝相关相交非零是否需要修复')
    assert result['matches'][0]['card']['revision']['entry_id'] == 'garment.intersection_semantics'
    assert digest(store.read_snapshot(path)) == before
    assert list(w.jobs()) == []
    assert not list((w.owner / 'knowledge_uses').glob('*.json'))


def test_pack_opt_in_and_lifecycle_filters_still_apply(tmp_path):
    s = snapshot(tmp_path)
    assert not retrieve.search(s, '缝合', 'PREPARING', None, allowed_groups=['unrelated'])['matches']
    assert not retrieve.search(s, '缝合', 'PACKAGING', None)['matches']
    assert not retrieve.search(s, '服装', 'PREPARING', None, card_id=PARENT)['matches']


def test_owner_task_query_does_not_search_execution_boilerplate(tmp_path):
    from clothbenchagent.workspace_knowledge import context, task_query
    s = snapshot(tmp_path)
    frozen = tmp_path / 'references/snapshots' / (s['snapshot_id'] + '.json')
    source = tmp_path / 'task_source'
    source.mkdir()
    text = '成功的短袖上衣直筒裤缝合初始化案例'
    immutable_json(source / 'knowledge_task.json', dict(schema_version='knowledge-task-v1', query=text))
    w = create(tmp_path / 'workspace', text + '\n普通布固定区域静止诊断等通用操作说明',
               sources={'task': source}, mainline=True, knowledge_snapshot=frozen)
    assert task_query(w) == text
    delivered = context(w)
    assert delivered['matches'][0]['card']['revision']['entry_id'] == SUCCESS
    query = json.loads(next((w.owner / 'knowledge_queries').glob('*.json')).read_text())
    assert query['query'] == text
    assert '操作说明' not in query['query']
    (w.root / 'source/task/knowledge_task.json').write_text('{}')
    with pytest.raises(ValueError, match='source changed'):
        context(w)


def test_mainline_question_refreshes_context_in_same_stage(tmp_path, monkeypatch):
    from clothbenchagent import workflow_state
    from clothbenchagent.workspace_knowledge import context, task_query, context_query
    s = snapshot(tmp_path)
    frozen = tmp_path / 'references/snapshots' / (s['snapshot_id'] + '.json')
    w = create(tmp_path / 'workspace', '服装', mainline=True, knowledge_snapshot=frozen)
    assert task_query(w) == '服装'  # Legacy generic workspaces still work.
    state = workflow_state.state(w)
    first = context(w)
    state['active_intent'] = dict(purpose='检查接缝分类', question='接缝相关相交非零是否需要修复')
    monkeypatch.setattr(workflow_state, 'state', lambda workspace: state)
    second = context(w)
    assert first['context_key'] != second['context_key'] and not second['unchanged']
    assert second['matches'][0]['card']['revision']['entry_id'] == 'garment.intersection_semantics'
    assert context(w)['unchanged']
    assert '接缝相关相交' in context_query(w, state)


def test_task_query_schema_rejects_malformed_owner_record(tmp_path):
    from clothbenchagent.workspace_knowledge import task_query
    source = tmp_path / 'bad_task'
    source.mkdir()
    immutable_json(source / 'knowledge_task.json', dict(schema_version='unknown', query='服装'))
    w = create(tmp_path / 'workspace', '服装', sources={'task': source})
    with pytest.raises(ValueError, match='schema'):
        task_query(w)
