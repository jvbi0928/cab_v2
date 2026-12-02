"""Read-only ABI/import probe. Never builds, modifies, or steps the solver."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


PROBE = '''import json, sys
sys.path.insert(0, sys.argv[1])
import JGSL
backend = JGSL.FEM.DiscreteShell
result = {"module": JGSL.__file__, "binding_namespace": "JGSL.FEM.DiscreteShell", "bindings": {name: hasattr(backend, name) for name in
          ("CBA_Runtime_Snapshot", "CBA_Reset_Observation", "Compute_Telemetry")}}
try:
    value = JGSL.Vector4i(1, 2, 3, 4)
    result["vector4i_values"] = [value[i] for i in range(4)]
except Exception as exc:
    result["vector4i_error"] = type(exc).__name__ + ": " + str(exc)
print(json.dumps(result))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--diagnostic-preload")
    parser.add_argument("--build-directory", help="explicit independent build, never inferred from source availability")
    args = parser.parse_args()
    repository, output = Path(args.repository).resolve(), Path(args.output)
    if output.exists():
        raise ValueError("probe output exists")
    records = []
    for name, preload in [("activated_IPC_environment", None)] + ([("child_local_diagnostic_preload", args.diagnostic_preload)] if args.diagnostic_preload else []):
        env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        if preload:
            if not Path(preload).is_file():
                raise ValueError("diagnostic library missing")
            env["LD_PRELOAD"] = str(Path(preload).resolve())
        command = [sys.executable, "-c", PROBE, str(Path(args.build_directory).resolve() if args.build_directory else repository/"build")]
        result = subprocess.run(command, cwd=str(repository), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                universal_newlines=True, timeout=15)
        records.append({"name": name, "argv": command, "returncode": result.returncode,
                        "stdout": result.stdout, "stderr": result.stderr,
                        "diagnostic_preload": preload, "runtime": json.loads(result.stdout) if result.returncode == 0 else None})
    files = [repository/"Library/Math/VECTOR.h", repository/"Library/FEM/Shell/CBA_OBSERVATION.h",
             repository/"build/CMakeFiles/JGSL.dir/link.txt"] + sorted((Path(args.build_directory) if args.build_directory else repository/"build").glob("JGSL*.so"))
    data = {"scope": "readonly_import_and_attribute_probe_no_simulation_or_rebuild", "python": sys.version,
            "environment_name": os.environ.get("CONDA_DEFAULT_ENV"), "probes": records,
            "source_hashes": {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
