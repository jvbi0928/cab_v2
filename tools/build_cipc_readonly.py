"""Build a separate passive reader, never rebuild or register the solver."""
import argparse
import json
from pathlib import Path
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.cipc_solver_policy import verify_installation
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from build_cipc_observer import run


def build(output):
    base = verify_installation()
    if sys.version_info[:2] != (3, 10):
        raise ValueError('Use the verified IPC Python 3.10 ABI')
    root = Path(output).absolute()
    if root != root.resolve() or root.exists():
        raise ValueError('fresh canonical output required')
    original = Path(base['build'])
    argv = load(original/'exporter.json')['argv']
    flags = argv[1:argv.index('-c')]
    if any(v.startswith('-I') and 'overlay' in v for v in flags):
        raise ValueError('pristine include roots only')
    source = ROOT/'native_patches/CBA_READONLY.cpp'
    protected = {base['binary']: file_digest(base['binary']), str(source): file_digest(source)}
    manifest = load(original/'build_manifest.json')
    protected.update(manifest['source_hashes'])
    protected.update(manifest['dependency_hashes'])
    root.mkdir()
    immutable_json(root/'plan.json', dict(base=base, files=protected, compile_flags=flags,
        numerical_solver_rebuilt=False, automatically_admitted=False,
        provenance='external maintenance installation; not internally authored adaptation'))
    obj = root/'reader.o'
    if not run(['/usr/bin/g++']+flags+['-c',str(source),'-o',str(obj)],root,'compile',600,6*1024**3):
        return 2
    binary = root/('CBAReadOnly'+sysconfig.get_config_var('EXT_SUFFIX'))
    # No computational JGSL object or solver library is linked into the reader.
    # Storage's sequential iteration only needs its inline type declarations.
    if not run(['/usr/bin/g++','-shared','-fPIC','-O3','-flto=1','-fopenmp',
                '-o',str(binary),str(obj)],root,'link',600,6*1024**3):
        return 2
    if any(file_digest(p)!=sha for p,sha in protected.items()):
        raise ValueError('source or protected solver changed during build')
    immutable_json(root/'build_result.json',dict(status='BUILT_NOT_ADMITTED',binary=str(binary),
        binary_sha256=file_digest(binary),solver_sha256=base['binary_sha256'],
        protected_sources_unchanged=True,observations='passive caller-boundary state, not native consumed trace'))
    print(json.dumps(dict(status='BUILT_NOT_ADMITTED',path=str(binary))),flush=True)
    return 0


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    sys.exit(build(a.output))
