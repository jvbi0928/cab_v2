"""Actual native artifact replay is opt-in, separate from synthetic fixtures."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from tools.audit_cipc_observation_probe import audit, read_execution
from tools.launch_cipc_native import validate_binary
from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path


def test_native_launcher_rejects_stale_hash_and_redirects(tmp_path,monkeypatch):
    binary = tmp_path/"JGSL.test.so"
    binary.write_bytes(b"test fixture, not a loadable module")
    monkeypatch.delenv("LD_PRELOAD",raising=False)
    assert validate_binary(binary,file_digest(binary)) == binary
    with pytest.raises(ValueError,match="hash"):
        validate_binary(binary,"0"*64)
    link = tmp_path/"JGSL.link.so"
    link.symlink_to(binary)
    with pytest.raises(ValueError,match="redirected"):
        validate_binary(link,file_digest(binary))
    monkeypatch.setenv("LD_PRELOAD","unregistered-fixture.so")
    with pytest.raises(ValueError,match="LD_PRELOAD"):
        validate_binary(binary,file_digest(binary))


def native_root():
    value = os.environ.get("CBA_NATIVE_TEST_ROOT")
    if not value:
        pytest.skip("requires explicit actual native build/probe evidence directory")
    return Path(value).resolve()


def test_real_native_ports_and_counterexamples():
    result = audit(native_root())
    assert result["status"] == "PASS"
    assert len(result["checks"]) == 14
    assert result["checks"]["actual_counts"]["observed"]["tetrahedra"] == 6851
    assert result["checks"]["effective_dof_identity"]["effective_dofs"] == 1323


def test_real_vector4i_readonly_bounds_and_correct_binding_namespace():
    root = native_root()
    manifest = json.loads((root/"build/build_manifest.json").read_text())
    code = '''import sys, json
sys.path.insert(0, sys.argv[1])
import JGSL
v = JGSL.Vector4i(1,2,3,4)
assert list(v) == [1,2,3,4] and v[-1] == 4 and len(v) == 4
for index in (-5,4):
    try: v[index]
    except IndexError: pass
    else: raise AssertionError("out-of-bounds read accepted")
try: v[0] = 9
except TypeError: pass
else: raise AssertionError("mutable loader range exposed")
assert hasattr(JGSL.FEM.DiscreteShell, "CBA_Runtime_Snapshot")
assert hasattr(JGSL.FEM.DiscreteShell, "CBA_Reset_Observation")
print(json.dumps({"module":JGSL.__file__,"readonly":True}))
'''
    env = dict(os.environ)
    env.pop("LD_PRELOAD",None)
    result = subprocess.run([manifest["python_executable"],"-c",code,str(root/"build")],env=env,
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,timeout=15)
    assert result.returncode == 0,result.stderr
    assert Path(json.loads(result.stdout)["module"]).parent == root/"build"


def test_real_raw_artifact_tamper_is_rejected(tmp_path):
    source = native_root()/"contact_observe_on"
    target = tmp_path/"copied_native_execution"
    shutil.copytree(str(source),str(target))
    assert read_execution(target)["returncode"] == 0
    path = target/"final_snapshot.json"
    path.write_text(path.read_text()+" ")
    with pytest.raises(ValueError,match="raw output changed"):
        read_execution(target)
