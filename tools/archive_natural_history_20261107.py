"""Move four settled studies; one pkexec for read-only bind mounts only.

Owner copies and hashes every file, checks retained source snapshots and settled
accounting, switches paths, then retires only verified local duplicates. The
privileged branch uses only the standard library and four literal mount pairs.
No fstab, sudoers, credentials, native build or live experiment is modified.
"""
import argparse
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path('/home/gts/ClothBenchAgent')
SOURCE = ROOT / 'output'
VOLUME = Path('/media/gts/1A807FBB807F9C47')
DEST = VOLUME / 'ClothBenchAgent_archive/20261107_natural_history'
RECORDS = Path('/home/gts/ClothBenchAgent_archive_records/20261107_natural_history')
PLAN = RECORDS / 'plan.json'
NAMES = ('natural_scene_study_20261106_v1', 'natural_scene_retry_20261106_v2',
         'natural_pins_study_20261106_v1', 'natural_pins_retry_20261107_v2')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def regular(path, directory=True):
    if any(p.is_symlink() for p in (path,) + tuple(path.parents)):
        raise ValueError('redirected archive path: ' + str(path))
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError('missing archive path: ' + str(path))


def read(path):
    regular(path, False)
    if path.stat().st_size > 32 * 1024**2:
        raise ValueError('oversized metadata')
    return json.loads(path.read_text())


def marker(name):
    if name not in NAMES:
        raise ValueError('outside fixed batch')
    return dict(archive=str(DEST / name), record=str(RECORDS / (name + '.manifest.json')),
                instruction='mount archive at this original path; do not fabricate missing experiment evidence')


def placeholder(name):
    source = SOURCE / name
    regular(source)
    path = source / 'ARCHIVE_MOUNT_REQUIRED.json'
    if os.path.ismount(str(source)) or set(source.iterdir()) != {path} or read(path) != marker(name):
        raise ValueError('refusing to cover non-placeholder data: ' + name)


def privileged_mount():
    if os.geteuid() != 0 or os.environ.get('PKEXEC_UID') != '1000':
        raise ValueError('one explicitly approved owner pkexec required')
    plan = read(PLAN)
    if (plan['names'] != list(NAMES) or plan['script_sha256'] != digest(Path(__file__).resolve())
            or set(plan['manifest_sha256']) != set(NAMES)):
        raise ValueError('batch identity changed')
    row = subprocess.check_output(['/usr/bin/findmnt', '-rn', '-o', 'SOURCE,FSTYPE,OPTIONS',
                                   '--target', str(VOLUME)], universal_newlines=True).splitlines()[0].split()
    uuid = subprocess.check_output(['/usr/bin/lsblk', '-no', 'UUID', '/dev/sda3'], universal_newlines=True).strip()
    if row[:2] != ['/dev/sda3', 'fuseblk'] or 'rw' not in row[2].split(',') or uuid != '1A807FBB807F9C47':
        raise ValueError('archive volume identity/state changed')
    for name in NAMES:
        placeholder(name)
        regular(DEST / name)
        regular(RECORDS / 'hold' / name)
        path = RECORDS / (name + '.manifest.json')
        value = read(path)
        if (digest(path) != plan['manifest_sha256'][name] or value['source'] != str(SOURCE / name)
                or value['destination'] != str(DEST / name)):
            raise ValueError('manifest identity changed')
    created = []
    try:
        for name in NAMES:
            placeholder(name)
            subprocess.run(['/usr/bin/mount', '--bind', str(DEST / name), str(SOURCE / name)], check=True)
            created.append(name)
            subprocess.run(['/usr/bin/mount', '-o', 'remount,bind,ro', str(SOURCE / name)], check=True)
            if not os.path.samefile(str(SOURCE / name), str(DEST / name)):
                raise ValueError('incorrect mount target')
            print('Read-only bind: ' + name, flush=True)
    except BaseException:
        for name in reversed(created):
            subprocess.run(['/usr/bin/umount', str(SOURCE / name)], check=False)
        raise


