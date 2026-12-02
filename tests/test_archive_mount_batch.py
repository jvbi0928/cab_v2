"""Single-auth archive helper checks; no live mounts, pkexec or deletes."""
from pathlib import Path
import pytest
from .test_scene_package_pipeline import tmp_path
from tools import archive_mount_batch_20261010 as batch
from tools.archive_completed_msc import write_new


def test_literal_batch_has_only_nine_previously_pending_paths():
    assert len(batch.NAMES) == len(set(batch.NAMES)) == 9
    assert batch.NAMES[0] == 's20_contact_mesh80_20261010_r01'
    assert all('/' not in n and '..' not in n for n in batch.NAMES)
    with pytest.raises(ValueError, match='fixed nine'):
        batch.marker_value('../elsewhere')


def test_non_privileged_call_never_attempts_mount(monkeypatch):
    monkeypatch.setattr(batch.os, 'geteuid', lambda: 1000)
    with pytest.raises(ValueError, match='owner-approved'):
        batch.privileged_mount()


def test_wrong_invoking_owner_never_attempts_mount(monkeypatch):
    monkeypatch.setattr(batch.os, 'geteuid', lambda: 0)
    monkeypatch.setenv('PKEXEC_UID', '1234')
    with pytest.raises(ValueError, match='owner-approved'):
        batch.privileged_mount()


def test_real_digest_accepts_path_and_string(tmp_path):
    p = tmp_path / 'data'
    p.write_bytes(b'abc')
    assert batch.digest(p) == batch.digest(str(p))
    assert batch.digest(p) == 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'


def test_placeholder_refuses_extra_files_and_symlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, 'SOURCE', tmp_path)
    name = batch.NAMES[0]
    root = tmp_path / name
    root.mkdir()
    write_new(root / 'ARCHIVE_MOUNT_REQUIRED.json', batch.marker_value(name))
    batch.placeholder(name)
    (root / 'user-file').write_bytes(b'keep')
    with pytest.raises(ValueError, match='non-placeholder'):
        batch.placeholder(name)
    alias = tmp_path / 'alias'
    alias.symlink_to(root)
    with pytest.raises(ValueError, match='redirected'):
        batch.regular(alias)


def test_denied_batch_restores_original_without_deleting_its_bytes(tmp_path, monkeypatch):
    source, records = tmp_path / 'source', tmp_path / 'records'
    monkeypatch.setattr(batch, 'SOURCE', source)
    monkeypatch.setattr(batch, 'RECORDS', records)
    name = batch.NAMES[0]
    (source / name).mkdir(parents=True)
    hold = records / 'hold' / name
    hold.mkdir(parents=True)
    (hold / 'original').write_bytes(b'preserved')
    write_new(source / name / 'ARCHIVE_MOUNT_REQUIRED.json', batch.marker_value(name))
    batch.rollback_placeholders([name])
    assert (source / name / 'original').read_bytes() == b'preserved'
    assert not hold.exists()


def test_rollback_does_not_cover_live_mount(tmp_path, monkeypatch):
    monkeypatch.setattr(batch.os.path, 'ismount', lambda p: True)
    batch.rollback_placeholders([batch.NAMES[0]])


def test_regular_root_checks_parent_symlinks(tmp_path):
    real = tmp_path / 'real'
    real.mkdir()
    (real / 'child').mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(real)
    with pytest.raises(ValueError, match='redirected'):
        batch.regular(alias / 'child')
