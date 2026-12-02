"""Preserve the exact frozen execution sources before a later code revision."""
import argparse
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined


def archive(root):
    plan=load(root/'batch_plan.json'); destination=root/'source_snapshot'
    if destination.exists(): raise ValueError('source snapshot already exists; never overwrite')
    # Check EVERY source before creating anything, not a partially current set.
    for relative,sha in plan['source_files'].items():
        if file_digest(confined(ROOT,relative))!=sha: raise ValueError('source already differs from frozen batch: '+relative)
    destination.mkdir()
    for relative,sha in plan['source_files'].items():
        source=confined(ROOT,relative); target=destination/'files'/relative
        target.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(str(source),str(target))
        if file_digest(target)!=sha or file_digest(source)!=sha: raise ValueError('source changed while archiving')
    immutable_json(destination/'manifest.json',{'schema_version':'shell-expansion-source-snapshot-v1',
        'batch_plan_sha256':file_digest(root/'batch_plan.json'),'files':plan['source_files'],
        'scope':'Code only; no credentials, cached model home, prior assets or simulation outputs.'})


def verify_retained_plan(root):
    """Audit old evidence after an implementation revision, without executing it."""
    plan=load(root/'batch_plan.json')
    from tools.shell_expansion_protocol import CASES
    expected = list(CASES)
    if plan.get('schema_version') == 'shell-expansion-continuation-v1':
        expected = ['sphere_drape', 'incline_slide']
    elif plan.get('schema_version') == 'shell-runtime-continuation-v1':
        expected = ['incline_slide']
    elif plan.get('schema_version') != 'shell-expansion-batch-v1':
        raise ValueError('unknown retained batch schema')
    if plan['root']!=str(root) or plan['cases']!=expected: raise ValueError('wrong retained batch identity')
    snapshot=root/'source_snapshot'; manifest=None
    if (snapshot/'manifest.json').exists():
        manifest=load(snapshot/'manifest.json')
        if manifest['batch_plan_sha256']!=file_digest(root/'batch_plan.json') or manifest['files']!=plan['source_files']:
            raise ValueError('source snapshot does not bind frozen plan')
    for relative,sha in plan['source_files'].items():
        path=confined(snapshot/'files',relative) if manifest else confined(ROOT,relative)
        if file_digest(path)!=sha: raise ValueError('retained implementation source changed: '+relative)
    for relative,sha in plan['protocol_files'].items():
        if file_digest(confined(root,relative))!=sha: raise ValueError('retained protocol changed')
    binaries=list(Path(plan['build_directory']).glob('JGSL*.so'))
    if len(binaries)!=1 or file_digest(binaries[0])!=plan['binary_sha256']: raise ValueError('configured binary changed')
    return plan


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--root',required=True)
    args=parser.parse_args(); archive(Path(args.root).absolute())
