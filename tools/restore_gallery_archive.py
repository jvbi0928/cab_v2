"""Restore only the six verified October 10 cold-archive read-only binds.

Useful after a system restart. This never copies, overwrites, or deletes data.
It refuses to cover any directory other than an exact archive placeholder.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from tools import archive_gallery_history as policy
from tools import archive_completed_msc as core


def restore(name,execute=False):
    policy.configure(); core.volume_ready(); value=core.manifest(name)
    source=core.SOURCE/name; target=core.DEST/name
    if not core.load(core.RECORDS/(name+'.retired.json'))['original_duplicate_removed']:
        raise ValueError('archive retirement is not complete')
    core.regular_root(source); core.regular_root(target)
    if os.path.ismount(str(source)):
        core.mounted(name); print('Already correctly bound: '+name,flush=True); return
    marker=source/'ARCHIVE_MOUNT_REQUIRED.json'
    if set(source.iterdir())!={marker} or core.load(marker)['archive']!=str(target):
        raise ValueError('refusing to hide non-placeholder data at original path')
    core.verify(target,value['inventory'])
    if not execute: print('Verified; ready to restore: '+name,flush=True); return
    subprocess.run(['pkexec','/usr/bin/mount','--bind',str(target),str(source)],check=True)
    subprocess.run(['pkexec','/usr/bin/mount','-o','remount,bind,ro',str(source)],check=True)
    core.mounted(name); core.verify(source,value['inventory'])
    print('Verified original read-only path restored: '+name,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--name',choices=policy.NAMES)
    p.add_argument('--execute',action='store_true'); a=p.parse_args()
    for name in ([a.name] if a.name else policy.NAMES): restore(name,a.execute)


if __name__=='__main__': main()
