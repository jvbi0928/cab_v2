"""Owner-authored mechanism fixtures, never supplied to autonomous trials."""
import copy
import json
import os
import time

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_scene import plan,policy,faces
from tests.test_native_workspace import NATIVE,vector,fake_port
from tests.test_agent_workspace import bench
from clothbenchagent.workspace_scene import requirements,reference_vertices
from clothbenchagent.workspace_objects import case,frame_groups,sampled_metrics
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.native_workspace import freeze_assets,observations
from clothbenchagent.tet_sphere import generate_tet_sphere
from clothbenchagent.cipc_state_port import validate_fixed_volumes


def mixed_plan():
    p=plan();g=p['groups'][0]
    g.update(role='sheet',mode='free_dynamics',fixed_regions=[],geometry=dict(size=[.3,.2],segments=[6,4]))
    g['placement'].update(center=[0,.56,0])
    floor=copy.deepcopy(g);floor.update(role='floor',mode='static',geometry=dict(size=[.8,.8],segments=[2,2]))
    floor['placement']['center']=[0,0,0]
    sphere=copy.deepcopy(g);sphere.update(role='sphere',shape='solid_sphere',mode='static',
        geometry=dict(radius=.12,nominal_spacing=.06,subdivisions=4));sphere['placement']['center']=[0,.42,0]
    p.update(groups=[sphere,g,floor],duration=.12,gravity=[0,-9.81,0])
    return p


def vtk(mesh):
    v,t=mesh['vertices'],mesh['tets']
    return '\n'.join(['# vtk DataFile Version 2.0','generic test fixture','ASCII','DATASET UNSTRUCTURED_GRID',
        'POINTS %d double'%len(v)]+[' '.join(map(str,p)) for p in v]+['CELLS %d %d'%(len(t),len(t)*5)]+
        ['4 '+' '.join(map(str,c)) for c in t]+['CELL_TYPES %d'%len(t)]+['10']*len(t))+'\n'


def test_composition_preserves_duration_and_rejects_unsupported_dynamic_volume():
    p=mixed_plan();p.update(duration=4,requested_execution=dict(dt=.02,output_interval=.02))
    r=requirements(p,policy());assert r['steps']==200 and r['duration']==4 and len(r['objects'])==3
    assert r['vertex_count']==35+9+125 and r['tetrahedron_count']==384
    p['groups'][0]['mode']='free_dynamics'
    with pytest.raises(ValueError,match='stationary'):requirements(p,policy())


def test_vtk_freeze_is_typed_and_native_line_layout_is_checked(tmp_path):
    w=bench(tmp_path);w.authority['native']={'limits':{'max_vertices':1000,'max_triangles':1000}}
    mesh=generate_tet_sphere(.1,2);(w.work/'body.vtk').write_text(vtk(mesh));folder=tmp_path/'inputs';folder.mkdir()
    row=freeze_assets(w,['work/body.vtk'],folder)['work/body.vtk']
    assert row['kind']=='fixed_volume' and row['tetrahedra']==48 and row['vertices']==27
    text=vtk(mesh).splitlines();text[5]+=' '+text.pop(6);(w.work/'packed.vtk').write_text('\n'.join(text)+'\n')
    # Legal whitespace-packed VTK is not legal for this native reader.
    assert len(read_mesh(w.work/'packed.vtk','vtk-legacy-ascii-tet4-v1')['vertices'])==27
    with pytest.raises(ValueError,match='one point'):freeze_assets(w,['work/packed.vtk'],folder)


