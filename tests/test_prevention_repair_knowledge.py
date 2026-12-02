"""Curated reference/retrieval checks, not simulated or autonomous successes."""
import json
import os
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.experience import records,store,retrieve
from clothbenchagent.workspace_reference_feedback import bounded_facts

ROOT=Path(__file__).resolve().parents[1]
PACK=ROOT/'knowledge/prevention_repair'
GROUP='prevention_repair_20261119'


def cards():
    return [json.loads(p.read_text()) for p in sorted(PACK.glob('*.json'))]


def snapshot(tmp_path):
    rows=[];groups=[GROUP]
    if os.environ.get('CBA_KNOWLEDGE_BASE_SNAPSHOT'):
        base=store.read_snapshot(os.environ['CBA_KNOWLEDGE_BASE_SNAPSHOT'])
        rows=list(base['cards'].values());groups+=base['allowed_groups']
    rows+=cards()
    for c in sorted(rows,key=lambda c:c.get('revision',{}).get('number',1)):store.put(tmp_path/'kb',c)
    return store.snapshot(tmp_path/'kb',groups)


def test_methods_include_prevention_repair_and_boundaries_not_fixed_recipe():
    rows=cards();assert len(rows)==6
    for c in rows:
        records.validate(c)
        assert c['kind']=='method' and c['status']=='observed'
        assert c['origin']['author']=='external_agent'
        assert c['case_record'] is None and c['conditions'] and c['limitations']
        assert any(a['description'].startswith('预防') for a in c['details']['actions'])
        assert any(a['description'].startswith('修复') for a in c['details']['actions'])
        assert all(not a['parameters'] for a in c['details']['actions'])
        assert c['applicability']['runtime_identity_digest'] is None
    rejected=next(c for c in rows if c['revision']['entry_id']=='repair.first_bad_transition')
    assert rejected['details']['hypotheses'][0]['status']=='rejected'
    assert rejected['details']['hypotheses'][0]['counterevidence']


@pytest.mark.parametrize('query,focus,expected',[
    ('写布料驱动，材料参数如何映射','参数 单位 覆盖 material parameters','prevention.parameter_semantics'),
    ('构建连续动作驱动','unconsumed control changes at close reset_initialization_velocity','prevention.driver_lifecycle'),
    ('生成完整服装','surface intersections detected nonadjacent_cloth_intersections step','repair.first_bad_transition'),
    ('继续正式构建','已知失败 反例 诊断 修复 主线 重复','repair.evidence_closure'),
    ('物体运动','kinetic collapse phase reset flags','repair.phase_observation'),
    ('配置参数','TOO_MANY_ITEMS INVALID_TYPE tool contract error','repair.failure_layer'),
])
def test_actual_failure_language_retrieves_method_in_mixed_library(tmp_path,query,focus,expected):
    s=snapshot(tmp_path)
    result=retrieve.search(s,query,'REPAIRING',None,focus=focus,prefer_methods=True,general_guidance=False)
    assert expected in [m['card'].get('revision',{}).get('entry_id') for m in result['matches']]
    assert sum(len(json.dumps(m,ensure_ascii=False).encode()) for m in result['matches'])<=12288
    assert not retrieve.search(s,query,'REPAIRING',None,focus=focus,allowed_groups=['unrelated'])['matches']


def test_construction_uses_task_not_transport_boilerplate_in_full_library(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.workspace_knowledge import context
    s=snapshot(tmp_path)
    w=create(tmp_path/'w',(ROOT/'docs/development_texts/tshirt_unified_cold_20261117.txt').read_text(),mainline=True,
        knowledge_snapshot=tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'))
    result=context(w,feedback=dict(operation='session_start',purpose='Construction prevention and evidence-based repair within the current task; references are not mandatory steps.'),incremental=True)
    assert result['matches'] and result['matches'][0]['card']['kind']=='method'
    # With this fixture there are enough applicable methods to fill the grant.
    assert all(m['card']['kind']!='case' for m in result['matches'])
    query=json.loads(next((w.owner/'knowledge_queries').glob('*.json')).read_text())
    assert query['focus'] is None


@pytest.mark.skipif(not os.environ.get('CBA_KNOWLEDGE_SOURCE_DATASETS'),reason='explicit source mounts required')
def test_all_new_sources_available_and_unchanged():
    mounts=json.loads(Path(os.environ['CBA_KNOWLEDGE_SOURCE_DATASETS']).read_text())
    for c in cards():
        result=store.verify_references(c,mounts)
        assert result['references_checked']==len(c['evidence'])
        assert not result['semantic_claim_verified']


@pytest.mark.skipif(not os.environ.get('CBA_REFERENCE_REPLAY_ROOT'),reason='explicit historical run required; not a new simulation')
def test_real_failed_short_report_drives_retrieval_without_raw_geometry(tmp_path):
    root=Path(os.environ['CBA_REFERENCE_REPLAY_ROOT'])
    report=json.loads((root/'workspace/owner/jobs/job_0010/short_gate/check_0001/output/report.json').read_text())
    facts=bounded_facts(report)
    assert any(f['value']=='surface intersections detected' for f in facts)
    assert any(f['field'].endswith('nonadjacent_cloth_intersections') and f['value']==9 for f in facts)
    s=snapshot(tmp_path)
    result=retrieve.search(s,(ROOT/'docs/development_texts/tshirt_unified_cold_20261117.txt').read_text(),
        'REPAIRING',None,focus=json.dumps(facts),prefer_methods=True,general_guidance=False)
    selected=[m['card']['revision']['entry_id'] for m in result['matches']]
    assert 'repair.first_bad_transition' in selected
    assert result['matches'][0]['card']['kind']=='method'
