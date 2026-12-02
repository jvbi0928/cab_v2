"""Fixed inactive historical batches selected for the S05-S24 disk budget.

Reuses reviewed copy/hash/bind/retire mechanics; keeps the October 4 archive
policy and records untouched. This allowlist contains no current gallery run,
native binary build, repository, environment, or generated gallery asset.
"""
import argparse
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from tools import archive_completed_msc as core
from clothbenchagent.contracts.strict_io import confined

NAMES=('msc_interface_repair_20260929_r01','msc_reliability_20260929_r01',
    'msc_asset_revision_20261004_r01','msc_closed_loop_20260927',
    'msc_all_generated_20260928','msc_from_zero_20260929_r04')
TERMINALS=('repair_study_report.json','study_report.json','delivery_summary.json',
    'final_report.json','final_report.json','result.json')


def configure():
    core.NAMES=NAMES
    core.DEST=core.VOLUME/'ClothBenchAgent_archive/20261009_gallery'
    core.RECORDS=Path('/home/gts/ClothBenchAgent_archive_records/20261009_gallery')


def audit():
    findings=[]
    for name,terminal in zip(NAMES,TERMINALS):
        value=core.manifest(name); core.mounted(name)
        core.verify(core.SOURCE/name,value['inventory'])
        core.verify(core.DEST/name,value['inventory'])
        # Exercise the framework's no-symlink path policy at restored paths.
        path=confined(core.SOURCE/name,terminal)
        core.load(path)
        findings.append({'name':name,'terminal_sha256':core.digest_file(path),
            'byte_for_byte_verified':True,'original_path_policy_passed':True})
    core.write_new(core.RECORDS/'post_mount_audit.json',{'passed':True,'findings':findings,
        'scope':'independent post-mount full byte inventory plus strict framework path/terminal JSON reread; not re-running old scientific claims',
        'auditor_sha256':core.digest_file(Path(__file__))})


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('stage',choices=('copy','mount','audit','retire'))
    p.add_argument('--name',choices=NAMES); p.add_argument('--execute',action='store_true'); args=p.parse_args()
    if not args.execute: p.error('--execute required')
    if args.stage!='audit' and args.name is None: p.error('one exact selected batch is required')
    configure(); core.volume_ready()
    policy=core.RECORDS/'authority.json'
    if not policy.exists():
        for name,terminal in zip(NAMES,TERMINALS):
            core.regular_root(core.SOURCE/name)
            if os.path.ismount(str(core.SOURCE/name)): raise ValueError('selected history is already mounted')
            core.load(core.SOURCE/name/terminal)
        core.write_new(policy,{'scope':'user authorized archiving previous experimental artifacts to 308GB volume for continued scenes',
            'names':list(NAMES),'terminal_records':dict(zip(NAMES,TERMINALS)),
            'destination':str(core.DEST),'wrapper_sha256':core.digest_file(Path(__file__)),
            'core_sha256':core.digest_file(Path(core.__file__)),
            'safety':'No symlinks; full hash verification before and after binding; only verified duplicate local files removed at retire.'})
    bound=core.load(policy)
    if bound['wrapper_sha256']!=core.digest_file(Path(__file__)) or bound['core_sha256']!=core.digest_file(Path(core.__file__)):
        raise ValueError('archive implementation changed after authority freeze')
    if args.stage=='audit': audit()
    else: {'copy':core.copy_one,'mount':core.mount_one,'retire':core.retire_one}[args.stage](args.name)


if __name__=='__main__': main()
