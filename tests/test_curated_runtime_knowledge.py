"""Repeated operational failures become bounded references, never hidden drivers."""
import json
import os
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.experience import records, retrieve, store


ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / 'knowledge/runtime/01_path_namespaces.json'
GROUP = 'runtime_curated_20261119'
CASE_GROUP = 'workspace_cases_20261119'


def new_cards():
    paths = sorted((ROOT / 'knowledge/runtime').glob('*.json'))
    paths += sorted((ROOT / 'knowledge/workspace_cases').glob('*.json'))
    return [json.loads(p.read_text()) for p in paths]


def card():
    return json.loads(CARD.read_text())


def snapshot(tmp_path):
    base_path = os.environ.get('CBA_KNOWLEDGE_BASE_SNAPSHOT')
    if base_path:
        original = Path(base_path).read_bytes()
        base = store.read_snapshot(base_path)
        rows = base['cards'].values()
        groups = sorted(set(base['allowed_groups'] + [GROUP, CASE_GROUP]))
    else:
        rows = [json.loads(p.read_text()) for folder in ('engineering', 'garments')
                for p in (ROOT / 'knowledge' / folder).rglob('*.json')]
        groups = sorted({g for c in rows for g in c['applicability']['source_groups']} | {GROUP, CASE_GROUP})
    for row in sorted(rows, key=lambda c: c.get('revision', {}).get('number', 1)):
        store.put(tmp_path / 'references', row)
    for row in new_cards():
        store.put(tmp_path / 'references', row)
    result = store.snapshot(tmp_path / 'references', groups)
    if base_path:
        assert Path(base_path).read_bytes() == original
        assert all(result['cards'][key] == value for key, value in base['cards'].items())
    return result


def test_path_reference_is_scoped_and_cites_repeated_failures():
    row = records.validate(card())
    assert row['kind'] == 'method' and row['case_record'] is None
    assert row['status'] == 'observed'
    assert row['origin']['author'] == 'external_agent'
    assert row['revision']['entry_id'] == 'runtime.path_namespaces'
    assert row['details']['observations'][0]['value'] == 3
    assert len(row['evidence']) >= 6
    assert len(CARD.read_bytes()) < 12288
    assert '不能自动删除' in row['limitations']
    # Knowledge text explains a namespace, not a garment solver's parameters.
    assert 'seam_stiffness' not in row['statement']
    assert 'runtime_environment' in row['modules']
    # An illustrative source version is evidence, not a prerequisite for the
    # transferable namespace-checking method. Exact behavior stays conditional.
    assert row['details']['dependencies'] == []
    assert '不是所有后端的固定约定' in row['conditions']


def test_new_entries_preserve_observational_scope_and_case_authorship():
    rows = new_cards()
    assert len(rows) == 3
    for row in rows:
        records.validate(row)
        assert row['status'] == 'observed'
        assert len(json.dumps(row, ensure_ascii=False).encode()) < 12288
    case = next(r for r in rows if r['kind'] == 'case')
    assert case['origin']['author'] == 'internal_agent'
    assert case['case_record']['raw_status'] == 'TARGET_BINDING_VERIFIED'
    assert case['case_record']['initialization_gate_passed'] is None
    assert case['case_record']['dynamics_gate_passed'] is None
    assert '第9步没有' in case['limitations']
    assert '不在此声称视频交付' in case['limitations']


@pytest.mark.parametrize('query', [
    '写了文件，启动却报找不到文件，工作目录路径怎么对应',
    'No such file when launching work/example.py; check cwd and argv path',
    '沙箱进程的路径和工具工作区的路径为什么不一样',
])
def test_repeated_path_problem_is_retrievable_in_combined_library(tmp_path, query):
    result = retrieve.search(snapshot(tmp_path), query, 'REPAIRING', None, general_guidance=False)
    assert 'runtime.path_namespaces' in [r['card'].get('revision', {}).get('entry_id') for r in result['matches']]
    assert len(result['matches']) <= 8
    assert sum(len(json.dumps(r, ensure_ascii=False).encode()) for r in result['matches']) <= 12288


