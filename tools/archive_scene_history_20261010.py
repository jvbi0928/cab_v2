"""Fixed October 10 cold archive; preserve successes, failures and old paths.

No simulation/configuration changes. Reuse the existing byte-verified archive
mechanics without changing older allowlists or manifests. Explicit stages keep
the source copy until all restored paths have passed an independent audit.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import archive_completed_msc as core
from clothbenchagent.contracts.strict_io import confined, load

TARGETS = {
    'gallery_first_pair_mesh80_20261010_r01': 'summary.json',
    'material_study_20261009_r01': 'summary.json',
    'material_study_20261009_r02': 'summary.json',
    'material_study_20261009_r03': 'summary.json',
    'msc_loaded_matrix_20260928': 'report.json',
    'msc_mode_repair_20260928': 'final_report.json',
    'msc_native_faults_20260928_run': 'final_report.json',
    's02_boundary_study_20261009_r01': 'summary.json',
    's02_bright_mesh80_20261010_r02': 'result.json',
    's02_shape_adjustment_20261010_r01': 'result.json',
    's02_shape_adjustment_20261010_r02': 'result.json',
    's03_resolution_study_20261009_r01': 'summary.json',
    's03_resolution_study_20261009_r02': 'summary.json',
    's04_release_controls_20261009_r01': 'summary.json',
    's04_release_controls_20261009_r02': 'summary.json',
    's04_release_mesh80_20261009_r01': 'summary.json',
    's04_release_mesh80_20261009_r02': 'summary.json',
    's05_contact_mesh20_20261009_r02': 'result.json',
    's05_contact_mesh20_20261009_r03': 'result.json',
    's05_contact_mesh80_20261009_r01': 'result.json',
    's06_contact_mesh20_20261009_r01': 'result.json',
    's06_contact_mesh80_20261009_r01': 'result.json',
    's07_contact_mesh20_20261009_r01': 'result.json',
    's07_contact_mesh20_20261009_r02': 'result.json',
    's07_contact_mesh80_20261009_r01': 'result.json',
    's07_contact_mesh80_20261009_r02': 'result.json',
    's08_contact_mesh20_20261009_r01': 'result.json',
    's08_contact_mesh80_20261009_r01': 'result.json',
    's09_contact_mesh20_20261009_r01': 'result.json',
    's09_contact_mesh20_20261009_r02': 'result.json',
    's09_contact_mesh80_20261009_r01': 'result.json',
    's10_contact_mesh20_20261009_r01': 'result.json',
    's10_contact_mesh80_20261009_r01': 'result.json',
    's11_contact_mesh20_20261009_r01': 'result.json',
    's11_contact_mesh80_20261009_r01': 'result.json',
    's12_contact_mesh20_20261009_r01': 'result.json',
    's12_contact_mesh80_20261009_r01': 'result.json',
    's13_contact_mesh20_20261009_r01': 'result.json',
    's13_contact_mesh80_20261009_r01': 'result.json',
    's14_contact_mesh20_20261009_r01': 'result.json',
    's14_contact_mesh80_20261009_r01': 'result.json',
    's15_contact_mesh20_20261009_r01': 'result.json',
    's15_contact_mesh80_20261009_r01': 'result.json',
    's16_contact_mesh20_20261009_r01': 'result.json',
    's16_contact_mesh80_20261009_r01': 'result.json',
    's17_contact_mesh20_20261010_r01': 'result.json',
    's17_contact_mesh80_20261010_r01': 'result.json',
    's17_contact_mesh80_20261010_r02': 'result.json',
    's18_contact_mesh20_20261010_r01': 'result.json',
    's18_contact_mesh80_20261010_r01': 'result.json',
    's19_contact_mesh20_20261010_r01': 'result.json',
    's19_contact_mesh80_20261010_r01': 'result.json',
    's20_contact_mesh20_20261010_r01': 'result.json',
    's20_contact_mesh80_20261010_r01': 'result.json',
    's21_contact_mesh20_20261010_r01': 'result.json',
    's21_contact_mesh80_20261010_r01': 'result.json',
    's22_contact_mesh20_20261010_r01': 'result.json',
    's22_contact_mesh80_20261010_r01': 'result.json',
    's23_contact_mesh20_20261010_r01': 'result.json',
    's23_contact_mesh80_20261010_r01': 'result.json',
    's24_contact_mesh20_20261010_r01': 'result.json',
    's24_contact_mesh80_20261010_r01': 'result.json',
}


def configure():
    core.NAMES = tuple(TARGETS)
    core.DEST = core.VOLUME / 'ClothBenchAgent_archive/20261010_scene_history'
    core.RECORDS = Path('/home/gts/ClothBenchAgent_archive_records/20261010_scene_history')


def under_target(path, roots):
    return any(path == str(root) or path.startswith(str(root) + '/') for root in roots)


def inactive():
    # A sandbox PID namespace is not evidence that no host simulation is active.
    if Path('/proc/1/comm').read_text().strip() != 'systemd':
        raise ValueError('Host process visibility required for cold migration')
    roots = [core.SOURCE / name for name in TARGETS]
    roots += [core.RECORDS / 'hold' / name for name in TARGETS]
    conflicts = []
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            # Host inspection identified these three protected login/credential
            # services. Do not inspect their descriptors or credentials.
            if (proc / 'comm').read_text().strip() in ('(sd-pam)', 'gnome-keyring-d', 'ssh-agent'):
                continue
            handles = [proc / 'cwd'] + list((proc / 'fd').iterdir())
            for handle in handles:
                try:
                    value = os.readlink(str(handle))
                except FileNotFoundError:
                    continue
                if under_target(value, roots):
                    conflicts.append({'pid': proc.name, 'path': value})
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            raise ValueError('Cannot inspect same-user process: ' + proc.name) from exc
    if conflicts:
        raise ValueError('Selected experiments are still open: ' + str(conflicts))


def authority():
    path = core.RECORDS / 'authority.json'
    value = core.load(path)
    if (value['targets'] != TARGETS or value['destination'] != str(core.DEST)
            or value['wrapper_sha256'] != core.digest_file(Path(__file__).resolve())
            or value['core_sha256'] != core.digest_file(Path(core.__file__).resolve())):
        raise ValueError('Archive policy changed after freeze')
    return value


def prepare():
    if (core.RECORDS / 'authority.json').exists() or core.DEST.exists():
        raise ValueError('Fresh archive batch required')
    inactive()
    sizes, terminals = {}, {}
    for name, terminal in TARGETS.items():
        root = core.SOURCE / name
        core.regular_root(root)
        if os.path.ismount(str(root)):
            raise ValueError('Target is already archived: ' + name)
        load(confined(root, terminal))  # Status may be FAIL/ERROR/INCOMPLETE; preserve it.
        terminals[name] = core.digest_file(root / terminal)
        size = 0
        for entry in root.rglob('*'):
            if entry.is_symlink() or (not entry.is_file() and not entry.is_dir()):
                raise ValueError('Special file in selected history: ' + str(entry))
            if entry.is_file():
                size += entry.stat().st_size
        sizes[name] = size
    stat = os.statvfs(str(core.VOLUME))
    if stat.f_bavail * stat.f_frsize < sum(sizes.values()) + 2 * 1024**3:
        raise ValueError('Insufficient destination free space for whole batch')
    core.write_new(core.RECORDS / 'authority.json', {
        'scope': 'User requested moving prior experimental data to the 308GB volume before later scene-description review.',
        'targets': TARGETS, 'destination': str(core.DEST), 'logical_bytes': sizes,
        'terminal_sha256': terminals, 'wrapper_sha256': core.digest_file(Path(__file__).resolve()),
        'core_sha256': core.digest_file(Path(core.__file__).resolve()),
        'safety': 'Copy/hash/bind/audit before retiring only verified duplicates; never alter simulations, prompts, images, code repositories or environments.',
        'publication': 'Original paths are read-only bind mounts. After reboot, mount archive volume then run restore --execute.',
        'process_check': 'Host same-user cwd/fd scan; only protected (sd-pam), gnome-keyring-d and ssh-agent services excluded. No credential contents inspected.',
    })
    print('Prepared %d fixed directories, %.3f GiB' % (len(sizes), sum(sizes.values()) / 1024**3), flush=True)


def terminal_check(name, bound):
    path = confined(core.SOURCE / name, TARGETS[name])
    load(path)
    if core.digest_file(path) != bound['terminal_sha256'][name]:
        raise ValueError('Historical result changed: ' + name)


def audit():
    bound = authority()
    findings = {}
    for name in TARGETS:
        value = core.manifest(name)
        core.mounted(name)
        core.verify(core.SOURCE / name, value['inventory'])
        core.verify(core.DEST / name, value['inventory'])
        terminal_check(name, bound)
        findings[name] = {'manifest_sha256': core.digest_file(core.RECORDS / (name + '.manifest.json')),
                          'full_content_verified': True, 'strict_original_path_reread': True}
        print('Independent audit passed: ' + name, flush=True)
    core.write_new(core.RECORDS / 'post_mount_audit.json', {
        'passed': True, 'authority_sha256': core.digest_file(core.RECORDS / 'authority.json'),
        'findings': findings, 'scope': 'Byte integrity and readable original paths only; no scientific PASS reassignment.',
    })


def retirement_gate():
    value = core.load(core.RECORDS / 'post_mount_audit.json')
    if (value.get('passed') is not True or set(value['findings']) != set(TARGETS)
            or value['authority_sha256'] != core.digest_file(core.RECORDS / 'authority.json')):
        raise ValueError('Complete bound independent audit required')
    for name, finding in value['findings'].items():
        if finding['manifest_sha256'] != core.digest_file(core.RECORDS / (name + '.manifest.json')):
            raise ValueError('Audited manifest changed')


def restore(name):
    value = core.manifest(name)
    source, target = core.SOURCE / name, core.DEST / name
    retired = core.load(core.RECORDS / (name + '.retired.json'))
    if not retired['original_duplicate_removed'] or retired['recoverable_copy'] != str(target):
        raise ValueError('Migration is incomplete')
    core.regular_root(source)
    core.regular_root(target)
    if os.path.ismount(str(source)):
        core.mounted(name)
        return
    marker = source / 'ARCHIVE_MOUNT_REQUIRED.json'
    if set(source.iterdir()) != {marker} or core.load(marker)['archive'] != str(target):
        raise ValueError('Refusing to hide non-placeholder data')
    core.verify(target, value['inventory'])
    subprocess.run(['pkexec', '/usr/bin/mount', '--bind', str(target), str(source)], check=True)
    subprocess.run(['pkexec', '/usr/bin/mount', '-o', 'remount,bind,ro', str(source)], check=True)
    core.mounted(name)
    core.verify(source, value['inventory'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('prepare', 'copy', 'mount', 'audit', 'retire', 'restore'))
    parser.add_argument('--name', choices=tuple(TARGETS))
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if not args.execute or (args.name and args.stage in ('prepare', 'audit')):
        parser.error('Explicit --execute required; prepare/audit always cover the whole batch')
    configure()
    core.volume_ready()
    if args.stage == 'prepare':
        prepare()
        return
    bound = authority()
    if args.stage == 'audit':
        audit()
        return
    if args.stage == 'retire':
        retirement_gate()
    for name in ([args.name] if args.name else TARGETS):
        if args.stage in ('copy', 'mount', 'retire'):
            inactive()
            terminal_check(name, bound)
        if args.stage == 'copy':
            core.copy_one(name)
        elif args.stage == 'mount':
            core.mount_one(name)
        elif args.stage == 'retire':
            core.retire_one(name)
        else:
            restore(name)


if __name__ == '__main__':
    main()