def finish():
    if os.geteuid() != 1000:
        raise ValueError('copy, audit and cleanup must run as owner')
    sys.path.insert(0, str(ROOT))
    from tools import archive_completed_msc as core
    from tools.archive_natural_scene_sources import verify as verify_snapshot
    core.SOURCE, core.VOLUME, core.DEST, core.RECORDS, core.NAMES = SOURCE, VOLUME, DEST, RECORDS, NAMES
    core.volume_ready()
    if RECORDS.exists() or DEST.exists():
        raise ValueError('existing batch requires explicit reconciliation; never overwrite/replay')
    snapshots = {}
    with ExitStack() as stack:
        for name in NAMES:
            source = SOURCE / name
            regular(source)
            if os.path.ismount(str(source)):
                raise ValueError('source already archived')
            lock = stack.enter_context((source / 'study.lock').open('r+b'))
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            report = read(source / 'report.json')
            if (report['all_cases_evaluated'] is not True or report['accounting_reconciled'] is not True
                    or any(r['status'] == 'RESERVED' for r in report['budget']['work'])):
                raise ValueError('unsettled experiment: ' + name)
            snapshots[name] = verify_snapshot(source)
        for name in NAMES:
            core.copy_one(name)
        core.write_new(PLAN, dict(names=list(NAMES), script_sha256=digest(Path(__file__).resolve()),
            manifest_sha256={name: digest(RECORDS / (name + '.manifest.json')) for name in NAMES},
            source_snapshots=snapshots,
            scope='Four completed study trees only; one pkexec for read-only mounts; owner removes verified duplicates.'))
        (RECORDS / 'hold').mkdir()
        prepared = []
        try:
            for name in NAMES:
                (SOURCE / name).rename(RECORDS / 'hold' / name)
                prepared.append(name)
                (SOURCE / name).mkdir()
                core.write_new(SOURCE / name / 'ARCHIVE_MOUNT_REQUIRED.json', marker(name))
            print('ONE password authorization for four read-only mounts', flush=True)
            subprocess.run(['/usr/bin/pkexec', '/usr/bin/python3', '-I', '-B',
                            str(Path(__file__).resolve()), 'privileged-mount'], check=True)
        except BaseException:
            for name in reversed(prepared):
                if os.path.ismount(str(SOURCE / name)):
                    continue
                placeholder(name)
                (SOURCE / name / 'ARCHIVE_MOUNT_REQUIRED.json').unlink()
                (SOURCE / name).rmdir()
                (RECORDS / 'hold' / name).rename(SOURCE / name)
            raise
        findings = {}
        for name in NAMES:
            core.mounted(name)
            core.verify(SOURCE / name, core.manifest(name)['inventory'])
            if verify_snapshot(SOURCE / name) != snapshots[name]:
                raise ValueError('retained study changed')
            core.write_new(RECORDS / (name + '.mounted.json'), dict(verified=True,
                original_copy_retained=str(RECORDS / 'hold' / name), batch_plan_sha256=digest(PLAN)))
            findings[name] = dict(full_content_verified=True,
                manifest_sha256=digest(RECORDS / (name + '.manifest.json')), source_snapshot=snapshots[name])
        core.write_new(RECORDS / 'post_mount_audit.json', dict(passed=True, findings=findings))
        for name in NAMES:
            core.retire_one(name)
        result = dict(completed=True, directories=len(NAMES),
            bytes_relocated=sum(core.manifest(name)['bytes'] for name in NAMES),
            original_paths_readable=True, password_requests=1, persistent_permission_changes=False)
        core.write_new(RECORDS / 'completion.json', result)
        print(json.dumps(result), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('finish', 'privileged-mount'))
    args = p.parse_args()
    {'finish': finish, 'privileged-mount': privileged_mount}[args.action]()
