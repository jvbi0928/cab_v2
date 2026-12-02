"""Build the small read-only seam bridge using configured JGSL ABI flags."""
import argparse
from pathlib import Path
import shlex
import sys
import sysconfig
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.build_cipc_observer import run,save,sha


def build(output):
    if sys.version_info[:2]!=(3,10):raise ValueError('IPC Python ABI required')
    output=Path(output).absolute();output.relative_to(ROOT)
    if output!=output.resolve():raise ValueError('canonical build directory required')
    output.mkdir(parents=True,exist_ok=False)
    repo=Path('/home/gts/benchmark/projects/Codim-IPC-main')
    deps=Path('/home/gts/cipc/build_full_success_copy_not_active_20260618')
    flagsfile=deps/'CMakeFiles/JGSL.dir/flags.make'
    variables=dict(line.split(' = ',1) for line in flagsfile.read_text().splitlines() if ' = ' in line)
    includes=shlex.split(variables['CXX_INCLUDES'])
    old=next(x[2:-8] for x in includes if x.startswith('-I') and x.endswith('/Library'))
    includes=[v.replace(old+'/build/',str(deps)+'/').replace(old+'/',str(repo)+'/') for v in includes]
    flags=shlex.split(variables['CXX_FLAGS'])+shlex.split(variables['CXX_DEFINES'])
    source=ROOT/'native_patches/cipc_seam_reader.cpp';binary=output/('CBA_SEAMS'+sysconfig.get_config_var('EXT_SUFFIX'))
    hashes={str(p):sha(p) for p in [source,flagsfile,Path(__file__).resolve(),repo/'Library/Math/VECTOR.h']}
    save(output/'build_manifest.json',dict(source_hashes=hashes,python=sys.executable,flags=flags,includes=includes,
        scope='read-only native stitch indices/ratios; no physics or state mutation'))
    ok=run(['/usr/bin/g++']+flags+includes+['-shared',str(source),'-o',str(binary)],output,'compile_link',180,4*1024**3)
    unchanged=all(sha(p)==digest for p,digest in hashes.items())
    save(output/'build_result.json',dict(status='BUILT' if ok and unchanged else 'FAILED',binary=str(binary),
        sha256=sha(binary) if binary.exists() else None,sources_unchanged=unchanged))
    return 0 if ok and unchanged else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    sys.exit(build(p.parse_args().output))
