"""Synthetic cache integrity tests, not physical or autonomous acceptance."""
import json
import shutil

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from tests.test_native_target_composition import stream_fixture
from clothbenchagent.contracts.scene_package import file_digest,immutable_json,digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_target_observation import verified_stream
from clothbenchagent.native_stream_validation import verify


def fixture(tmp_path,monkeypatch):
    (tmp_path/'w').mkdir();(tmp_path/'s').mkdir()
    w=bench(tmp_path/'w');_,original,identity=stream_fixture(tmp_path/'s')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native'))
    immutable_json(folder/'job_result.json',dict(status='COMPLETE'))
    root=folder/'native';shutil.copytree(str(original),str(root))
    accesses=[]
    def source(workspace,job):
        manifest=load(root/'stream_manifest.json')
        binding=dict(source_identity=identity,source_manifest_kind=manifest['schema_version'],
            source_manifest_sha256=file_digest(root/'stream_manifest.json'))
        def observed():
            accesses.append('full traversal')
            for row in verified_stream(root,identity):yield row
        return observed(),binding
    monkeypatch.setattr('clothbenchagent.native_workspace.observation_source',source)
    return w,root,accesses


def test_second_check_keeps_verification_without_decoding_the_whole_stream_again(tmp_path,monkeypatch):
    from clothbenchagent.workspace_scene import retained_check
    w,root,accesses=fixture(tmp_path,monkeypatch)
    req={'test':'synthetic'};p=w.owner/'scene_checks/job_0001/scene_check.json'
    p.parent.mkdir(parents=True)
    row=dict(job='job_0001',requirements_digest=digest(req),status='TARGET_BINDING_VERIFIED',
        state_stream_sha256=file_digest(root/'states.jsonl'),physics_certified=False)
    immutable_json(p,row)
    assert retained_check(w,req,'job_0001')==row
    assert retained_check(w,req,'job_0001')==row and accesses==['full traversal']
    assert verify(w,'job_0001')['cache_hit']
    row['state_stream_sha256']='f'*64;p.write_text(json.dumps(row))
    with pytest.raises(ValueError,match='different state stream'):retained_check(w,req,'job_0001')


@pytest.mark.parametrize('change',['raw','states','manifest','spec','result','receipt','symlink','manifest_symlink'])
def test_cached_identity_cannot_hide_source_or_receipt_tampering(tmp_path,monkeypatch,change):
    w,root,accesses=fixture(tmp_path,monkeypatch);assert not verify(w,'job_0001')['cache_hit']
    receipt=w.owner/'native_stream_validation/job_0001.json'
    if change in ('raw','states'):
        with (root/('raw_states.jsonl' if change=='raw' else 'states.jsonl')).open('a') as f:f.write('{}\n')
    elif change=='manifest':
        p=root/'stream_manifest.json';row=load(p);row['state_count']+=1;p.write_text(json.dumps(row))
    elif change in ('spec','result'):
        p=root.parent/('spec.json' if change=='spec' else 'job_result.json');p.write_text('{}')
    elif change=='receipt':receipt.write_text('{}')
    elif change=='symlink':
        old=receipt.with_suffix('.retained');receipt.rename(old);receipt.symlink_to(old)
    else:
        p=root/'stream_manifest.json';old=p.with_suffix('.retained');p.rename(old);p.symlink_to(old)
    with pytest.raises(ValueError):verify(w,'job_0001')
    assert accesses==['full traversal']


def test_incomplete_first_traversal_is_not_cached_as_a_verified_stream(tmp_path,monkeypatch):
    w,root,accesses=fixture(tmp_path,monkeypatch)
    p=root/'stream_manifest.json';row=load(p);row['state_count']+=1;p.write_text(json.dumps(row))
    with pytest.raises(ValueError,match='count mismatch'):verify(w,'job_0001')
    assert not (w.owner/'native_stream_validation/job_0001.json').exists()


def test_failed_prefix_never_receives_a_complete_stream_validation_receipt(tmp_path,monkeypatch):
    w,root,accesses=fixture(tmp_path,monkeypatch)
    monkeypatch.setattr('clothbenchagent.native_workspace.observation_source',lambda *args:
        (iter([]),dict(source_manifest_kind='committed-failure-prefix')))
    with pytest.raises(ValueError,match='complete sealed'):verify(w,'job_0001')
    assert not (w.owner/'native_stream_validation/job_0001.json').exists()
