import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import file_digest
from tools.review_gallery_preview import review


def test_actual_published_previews_have_bound_visual_review_records():
    # Read-only regression of actual engineering records, not a synthetic
    # visual-judgment test. The review was performed by the owner separately.
    from pathlib import Path
    root=Path('/home/gts/ClothBenchAgent/output/s13_gallery_preview_20261010_002')
    if not root.exists(): pytest.skip('local engineering preview unavailable')
    r=json.loads((root/'visual_review.json').read_text())
    assert r['verdict']=='ACCEPTED_SAMPLED_VISUAL_REVIEW'
    assert r['manifest_sha256']==file_digest(root/'render_manifest.json')
    assert r['native_result_rewritten'] is False
    for frame in r['reviewed_frames']: assert file_digest(root/frame['path'])==frame['sha256']
