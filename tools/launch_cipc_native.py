"""Launch an existing C-IPC driver with one explicitly hash-pinned JGSL module.

Use this argv entry point in an owner-frozen execution plan; include this file,
the binary, driver, dependencies and assets in the candidate input inventory.
It does not choose scene parameters or grant validation/repair permissions.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.contracts.strict_io import confined


def validate_binary(binary, expected_sha256):
    path = Path(binary).absolute()
    if any(p.is_symlink() for p in (path,)+tuple(path.parents)) or not path.is_file():
        raise ValueError("missing or redirected JGSL binary")
    if file_digest(path) != expected_sha256:
        raise ValueError("JGSL binary hash differs from the frozen execution plan")
    if not path.name.startswith("JGSL.") or path.suffix != ".so":
        raise ValueError("explicit JGSL extension module required")
    if os.environ.get("LD_PRELOAD"):
        raise ValueError("unregistered LD_PRELOAD is not allowed by this launch profile")
    return path


def driver_arguments(repository, driver_name, config_name, forwarded=None):
    """Resolve owner-frozen inventory paths; never select another config silently."""
    repo = Path(repository).resolve(strict=True)
    driver_path = Path(driver_name)
    if driver_path.is_absolute():
        # Keep symlink/traversal checks in confined(), including absolute inputs
        # emitted by the execution-plan inventory resolver.
        driver_name = driver_path.relative_to(repo).as_posix()
    driver = confined(repo, driver_name)
    config = Path(config_name).absolute()
    if any(p.is_symlink() for p in (config,) + tuple(config.parents)) or not config.is_file():
        raise ValueError('missing or redirected driver configuration')
    config = config.resolve(strict=True)
    if not forwarded:
        return driver, [str(driver), str(config)]
    # This explicit protocol is for registered --config drivers. Existing
    # positional-config drivers retain exactly their old argv above.
    if forwarded.count('--config') != 1 or any(v.startswith('--config=') for v in forwarded):
        raise ValueError('forwarded driver must name the one inventoried --config')
    index = forwarded.index('--config')
    if index + 1 >= len(forwarded) or forwarded[index + 1] != str(config):
        raise ValueError('forwarded config differs from the frozen inventory')
    return driver, [str(driver)] + list(forwarded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("repository", "binary", "binary-sha256", "driver", "config"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--driver-arg", action="append", default=[],
                        help="Owner-frozen explicit argv, use --driver-arg=--flag for flag values")
    args = parser.parse_args()
    binary = validate_binary(args.binary,args.binary_sha256)
    repo = Path(args.repository).resolve()
    from clothbenchagent.cipc_solver_policy import require_runtime
    require_runtime(repo,binary.parent,'full_state')
    driver, driver_argv = driver_arguments(repo, args.driver, args.config, args.driver_arg)
    # Preload the exact module, not the first `JGSL` found via a driver's
    # legacy ../../build insertion. Subsequent imports reuse this same object.
    spec = importlib.util.spec_from_file_location("JGSL",str(binary))
    module = importlib.util.module_from_spec(spec)
    sys.modules["JGSL"] = module
    spec.loader.exec_module(module)
    backend = module.FEM.DiscreteShell
    if not all(hasattr(backend,name) for name in ("CBA_Runtime_Snapshot","CBA_Reset_Observation")):
        raise ValueError("selected binary lacks required native observation ports")
    if [module.Vector4i(0,1,2,3)[i] for i in range(4)] != [0,1,2,3]:
        raise ValueError("native loader-range binding mismatch")
    if args.check_only:
        print(json.dumps({"binary":str(binary),"sha256":file_digest(binary),"driver":str(driver),"status":"ABI_READY_NOT_SCENE_ACCEPTED"}))
        return 0
    sys.path.insert(0,str(repo/"Python"))
    sys.argv = driver_argv
    runpy.run_path(str(driver),run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
