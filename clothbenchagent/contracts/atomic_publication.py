"""Immutable publication without assuming hard links (e.g. removable volumes).

All cooperating owner writers use a retained advisory lock and one same-volume
rename. Candidate sandboxes cannot access these paths. This is not protection
against a privileged external writer deliberately ignoring the lock.
"""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shutil
import stat
import tempfile

from .scene_package import file_digest

BACKEND = 'owner-lock-atomic-rename-v1'


def regular_path(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path,)+tuple(path.parents)) or path.resolve() != path:
        raise ValueError('redirected immutable publication path')
    if path.exists() and not path.is_file():raise ValueError('immutable publication requires a regular file')
    return path


def sync_directory(path):
    fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


@contextmanager
def lock(path):
    path = regular_path(path);path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError('publication lock is not regular')
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:yield
        finally:fcntl.flock(fd, fcntl.LOCK_UN)
    finally:os.close(fd)


def publish(path, writer, equivalent, lock_path=None, temporary_parent=None, retain_failed=True):
    """Writer fills an unpublished file. Only verified complete bytes are renamed.

    Failed temporary copies may remain; they never occupy the final path or
    become evidence. Put temporary_parent outside an artifact inventory when
    publishing a payload file. Its source remains unchanged on any failure.
    """
    path = regular_path(path);path.parent.mkdir(parents=True, exist_ok=True)
    temporary_parent = Path(temporary_parent).absolute() if temporary_parent else path.parent
    if any(p.is_symlink() for p in (temporary_parent,)+tuple(temporary_parent.parents)) or temporary_parent.resolve()!=temporary_parent:
        raise ValueError('redirected publication staging directory')
    temporary_parent.mkdir(parents=True, exist_ok=True)
    if os.stat(str(temporary_parent)).st_dev != os.stat(str(path.parent)).st_dev:
        raise ValueError('atomic publication requires same-volume staging')
    with lock(lock_path or path.parent/'.cba-publication.lock'):
        regular_path(path)
        if path.exists():
            if not equivalent(path):raise ValueError('immutable publication changed; refusing overwrite')
            sync_directory(path.parent)
            return path
        pending = None
        try:
            with tempfile.NamedTemporaryFile(prefix=path.name+'.pending.', dir=str(temporary_parent), delete=False) as stream:
                pending = Path(stream.name);writer(stream);stream.flush();os.fsync(stream.fileno())
            if not equivalent(pending):raise ValueError('unpublished bytes differ from expected content')
            # The retained lock serializes every owner publisher for this path.
            # Never substitute an overwrite/retry after an unexpected conflict.
            if path.exists() or path.is_symlink():raise ValueError('publication target appeared outside the owner lock')
            os.rename(str(pending), str(path))
            sync_directory(path.parent)
            if temporary_parent != path.parent:sync_directory(temporary_parent)
        finally:
            if pending is not None and pending.exists() and not retain_failed:pending.unlink()
    return path


def write_bytes(path, data, equivalent=None, retain_failed=True):
    if not isinstance(data, bytes):raise ValueError('explicit immutable bytes required')
    def same(p):return p.stat().st_size == len(data) and p.read_bytes() == data
    return publish(path, lambda stream:stream.write(data), equivalent or same, retain_failed=retain_failed)


def copy_file(source, target, expected, temporary_parent, lock_path, max_temporary_bytes):
    source = regular_path(source)
    if source.stat().st_size != expected['bytes'] or file_digest(source) != expected['sha256']:
        raise ValueError('publication source changed')
    temporary_parent = Path(temporary_parent)
    # Killed publishers can leave orphan copies. Bound their accumulation and
    # report it, rather than silently deleting evidence or creating endless copies.
    used = 0
    if temporary_parent.exists():
        for p in temporary_parent.iterdir():
            regular_path(p);used += p.stat().st_size
    target = regular_path(target)
    if not target.exists() and used+expected['bytes'] > max_temporary_bytes:
        raise OSError('bounded publication staging exhausted; preserve completed source and inspect orphan temporary copies')
    def same(p):return p.stat().st_size==expected['bytes'] and file_digest(p)==expected['sha256']
    def writer(out):
        with source.open('rb') as src:shutil.copyfileobj(src, out, 1024*1024)
    return publish(target, writer, same, lock_path=lock_path, temporary_parent=temporary_parent)


def storage_preflight(root):
    """Exercise the actual publication operations before spending model tokens."""
    root = Path(root)
    with tempfile.TemporaryDirectory(prefix='storage_probe_', dir=str(root)) as temporary:
        base = Path(temporary);source = base/'record.json';data=b'{"probe":"owner publication"}\n'
        write_bytes(source, data);write_bytes(source, data)
        rejected=False
        try:write_bytes(source, b'changed')
        except ValueError:rejected=True
        if not rejected or source.read_bytes()!=data:raise ValueError('immutable publication preflight failed')
        expected=dict(bytes=len(data),sha256=file_digest(source))
        copy_file(source,base/'publication/record.json',expected,base/'copy_staging',base/'copy.lock',65536)
        os.rename(str(base/'publication'),str(base/'delivered'));sync_directory(base)
        if file_digest(base/'delivered/record.json')!=expected['sha256']:raise ValueError('directory publication preflight failed')
    return dict(schema_version='storage-publication-preflight-v1',status='OPERATIONS_VERIFIED',backend=BACKEND,
        hard_links_required=False,operations=['file_fsync','owner_advisory_lock','immutable_conflict_rejection',
            'verified_copy','file_rename','directory_rename','directory_fsync'],model_calls=0,
        scope='Actual operations on the selected output volume; not a guarantee against future disk/permission failures or hardware power loss.')
