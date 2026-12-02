"""Thin-port tests. Integration fixtures are OWNER authored, not model trials."""
import io
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from clothbenchagent.native_rpc import encode, receive, MAX_MESSAGE
from clothbenchagent.native_rpc import RequestRejected
from clothbenchagent.native_client import Client, Vector
from clothbenchagent.cipc_rpc_port import Port
from clothbenchagent.native_workspace import freeze_assets, observations
from clothbenchagent.contracts.scene_package import immutable_json


@pytest.mark.parametrize('payload', [b'{"x":1,"x":2}\n', b'{"x":NaN}\n', b'{"x":1e400}\n',
    b'{}', b'"'+b'x'*MAX_MESSAGE+b'"\n', encode(list(range(33))),
    b'['*14+b'0'+b']'*14+b'\n'])
def test_rpc_rejects_ambiguous_unbounded_or_nonfinite_data(payload):
    with pytest.raises(ValueError):receive(io.BytesIO(payload))


def test_rpc_and_client_are_data_only_and_vectors_bounded():
    assert receive(io.BytesIO(encode({'x':[1,2,3]})))=={'x':[1,2,3]}
    assert list(Vector('JGSL.Vector3d',[1,2,3]))==[1,2,3]
    with pytest.raises(EOFError):receive(io.BytesIO(b''))
    with pytest.raises(ValueError):encode(float('nan'))


class Vec:
    def __init__(self,*values):self.values=values
    def __getitem__(self,i):return self.values[i]


class V2(Vec):pass
class V3(Vec):pass
class V4(Vec):pass


def fake_port():
    calls=[]
    backend=SimpleNamespace(CBA_Reset_Observation=lambda:None)
    jgsl=SimpleNamespace(FEM=SimpleNamespace(DiscreteShell=backend),Set_Parameter=lambda *a:None,
        Vector2d=V2,Vector3d=V3,Vector4i=V4)
    class Sim:
        t=0.;dt=.005
        def __getattr__(self,name):
            def call(*args):
                calls.append((name,args))
                return V4(0,0,20,24) if name.startswith('add_shell') else None
            return call
    port=Port(jgsl,SimpleNamespace(FEMDiscreteShellBase=lambda *a:Sim()),dict(
        assets={'work/mesh.obj':dict(path='/frozen/mesh.obj',vertices=20)},limits={'max_steps':3}))
    port.request(dict(id=1,op='create',name='Drivers.FEMDiscreteShellBase',args=['double',3]))
    return port,calls


def vector(*v):return dict(vector='JGSL.Vector3d',values=list(v))


def load_mesh(port):
    port.request(dict(id=2,op='call',handle='sim',name='add_shell_3D',args=[
        {'asset':'work/mesh.obj'},vector(0,0,0),vector(0,0,0),vector(0,1,0),0]))


@pytest.mark.parametrize('name', ['__dict__','t','X','output_folder','staticSolve'])
def test_port_cannot_rewrite_time_memory_paths_or_unreviewed_fields(name):
    p,c=fake_port()
    with pytest.raises(ValueError):p.request(dict(id=2,op='set',handle='sim',name=name,value=0))
    assert not c


@pytest.mark.parametrize('args', [[], ['/etc/passwd',vector(0,0,0),vector(0,0,0),vector(0,1,0),0],
    [{'asset':'/etc/passwd'},vector(0,0,0),vector(0,0,0),vector(0,1,0),0]])
def test_port_cannot_load_unfrozen_paths(args):
    p,c=fake_port()
    with pytest.raises(ValueError):p.request(dict(id=2,op='call',handle='sim',name='add_shell_3D',args=args))
    assert not c


