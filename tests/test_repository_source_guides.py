"""Source-only repository knowledge, never a claim of native execution."""
import json
from pathlib import Path
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.experience import records,store,retrieve

ROOT=Path(__file__).resolve().parents[1]


def test_source_guides_are_version_bound_and_do_not_cross_repository_identity(tmp_path):
    rows=[records.validate(json.loads(p.read_text())) for p in sorted((ROOT/'knowledge/repositories').glob('*.json'))]
    assert rows
    # Catalogue growth is not a failure of dependency isolation. Exercise
    # every current record independently, including those that would exceed
    # the combined retrieval page's byte limit.
    for index,row in enumerate(rows):
        assert row['kind']=='repository_fact' and row['origin']['author']=='external_agent'
        assert row['applicability']['binding_scope']=='source_text_only'
        assert row['applicability']['runtime_identity_digest'] is None
        assert row['status']=='observed' and row['case_record'] is None
        root=tmp_path/('kb_'+str(index))
        key=store.put(root,row)
        snapshot=store.snapshot(root,row['applicability']['source_groups'])
        dependencies=[d['identity'] for d in row['details']['dependencies']]
        found=retrieve.search(snapshot,'初始化 材料 时间步','PREPARING',None,dependencies=dependencies,card_id=key)
        assert [m['card_id'] for m in found['matches']]==[key]
        for deps in ([],['f'*64]):
            missing=retrieve.search(snapshot,'初始化 材料 时间步','PREPARING',None,dependencies=deps,card_id=key)
            assert not missing['matches'] and missing['filtered']['dependency']==1