@pytest.mark.parametrize('query,identity', [
    ('动能骤降告警是否全部是初始化速度清零导致的，怎样逐条核对证据',
     'diagnostics.phase_control_attribution'),
    ('内部自主短袖短跑冻结后同状态完成动作的案例',
     'workspace.autonomous_tshirt_short_freeze_20261119'),
])
def test_review_lessons_and_case_are_retrievable(tmp_path, query, identity):
    result = retrieve.search(snapshot(tmp_path), query, 'EVALUATING', None, general_guidance=False)
    assert identity in [r['card'].get('revision', {}).get('entry_id') for r in result['matches']]
    assert sum(len(json.dumps(r, ensure_ascii=False).encode()) for r in result['matches']) <= 12288


def test_reference_respects_group_and_stage_without_mutating_baseline(tmp_path):
    frozen = snapshot(tmp_path)
    key = digest(card())
    assert retrieve.search(frozen, 'path', 'READY', None, card_id=key)['matches']
    assert not retrieve.search(frozen, 'path', 'RUNNING', None, card_id=key)['matches']
    assert not retrieve.search(frozen, 'path', 'READY', None, card_id=key,
                               allowed_groups=['historical_development'])['matches']


@pytest.mark.skipif(not os.environ.get('CBA_KNOWLEDGE_SOURCE_DATASETS'),
                    reason='explicit dataset map required; portable test does not assume archived experiments')
def test_real_evidence_has_exact_bytes_and_matching_launch_failure():
    datasets = json.loads(Path(os.environ['CBA_KNOWLEDGE_SOURCE_DATASETS']).read_text())
    row = card()
    assert not store.verify_references(row, datasets)['semantic_claim_verified']
    for index in (1, 2, 4):
        ref = row['evidence'][index]
        data = (Path(datasets[ref['dataset_id']]) / ref['path']).read_text()
        assert "can't open file 'work/" in data
        assert 'No such file or directory' in data
    def source(index):
        ref = row['evidence'][index]
        return json.loads((Path(datasets[ref['dataset_id']]) / ref['path']).read_text())
    assert source(3)['argv'] == ['python3', 'work/describe_port.py']
    assert source(5)['argv'] == ['python3', 'describe_port.py']
    assert source(6)['result']['returncode'] == 0


@pytest.mark.skipif(not os.environ.get('CBA_KNOWLEDGE_SOURCE_DATASETS'),
                    reason='explicit dataset map required for independent trajectory facts')
def test_case_values_and_diagnostic_correction_match_retained_states():
    datasets = json.loads(Path(os.environ['CBA_KNOWLEDGE_SOURCE_DATASETS']).read_text())
    rows = new_cards()
    for row in rows:
        store.verify_references(row, datasets)
    case = next(r for r in rows if r['kind'] == 'case')
    def source(index):
        ref = case['evidence'][index]
        return (Path(datasets[ref['dataset_id']]) / ref['path']).read_text()
    report = json.loads(source(0))
    metrics = [json.loads(line) for line in source(1).splitlines()]
    motion = [m for m in metrics if m['phase'] == 'motion']
    values = {q['name']: q['value'] for q in case['details']['observations']}
    assert report['status'] == case['case_record']['raw_status']
    assert case['case_record']['errors'] == report['issues'] == []
    assert values['states'] == len(metrics) == report['garment_audit']['geometry_evaluated_states']
    assert values['motion_steps'] == len(motion) == 20
    assert values['motion_duration'] == pytest.approx(len(motion) * report['checking_policy']['dt'])
    assert values['motion_seam_max'] == max(m['seam_max_m'] for m in motion)
    assert values['motion_body_error_max'] == max(m['body_max_coordinate_error_m'] for m in motion)
    assert report['garment_audit']['maximum_seam_gap_m'] > values['motion_seam_max']
    frozen = json.loads(source(2))
    assert values['short_prefix_states'] == frozen['head']['state_count']
    assert frozen['head']['identity'] == report['garment_audit']['native_identity']
    diagnostic = json.loads(source(4))
    assert values['initialization_screen_flags'] == len(diagnostic['flags']) == 3
    per_step = {r['step']: r for r in map(json.loads, source(5).splitlines())}
    assert {f['step'] for f in diagnostic['flags']} == {9, 18, 25}
    assert per_step[9]['control_operations'] == []
    for step in (18, 25):
        assert 'reset_initialization_velocity' in per_step[step]['control_operations']
    task = json.loads(source(6))
    assert task['status'] == 'AGENT_TASK_COMPLETE'
    assert not task['usage_complete']
    assert any(t.get('interrupted') == 'wall_clock_limit' for t in task['turns'])