@pytest.mark.parametrize('indices', [[-1,0,20,24],[20,0,21,24],[0,0,21,24],[3,0,3,24]])
def test_native_range_must_start_at_existing_node(indices):
    p,c=fake_port();load_mesh(p)
    args=[vector(0,0,0),vector(0,1,1),vector(0,0,0),vector(0,0,0),vector(0,1,0),0,
        dict(vector='JGSL.Vector4i',values=indices)]
    with pytest.raises(ValueError,match='existing native vertices'):
        p.request(dict(id=3,op='call',handle='sim',name='set_DBC_with_range',args=args))
    assert len(c)==1


def test_no_implicit_setup_step_or_retry_and_clock_increment_matches_native_dt():
    p,c=fake_port();assert not c
    load_mesh(p);assert [r[0] for r in c]==['add_shell_3D']
    p.initialized=True
    with pytest.raises(ValueError,match='clock increment'):
        p.request(dict(id=4,op='call',handle='sim',name='advance_one_time_step',args=[.01]))
    assert p.steps==0 and len(c)==1
    p.started=True
    with pytest.raises(ValueError,match='fresh job'):
        p.request(dict(id=5,op='set',handle='sim',name='dt',value=.001))


def test_preflight_rejection_is_recoverable_but_entered_native_failure_is_not():
    p,c=fake_port()
    with pytest.raises(RequestRejected):p.request(dict(id=2,op='set',handle='sim',name='not_an_api',value=0))
    p.request(dict(id=3,op='set',handle='sim',name='dt',value=.01))
    assert p.sim.dt==.01
    def faulty(*args):raise ValueError('native failure after entry')
    p.sim.add_shell_3D=faulty
    with pytest.raises(ValueError) as exc:load_mesh(p)
    assert not isinstance(exc.value,RequestRejected)


def test_prestep_status_reads_actual_memory_without_changing_setup_or_stream(monkeypatch):
    from clothbenchagent import cipc_rpc_port
    p,c=fake_port()
    assert p.status()['inventory_available'] is False
    p.initialized=True
    seen=[]
    def read(*args):
        seen.append(args)
        return dict(positions=[None]*20,constraints=[None]*4),{},{}
    monkeypatch.setattr(cipc_rpc_port,'_normalize',read)
    status=p.status()
    assert status['vertices']==20 and status['fixed_vertices']==4 and status['inventory_available']
    assert seen[0][3:] == (None,0)
    assert p.steps==0 and not p.started and p.writer is None and p.last is None


def test_native_requires_explicit_registration(tmp_path):
    w=bench(tmp_path)
    with pytest.raises(ValueError,match='no authorized native runtime'):
        w.start_job(['/usr/bin/python3','driver.py'],1,native_assets=['work/mesh.obj'])
    assert not w.jobs()


def test_asset_freeze_never_accepts_traversal_symlink_or_nontriangle(tmp_path):
    w=bench(tmp_path);w.authority['native']={'limits':{'max_vertices':100,'max_triangles':100}}
    folder=tmp_path/'frozen';folder.mkdir()
    for paths in ([],['../secret.obj'],['source/example/api.py'],['work/x.obj','work/x.obj']):
        with pytest.raises(ValueError):freeze_assets(w,paths,folder)
    (w.work/'link.obj').symlink_to('/etc/passwd')
    with pytest.raises(ValueError):freeze_assets(w,['work/link.obj'],folder)
    (w.work/'bad.obj').write_text('v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n')
    with pytest.raises(ValueError):freeze_assets(w,['work/bad.obj'],folder)


def test_poll_returns_inventory_digest_not_geometry_or_large_file_list(tmp_path):
    w=bench(tmp_path);folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'job_result.json',dict(status='COMPLETE',output_inventory={
        str(i)+'.obj':dict(bytes=100,sha256='x'*64) for i in range(1000)}))
    result=w.poll('job_0001',0)['result']
    assert 'output_inventory' not in result
    assert result['output_inventory_summary']['files']==1000 and len(json.dumps(result))<500


