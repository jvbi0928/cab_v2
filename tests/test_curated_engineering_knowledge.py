"""Transferable references, not claims of autonomous adoption or physics success."""
import json
import os
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.experience import records, retrieve, store
from clothbenchagent.experience.guidance import cards as guidance_cards


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'knowledge/engineering'
GROUPS = ['historical_development', 'garment_curated_20261118',
          'engineering_curated_20261118', 'engineering_guidance']
QUERIES = [
    ('胸围和衣长参数是什么单位，量体数据有没有估计值', 'pattern.measurement_semantics'),
    ('长袖要遮住手臂但不能卡袖口，改哪些关系', 'pattern.top_sleeve_coupling'),
    ('裤脚到脚踝但生成后仍拖地，怎样核对裤长', 'pattern.pants_hem_rise'),
    ('上衣和半裙组合时要不要在腰部缝起来', 'pattern.skirt_assembly'),
    ('接缝开了是不是衣服太紧，全部放大会好吗', 'pattern.ease_diagnosis'),
    ('布料更细了固定点要保持相同数量吗', 'cloth.refinement_support'),
    ('布料像纸，弯曲倍数大就是刚度大吗', 'cloth.material_coupling'),
    ('为什么两角固定和夹住整条边褶皱不同', 'cloth.boundary_geometry'),
    ('初始网格加载正确怎么检查质量和参考形状', 'cloth.initial_state'),
    ('多层布和球的初始间距怎么检查碰撞', 'cloth.contact_layout'),
    ('动作停止布就不动，怎么判断是否异常', 'cloth.motion_time'),
    ('原生示例的参数可以直接复制过来吗', 'cloth.parameter_reference'),
    ('成功长袖半裙的动态接缝峰值',
     'historical:432d4e4e43c31eb6d290d5831c44acd1208264e6866f4b53ffe77b7691686f82'),
    ('长袖直筒裤脚踝历史动作接缝告警',
     'historical:1497a5818569093ddd287807928fc589390a5e83d926729e9c1bf20f8d4e4835'),
]


def pack():
    return [json.loads(p.read_text()) for p in sorted(PACK.rglob('*.json'))]


def identity(card):
    return card.get('revision', {}).get('entry_id')


def combined_snapshot(tmp_path):
    base_path = os.environ.get('CBA_KNOWLEDGE_BASE_SNAPSHOT')
    if base_path:
        base = store.read_snapshot(base_path)
        rows = list(base['cards'].values())
        groups = sorted(set(GROUPS + base['allowed_groups']))
    else:
        rows = [json.loads(p.read_text()) for p in
                (ROOT / 'knowledge/garments').rglob('*.json')]
        rows += guidance_cards('framework_development_docs', 'engineering_guidance')
        groups = GROUPS
    rows += pack()
    for card in sorted(rows, key=lambda c: c.get('revision', {}).get('number', 1)):
        store.put(tmp_path / 'references', card)
    return store.snapshot(tmp_path / 'references', groups)


def test_pack_has_twelve_methods_and_two_explicit_case_revisions():
    rows = pack()
    assert len(rows) == 16  # 12 methods, 2 revisions, 2 unchanged parents.
    assert sum(c['kind'] == 'method' for c in rows) == 12
    for card in rows:
        records.validate(card)
        assert card['status'] == 'observed'
        assert card['evidence'] and card['limitations'] and card['conditions']
        assert len(json.dumps(card, ensure_ascii=False).encode()) < 12288
    by_id = {digest(c): c for c in rows}
    store.validate_graph(by_id)
    for card in rows:
        if card['revision']['number'] == 2:
            parent = by_id[card['revision']['supersedes'][0]]
            assert card['revision']['entry_id'] == parent['revision']['entry_id']
            assert card['origin']['author'] == parent['origin']['author'] == 'unknown'
            for key in ('raw_status', 'initialization_gate_passed', 'dynamics_gate_passed', 'errors'):
                assert card['case_record'][key] == parent['case_record'][key]


@pytest.mark.parametrize('query,expected', QUERIES)
def test_problem_retrieval_in_combined_library(tmp_path, query, expected):
    snapshot = combined_snapshot(tmp_path)
    result = retrieve.search(snapshot, query, 'PREPARING', None, general_guidance=False)
    assert expected in [identity(m['card']) for m in result['matches']]
    assert len(result['matches']) <= 8
    # The production budget sums serialized items, excluding list separators.
    assert sum(len(json.dumps(m, ensure_ascii=False).encode()) for m in result['matches']) <= 12288
    assert not set(store.revision_view(snapshot['cards'])['superseded']) & {
        m['card_id'] for m in result['matches']}


