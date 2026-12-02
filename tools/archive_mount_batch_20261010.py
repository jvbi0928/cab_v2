"""Finish the nine pending cold mounts with ONE scoped pkexec invocation.

The privileged branch imports only the standard library and only mounts the
nine literal paths below. Hashing, renames, evidence checks, duplicate cleanup
and reporting run as the ordinary owner. No sudoers/polkit/fstab edits.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path('/home/gts/ClothBenchAgent')
SOURCE = ROOT / 'output'
VOLUME = Path('/media/gts/1A807FBB807F9C47')
DEST = VOLUME / 'ClothBenchAgent_archive/20261010_scene_history'
RECORDS = Path('/home/gts/ClothBenchAgent_archive_records/20261010_scene_history')
PLAN = RECORDS / 'remaining_batch_mount_v1.json'
NAMES = (
    's20_contact_mesh80_20261010_r01',
    's21_contact_mesh20_20261010_r01', 's21_contact_mesh80_20261010_r01',
    's22_contact_mesh20_20261010_r01', 's22_contact_mesh80_20261010_r01',
    's23_contact_mesh20_20261010_r01', 's23_contact_mesh80_20261010_r01',
    's24_contact_mesh20_20261010_r01', 's24_contact_mesh80_20261010_r01',
)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def regular(path, directory=True):
    path = Path(path)
    if any(p.is_symlink() for p in (path,) + tuple(path.parents)):
        raise ValueError('No redirected archive paths permitted')
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError('Missing fixed archive path: ' + str(path))


def read(path):
    regular(path, False)
    if Path(path).stat().st_size > 4 * 1024**2:
        raise ValueError('Oversized archive metadata')
    with Path(path).open() as stream:
        return json.load(stream)


def marker_value(name):
    if name not in NAMES:
        raise ValueError('Outside the fixed nine-directory batch')
    return {'archive': str(DEST / name), 'record': str(RECORDS / (name + '.manifest.json')),
            'instruction': 'mount archive at this original path; do not fabricate missing experiment evidence'}


def placeholder(name):
    source = SOURCE / name
    regular(source)
    marker = source / 'ARCHIVE_MOUNT_REQUIRED.json'
    if os.path.ismount(str(source)) or set(source.iterdir()) != {marker} or read(marker) != marker_value(name):
        raise ValueError('Refusing to cover or remove non-placeholder data: ' + name)


def bound_plan():
    plan = read(PLAN)
    if (plan['names'] != list(NAMES) or plan['script_sha256'] != digest(Path(__file__).resolve())
            or plan['authority_sha256'] != digest(RECORDS / 'authority.json')
            or set(plan['manifest_sha256']) != set(NAMES)):
        raise ValueError('Batch identity changed')
    for name in NAMES:
        if plan['manifest_sha256'][name] != digest(RECORDS / (name + '.manifest.json')):
            raise ValueError('Batch manifest changed')
    return plan


def mounted(name):
    source, target = SOURCE / name, DEST / name
    regular(source)
    regular(target)
    if not os.path.ismount(str(source)) or not os.path.samefile(str(source), str(target)):
        raise ValueError('Incorrect bind target: ' + name)
    opts = subprocess.check_output(['/usr/bin/findmnt', '-rn', '-o', 'OPTIONS', '--mountpoint', str(source)],
                                   universal_newlines=True).strip().split(',')
    if 'ro' not in opts:
        raise ValueError('Archive bind must be read-only')


def privileged_mount():
    if os.geteuid() != 0 or os.environ.get('PKEXEC_UID') != '1000':
        raise ValueError('One explicit owner-approved pkexec session required')
    bound_plan()
    volume = subprocess.check_output(['/usr/bin/findmnt', '-rn', '-o', 'SOURCE,FSTYPE,OPTIONS', '--target', str(VOLUME)],
                                     universal_newlines=True).splitlines()[0].split()
    uuid = subprocess.check_output(['/usr/bin/lsblk', '-no', 'UUID', '/dev/sda3'], universal_newlines=True).strip()
    if volume[:2] != ['/dev/sda3', 'fuseblk'] or 'rw' not in volume[2].split(',') or uuid != '1A807FBB807F9C47':
        raise ValueError('Archive volume identity or mount state changed')
    for name in NAMES:
        placeholder(name)
        regular(DEST / name)
        regular(RECORDS / 'hold' / name)
        value = read(RECORDS / (name + '.manifest.json'))
        if value['source'] != str(SOURCE / name) or value['destination'] != str(DEST / name):
            raise ValueError('Manifest redirects fixed mount')
    created = []
    try:
        for name in NAMES:
            placeholder(name)
            subprocess.run(['/usr/bin/mount', '--bind', str(DEST / name), str(SOURCE / name)], check=True)
            created.append(name)
            subprocess.run(['/usr/bin/mount', '-o', 'remount,bind,ro', str(SOURCE / name)], check=True)
            mounted(name)
            print('Batch read-only bind: ' + name, flush=True)
    except BaseException:
        # Unmount only binds this invocation created; no archive bytes deleted.
        for name in reversed(created):
            subprocess.run(['/usr/bin/umount', str(SOURCE / name)], check=False)
        raise


def rollback_placeholders(names):
    for name in reversed(names):
        if os.path.ismount(str(SOURCE / name)):
            continue  # Never cover or remove a live bind after partial failure.
        placeholder(name)
        regular(RECORDS / 'hold' / name)
        (SOURCE / name / 'ARCHIVE_MOUNT_REQUIRED.json').unlink()
        (SOURCE / name).rmdir()
        (RECORDS / 'hold' / name).rename(SOURCE / name)


def check_page_links():
    from html.parser import HTMLParser
    from urllib.parse import unquote, urlsplit
    atlas = SOURCE / 'gallery_images_S01-S24_20261010_final'
    pages = list(atlas.rglob('*.html')) + [Path('/home/gts/桌面/S02_褶皱调整对照_20261010.html')]
    links = []
    class Parser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            for key, value in attrs:
                if key not in ('href', 'src') or not value:
                    continue
                url = urlsplit(value)
                if url.scheme or url.netloc or not url.path:
                    continue
                target = Path(unquote(url.path))
                if not target.is_absolute():
                    target = page.parent / target
                if not target.is_file():
                    raise ValueError('Broken existing gallery link: ' + str(target))
                links.append(str(target))
    for page in pages:
        Parser().feed(page.read_text())
    return {'pages': len(pages), 'local_links_checked': len(links)}


def finish():
    if os.geteuid() != 1000:
        raise ValueError('Archive owner must run checks and cleanup without root')
    sys.path.insert(0, str(ROOT))
    from tools import archive_scene_history_20261010 as policy
    from tools import archive_completed_msc as core
    policy.configure()
    core.volume_ready()
    bound = policy.authority()
    policy.inactive()
    if PLAN.exists():
        raise ValueError('Batch already attempted: reconcile existing records, never silently replay')
    remaining = tuple(name for name in policy.TARGETS if not (RECORDS / (name + '.mounted.json')).exists())
    if remaining != NAMES:
        raise ValueError('Pending mounts differ from the approved nine-directory batch')
    for name in policy.TARGETS:
        if name not in NAMES:
            core.mounted(name)
    for name in NAMES:
        if (RECORDS / 'hold' / name).exists() or os.path.ismount(str(SOURCE / name)):
            raise ValueError('Unreconciled source/hold: ' + name)
        value = core.manifest(name)
        receipt = read(RECORDS / (name + '.copied.json'))
        if not receipt['verified'] or receipt['manifest_sha256'] != digest(RECORDS / (name + '.manifest.json')):
            raise ValueError('Unverified copy receipt')
        core.verify(SOURCE / name, value['inventory'])
        core.verify(DEST / name, value['inventory'])
        policy.terminal_check(name, bound)
        print('Preflight byte verification: ' + name, flush=True)
    core.write_new(PLAN, {'names': list(NAMES), 'script_sha256': digest(Path(__file__).resolve()),
        'authority_sha256': digest(RECORDS / 'authority.json'),
        'manifest_sha256': {name: digest(RECORDS / (name + '.manifest.json')) for name in NAMES},
        'privilege_scope': 'Single pkexec: nine literal read-only bind mounts only; no persistent permission changes.',
        'user_scope': 'Owner verifies all 62 archives and gallery links, then removes only verified local duplicates.'})
    policy.inactive()
    prepared = []
    try:
        for name in NAMES:
            (SOURCE / name).rename(RECORDS / 'hold' / name)
            (SOURCE / name).mkdir()
            core.write_new(SOURCE / name / 'ARCHIVE_MOUNT_REQUIRED.json', marker_value(name))
            prepared.append(name)
        print('Requesting ONE system authorization for all nine mounts', flush=True)
        subprocess.run(['/usr/bin/pkexec', '/usr/bin/python3', '-I', '-B', str(Path(__file__).resolve()), 'privileged-mount'], check=True)
    except BaseException:
        rollback_placeholders(prepared)
        raise
    bound_plan()
    for name in NAMES:
        core.mounted(name)
        core.verify(SOURCE / name, core.manifest(name)['inventory'])
        core.write_new(RECORDS / (name + '.mounted.json'), {
            'verified': True, 'original_copy_retained': str(RECORDS / 'hold' / name),
            'batch_plan_sha256': digest(PLAN)})
    print('All 62 original paths restored; starting independent audit', flush=True)
    policy.audit()
    from tools.assemble_bright_gallery import audit as atlas_audit
    from tools.publish_gallery_bright import verify_images
    atlas = atlas_audit(SOURCE / 'gallery_images_S01-S24_20261010_final')
    for trial in ('r01', 'r02'):
        verify_images(SOURCE / ('s02_shape_preview_20261010_' + trial) / 'S02')
    links = check_page_links()
    core.write_new(RECORDS / 'post_mount_gallery_access.json', {
        'passed': True, 'atlas': atlas, 's02_new_stills_verified': 10, 'links': links,
        'scope': 'Existing file bytes, identities and links only; not a new physics/visual approval.'})
    subprocess.run(['/usr/bin/sync', '-f', str(DEST)], check=True)
    policy.retirement_gate()
    policy.inactive()
    print('Archive and gallery checks passed; releasing verified owner-held duplicate files', flush=True)
    before = os.statvfs(str(ROOT))
    for name in policy.TARGETS:
        policy.terminal_check(name, bound)
        core.retire_one(name)
    after = os.statvfs(str(ROOT))
    manifests = [core.manifest(name) for name in policy.TARGETS]
    if any((RECORDS / 'hold').iterdir()):
        raise ValueError('Unexpected remaining held original')
    for name in policy.TARGETS:
        core.mounted(name)
    core.write_new(RECORDS / 'completion.json', {
        'status': 'COMPLETED_BYTE_VERIFIED_ARCHIVE', 'directories': len(policy.TARGETS),
        'files': sum(sum(e['type'] == 'file' for e in m['inventory'].values()) for m in manifests),
        'logical_bytes_relocated': sum(m['bytes'] for m in manifests),
        'destination': str(DEST), 'all_original_paths_read_only': True,
        'owner_free_bytes_before_cleanup': before.f_bavail * before.f_frsize,
        'owner_free_bytes_after_cleanup': after.f_bavail * after.f_frsize,
        'single_privileged_batch': True, 'persistent_security_policy_changed': False,
        'post_mount_audit_sha256': digest(RECORDS / 'post_mount_audit.json'),
        'gallery_access_sha256': digest(RECORDS / 'post_mount_gallery_access.json'),
        'scope': 'Storage migration only; no scene prompts, native simulation or image content changed.'})
    print(json.dumps(read(RECORDS / 'completion.json')), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('execute', 'privileged-mount'))
    args = parser.parse_args()
    privileged_mount() if args.operation == 'privileged-mount' else finish()