def test_tiny_oracle_accepts_both_diagonals_but_not_missing_overlap_or_reversed_faces():
    from tools.run_workspace_native_trial import checked_grid_faces,expected_vertices
    vertices=expected_vertices();faces=[]
    for z in range(3):
        for x in range(4):
            a=z*5+x
            faces.extend([[a,a+5,a+6],[a,a+6,a+1]])
    assert checked_grid_faces(vertices,faces)==faces
    for broken in (faces[:-1], [faces[0]]+faces[:-1], [faces[0][::-1]]+faces[1:]):
        with pytest.raises(ValueError):checked_grid_faces(vertices,broken)


NATIVE=dict(port='cipc-fresh-shell-rpc-v1',repository='/home/gts/benchmark/projects/Codim-IPC-main',
    build='/home/gts/ClothBenchAgent/output/cipc_state_port_20261104_r02/build',
    python='/home/gts/anaconda3/envs/IPC/bin/python',limits={'max_steps':3,'max_vertices':100,'max_triangles':100})


def mesh_text():
    vertices=[[.3*(x/4-.5),.8,.2*(z/3-.5)] for z in range(4) for x in range(5)]
    faces=[]
    for z in range(3):
        for x in range(4):
            a=z*5+x;faces.extend([[a,a+5,a+1],[a+1,a+5,a+6]])
    return '\n'.join(['v '+' '.join(map(str,p)) for p in vertices]+['f '+' '.join(str(v+1) for v in t) for t in faces])+'\n'


