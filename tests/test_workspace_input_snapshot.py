"""Snapshot recovery fixtures: no real subprocess is claimed by the mocked launch."""
from types import SimpleNamespace
import zipfile

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench,invoke
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_input_snapshot import export_inputs


def started(tmp_path,monkeypatch,files,**limits):
    w=bench(tmp_path,**limits)
    for name,value in files.items():
        p=w.work/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(value)
    monkeypatch.setattr('clothbenchagent.agent_workspace.subprocess.Popen',lambda *a,**k:SimpleNamespace(pid=999999999))
    job=w.start_job(['/usr/bin/python3','-c','pass'],1)['job']
    return w,job,w.owner/'jobs'/job


def test_live_read_blocked_but_original_input_readable_and_idempotent(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'driver.py':b'print(7)\n','identity.json':b'{}'})
    (w.work/'driver.py').write_text('different live file')
    r,v=invoke(w,'live',op='read',path='work/driver.py');assert not r['success']
    r,v=invoke(w,'snapshot',op='input_snapshot',job=job,paths=['work/driver.py','work/identity.json'])
    assert r['success'] and v['read_only']
    path=v['files']['work/driver.py']['path']
    assert (w.root/path).read_text()=='print(7)\n'
    r,content=invoke(w,'read-copy',op='read',path=path)
    assert r['success'] and content['text']=='1: print(7)'
    r,_=invoke(w,'edit-copy',op='write',path=path,content='change',expected_sha256=content['sha256']);assert not r['success']
    assert export_inputs(w,job,['work/identity.json','work/driver.py'])==v
    assert not list(w.owner.glob('input_export_*'))


def test_unretained_file_never_falls_back_to_live_and_cleans_partial_copy(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'a.py':b'pass','z.bin':b'not retained'})
    with pytest.raises(ValueError,match='not retained'):export_inputs(w,job,['work/a.py','work/z.bin'])
    assert not list(w.owner.glob('input_export_*')) and not list((w.root/'evidence').glob('input_*'))


def test_frozen_native_assets_are_exported_and_hash_checked(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'mesh.obj':b'v 0 0 0\n'})
    (folder/'inputs').mkdir();frozen=folder/'inputs/asset_0.obj';frozen.write_bytes((w.work/'mesh.obj').read_bytes())
    spec=load(folder/'spec.json');spec['native_assets']={'work/mesh.obj':dict(path=str(frozen),sha256=file_digest(frozen))}
    # Test fixture adds a native frozen input; it does not claim native execution.
    (folder/'spec.json').unlink();immutable_json(folder/'spec.json',spec)
    (w.work/'mesh.obj').write_text('changed')
    v=export_inputs(w,job,['work/mesh.obj'])
    assert v['files']['work/mesh.obj']['origin']=='frozen_native_input'
    assert (w.root/v['files']['work/mesh.obj']['path']).read_text()=='v 0 0 0\n'
    (w.root/v['files']['work/mesh.obj']['path']).write_text('tampered evidence')
    with pytest.raises(ValueError,match='changed'):export_inputs(w,job,['work/mesh.obj'])


def test_source_archive_tamper_is_not_read_and_leaves_no_temp_cache(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'driver.py':b'pass'})
    with zipfile.ZipFile(str(folder/'candidate_sources.zip'),'a') as z:z.writestr('extra.py','tamper')
    with pytest.raises(ValueError,match='archive changed'):export_inputs(w,job,['work/driver.py'])
    assert not list(w.owner.glob('input_export_*'))


def test_component_frozen_input_requires_owner_snapshot_and_original_hash(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'mesh.obj':b'v 0 0 0\n'})
    (folder/'component_inputs').mkdir();frozen=folder/'component_inputs/0.obj'
    frozen.write_bytes((w.work/'mesh.obj').read_bytes());sha=file_digest(frozen)
    spec=load(folder/'spec.json');spec['component_call']=dict(request_sha256='fixture-request',inputs={'work/mesh.obj':dict(sha256=sha)})
    (folder/'spec.json').unlink();immutable_json(folder/'spec.json',spec)
    immutable_json(folder/'component_input_snapshot.json',dict(request_sha256='fixture-request',
        files={'work/mesh.obj':dict(path=str(frozen),sha256=sha,bytes=frozen.stat().st_size)}))
    (w.work/'mesh.obj').write_text('live mutation')
    r=export_inputs(w,job,['work/mesh.obj'])
    assert r['files']['work/mesh.obj']['origin']=='frozen_component_input'


@pytest.mark.parametrize('paths',[['/etc/passwd'],['work/../secret'],['work/missing.py'],['work/a.py']*2,[],[{}]])
def test_snapshot_paths_are_explicit_registered_inputs(tmp_path,monkeypatch,paths):
    w,job,folder=started(tmp_path,monkeypatch,{'a.py':b'pass'})
    with pytest.raises(ValueError):export_inputs(w,job,paths)


def test_snapshot_respects_shared_evidence_quota(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'a.py':b'pass'},max_work_bytes=16384)
    with pytest.raises(ValueError,match='evidence allowance'):export_inputs(w,job,['work/a.py'])
    assert not list(w.owner.glob('input_export_*'))


def test_snapshot_manifest_itself_respects_file_limit(tmp_path,monkeypatch):
    w,job,folder=started(tmp_path,monkeypatch,{'a.py':b'pass'},max_file_bytes=128)
    with pytest.raises(ValueError,match='resource inventory exceeded'):export_inputs(w,job,['work/a.py'])
    assert not list(w.owner.glob('input_export_*')) and not list((w.root/'evidence').glob('input_*'))
