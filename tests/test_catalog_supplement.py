from tools.assemble_catalog_nl_supplement import select_cases,collect
from tests.test_scene_package_pipeline import tmp_path
import pytest


def test_gallery_can_choose_success_without_deleting_later_failure():
    records=[dict(case_id='short_skirt',status='STOPPED',trial_id='a'),
             dict(case_id='short_skirt',status='ACCEPTED',trial_id='b'),
             dict(case_id='short_skirt',status='STOPPED',trial_id='c')]
    assert select_cases(records)['short_skirt']['trial_id']=='b'
    assert len(records)==3 and records[-1]['status']=='STOPPED'


def test_aggregator_never_double_counts_same_campaign(tmp_path):
    with pytest.raises(ValueError,match='unique'):collect([tmp_path,tmp_path])
