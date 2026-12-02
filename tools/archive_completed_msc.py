"""Owner-only, fixed-target cold migration; never replace evidence with symlinks.

copy -> mount (keep original bytes in hold) -> audit externally -> retire.
NTFS ownership/mode is not POSIX: original modes/timestamps are recorded in
manifests, and published archive bind mounts are read-only. No solver rebuild,
credentials, Windows files, or arbitrary source directories are touched.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

SOURCE = Path('/home/gts/ClothBenchAgent/output')
VOLUME = Path('/media/gts/1A807FBB807F9C47')
DEST = VOLUME/'ClothBenchAgent_archive/20261004'
RECORDS = Path('/home/gts/ClothBenchAgent_archive_records/20261004')
NAMES = ('msc_completion_20260930_r01', 'msc_completion_20260930_boundaries_r01',
         'msc_completion_20260930_recovery_r01', 'msc_mechanism_extension_20260930_r01')


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def load(path):
    with path.open(encoding='utf-8') as stream:
        return json.load(stream)


def digest_file(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def regular_root(root):
    if not root.is_dir() or any(p.is_symlink() for p in (root,) + tuple(root.parents)):
        raise ValueError('missing or symlinked root: '+str(root))


def inventory(root):
    regular_root(root)
    result = {}
    for directory, dirs, files in os.walk(str(root), followlinks=False):
        for name in sorted(dirs + files):
            path = Path(directory)/name
            before = path.lstat()
            entry = {'mode': stat.S_IMODE(before.st_mode), 'mtime_ns': before.st_mtime_ns}
            if stat.S_ISDIR(before.st_mode):
                entry['type'] = 'directory'
            elif stat.S_ISREG(before.st_mode):
                entry.update(type='file', bytes=before.st_size, sha256=digest_file(path))
                after = path.lstat()
                if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                    raise ValueError('file changed during hashing: '+str(path))
            else:
                raise ValueError('symlink/special file not permitted in selected cold archive: '+str(path))
            result[path.relative_to(root).as_posix()] = entry
    return result


def content(entries):
    return {k: {f: v[f] for f in ('type', 'bytes', 'sha256') if f in v} for k, v in entries.items()}


def verify(root, expected, remaining=False):
    actual = content(inventory(root))
    expected = content(expected)
    if (not remaining and actual != expected) or any(k not in expected or expected[k] != v for k,v in actual.items()):
        raise ValueError('archive inventory/content mismatch: '+str(root))
    return actual


def volume_ready():
    regular_root(VOLUME)
    row = subprocess.check_output(['findmnt', '-rn', '-o', 'SOURCE,FSTYPE,OPTIONS', '--target', str(VOLUME)],
                                  universal_newlines=True).splitlines()[0].split()
    if row[0] != '/dev/sda3' or row[1] != 'fuseblk' or 'rw' not in row[2].split(','):
        raise ValueError('expected mounted read-write archive volume')
    uuid = subprocess.check_output(['lsblk', '-no', 'UUID', '/dev/sda3'], universal_newlines=True).strip()
    if uuid != '1A807FBB807F9C47':
        raise ValueError('archive volume UUID changed')


def manifest(name):
    if name not in NAMES:
        raise ValueError('only the four explicitly selected finished experiments are permitted')
    value = load(RECORDS/(name+'.manifest.json'))
    if value['source'] != str(SOURCE/name) or value['destination'] != str(DEST/name):
        raise ValueError('manifest redirected a migration target')
    for key in value['inventory']:
        p = Path(key)
        if p.is_absolute() or '..' in p.parts or str(p) != key or key == '.':
            raise ValueError('unsafe relative manifest path')
    return value


def copy_one(name):
    source, target = SOURCE/name, DEST/name
    if target.exists() or (RECORDS/(name+'.manifest.json')).exists():
        raise ValueError('copy is never implicitly restarted or overwritten')
    print('Hash original: '+name, flush=True)
    entries = inventory(source)
    size = sum(v.get('bytes',0) for v in entries.values())
    available = os.statvfs(str(VOLUME))
    if available.f_bavail*available.f_frsize < size + 2*1024**3:
        raise ValueError('insufficient destination free space')
    write_new(RECORDS/(name+'.manifest.json'), {'schema_version':'msc-cold-archive-v1',
        'source':str(source), 'destination':str(target), 'volume_uuid':'1A807FBB807F9C47',
        'inventory':entries, 'bytes':size, 'tool_sha256':digest_file(Path(__file__)),
        'mode_policy':'original POSIX metadata recorded here; NTFS data copy, read-only publication'})
    target.mkdir(parents=True, exist_ok=False)
    subprocess.run(['rsync','-rt','--protect-args','--whole-file','--info=stats2',str(source)+'/',str(target)+'/'],check=True)
    print('Verify source and copy: '+name, flush=True)
    verify(source,entries)
    verify(target,entries)
    write_new(RECORDS/(name+'.copied.json'), {'verified':True,'bytes':size,
        'manifest_sha256':digest_file(RECORDS/(name+'.manifest.json'))})
    print('Verified copy: '+name, flush=True)


def mounted(name):
    source, target = SOURCE/name, DEST/name
    regular_root(source)
    regular_root(target)
    if not os.path.ismount(str(source)) or not os.path.samefile(str(source),str(target)):
        raise ValueError('original path is not bound to the verified archive')
    options = subprocess.check_output(['findmnt','-rn','-o','OPTIONS','--mountpoint',str(source)],
                                     universal_newlines=True).strip().split(',')
    if 'ro' not in options:
        raise ValueError('archive publication must be read-only')


def mount_one(name):
    value = manifest(name)
    if load(RECORDS/(name+'.copied.json'))['manifest_sha256'] != digest_file(RECORDS/(name+'.manifest.json')):
        raise ValueError('copy manifest changed')
    source, target, hold = SOURCE/name, DEST/name, RECORDS/'hold'/name
    if hold.exists() or os.path.ismount(str(source)):
        raise ValueError('pending switch requires explicit reconciliation')
    verify(source,value['inventory'])
    verify(target,value['inventory'])
    hold.parent.mkdir(parents=True, exist_ok=True)
    source.rename(hold)
    source.mkdir()
    write_new(source/'ARCHIVE_MOUNT_REQUIRED.json', {'archive':str(target),'record':str(RECORDS/(name+'.manifest.json')),
        'instruction':'mount archive at this original path; do not fabricate missing experiment evidence'})
    try:
        subprocess.run(['pkexec','/usr/bin/mount','--bind',str(target),str(source)],check=True)
    except BaseException:
        if not os.path.ismount(str(source)):
            (source/'ARCHIVE_MOUNT_REQUIRED.json').unlink()
            source.rmdir()
            hold.rename(source)
        raise
    subprocess.run(['pkexec','/usr/bin/mount','-o','remount,bind,ro',str(source)],check=True)
    mounted(name)
    verify(source,value['inventory'])
    write_new(RECORDS/(name+'.mounted.json'), {'verified':True,'original_copy_retained':str(hold)})
    print('Read-only original path restored: '+name, flush=True)


def retire_one(name):
    value = manifest(name)
    mounted(name)
    if not load(RECORDS/'post_mount_audit.json')['passed']:
        raise ValueError('independent post-mount framework audit required before freeing original bytes')
    verify(SOURCE/name,value['inventory'])
    hold = RECORDS/'hold'/name
    regular_root(hold)
    actual = verify(hold,value['inventory'],remaining=True)
    # Delete only validated duplicate files, never recursively delete a broad root.
    for relative,entry in sorted(actual.items()):
        if entry['type']=='file':
            (hold/relative).unlink()
    for relative,entry in sorted(actual.items(),key=lambda item:len(Path(item[0]).parts),reverse=True):
        if entry['type']=='directory':
            (hold/relative).rmdir()
    hold.rmdir()
    write_new(RECORDS/(name+'.retired.json'), {'original_duplicate_removed':True,
        'recoverable_copy':str(DEST/name),'bytes_relocated':value['bytes']})
    print('Released original filesystem copy: '+name, flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('copy','mount','retire'))
    parser.add_argument('--name',choices=NAMES,required=True)
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute: parser.error('migration requires --execute')
    volume_ready()
    {'copy':copy_one,'mount':mount_one,'retire':retire_one}[args.stage](args.name)
