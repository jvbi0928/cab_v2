"""Bind the configured binary BEFORE upstream Drivers prepends ../../build.

The original driver still executes unchanged with its original arguments.
An environment-only PYTHONPATH is insufficient because upstream inserts a
different, potentially broken build directory at the front of sys.path.
"""
from pathlib import Path
import runpy
import sys

if __name__ == '__main__':
    build=Path(sys.argv[1]).resolve();driver=Path(sys.argv[2]).resolve()
    sys.path.insert(0,str(build))
    import JGSL
    if Path(JGSL.__file__).resolve().parent!=build:
        raise RuntimeError('configured JGSL binary was not loaded')
    print('CBA native garment binary:',JGSL.__file__,flush=True)
    sys.argv=[str(driver)]+sys.argv[3:]
    runpy.run_path(str(driver),run_name='__main__')