@pytest.mark.parametrize('fault',['missing_fixed','moving','shared_shell_node','missing_material'])
def test_fixed_volume_gate_rejects_unsupported_or_incomplete_state(fault):
    s=dict(node_count=4,nodes=[dict(position=[i,0,0],velocity=[0,0,0]) for i in range(4)],
        tetrahedra=[[0,0,1,2,3]],volume_material=[[0,.1,10,10]],triangles=[],
        constraints=[[i,i,i,0,0] for i in range(4)],constraint_motions=[])
    validate_fixed_volumes(s)
    if fault=='missing_fixed':s['constraints'].pop()
    elif fault=='moving':s['nodes'][0]['velocity'][1]=.01
    elif fault=='shared_shell_node':s['triangles']=[[0,0,1,2]]
    else:s['volume_material']=[]
    with pytest.raises(ValueError):validate_fixed_volumes(s)


def test_native_asset_object_aliases_must_be_bijective_before_a_job(tmp_path):
    w=bench(tmp_path);w.authority['native']={ 'dummy':True }
    for binding in ({'a':'work/a.obj','b':'work/a.obj'},{'a':'work/missing.obj'},{}):
        with pytest.raises(ValueError,match='bind each'):w.start_job(['python3','driver.py'],1,native_assets=['work/a.obj'],objects=binding)
    assert not w.jobs()


