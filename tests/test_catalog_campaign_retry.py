"""Synthetic campaign provenance checks, not actual garment acceptance."""
import pytest

from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.run_catalog_nl_campaign import retry_lineage, text_for
from tests.test_scene_package_pipeline import tmp_path


def prior(tmp_path):
    root=tmp_path/'old'
    immutable_json(root/'campaign_result.json',dict(cases=[dict(case_id='short_skirt',status='STOPPED')]))
    immutable_json(root/'runtime.json',dict(unit_test=True))
    immutable_json(root/'short_skirt/result.json',dict(status='STOPPED'))
    immutable_json(root/'short_ankle/result.json',dict(status='ACCEPTED'))
    immutable_json(root/'short_ankle/delivery/receipt.json',dict(status='DELIVERED'))
    (root/'inputs').mkdir()
    (root/'inputs/short_skirt.txt').write_text(text_for('短袖 T 恤','短裙')+'\n')
    immutable_json(root/'campaign_plan.json',dict(baseline_reference=str(root/'short_ankle'),
        input_hashes={'short_skirt':file_digest(root/'inputs/short_skirt.txt')}))
    return root


def test_retry_preserves_input_and_failed_evidence_without_candidate_replay(tmp_path):
    root=prior(tmp_path)
    result=retry_lineage(root,['short_skirt'])
    assert result['previous_campaign']==str(root)
    assert set(result['previous_failed_results'])=={'short_skirt'}
    assert 'No previous model response' in result['reuse']
    assert not (root/'short_skirt/normalized_plan.json').exists()


@pytest.mark.parametrize('cases',[[],['short_skirt','short_skirt'],['short_ankle'],['unknown']])
def test_retry_does_not_rerun_success_or_fabricate_cases(tmp_path,cases):
    with pytest.raises(ValueError):retry_lineage(prior(tmp_path),cases)


def test_retry_rejects_changed_user_text(tmp_path):
    root=prior(tmp_path);(root/'inputs/short_skirt.txt').write_text('weaker conditions')
    with pytest.raises(ValueError,match='exact original'):retry_lineage(root,['short_skirt'])
