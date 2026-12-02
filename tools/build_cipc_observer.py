"""Offline isolated JGSL rebuild using an audited successful dependency build.

Reuses the native compile flags/static libraries, rewrites obsolete include
roots, and fixes the incomplete MKL link. Does not run old Makefiles, download
dependencies, or overwrite source-tree binaries. Run with activated IPC Python.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import shlex
import signal
import subprocess
import sys
import sysconfig
import time


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def run(argv, output, tag, timeout, memory):
    def limits():
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (timeout, timeout))
        resource.setrlimit(resource.RLIMIT_FSIZE, (2*1024**3, 2*1024**3))
    started = time.monotonic()
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    with (output/(tag+".stdout.txt")).open("xb") as out, (output/(tag+".stderr.txt")).open("xb") as err:
        process = subprocess.Popen(argv, cwd=str(output), env=env, stdout=out, stderr=err,
                                   start_new_session=True, preexec_fn=limits)
        timed_out = False
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out, code = True, None
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    record = {"argv": argv, "returncode": code, "timed_out": timed_out, "seconds": time.monotonic()-started,
              "child_peak_rss_kib_cumulative": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss}
    save(output/(tag+".json"), record)
    print(json.dumps(dict(record, tag=tag)), flush=True)
    return code == 0 and not timed_out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("repository", "dependency-build", "output", "mkl-library-directory"):
        parser.add_argument("--"+field, required=True)
    parser.add_argument("--timeout-seconds", type=int, default=1200)
    parser.add_argument("--memory-mib", type=int, default=16384)
    parser.add_argument("--include-overlay", help="Explicit isolated reviewed header overrides; original repository remains untouched")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 10) or args.timeout_seconds <= 0 or args.memory_mib <= 0:
        raise ValueError("IPC Python 3.10 and positive explicit resource limits required")
    repo, deps, output, mkl = [Path(v).resolve() for v in (args.repository, args.dependency_build, args.output, args.mkl_library_directory)]
    if output == repo or repo in output.parents or output == deps or deps in output.parents:
        raise ValueError("build output must be outside the native source and dependency trees")
    output.mkdir(parents=True, exist_ok=False)
    flags_path = deps/"CMakeFiles/JGSL.dir/flags.make"
    link_path = deps/"CMakeFiles/JGSL.dir/link.txt"
    variables = dict(line.split(" = ", 1) for line in flags_path.read_text().splitlines() if " = " in line)
    includes = shlex.split(variables["CXX_INCLUDES"])
    roots = [v[2:-len("/Library")] for v in includes if v.startswith("-I") and v.endswith("/Library")]
    if len(roots) != 1:
        raise ValueError("ambiguous historical source root")
    old = roots[0]
    includes = [v.replace(old+"/build/", str(deps)+"/").replace(old+"/", str(repo)+"/") for v in includes]
    includes = [v for v in includes if not (v.startswith("-I") and "/include/python" in v)]
    includes.append("-I"+sysconfig.get_paths()["include"])
    overlay_files = []
    if args.include_overlay:
        overlay = Path(args.include_overlay).absolute()
        overlay_files = sorted(overlay.rglob('*'))
        if (not overlay_files or any(p.is_symlink() for p in (overlay,)+tuple(overlay.parents)+tuple(overlay_files)) or
                any(p.is_file() and p.suffix != '.h' for p in overlay_files)):
            raise ValueError('nonredirected header-only overlay required')
        overlay_files = [p for p in overlay_files if p.is_file()]
        if not overlay_files: raise ValueError('empty include overlay')
        includes.insert(0, '-I'+str(overlay))
    flags = shlex.split(variables["CXX_FLAGS"]) + shlex.split(variables["CXX_DEFINES"])
    # Reuse identical compilation semantics, including CHOLMOD, optimization,
    # CPU flags and NDEBUG. No substitution of Eigen or a different solver.
    libraries = [deps/p for p in ("Cabana-build/core/src/libcabanacore.a", "gnu_9.4_cxx17_64_release/libtbb.a",
                  "Kokkos-build/containers/src/libkokkoscontainers.a", "Kokkos-build/core/src/libkokkoscore.a",
                  "libcholmod.a", "libamd.a", "libcamd.a", "libccolamd.a", "libcolamd.a", "libsuitesparseconfig.a")]
    mkl_libraries = [mkl/p for p in ("libmkl_intel_lp64.so", "libmkl_sequential.so", "libmkl_core.so")]
    for path in libraries+mkl_libraries:
        if not path.is_file():
            raise ValueError("missing audited dependency: "+str(path))
    source_files = list((repo/"Library").rglob("*.h"))+list((repo/"Library").rglob("*.cpp"))+overlay_files
    manifest = {"schema_version": "cipc-isolated-build-v1", "python": sys.version, "python_executable": sys.executable,
                "repository": str(repo), "dependency_build": str(deps), "historical_source_root": old,
                "include_overlay": str(Path(args.include_overlay).absolute()) if args.include_overlay else None,
                "compiler": subprocess.check_output(["/usr/bin/g++", "--version"]).decode(),
                "original_flags": flags_path.read_text(), "original_link": link_path.read_text(),
                "source_hashes": {str(p): sha(p) for p in source_files},
                "dependency_hashes": {str(p): sha(p) for p in libraries+mkl_libraries+[flags_path, link_path]},
                "protected_binary_sha256": sha(repo/"build"/("JGSL"+sysconfig.get_config_var("EXT_SUFFIX"))),
                "link_correction": "MKL LP64 + sequential + core with --no-as-needed; no LD_PRELOAD",
                "budgets": {"seconds_per_command": args.timeout_seconds, "memory_mib": args.memory_mib, "parallel_compile_jobs": 1}}
    save(output/"build_manifest.json", manifest)
    objects = []
    for name, source in (("exporter", repo/"Library/EXPORTER.cpp"), ("ctcd", repo/"Library/Math/Distance/EVCTCD/CTCD.cpp")):
        obj = output/(name+".o")
        if not run(["/usr/bin/g++"]+flags+includes+["-c", str(source), "-o", str(obj)], output, name,
                   args.timeout_seconds, args.memory_mib*1024**2):
            return 2
        objects.append(str(obj))
    binary = output/("JGSL"+sysconfig.get_config_var("EXT_SUFFIX"))
    link = ["/usr/bin/g++", "-shared", "-fPIC", "-O3", "-fopenmp", "-flto=1", "-o", str(binary)] + objects
    link += [str(p) for p in libraries]+["-Wl,--no-as-needed"]+[str(p) for p in mkl_libraries]
    link += ["-Wl,--as-needed", "-Wl,-rpath,"+str(mkl), "-lglut", "-lXi", "-ldl", "-lpthread", "-lm"]
    if not run(link, output, "link", args.timeout_seconds, args.memory_mib*1024**2):
        return 2
    unchanged = all(sha(path) == value for path, value in manifest["source_hashes"].items())
    protected_unchanged = manifest["protected_binary_sha256"] == sha(repo/"build"/binary.name)
    save(output/"build_result.json", {"status": "BUILT" if unchanged and protected_unchanged else "SOURCE_CHANGED",
         "binary": str(binary), "sha256": sha(binary), "sources_unchanged_during_build": unchanged,
         "original_binary_unchanged": protected_unchanged, "meaning": "compiled, not yet native-ABI or numerical acceptance"})
    return 0 if unchanged and protected_unchanged else 2


if __name__ == "__main__":
    sys.exit(main())
