"""Snapshot a completed natural-scene protocol before changing its sources."""
import argparse
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load


def archive(root):
    protocol = load(root/'protocol.json')
    report = load(root/'report.json')
    if not report['all_cases_evaluated'] or not report['accounting_reconciled']:
        raise ValueError('only fully settled batches can be archived')
    if report['protocol_sha256'] != file_digest(root/'protocol.json'):
        raise ValueError('report protocol binding changed')
    target = root/'source_snapshot'
    if target.exists():
        raise ValueError('snapshot already exists; never overwrite')
    sources = protocol['source_files']
    for path, sha in sources.items():
        if file_digest(path) != sha:
            raise ValueError('source already changed: '+path)
    target.mkdir()
    files = {}
    for path, sha in sources.items():
        dest = target/'blobs'/sha
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists():
            shutil.copyfile(path, str(dest))
        if file_digest(dest) != sha or file_digest(path) != sha:
            raise ValueError('source changed during snapshot')
        files[path] = dict(sha256=sha, snapshot=dest.relative_to(target).as_posix())
    immutable_json(target/'manifest.json', dict(schema_version='natural-scene-source-snapshot-v1',
        protocol_sha256=file_digest(root/'protocol.json'), report_sha256=file_digest(root/'report.json'),
        files=files, scope='Only exact protocol-listed sources, binaries, inputs and owner expectations; no credentials.'))
    return verify(root)


def verify(root):
    protocol = load(root/'protocol.json')
    manifest = load(root/'source_snapshot/manifest.json')
    if (manifest['protocol_sha256'] != file_digest(root/'protocol.json') or
            manifest['report_sha256'] != file_digest(root/'report.json') or
            set(manifest['files']) != set(protocol['source_files'])):
        raise ValueError('retained batch binding changed')
    for path, sha in protocol['source_files'].items():
        item = manifest['files'][path]
        if item != dict(sha256=sha, snapshot='blobs/'+sha):
            raise ValueError('invalid snapshot entry')
        if file_digest(root/'source_snapshot'/item['snapshot']) != sha:
            raise ValueError('retained source changed')
    return dict(verified_sources=len(manifest['files']), report_sha256=manifest['report_sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    args = parser.parse_args()
    print(archive(Path(args.root).resolve()))
