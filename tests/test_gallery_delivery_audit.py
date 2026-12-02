"""Synthetic chain-integrity checks; these are not physical scene tests."""
import copy
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import file_digest
from tools import audit_gallery_delivery as delivery


def fixture_chain(tmp_path, monkeypatch):
    monkeypatch.setattr(delivery, 'ROOT', tmp_path)
    study = tmp_path / 'study'
    preview = tmp_path / 'preview'
    study.mkdir(); preview.mkdir()
    snapshot = study / 'implementation_snapshot' / 'tools'
    snapshot.mkdir(parents=True)
    (snapshot / 'driver.py').write_text('frozen implementation\n')
    (study / 'trajectory.bin').write_bytes(b'synthetic trajectory, not native evidence')
    common = {'candidate_id': 'S05', 'model_calls': 0,
              'agent_closed_loop_success': False, 'formal_ready': False}
    def write(path, data):
        path.write_text(json.dumps(data))
    plan = dict(common, spec={'segments': 80, 'steps': 1, 'dt': .02},
                source_hashes={str(tmp_path / 'tools/driver.py'): file_digest(snapshot / 'driver.py')})
    write(study / 'plan.json', plan)
    result = dict(common, status='PASS', wall_seconds=1,
                  plan_sha256=file_digest(study / 'plan.json'),
                  artifacts={'trajectory.bin': file_digest(study / 'trajectory.bin')})
    write(study / 'result.json', result)
    frames = []
    for step in range(2):
        path = preview / ('frame_%04d.png' % step)
        path.write_bytes(b'synthetic image ' + str(step).encode())
        frames.append({'step': step, 'time_s': step * .02, 'path': path.name, 'sha256': file_digest(path)})
    (preview / 'movie.mp4').write_bytes(b'synthetic movie')
    (preview / 'index.html').write_text('synthetic page')
    manifest = dict(common, geometry_modifiers=[], smooth_shading=False, frames=frames,
        index_sha256=file_digest(preview / 'index.html'),
        video={'path': 'movie.mp4', 'sha256': file_digest(preview / 'movie.mp4'), 'interpolation': False},
        provenance={'study_root': str(study), 'plan_sha256': file_digest(study / 'plan.json'),
                    'result_sha256': file_digest(study / 'result.json'),
                    'source': str(study / 'trajectory.bin'), 'source_sha256': file_digest(study / 'trajectory.bin')})
    write(preview / 'render_manifest.json', manifest)
    review = {'candidate_id': 'S05', 'verdict': 'ACCEPTED_SAMPLED_VISUAL_REVIEW',
              'manifest_sha256': file_digest(preview / 'render_manifest.json'), 'reviewed_frames': [frames[-1]]}
    write(preview / 'visual_review.json', review)
    entry = {'candidate_id': 'S05', 'state': 'GALLERY_READY',
             'previews': [{'path': str(preview / 'index.html'), 'fine_resolution': True, 'visual_review_accepted': True}]}
    return entry, study, preview, manifest, review, write


def test_intact_synthetic_chain_is_verified(tmp_path, monkeypatch):
    entry, _, _, _, _, _ = fixture_chain(tmp_path, monkeypatch)
    record = delivery.verify(entry)
    assert record['status'] == 'VERIFIED_CHAIN'
    assert record['frame_count'] == 2
    assert record['formal_ready'] is False
    assert record['attempt_wall_seconds_including_measurement']==1
    assert record['native_seconds_including_observation_and_export'] is None
    assert 'native_wall_seconds' not in record


@pytest.mark.parametrize('relative', ['study/trajectory.bin',
    'study/implementation_snapshot/tools/driver.py', 'preview/frame_0000.png',
    'preview/movie.mp4', 'preview/index.html'])
def test_changed_file_rejected(tmp_path, monkeypatch, relative):
    entry, _, _, _, _, _ = fixture_chain(tmp_path, monkeypatch)
    (tmp_path / relative).write_bytes(b'changed')
    with pytest.raises(ValueError): delivery.verify(entry)


@pytest.mark.parametrize('mutation', ['wrong_candidate', 'empty_frame_inventory',
    'duplicate_frame', 'wrong_time', 'interpolation', 'formal_claim'])
def test_changed_manifest_rejected_even_with_rebound_review(tmp_path, monkeypatch, mutation):
    entry, _, preview, manifest, review, write = fixture_chain(tmp_path, monkeypatch)
    if mutation == 'wrong_candidate': manifest['candidate_id'] = 'S01'
    if mutation == 'empty_frame_inventory': manifest['frames'] = []
    if mutation == 'duplicate_frame': manifest['frames'].append(copy.deepcopy(manifest['frames'][0]))
    if mutation == 'wrong_time': manifest['frames'][0]['time_s'] = .2
    if mutation == 'interpolation': manifest['video']['interpolation'] = True
    if mutation == 'formal_claim': manifest['formal_ready'] = True
    write(preview / 'render_manifest.json', manifest)
    review['manifest_sha256'] = file_digest(preview / 'render_manifest.json')
    write(preview / 'visual_review.json', review)
    with pytest.raises(ValueError): delivery.verify(entry)


def test_no_fine_review_remains_pending():
    assert delivery.verify({'candidate_id': 'S05', 'state': 'DEVELOPMENT_IN_PROGRESS',
        'previews': []})['status'] == 'PENDING_FINE_REVIEW'


def test_unbound_native_timing_file_rejected(tmp_path,monkeypatch):
    entry,study,_,_,_,write=fixture_chain(tmp_path,monkeypatch)
    (study/'execution').mkdir()
    write(study/'execution/child_result.json',{'simulation_seconds_including_observation_and_export':.5})
    with pytest.raises(ValueError): delivery.verify(entry)
