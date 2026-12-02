"""Build a small target-only extension using the configured JGSL ABI/headers."""
import argparse
import json
from pathlib import Path
import shlex
import sys
import sysconfig

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from tools.build_cipc_observer import run,save,sha


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',required=True); a=p.parse_args()
    if sys.version_info[:2]!=(3,10): raise ValueError('IPC Python ABI required')
    output=Path(a.output).absolute(); output.relative_to(ROOT); output.mkdir(parents=True,exist_ok=False)
    repo=Path('/home/gts/benchmark/projects/Codim-IPC-main'); deps=Path('/home/gts/cipc/build_full_success_copy_not_active_20260618')
    flagsfile=deps/'CMakeFiles/JGSL.dir/flags.make'
    variables=dict(line.split(' = ',1) for line in flagsfile.read_text().splitlines() if ' = ' in line)
    includes=shlex.split(variables['CXX_INCLUDES']); old=next(x[2:-8] for x in includes if x.startswith('-I') and x.endswith('/Library'))
    includes=[v.replace(old+'/build/',str(deps)+'/').replace(old+'/',str(repo)+'/') for v in includes]
    flags=shlex.split(variables['CXX_FLAGS'])+shlex.split(variables['CXX_DEFINES'])
    source=ROOT/'native_patches/cipc_boundary_targets.cpp'; binary=output/('CBA_TARGETS'+sysconfig.get_config_var('EXT_SUFFIX'))
    hashes={str(path):sha(path) for path in [source,flagsfile]+list((repo/'Library').rglob('*.h'))+list((repo/'Library/Storage').rglob('*.hpp'))}
    libraries=[deps/'gnu_9.4_cxx17_64_release/libtbb.a']
    save(output/'build_manifest.json',{'source_hashes':hashes,'python':sys.executable,'flags':flags,'includes':includes,
        'native_solver_unchanged':True,'scope':'target-only in-place mutation of existing native Dirichlet entries; no free-node edits',
        'dependency_hashes':{str(x):sha(x) for x in libraries}})
    ok=run(['/usr/bin/g++']+flags+includes+['-shared',str(source),'-o',str(binary)]+[str(x) for x in libraries],
        output,'compile_link',180,4*1024**3)
    unchanged=all(sha(path)==value for path,value in hashes.items())
    save(output/'build_result.json',{'status':'BUILT' if ok and unchanged else 'FAILED','binary':str(binary),
        'sha256':sha(binary) if binary.exists() else None,'sources_unchanged':unchanged,
        'note':'Compilation alone is not native API or numerical validation'})
    return 0 if ok and unchanged else 1


if __name__=='__main__': sys.exit(main())
