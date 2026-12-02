"""Bounded fresh build of the isolated StiffGIPC read-only observer source.

Never cleans or overwrites an existing binary. Source/flags/compiler/tool hashes
are retained before and after compilation. Native acceptance is a separate step.
"""
import argparse
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json


def source_inventory(source):
    return {p.relative_to(source).as_posix(): file_digest(p) for p in sorted(source.rglob('*'))
            if p.is_file() and 'Assets' not in p.relative_to(source).parts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'build', 'output', 'cmake'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument('--timeout-seconds', type=int, default=1200)
    parser.add_argument('--memory-mib', type=int, default=10000)
    parser.add_argument('--dependency-prefix', help='Explicit successful local dependency prefix to hash before/after build')
    args = parser.parse_args()
    source, build, output, cmake = [Path(v).resolve() for v in (args.source,args.build,args.output,args.cmake)]
    if (build == source or source in build.parents or (build/'gipc').exists() or
            any((build/'CMakeFiles/gipc.dir').rglob('*.o')) or
            not (build/'CMakeCache.txt').is_file() or args.timeout_seconds < 1 or args.memory_mib < 1):
        raise ValueError('fresh configured build without native objects/binary and positive budgets required')
    output.mkdir(parents=True, exist_ok=False)
    snapshots = source_inventory(source)
    dependencies = ({str(p.resolve()):file_digest(p) for p in sorted(Path(args.dependency_prefix).resolve().rglob('*'))
                     if p.is_file()} if args.dependency_prefix else {})
    configs = {str(p): file_digest(p) for p in sorted(build.rglob('*')) if p.is_file() and
               (p.name in ('CMakeCache.txt','compile_commands.json','flags.make','link.txt','dlink.txt') or p.suffix == '.rsp')}
    argv = [str(cmake),'--build',str(build),'--parallel','1','--target','gipc']
    record = {'schema_version':'stiffgipc-fresh-build-v1', 'source_root':str(source),
        'source_hashes':snapshots, 'source_digest':digest(snapshots), 'build_configuration_hashes':configs,
        'dependency_hashes':dependencies,
        'command':argv, 'cmake_sha256':file_digest(cmake), 'instrumentation_sha256':file_digest(source/'StiffGIPC/cba_stiffgipc_snapshot_v1.hpp'),
        'compiler_hashes':{str(p):file_digest(p) for p in (Path('/usr/bin/c++').resolve(),Path('/home/gts/.local/cuda-12.2/bin/nvcc'))},
        'budgets':{'seconds':args.timeout_seconds,'memory_mib':args.memory_mib,'compile_jobs':1},
        'limitations':['System headers/dependency libraries are not a hermetic toolchain snapshot.',
                       'Compile definitions including original fast-math remain unchanged; double storage is not an IEEE strict-math claim.',
                       'Fresh binary build is not native ABI, numerical or task acceptance.']}
    immutable_json(output/'build_manifest.json',record)
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(args.memory_mib*1024**2,)*2)
        resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    start = time.monotonic()
    with (output/'stdout.txt').open('xb') as out, (output/'stderr.txt').open('xb') as err:
        process = subprocess.Popen(argv,cwd=str(build),stdout=out,stderr=err,start_new_session=True,preexec_fn=limits)
        timeout = False
        try:
            process.wait(timeout=args.timeout_seconds)
        except subprocess.TimeoutExpired:
            timeout = True
        finally:
            try: os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            process.wait()
    binary = build/'gipc'
    unchanged = source_inventory(source) == snapshots and all(file_digest(p)==h for p,h in dict(configs,**dependencies).items())
    result = {'schema_version':'stiffgipc-fresh-build-result-v1', 'build_manifest_sha256':file_digest(output/'build_manifest.json'),
        'returncode':process.returncode,'timed_out':timeout,'wall_seconds':time.monotonic()-start,
        'sources_and_configuration_unchanged':unchanged, 'binary':str(binary),
        'binary_sha256':file_digest(binary) if binary.exists() else None,
        'status':'BUILT' if process.returncode == 0 and not timeout and unchanged and binary.is_file() else 'BUILD_FAILED'}
    immutable_json(output/'build_result.json',result)
    print(result)
    return 0 if result['status']=='BUILT' else 2


if __name__ == '__main__':
    sys.exit(main())
