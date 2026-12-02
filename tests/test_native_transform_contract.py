"""Native loader compatibility, not autonomous-task or physics validation."""
import json
import os
from pathlib import Path
import subprocess

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_workspace import fake_port,vector
from clothbenchagent.native_transforms import validate_axis_angle


@pytest.mark.parametrize('axis,angle',[(a,0) for a in ([0,0,0],[0,1,0],[0,7,0])]+[([0,1,0],90)])
def test_valid_transform_is_not_rewritten(axis,angle):
    original=list(axis)
    validate_axis_angle(axis,angle)
    assert axis==original


@pytest.mark.parametrize('axis,angle',[
    ([0,0,0],90),([0,2,0],90),([0,float('nan'),0],0),([0,1,0],float('inf')),
    ([True,0,0],0),([0,1,0],True),([0,1,0],36001),([0,1e7,0],0)])
def test_undefined_nonidentity_and_nonfinite_transforms_are_still_rejected(axis,angle):
    with pytest.raises(ValueError):validate_axis_angle(axis,angle)


@pytest.mark.parametrize('loader',['add_shell_3D','add_shell_with_scale_3D'])
def test_port_passes_identity_operands_unchanged(loader):
    p,calls=fake_port()
    args=[{'asset':'work/mesh.obj'},vector(0,0,0)]
    if loader.endswith('with_scale_3D'):args.append(vector(1,1,1))
    args.extend([vector(0,0,0),vector(0,0,0),0])
    p.request(dict(id=2,op='call',handle='sim',name=loader,args=args))
    assert len(calls)==1 and calls[0][0]==loader and calls[0][1][-2].values==(0,0,0)
    assert p.components[0]['operands']==args[1:]


@pytest.mark.skipif(os.environ.get('CBA_RUN_UPSTREAM_NATIVE_TESTS')!='1',reason='actual registered upstream observation build')
@pytest.mark.parametrize('loader',['add_shell_3D','add_shell_with_scale_3D'])
def test_actual_upstream_identity_loader_preserves_vertices(tmp_path,loader):
    from clothbenchagent.cipc_solver_policy import verify_observer,runtime_installation
    approved=verify_observer();cfg=runtime_installation()
    script=Path(__file__).parent/'fixtures/native_identity_transform.py'
    result=subprocess.run([cfg['python'],str(script),approved['binary'],approved['repository'],str(tmp_path),loader],
        cwd=str(tmp_path),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60)
    assert result.returncode==0,(result.stdout+result.stderr)[-3000:].decode(errors='replace')
    assert json.loads((tmp_path/'identity_result.json').read_text())==dict(vertices_unchanged=True,steps=0,vertices=4)