# EXTERNAL regression fixture. This is never mounted for a real internal Agent.
DRIVER='''from native_client import Client
from pathlib import Path
assert not Path('/home/gts/.codex/auth.json').exists()
assert not Path('/native-channel').exists()
assert not Path('/owner').exists()
with Client() as client:
    v=lambda *a:client.vector('JGSL.Vector3d',*a)
    sim=client.create('Drivers.FEMDiscreteShellBase','double',3)
    sim.dt=.005
    sim.gravity=v(0,-3,0)
    sim.withCollision=False
    sim.add_shell_3D(client.asset('work/mesh.obj'),v(0,0,0),v(0,0,0),v(0,1,0),0)
    sim.initialize(500,20000,.25,.001,0)
    assert client.status()['vertices']==20
    assert client.status()['fixed_vertices']==0
    for _ in range(3):sim.advance_one_time_step(.005)
    print(client.status())
'''


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in real IPC/native namespaces, no model')
@pytest.mark.parametrize('case', ['success','fake_evidence','unclosed','bad_dt','recoverable'])
def test_actual_native_worker_isolated_and_false_success_rejected(tmp_path,case):
    from clothbenchagent.agent_workspace import create
    w=create(tmp_path/'trial','OWNER fixture for native transport, not a model or scene trial.',native=NATIVE)
    from clothbenchagent.diagnostic_adapters import capabilities
    capability=capabilities(w)
    assert capability['binding_status']=='OWNER_VERIFIED_RUNTIME'
    assert capability['catalog']['linear_relative_residual']['availability']=='unsupported'
    (w.work/'mesh.obj').write_text(mesh_text())
    program=DRIVER
    if case=='fake_evidence':program="from pathlib import Path\nPath('states.jsonl').write_text('PASS')\nprint('PASS')\n"
    if case=='unclosed':program="from native_client import Client\nc=Client()\nprint(c.describe())\n"
    if case=='bad_dt':program=DRIVER.replace('sim.advance_one_time_step(.005)','sim.advance_one_time_step(.01)')
    if case=='recoverable':program=DRIVER.replace('    sim.dt=.005',
        "    from native_client import NativeCallError\n    try:sim.dt=-1\n    except NativeCallError as exc:assert exc.recoverable\n    else:raise AssertionError('invalid request accepted')\n    sim.dt=.005")
    (w.work/'driver.py').write_text(program)
    job=w.start_job(['/usr/bin/python3','driver.py'],30,native_assets=['work/mesh.obj'])['job']
    deadline=time.monotonic()+50
    while time.monotonic()<deadline:
        state=w.poll(job,0)
        if state['status']!='RUNNING':break
        time.sleep(.1)
    assert state['status']=='FINISHED',state
    if case in ('success','recoverable'):
        assert state['result']['status']=='COMPLETE',state
        from clothbenchagent.native_stream_validation import verify as verify_retained_source
        first=verify_retained_source(w,job);second=verify_retained_source(w,job)
        assert first['cache_hit'] is False and second['cache_hit'] is True
        assert first['states']==second['states']==4 and not second['scene_accepted']
        rows=list(observations(w,job));assert len(rows)==4
        from clothbenchagent.workspace_diagnostics import diagnose
        diagnostic=diagnose(w,job)
        assert diagnostic['states']==4 and not diagnostic['scene_accepted']
        assert diagnostic['last']['step']==3
        assert diagnostic['last']['numerical']['stopping_metric']['status']=='measured'
        assert diagnostic['solver_activity']['completed_integrations_observed']==3
        assert diagnostic['last']['solver_activity']['native_integrator_calls']==3
        assert diagnostic['coverage']['native.converged']=={'not_applicable':1,'measured':3}
        assert 'capabilities.json' in diagnostic['files']
        assert rows[-1][0]['time']==pytest.approx(.015)
        assert rows[-1][0]['process_integrator_calls']==3
        assert len(rows[0][0]['positions'])==20
        assert all(b[1]<a[1] for a,b in zip(rows[0][0]['positions'],rows[-1][0]['positions']))
        from clothbenchagent.native_workspace import export_observations
        exported=export_observations(w,job)
        assert exported['states']==4 and exported['scene_accepted'] is False
        assert export_observations(w,job)==exported
        states=w.root/'evidence'/job/'states.jsonl'
        assert states.is_file()
        if case=='success':
            probe="from pathlib import Path; import json; p=Path('/evidence/"+job+"/states.jsonl'); assert len(p.read_text().splitlines())==4\ntry:p.write_text('fake')\nexcept OSError:print('READ_ONLY_CONFIRMED')\nelse:raise AssertionError('evidence writable')\n"
            (w.work/'check_export.py').write_text(probe)
            follow=w.start_job(['python3','check_export.py'],10)['job']
            until=time.monotonic()+20
            while time.monotonic()<until:
                polled=w.poll(follow,0)
                if polled['status']!='RUNNING':break
                time.sleep(.1)
            assert polled['result']['status']=='COMPLETE',polled
            assert 'READ_ONLY_CONFIRMED' in polled['stdout']
    else:
        assert state['result']['status']!='COMPLETE',state
        with pytest.raises(ValueError):list(observations(w,job))
    assert state['result']['scene_accepted'] is False


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real native Python exploration, not model evidence')
def test_full_native_python_is_available_but_not_an_observation_authority(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.native_workspace import export_observations
    w=create(tmp_path/'trial','Owner fixture: direct native import and isolation.',native=NATIVE)
    code="""import sys
from pathlib import Path
import JGSL, Drivers
assert 'envs/IPC' in sys.executable
assert not Path('/home/gts/.codex/auth.json').exists()
assert not Path('/owner').exists()
v=JGSL.Vector3d(1,2,3)
assert v[0]+v[1]+v[2]==6
assert hasattr(Drivers.FEMDiscreteShellBase,'add_garment_3D')
print('NATIVE_EXPLORATION_ONLY_NOT_PASS')
"""
    (w.work/'probe.py').write_text(code)
    job=w.start_job(['python3','probe.py'],20,runtime='native')['job']
    deadline=time.monotonic()+35
    while time.monotonic()<deadline:
        state=w.poll(job,0)
        if state['status']!='RUNNING':break
        time.sleep(.1)
    assert state['result']['status']=='COMPLETE',state
    assert state['result']['observation_authority'] is False
    assert state['result']['scene_accepted'] is False
    assert 'NATIVE_EXPLORATION_ONLY_NOT_PASS' in state['stdout']
    with pytest.raises(ValueError):export_observations(w,job)
