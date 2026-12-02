"""Compile and execute the actual header used by the isolated native build."""
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]

def test_actual_cpp_seam_exclusions(tmpdir):
    compiler=shutil.which('g++')
    if compiler is None:pytest.skip('C++ compiler required')
    exe=Path(str(tmpdir))/'stitch_policy'
    subprocess.run([compiler,'-std=c++17','-Wall','-Wextra','-Werror',
        '-I'+str(ROOT/'native_patches'),str(ROOT/'tests/native/stitch_collision_policy.cpp'),
        '-o',str(exe)],check=True,timeout=30)
    subprocess.run([str(exe)],check=True,timeout=10)
