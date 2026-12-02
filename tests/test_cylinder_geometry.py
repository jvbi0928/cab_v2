"""Geometry/checker fixtures, not autonomous target assets."""
import copy
import math
import os
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_scene import raw_reading,policy,faces
from tests.test_workspace_objects import mixed_plan
from clothbenchagent.cylinder_geometry import audit,signed_distance
from clothbenchagent.workspace_scene import normalize_reading,requirements,reference_vertices


def fixture(axis='z',n=24):
    g=dict(radius=.12,length=.36,axis=axis,segments=None,center=[.13,.42,-.07])
    k='xyz'.index(axis);u=(k+1)%3;v=(k+2)%3;points=[];tri=[]
    for s in (-1,1):
        for i in range(n):
            p=list(g['center']);p[k]+=s*g['length']/2;p[u]+=.12*math.cos(2*math.pi*i/n);p[v]+=.12*math.sin(2*math.pi*i/n);points.append(p)
    for i in range(n):
        j=(i+1)%n;tri.extend([[i,j,n+j],[i,n+j,n+i]])
    for i in range(1,n-1):tri.extend([[0,i+1,i],[n,n+i,n+i+1]])
    return g,dict(vertices=points,faces=tri,tets=[])


@pytest.mark.parametrize('axis',['x','y','z'])
def test_cylinder_shape_is_independent_of_axis_and_vertex_order(axis):
    g,m=fixture(axis);s=audit(m,g);assert s['segments']==24 and s['boundary_edges']==0
    n=len(m['vertices']);m['vertices'].reverse();m['faces']=[[n-1-i for i in t] for t in m['faces']]
    assert audit(m,g)['polygonal_volume_m3']==pytest.approx(s['polygonal_volume_m3'])
    assert signed_distance(g['center'],g)==pytest.approx(-.12)


@pytest.mark.parametrize('fault',['radius','axis','length','center','segments','open','inverted','extra_vertex'])
def test_cylinder_rejects_wrong_geometry_and_topology(fault):
    g,m=fixture()
    if fault=='radius':g['radius']*=1.1
    elif fault=='axis':g['axis']='x'
    elif fault=='length':g['length']+=.1
    elif fault=='center':g['center'][0]+=.02
    elif fault=='segments':g['segments']=32
    elif fault=='open':m['faces'].pop()
    elif fault=='inverted':m['faces']=[f[::-1] for f in m['faces']]
    else:m['vertices'].append([0,0,0])
    with pytest.raises(ValueError):audit(m,g)


def test_cylinder_nl_scope_preserves_absent_resolution_and_legacy_rejection():
    from clothbenchagent import text_scene_plan
    r=raw_reading();c=copy.deepcopy(r['groups'][0]);c.update(label='body',shape='cylinder',mode='static',fixed_regions=[],
        geometry=dict(radius=.12,length=.36,axis='z',segments=None))
    r['groups'].append(c);text=dict(original_text='All synthetic fixture requirements.')
    p,_=normalize_reading(text,r,policy());req=requirements(p,policy())
    assert req['steps']==15 and req['vertex_count'] is None
    assert next(o for o in req['objects'] if o['shape']=='cylinder')['geometry']['segments'] is None
    with pytest.raises(ValueError,match='workspace'):text_scene_plan.normalize(text,r)
    with pytest.raises(ValueError,match='legacy'):text_scene_plan.compile_plan(text,p,policy())
    c['mode']='free_dynamics'
    with pytest.raises(ValueError,match='fixed cylinder'):normalize_reading(text,r,policy())


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in native geometry fixture; no model')
def test_real_fixed_cylinder_contact_and_independent_binding(tmp_path):
    from tests.test_native_workspace import NATIVE
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.native_workspace import observations
    from clothbenchagent.workspace_objects import case
    from clothbenchagent.native_target_observation import evaluate
    p=mixed_plan();c=p['groups'][0];g,m=fixture('z')
    c.update(role='cylinder',shape='cylinder',geometry={k:g[k] for k in ('radius','length','axis','segments')})
    c['placement']['center']=g['center'];p['groups'][1]['placement']['center']=[.13,.56,-.07]
    req=requirements(p,policy());w=create(tmp_path/'native','External cylinder interface fixture only.',native=dict(NATIVE,limits=dict(max_steps=20)))
    objects={}
    for o in req['objects']:
        name=o['object_id'].rsplit('_',1)[0];path='work/'+name+'.obj';objects[o['object_id']]=path
        mesh=m if name=='cylinder' else dict(vertices=reference_vertices(o),faces=faces(*o['geometry']['segments']))
        (w.root/path).write_text('\n'.join(['v '+' '.join(map(str,v)) for v in mesh['vertices']]+['f '+' '.join(str(i+1) for i in f) for f in mesh['faces']])+'\n')
    driver='''from native_client import Client
with Client() as c:
    v=lambda *x:c.vector('JGSL.Vector3d',*x)
    s=c.create('Drivers.FEMDiscreteShellBase','double',3)
    s.dt=.01;s.gravity=v(0,-9.81,0);s.withCollision=True;s.mu=.1
    for name in ('sheet','cylinder','floor'):
        r=s.add_shell_3D(c.asset('work/'+name+'.obj'),v(0,0,0),v(0,0,0),v(0,1,0),0)
        if name!='sheet':s.set_DBC_with_range(v(0,0,0),v(1,1,1),v(0,0,0),v(0,0,0),v(0,1,0),0,r)
    s.initialize(500,20000,.25,.001,0)
    s.initialize_OIPC(.001,0);s.kappa_s=c.vector('JGSL.Vector2d',1000,0)
    s.s=c.vector('JGSL.Vector2d',1.05,0)
    for _ in range(12):s.advance_one_time_step(.01)
'''
    (w.work/'driver.py').write_text(driver)
    job=w.start_job(['/usr/bin/python3','driver.py'],120,native_assets=list(objects.values()),objects=objects)['job']
    deadline=time.monotonic()+140
    while time.monotonic()<deadline:
        row=w.poll(job,0,1)
        if row['status']!='RUNNING':break
    assert row['result']['status']=='COMPLETE',row
    rows=list(observations(w,job));spec=load(w.owner/'jobs'/job/'spec.json')
    req['native_parameters']['kappa_s']=[1000.,0.]
    checked=case(req,spec,*rows[0]);native=w.owner/'jobs'/job/'native'
    result=evaluate(checked,native,load(native/'native_result.json')['identity'],tmp_path/'checks')
    assert result['status']=='TARGET_BINDING_VERIFIED' and result['states']==13,result
    assert max(len(raw['snapshot']['step'].get('stencils',[])) for _,raw in rows)>0
    bad=copy.deepcopy(req);next(o for o in bad['objects'] if o['shape']=='cylinder')['geometry']['length']*=2
    with pytest.raises(ValueError):case(bad,spec,*rows[0])
