import json
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import file_digest
from tools import gallery_campaign_status as campaign


def test_thumbnail_only_uses_bound_reviewed_image(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, 'ROOT', tmp_path)
    registry=tmp_path/'registry.csv'; registry.write_text('candidate_id,name\nS05,Sphere drape\n')
    monkeypatch.setattr(campaign, 'REGISTRY', registry)
    preview=tmp_path/'output/s05_gallery_preview_test'; preview.mkdir(parents=True)
    (preview/'index.html').write_text('synthetic page')
    (preview/'frame.png').write_bytes(b'synthetic image')
    manifest={'candidate_id':'S05','index_sha256':file_digest(preview/'index.html'),
        'provenance':{'spec':{'segments':80}},'frames':[{'path':'frame.png','step':60,
        'time_s':1.2,'sha256':file_digest(preview/'frame.png')}]}
    (preview/'render_manifest.json').write_text(json.dumps(manifest))
    status_root=tmp_path/'output/campaign'
    entry=campaign.refresh(status_root)[0]
    assert entry['state']=='RENDERED_AWAITING_VISUAL_REVIEW'
    assert 'thumbnail' not in entry['previews'][0]
    (preview/'visual_review.json').write_text(json.dumps({'verdict':'ACCEPTED_SAMPLED_VISUAL_REVIEW',
        'manifest_sha256':file_digest(preview/'render_manifest.json')}))
    entry=campaign.refresh(status_root)[0]
    assert entry['state']=='GALLERY_READY'
    assert entry['previews'][0]['thumbnail']['path']==str(preview/'frame.png')
    assert 'loading="lazy"' in (status_root/'index.html').read_text()
    (preview/'frame.png').write_bytes(b'changed image')
    entry=campaign.refresh(status_root)[0]
    assert entry['state']!='GALLERY_READY'
    assert 'thumbnail' not in entry['previews'][0]
    assert 'loading="lazy"' not in (status_root/'index.html').read_text()


def test_export_progress_is_not_claimed_as_native_or_visual_acceptance(tmp_path,monkeypatch):
    monkeypatch.setattr(campaign,'ROOT',tmp_path)
    registry=tmp_path/'registry.csv'; registry.write_text('candidate_id,name\nS17,MSC\n')
    monkeypatch.setattr(campaign,'REGISTRY',registry)
    trial=tmp_path/'output/s17_contact_mesh80_test'; native=trial/'execution/native'; native.mkdir(parents=True)
    (trial/'plan.json').write_text(json.dumps({'spec':{'steps':60}}))
    for step in (0,1,2): (native/('shell%d.obj'%step)).write_text('synthetic placeholder only')
    entry=campaign.refresh(tmp_path/'output/campaign')[0]
    assert entry['state']=='DEVELOPMENT_IN_PROGRESS'
    assert entry['attempts']==[] and entry['previews']==[]
    assert entry['unfinished_attempts'][0]['last_exported_step']==2
    assert entry['unfinished_attempts'][0]['expected_steps']==60
    assert '待最终检查' in (tmp_path/'output/campaign/index.html').read_text()
