"""Install the reviewed read-only port into a NEW source copy, never upstream.

This is first-port engineering, not a candidate repair API. Only the exact
reviewed local revision is supported. Other revisions require source review.
"""
import argparse
import difflib
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json

BASELINE = {
    'StiffGIPC/gl_main.cu': '1388740525ce8b646f6463c54c08d323577cd577591f2d36732e0e693ab81650',
    'StiffGIPC/GIPC.cu': '6e7dca649c0d215f29799aa42520f566b554d84df1c1c1a634e91b3a32410046',
}
REPLACEMENTS = (
    ('#include <GIPC.cuh>\n', '#include <GIPC.cuh>\n#include "cba_stiffgipc_snapshot_v1.hpp"\n'),
    ('    ipc.IPC_Solver(d_tetMesh);', '    cba_stiffgipc::advance(ipc, d_tetMesh, step + 1);'),
    ('    initScene();', '    initScene();\n    cba_stiffgipc::snapshot(ipc, d_tetMesh, 0, 0., 0.);'),
)


def instrument(text):
    for before, after in REPLACEMENTS:
        if text.count(before) != 1:
            raise ValueError('exact unique reviewed driver anchor missing or ambiguous')
        text = text.replace(before, after, 1)
    return text


def prepare(repository, output):
    repository, output = Path(repository).absolute(), Path(output).absolute()
    if (output.exists() or repository == output or repository in output.parents or
            any(p.is_symlink() for p in (repository, output)+tuple(repository.parents)+tuple(output.parents))):
        raise ValueError('fresh separate nonredirected source destination required')
    for name, expected in BASELINE.items():
        if file_digest(repository/name) != expected:
            raise ValueError('unreviewed StiffGIPC revision: '+name)
    selected = []
    for name in ('StiffGIPC', 'MeshProcess', 'Assets', 'CMakeLists.txt'):
        path = repository/name
        if not path.exists():
            raise ValueError('required native source/dependency/assets missing: '+name)
        selected += [p for p in path.rglob('*') if p.is_file()] if path.is_dir() else [path]
        if path.is_symlink() or (path.is_dir() and any(p.is_symlink() for p in path.rglob('*'))):
            raise ValueError('source copy may not follow redirected dependencies')
    inventory = {p.relative_to(repository).as_posix(): file_digest(p) for p in selected}
    original = (repository/'StiffGIPC/gl_main.cu').read_text()
    revised = instrument(original)
    header = ROOT/'clothbenchagent/native_ports/stiffgipc_snapshot_v1.hpp'
    output.mkdir(parents=True, exist_ok=False)
    source = output/'source'
    source.mkdir()
    for name in ('StiffGIPC', 'MeshProcess', 'Assets', 'CMakeLists.txt'):
        if (repository/name).is_dir():
            shutil.copytree(str(repository/name), str(source/name))
        else:
            shutil.copy2(str(repository/name), str(source/name))
    (source/'StiffGIPC/gl_main.cu').write_text(revised)
    shutil.copy2(str(header), str(source/'StiffGIPC'/header.name))
    if any(file_digest(repository/name) != expected for name, expected in inventory.items()):
        raise ValueError('upstream changed during source copy; copied tree not admitted')
    changed = {name for name, expected in inventory.items() if file_digest(source/name) != expected}
    if changed != {'StiffGIPC/gl_main.cu'}:
        raise ValueError('copy modified files outside reviewed driver instrumentation')
    receipt = {'schema_version': 'stiffgipc-port-install-v1', 'repository': str(repository), 'source_copy': str(source),
               'original_inventory': inventory, 'upstream_unchanged': True,
               'driver_before_sha256': inventory['StiffGIPC/gl_main.cu'],
               'driver_after_sha256': file_digest(source/'StiffGIPC/gl_main.cu'),
               'header_sha256': file_digest(header), 'installer_sha256': file_digest(__file__),
               'driver_diff': ''.join(difflib.unified_diff(original.splitlines(True), revised.splitlines(True),
                                       fromfile='original/gl_main.cu', tofile='isolated/gl_main.cu')),
               'scope': 'Reviewed three hook sites only. No kernel/precision/algorithm change. Fresh build and observer validation still required.'}
    immutable_json(output/'port_install.json', receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    receipt = prepare(args.repository, args.output)
    print({'source_copy': receipt['source_copy'], 'driver_after_sha256': receipt['driver_after_sha256'],
           'upstream_unchanged': receipt['upstream_unchanged']})


if __name__ == '__main__':
    main()
