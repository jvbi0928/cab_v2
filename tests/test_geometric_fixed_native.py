"""Opt-in actual native smoke test; synthetic config, not model evidence."""
import json
import os
from pathlib import Path
import subprocess

import pytest
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.text_scene_runtime import engineering_policy
from tests.test_geometric_fixed import reference,points,PINS

ROOT=Path(__file__).resolve().parents[1]
REPO=Path('/home/gts/benchmark/projects/Codim-IPC-main')
BUILD=ROOT/'output/cipc_native_20260924_CQ3UqC/build'


@pytest.mark.skipif(os.environ.get('CBA_RUN_GEOMETRIC_NATIVE')!='1',reason='opt-in configured CIPC, not autonomous model evidence')
@pytest.mark.parametrize('boxes,expected',[
    (PINS,[0,8]),
    ([dict(minimum=[0,0],maximum=[1,0])],list(range(9))),
    ([dict(minimum=[0,0],maximum=[1,.25])],list(range(27))),
])
def test_native_rotated_geometric_pins_match_measured_dofs(tmpdir,boxes,expected):
    folder=Path(str(tmpdir));ref=reference(8,37);vertices=points(ref)
    faces=[]
    for r in range(8):
        for c in range(8):
            a=r*9+c;faces.extend([[a,a+1,a+9],[a+1,a+10,a+9]])
    mesh=folder/'fresh.obj'
    mesh.write_text(''.join('v '+' '.join(map(str,v))+'\n' for v in vertices)+''.join('f '+' '.join(str(i+1) for i in f)+'\n' for f in faces))
    p=engineering_policy(REPO)
    config={k:p[k] for k in ('dt','mu','cloth','ipc_thickness','ipc_offset')}
    config.update(schema='cipc-world-shell-regions-v7',gravity=[0,-9.81,0],objects=[dict(
        object_id='test_cloth',path=str(mesh),sha256=file_digest(mesh),representation='cloth',mode='dynamic_constraint',
        fixed_selector=dict(frame={k:ref[k] for k in ('center','basis_u','basis_v','size')},regions=boxes,tolerance_m=1e-6))])
    path=folder/'config.json';path.write_text(json.dumps(config))
    out=folder/'native_run';out.mkdir()
    env=dict(os.environ,CBA_RUN_ID='synthetic-native-geometric-test',CBA_STAGE='probe',CBA_OUTPUT_DIR=str(out),
        PYTHONPATH=str(ROOT),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    with (folder/'native.log').open('w') as stream:
        process=subprocess.run(['/home/gts/anaconda3/envs/IPC/bin/python','-B','-m','clothbenchagent.cipc_shell_driver',
            '--config',str(path),'--repository',str(REPO),'--build-directory',str(BUILD),'--probe-steps','2'],
            cwd=str(ROOT),env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=120)
    assert process.returncode==0,(folder/'native.log').read_text()[-4000:]
    rows=[json.loads(line) for line in (out/'observations/observations.jsonl').read_text().splitlines()]
    assert len(rows)==3 and rows[-1]['time']==.04
    initial=rows[0]['native_snapshot']
    for row in rows:
        actual=row['native_snapshot']
        assert sorted(int(d[1]) for d in actual['constraints'])==expected
        for i in expected:
            assert actual['nodes'][i]['position']==initial['nodes'][i]['position']
