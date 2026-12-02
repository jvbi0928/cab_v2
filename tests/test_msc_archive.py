"""Cold migration guards; fixtures only, no mounts or real data deletion."""
import pytest
from .test_scene_package_pipeline import tmp_path
from tools import archive_completed_msc as archive


def test_copy_verification_detects_modified_and_extra_bytes(tmp_path):
    root=tmp_path/'data'; root.mkdir(); (root/'frame').write_bytes(b'original')
    expected=archive.inventory(root)
    (root/'frame').write_bytes(b'changed')
    with pytest.raises(ValueError,match='mismatch'): archive.verify(root,expected)
    (root/'frame').write_bytes(b'original'); (root/'extra').write_text('unexpected')
    with pytest.raises(ValueError,match='mismatch'): archive.verify(root,expected)


def test_archive_rejects_symlink_and_retains_original_posix_metadata(tmp_path):
    root=tmp_path/'data'; root.mkdir(); p=root/'frame'; p.write_bytes(b'original'); p.chmod(0o600)
    expected=archive.inventory(root)
    assert expected['frame']['mode']==0o600
    p.chmod(0o700)
    assert archive.verify(root,expected)  # NTFS mode is not claimed byte content.
    (root/'alias').symlink_to(p)
    with pytest.raises(ValueError,match='symlink'): archive.inventory(root)


def test_manifest_never_accepts_an_unselected_directory():
    with pytest.raises(ValueError,match='four explicitly'): archive.manifest('unrelated user folder')


def fixture(tmp_path,monkeypatch):
    source,records,target=tmp_path/'source',tmp_path/'records',tmp_path/'target'
    name=archive.NAMES[0]
    for root in (source/name, records/'hold'/name, target/name):
        root.mkdir(parents=True); (root/'frame').write_bytes(b'original')
    monkeypatch.setattr(archive,'SOURCE',source)
    monkeypatch.setattr(archive,'DEST',target)
    monkeypatch.setattr(archive,'RECORDS',records)
    monkeypatch.setattr(archive,'mounted',lambda name:None)
    archive.write_new(records/(name+'.manifest.json'),{'source':str(source/name),
        'destination':str(target/name),'inventory':archive.inventory(source/name),'bytes':8})
    return source,records,name


def test_failed_independent_audit_preserves_original_copy(tmp_path,monkeypatch):
    source,records,name=fixture(tmp_path,monkeypatch)
    archive.write_new(records/'post_mount_audit.json',{'passed':False})
    with pytest.raises(ValueError,match='independent'): archive.retire_one(name)
    assert (records/'hold'/name/'frame').read_bytes()==b'original'


def test_changed_archive_never_releases_original_copy(tmp_path,monkeypatch):
    source,records,name=fixture(tmp_path,monkeypatch)
    archive.write_new(records/'post_mount_audit.json',{'passed':True})
    (source/name/'frame').write_bytes(b'changed')
    with pytest.raises(ValueError,match='mismatch'): archive.retire_one(name)
    assert (records/'hold'/name/'frame').read_bytes()==b'original'