def test_every_new_entry_is_exactly_fetchable_and_scope_filtered(tmp_path):
    snapshot = combined_snapshot(tmp_path)
    for card in pack():
        if card['kind'] == 'case' and card['revision']['number'] == 1:
            continue
        key = digest(card)
        result = retrieve.search(snapshot, 'exact reference', 'REPAIRING', None, card_id=key)
        assert result['matches'][0]['card'] == card
        assert not retrieve.search(snapshot, 'exact reference', 'PACKAGING', None, card_id=key)['matches']
        assert not retrieve.search(snapshot, 'exact reference', 'PREPARING', None,
                                   allowed_groups=['historical_development'], card_id=key)['matches']


def test_warning_subset_is_not_the_full_motion_peak():
    card = next(c for c in pack() if c['title'].startswith('历史长袖上衣加独立半裙'))
    values = {q['name']: q for q in card['details']['observations']}
    assert values['maximum_warning_gap']['value'] == 0
    assert values['seam_max_motion']['value'] == pytest.approx(0.0011122073471778204)
    assert values['seam_max_motion']['unit'] == 'm'
    assert values['motion_steps']['value'] == 80
    assert values['motion_duration']['value'] == 3.2
    assert values['accepted_static_duration']['value'] == 5
    assert '告警' in values['maximum_warning_gap']['scope']


def test_tight_fit_is_a_hypothesis_not_an_automatic_redesign_rule():
    card = next(c for c in pack() if identity(c) == 'pattern.ease_diagnosis')
    claim = card['details']['hypotheses'][0]
    assert claim['status'] == 'hypothesis' and claim['counterevidence']
    assert claim['discriminating_check']


def test_current_workspace_delivers_references_without_starting_jobs(tmp_path):
    from clothbenchagent.workspace_knowledge import context, get
    snapshot = combined_snapshot(tmp_path)
    path = tmp_path / 'references/snapshots' / (snapshot['snapshot_id'] + '.json')
    workspace = create(tmp_path / 'workspace', '布料更细了固定点要保持相同数量吗',
                       mainline=True, knowledge_snapshot=path)
    delivered = context(workspace)
    assert identity(delivered['matches'][0]['card']) == 'cloth.refinement_support'
    key = next(k for k, c in snapshot['cards'].items() if identity(c) == 'pattern.skirt_assembly')
    assert identity(get(workspace, key)['card']) == 'pattern.skirt_assembly'
    assert context(workspace)['unchanged']
    assert list(workspace.jobs()) == []
    assert not list((workspace.owner / 'knowledge_uses').glob('*.json'))
    assert store.read_snapshot(path) == snapshot


@pytest.mark.skipif(not os.environ.get('CBA_KNOWLEDGE_SOURCE_DATASETS'),
                    reason='explicit owner dataset map required; no implicit historical data access')
def test_actual_sources_and_recorded_audit_samples_agree():
    datasets = json.loads(Path(os.environ['CBA_KNOWLEDGE_SOURCE_DATASETS']).read_text())
    for card in pack():
        result = store.verify_references(card, datasets)
        assert not result['semantic_claim_verified']
        if card['kind'] != 'case' or card['revision']['number'] != 2:
            continue
        ref = next(e for e in card['evidence'] if e['path'].endswith('dynamics_audit.json'))
        audit = json.loads((Path(datasets[ref['dataset_id']]) / ref['path']).read_text())
        values = {q['name']: q['value'] for q in card['details']['observations']}
        motion = [s for s in audit['samples'] if s['phase'] == 'body_motion']
        assert values['motion_steps'] == len(motion) == audit['motion_steps']
        assert values['motion_duration'] == audit['motion_duration_s']
        assert values['accepted_static_duration'] == audit['accepted_static_duration_s']
        assert values['seam_max_motion'] == max(s['seam_max_m'] for s in motion)
        history = audit['seam_quality']['motion_history']
        assert values['maximum_warning_gap'] == history['maximum_warning_gap_m']
        assert values['warning_steps'] == len(history['warning_steps'])
        for field in ('initialization_gate_passed', 'dynamics_gate_passed', 'errors'):
            assert card['case_record'][field] == audit[field]