# External regression driver ONLY: this code is not exposed in native_sources.
DRIVER='''from native_client import Client
with Client() as c:
    v=lambda *a:c.vector('JGSL.Vector3d',*a)
    s=c.create('Drivers.FEMDiscreteShellBase','double',3)
    s.dt=.01;s.gravity=v(0,-9.81,0);s.withCollision=True;s.mu=.1
    for name in ('sphere','floor','sheet'):
        if name=='sphere':r=s.add_object_3D(c.asset('work/sphere.vtk'),v(0,0,0),v(0,0,0),v(0,1,0),0,v(1,1,1))
        else:r=s.add_shell_3D(c.asset('work/'+name+'.obj'),v(0,0,0),v(0,0,0),v(0,1,0),0)
        if name!='sheet':s.set_DBC_with_range(v(0,0,0),v(1,1,1),v(0,0,0),v(0,0,0),v(0,1,0),0,r)
    s.initialize(500,20000,.25,.001,0)
    s.initialize_added_objects(v(0,0,0),1000,100000,.3)
    s.initialize_OIPC(.001,0)
    s.kappa_s=c.vector('JGSL.Vector2d',1000,0)
    s.s=c.vector('JGSL.Vector2d',1.05,0)
    for _ in range(12):s.advance_one_time_step(.01)
    print(c.status())
'''


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in native process, no model')
def test_real_mixed_native_contact_identity_and_negative_checks(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.native_target_observation import evaluate
    native=dict(NATIVE,build='/home/gts/ClothBenchAgent/output/cipc_fixed_volume_port_20261116_r01/build',
        limits=dict(max_steps=20,max_vertices=1000,max_triangles=1000))
    w=create(tmp_path/'mixed','OWNER generic contact regression; not autonomous.',native=native)
    req=requirements(mixed_plan(),policy());objects={}
    for obj in req['objects']:
        stem=obj['object_id'].split('_')[0];path='work/'+stem+('.vtk' if stem=='sphere' else '.obj');objects[obj['object_id']]=path
        if stem=='sphere':
            m=generate_tet_sphere(.12,4);m['vertices']=[[x,y+.42,z] for x,y,z in m['vertices']];data=vtk(m)
        else:
            points=reference_vertices(obj);tri=faces(*obj['geometry']['segments'])
            data='\n'.join(['v '+' '.join(map(str,p)) for p in points]+['f '+' '.join(str(i+1) for i in t) for t in tri])+'\n'
        (w.root/path).write_text(data)
    (w.work/'driver.py').write_text(DRIVER)
    job=w.start_job(['/usr/bin/python3','driver.py'],120,native_assets=list(objects.values()),objects=objects)['job']
    deadline=time.monotonic()+150
    while time.monotonic()<deadline:
        outcome=w.poll(job,0,1)
        if outcome['status']!='RUNNING':break
    assert outcome['result']['status']=='COMPLETE',outcome
    rows=list(observations(w,job));assert len(rows)==13
    first,raw=rows[0];spec=load(w.owner/'jobs'/job/'spec.json')
    req['fixed_volume_material']=dict(density=1000,youngs_modulus=100000,poisson_ratio=.3)
    req['native_parameters']['kappa_s']=[1000.,0.]
    checked=case(req,spec,first,raw)
    n=w.owner/'jobs'/job/'native';identity=load(n/'native_result.json')['identity']
    result=evaluate(checked,n,identity,tmp_path/'checked')
    assert result['status']=='TARGET_BINDING_VERIFIED',result
    assert result['states']==13 and result['maximum_fixed_drift_m']==0
    assert max(len(r['snapshot']['step'].get('stencils',[])) for _,r in rows)>0
    assert len(frame_groups(rows[-1][0]))==3
    assert sampled_metrics(rows[-1][0],first,req['objects'])['sampled_clearances']
    # Same fixed-volume problem, original and extended builds, witness off/on.
    # This deliberately uses an EXTERNAL regression script, not Agent evidence.
    direct=DRIVER.replace('from native_client import Client','''import JGSL, Drivers, json, os
class Direct:
    def __enter__(self):
        JGSL.Set_Parameter('CBA.observe',True)
        JGSL.Set_Parameter('CBA.observe_fixed_volumes',os.environ.get('WITNESS')=='1')
        JGSL.FEM.DiscreteShell.CBA_Reset_Observation()
        return self
    def __exit__(self,*a):pass
    def vector(self,kind,*a):return getattr(JGSL,kind.split('.')[-1])(*a)
    def create(self,kind,*a):return Drivers.FEMDiscreteShellBase(*a)
    def asset(self,path):return path.split('/',1)[1]
    def status(self):return {}
Client=Direct
records=[]''').replace('for _ in range(12):s.advance_one_time_step(.01)', '''for _ in range(12):
        s.advance_one_time_step(.01)
        snap=JGSL.FEM.DiscreteShell.CBA_Runtime_Snapshot(s.X,s.nodeAttr,s.DBC,s.DBCMotion,s.Elem,s.tet,s.elasticity,s.tetElasticity,s.bodyForce)
        records.append(snap)
    trace=JGSL.FEM.DiscreteShell.CBA_Input_Trace()
    assert bool(trace['input_json']) == (os.environ.get('WITNESS')=='1')
    with open('comparison.json','w') as f:json.dump(records,f)''')
    import subprocess
    from pathlib import Path
    references=[]
    for build,witness in ((NATIVE['build'],'0'),(native['build'],'0'),(native['build'],'1')):
        script=w.work/'direct_comparison.py';script.write_text(direct)
        env=dict(os.environ,PYTHONPATH=build+':'+native['repository']+'/Python',WITNESS=witness,
            OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',CIPC_OUTPUT_FOLDER=str(tmp_path/('direct_'+str(len(references)))))
        with (tmp_path/('comparison_'+str(len(references))+'.log')).open('wb') as log:
            subprocess.run([native['python'],'-B',str(script)],cwd=str(w.work),env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=60)
        references.append(json.loads((w.work/'comparison.json').read_text()))
    assert references[0]==references[1]==references[2], 'observation extension changed native trajectory or diagnostics'
    for fault in ('shape','binding','constraint','material','duration'):
        changed=copy.deepcopy(req);sp=copy.deepcopy(spec)
        if fault=='shape':changed['objects'][0]['geometry']['size'][0]+=.1
        elif fault=='binding':sp['objects']={k:'wrong' for k in objects}
        elif fault=='constraint':next(o for o in changed['objects'] if o['object_id']=='sheet_0')['mode']='static'
        elif fault=='material':changed['fixed_volume_material']['density']*=2
        else:changed['steps']=13
        if fault in ('shape','binding','material'):
            with pytest.raises(ValueError):case(changed,sp,first,raw)
        else:
            bad=case(changed,sp,first,raw);r=evaluate(bad,n,identity,tmp_path/fault)
            assert r['status']=='BINDING_REJECTED'
