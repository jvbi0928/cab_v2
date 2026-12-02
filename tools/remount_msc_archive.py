"""Reattach this fixed cold archive after reboot; no writes to experiment bytes.

Requires the original NTFS volume to be mounted first. Refuses to cover files
created in a vacated original directory. Administrator mount approval is still
required; this tool neither installs fstab entries nor stores credentials.
"""
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.archive_completed_msc import SOURCE,DEST,RECORDS,NAMES,volume_ready,manifest,load,verify,mounted


if __name__=='__main__':
    volume_ready()
    for name in NAMES:
        source,target=SOURCE/name,DEST/name
        if os.path.ismount(str(source)):
            mounted(name)
            print('Already mounted: '+name,flush=True)
            continue
        value=manifest(name)
        retired=load(RECORDS/(name+'.retired.json'))
        if retired.get('recoverable_copy')!=str(target) or not retired.get('original_duplicate_removed'):
            raise ValueError('migration was not finished; reconcile original hold first')
        if source.is_symlink() or set(p.name for p in source.iterdir())!={'ARCHIVE_MOUNT_REQUIRED.json'}:
            raise ValueError('original mountpoint contains unexpected files; will not hide them')
        if load(source/'ARCHIVE_MOUNT_REQUIRED.json')['archive']!=str(target):
            raise ValueError('mountpoint archive identity changed')
        verify(target,value['inventory'])
        subprocess.run(['pkexec','/usr/bin/mount','--bind',str(target),str(source)],check=True)
        subprocess.run(['pkexec','/usr/bin/mount','-o','remount,bind,ro',str(source)],check=True)
        mounted(name)
        print('Reattached verified archive: '+name,flush=True)
