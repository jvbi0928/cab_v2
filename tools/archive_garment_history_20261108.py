"""Cold archive the settled failed hood80 trial, one privileged mount batch.

Reuse the established byte-inventory/copy/retirement implementation. Only
verified duplicates are removed; read-only bind mounts preserve evidence paths.
Native builds, source repositories, credentials and active runs are excluded.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT=Path('/home/gts/ClothBenchAgent')
SOURCE=ROOT/'output'
VOLUME=Path('/media/gts/1A807FBB807F9C47')
DEST=VOLUME/'ClothBenchAgent_archive/20261108_hood80_failed_history'
RECORDS=Path('/home/gts/ClothBenchAgent_archive_records/20261108_hood80_failed_history')
PLAN=RECORDS/'plan.json'
NAMES=('sewn_hood_rumba80_20261108_v1',)


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def regular(path,directory=True):
    path=Path(path)
    if any(p.is_symlink() for p in (path,)+tuple(path.parents)):
        raise ValueError('redirected archive path: '+str(path))
    if not (path.is_dir() if directory else path.is_file()):raise ValueError('missing archive input: '+str(path))


def read(path):
    regular(path,False)
    if Path(path).stat().st_size>32*1024**2:raise ValueError('oversized metadata')
    return json.loads(Path(path).read_text())


def terminal(root):
    """Validate retained receipts, not mutable live implementation files."""
    root=Path(root);regular(root)
    if (root/'result.json').exists():
        result=read(root/'result.json');authority=read(root/'authority.json');snapshot=read(root/'frozen_sources.json')
        if result['status'] not in ('ACCEPTED','STOPPED','ERROR','REJECTED','BUDGET_EXHAUSTED'):
            raise ValueError('trial is not terminal')
        for name,field in (('execution_budget','work'),('proposal_budget','calls')):
            if any(r['status']=='RESERVED' or r['charged'] is None for r in result[name][field]):
                raise ValueError('unreconciled budget reservation')
        if (snapshot['authority_sha256']!=digest(root/'authority.json') or
                snapshot['result_sha256']!=digest(root/'result.json') or
                snapshot['archive_sha256']!=digest(root/'frozen_sources.zip') or
                snapshot['source_files']!=authority['source_files']):
            raise ValueError('frozen source snapshot identity mismatch')
        with zipfile.ZipFile(str(root/'frozen_sources.zip')) as archive:
            for path,sha in snapshot['source_files'].items():
                if hashlib.sha256(archive.read(path.lstrip('/'))).hexdigest()!=sha:
                    raise ValueError('frozen implementation archive corrupt')
        if result['status']=='ACCEPTED':
            accepted=read(root/'workflow_acceptance.json');audit=read(root/'simulation/dynamics_audit.json')
            if not accepted['checks'] or not all(accepted['checks'].values()) or not audit['dynamics_gate_passed'] or audit['errors'] or accepted['native_audit_sha256']!=digest(root/'simulation/dynamics_audit.json'):
                raise ValueError('accepted trial evidence mismatch')
        return dict(status=result['status'],result_sha256=digest(root/'result.json'),snapshot_sha256=digest(root/'frozen_sources.json'))
    execution=read(root/'execution.json');audit=read(root/'dynamics_audit.json');request=read(root/'request.json')
    if (execution['status']!='DYNAMICS_COMPLETE_PENDING_AUDIT' or execution['returncode']!=0 or
            not audit['dynamics_gate_passed'] or audit['errors'] or audit['execution_sha256']!=digest(root/'execution.json')):
        raise ValueError('native engineering run is not completed/audited')
    with zipfile.ZipFile(str(root/'implementation_sources.zip')) as archive:
        for path,sha in request['inputs'].items():
            if Path(path).suffix in ('.py','.cpp','.h') and hashlib.sha256(archive.read(path.lstrip('/'))).hexdigest()!=sha:
                raise ValueError('native run frozen source archive corrupt')
    return dict(status='ENGINEERING_DYNAMICS_AUDITED',execution_sha256=digest(root/'execution.json'),audit_sha256=digest(root/'dynamics_audit.json'))


def marker(name):
    if name not in NAMES:raise ValueError('outside fixed batch')
    return dict(archive=str(DEST/name),record=str(RECORDS/(name+'.manifest.json')),
        instruction='mount archive at this original path; do not fabricate missing experiment evidence')


def placeholder(name):
    source=SOURCE/name;regular(source);path=source/'ARCHIVE_MOUNT_REQUIRED.json'
    if os.path.ismount(str(source)) or set(source.iterdir())!={path} or read(path)!=marker(name):
        raise ValueError('refusing to cover non-placeholder data: '+name)


def privileged_mount():
    # Privileged branch is standard-library-only, with a literal fixed target.
    if os.geteuid()!=0 or os.environ.get('PKEXEC_UID')!='1000':raise ValueError('explicit owner pkexec required')
    plan=read(PLAN)
    if plan['names']!=list(NAMES) or plan['script_sha256']!=digest(Path(__file__).resolve()):raise ValueError('batch identity changed')
    row=subprocess.check_output(['/usr/bin/findmnt','-rn','-o','SOURCE,FSTYPE,OPTIONS','--target',str(VOLUME)],universal_newlines=True).splitlines()[0].split()
    uuid=subprocess.check_output(['/usr/bin/lsblk','-no','UUID','/dev/sda3'],universal_newlines=True).strip()
    if row[:2]!=['/dev/sda3','fuseblk'] or 'rw' not in row[2].split(',') or uuid!='1A807FBB807F9C47':raise ValueError('archive volume identity/state changed')
    for name in NAMES:
        placeholder(name);regular(DEST/name)
        hold=RECORDS/'hold'/name
        if hold.exists():regular(hold)
        else:
            retired=read(RECORDS/(name+'.retired.json'))
            if retired.get('original_duplicate_removed') is not True or retired.get('recoverable_copy')!=str(DEST/name):
                raise ValueError('missing original hold or verified retirement receipt')
        path=RECORDS/(name+'.manifest.json');value=read(path)
        if digest(path)!=plan['manifest_sha256'][name] or value['source']!=str(SOURCE/name) or value['destination']!=str(DEST/name):
            raise ValueError('manifest redirects batch target')
    created=[]
    try:
        for name in NAMES:
            placeholder(name)
            subprocess.run(['/usr/bin/mount','--bind',str(DEST/name),str(SOURCE/name)],check=True);created.append(name)
            subprocess.run(['/usr/bin/mount','-o','remount,bind,ro',str(SOURCE/name)],check=True)
            if not os.path.samefile(str(SOURCE/name),str(DEST/name)):raise ValueError('incorrect bind target')
            print('Read-only original path restored: '+name,flush=True)
    except BaseException:
        for name in reversed(created):subprocess.run(['/usr/bin/umount',str(SOURCE/name)],check=False)
        raise


def preflight():
    sys.path.insert(0,str(ROOT))
    from tools import archive_completed_msc as core
    core.SOURCE,core.VOLUME,core.DEST,core.RECORDS,core.NAMES=SOURCE,VOLUME,DEST,RECORDS,NAMES
    core.volume_ready()
    if RECORDS.exists() or DEST.exists():raise ValueError('existing batch needs explicit reconciliation, not overwrite')
    # Read-only runtime guard, with no arbitrary process termination.
    for unit in ('cba-sewn-hood80-20261108-v1.service',):
        state=subprocess.run(['systemctl','--user','show',unit,'--property=ActiveState','--value'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
        if state.returncode or state.stdout.strip() not in ('inactive','failed'):
            raise ValueError('cannot establish trial service is stopped: '+unit)
    evidence={}
    for name in NAMES:
        root=SOURCE/name;regular(root)
        if os.path.ismount(str(root)):raise ValueError('source already mounted')
        evidence[name]=terminal(root)
        for p in root.rglob('*'):
            if p.is_symlink() or (p.is_dir() and os.path.ismount(str(p))):raise ValueError('nested redirected/live archive input')
            if p.name=='build_manifest.json' or p.name.startswith('JGSL') and p.suffix=='.so':raise ValueError('configured native build is outside archive scope')
    return core,evidence


def finish():
    if os.geteuid()!=1000:raise ValueError('copy/audit/retirement runs as owner')
    core,evidence=preflight()
    for name in NAMES:core.copy_one(name)
    shutil.copyfile(str(Path(__file__).resolve()),str(RECORDS/'archive_tool.py'))
    core.write_new(PLAN,dict(names=list(NAMES),script_sha256=digest(Path(__file__).resolve()),
        manifest_sha256={n:digest(RECORDS/(n+'.manifest.json')) for n in NAMES},terminal_evidence=evidence,
        scope='Settled failed hood80 trial only. Native build and code excluded. One pkexec for read-only mounts.'))
    prepared=[]
    try:
        for name in NAMES:
            hold=RECORDS/'hold'/name;hold.parent.mkdir(parents=True,exist_ok=True)
            (SOURCE/name).rename(hold);prepared.append(name);(SOURCE/name).mkdir()
            core.write_new(SOURCE/name/'ARCHIVE_MOUNT_REQUIRED.json',marker(name))
        print('ONE password authorization for the read-only archive mount batch',flush=True)
        subprocess.run(['/usr/bin/pkexec','/usr/bin/python3','-I','-B',str(Path(__file__).resolve()),'privileged-mount'],check=True)
    except BaseException:
        for name in reversed(prepared):
            if os.path.ismount(str(SOURCE/name)):continue
            placeholder(name);(SOURCE/name/'ARCHIVE_MOUNT_REQUIRED.json').unlink();(SOURCE/name).rmdir()
            (RECORDS/'hold'/name).rename(SOURCE/name)
        raise
    findings={}
    for name in NAMES:
        core.mounted(name);core.verify(SOURCE/name,core.manifest(name)['inventory'])
        if terminal(SOURCE/name)!=evidence[name]:raise ValueError('terminal evidence changed during archive')
        findings[name]=dict(full_content_verified=True,manifest_sha256=digest(RECORDS/(name+'.manifest.json')))
        core.write_new(RECORDS/(name+'.mounted.json'),dict(verified=True,original_copy_retained=str(RECORDS/'hold'/name)))
    core.write_new(RECORDS/'post_mount_audit.json',dict(passed=True,findings=findings))
    for name in NAMES:core.retire_one(name)
    result=dict(completed=True,directories=len(NAMES),bytes_relocated=sum(core.manifest(n)['bytes'] for n in NAMES),
        original_paths_readable=True,copy_integrity_verified=True,password_requests=1,persistent_permission_changes=False,
        restore_after_reboot=['/home/gts/anaconda3/bin/python3','-B',str(RECORDS/'archive_tool.py'),'restore'])
    core.write_new(RECORDS/'completion.json',result);print(json.dumps(result),flush=True)


def restore():
    if os.geteuid()!=1000:raise ValueError('restore requested by workspace owner only')
    sys.path.insert(0,str(ROOT))
    from tools import archive_completed_msc as core
    core.SOURCE,core.VOLUME,core.DEST,core.RECORDS,core.NAMES=SOURCE,VOLUME,DEST,RECORDS,NAMES
    core.volume_ready();plan=read(PLAN)
    if plan['script_sha256']!=digest(Path(__file__).resolve()):raise ValueError('use the exact archived restore tool')
    for name in NAMES:
        placeholder(name);core.verify(DEST/name,core.manifest(name)['inventory'])
    subprocess.run(['/usr/bin/pkexec','/usr/bin/python3','-I','-B',str(Path(__file__).resolve()),'privileged-mount'],check=True)
    for name in NAMES:core.mounted(name)
    print('Restored verified read-only archive paths',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['preflight','finish','privileged-mount','restore']);a=p.parse_args()
    if a.action=='preflight':print(json.dumps(preflight()[1]))
    elif a.action=='finish':finish()
    elif a.action=='restore':restore()
    else:privileged_mount()
