"""Bounded syntax-only C++ check, without rebuilding or running the solver."""
import argparse
import json
import os
from pathlib import Path
import resource
import shlex
import signal
import subprocess
import time

from clothbenchagent.contracts.scene_package import file_digest, immutable_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timeout-seconds", required=True, type=int)
    parser.add_argument("--memory-mib", required=True, type=int)
    args = parser.parse_args()
    if args.timeout_seconds < 1 or args.memory_mib < 1:
        raise ValueError("explicit positive syntax-check budgets required")
    repository = Path(args.repository).resolve()
    flags_path = repository / "build/CMakeFiles/JGSL.dir/flags.make"
    variables = dict(line.split(" = ",1) for line in flags_path.read_text().splitlines() if " = " in line)
    includes = shlex.split(variables["CXX_INCLUDES"])
    # Extract the former project root from the exact Library include, without
    # rewriting the cache or touching the old source/binary tree.
    roots = [v[2:-len("/Library")] for v in includes if v.startswith("-I") and v.endswith("/Library")]
    if len(roots) != 1:
        raise ValueError("cannot unambiguously resolve native project include root")
    includes = [v.replace(roots[0]+"/",str(repository)+"/") for v in includes]
    # Retain build-mode macros (in particular Release's NDEBUG), but skip
    # optimization/link-time generation because this check emits no object.
    macros = [v for v in shlex.split(variables["CXX_FLAGS"]) if v.startswith(("-D", "-U"))]
    command = ["/usr/bin/g++","-std=c++17","-fsyntax-only","-fopenmp","-mfma","-mbmi2","-mavx2",
               "-Wno-unused-variable","-Wno-sign-compare","-Wno-reorder"] + macros + shlex.split(variables["CXX_DEFINES"]) + includes + [str(repository/"Library/EXPORTER.cpp")]
    output = Path(args.output)
    output.mkdir(parents=True,exist_ok=False)
    def limits():
        amount = args.memory_mib*1024*1024
        resource.setrlimit(resource.RLIMIT_AS,(amount,amount))
        resource.setrlimit(resource.RLIMIT_CPU,(args.timeout_seconds,args.timeout_seconds))
    started = time.monotonic()
    with (output/"stdout.txt").open("wb") as out, (output/"stderr.txt").open("wb") as err:
        process = subprocess.Popen(command,cwd=str(repository),stdout=out,stderr=err,
                                   preexec_fn=limits, start_new_session=True)
        try:
            code = process.wait(timeout=args.timeout_seconds)
            status = "PASS" if code == 0 else "ERROR"
        except subprocess.TimeoutExpired:
            status, code = "TIMEOUT", None
        finally:
            # g++ launches cc1plus: clean up the whole group even if the
            # compiler driver exits before its children.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    record = {"status":status,"returncode":code,"seconds":time.monotonic()-started,"command":command,
              "meaning":"C++ syntax/type checking only; no linked module, native ABI test or physics run",
              "budgets":{"seconds":args.timeout_seconds,"memory_mib":args.memory_mib},
              "cache_project_root":roots[0],"checked_project_root":str(repository),
              "sources":{name:file_digest(repository/name) for name in (
                  "Library/FEM/Shell/CBA_OBSERVATION.h","Library/FEM/Shell/DISCRETE_SHELL.h","Library/FEM/Shell/IMPLICIT_EULER.h")}}
    immutable_json(output/"result.json",record)
    print(json.dumps(record,ensure_ascii=False,indent=2))
    return 0 if status == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
