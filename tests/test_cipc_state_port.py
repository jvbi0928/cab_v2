"""Synthetic arithmetic/consumer tests; real native runs are separate artifacts."""
import copy
import pytest
from clothbenchagent.cipc_state_port import validate_input,material_quantities,fresh_digest,identity
from clothbenchagent.contracts.scalar_samples import scalar_bounds
from clothbenchagent.scene_verifier.predicates import evaluate_predicate

def input_fixture():
    e,nu,t,rho=1000.,.25,.01,100.
    xyz=[[0.,0.,0.],[1.,0.,0.],[0.,1.,0.]];mass=rho*t/6
    return dict(schema='cipc-fresh-shell-input-v1',positions=[[i,p] for i,p in enumerate(xyz)],
        nodes=[[i,p,[0.,0.,0.],mass] for i,p in enumerate(xyz)],triangles=[[0,[0,1,2]]],constraints=[],
        rest_metric=[[0,[1.,0.,0.,1.]]],material=[[0,.5*t,e*nu/(1-nu*nu),e/(2*(1+nu))]],
        mass_matrix=[[i,i,mass] for i in range(9)],mass_shape=[9,9],force=[0.,-9.81*mass,0.]*3,
        edge_to_triangle=[[0,1,0],[1,2,0],[2,0,0]],edges=[],edge_info=[],component_ranges=[0,3],mu_components=[],
        hinge_stiffness=e*t**3/(24*(1-nu*nu)),parameters=dict(offset=0.,bending=10.,fiber=[0.]*4,fiber_limit=[0.]*3,
        s=[1.06,0.],s_hat=[1.,1.],kappa_s=[1000.,0.],h=.02,tolerance=.001,collision=True,dhat2=1e-6,
        kappa=[10000.,0.,0.],mu=.1,epsv2=1e-6,friction_iterations=1,static_solve=False,terminate=False))

def snapshot():
    return dict(integration_input=input_fixture(),integration_trace=dict(process_integrator_calls=0,input_json=''),
        step=dict(sequence=0,available=False),constraint_motions=[])

def test_constitutive_inverse_is_plane_stress_and_keeps_actual_units():
    q=material_quantities(input_fixture(),dict(range=[0,0,3,1]))
    for name,expected in [('youngs_modulus',1000),('poisson_ratio',.25),('thickness',.01),('density',100),('bending_multiplier',10),('strain_limit',1.06)]:
        low,high=scalar_bounds(q['material.'+name]);assert low==pytest.approx(expected) and high==pytest.approx(expected)

@pytest.mark.parametrize('field',['velocity','rest','modulus','hinge','force','boundary','offset','friction','strain'])
def test_complete_digest_changes_without_changing_rendered_positions(field):
    a=snapshot();b=copy.deepcopy(a);r=b['integration_input']
    if field=='velocity':r['nodes'][0][2][0]=.1
    if field=='rest':r['rest_metric'][0][1][0]=1.01
    if field=='modulus':r['material'][0][2]*=2
    if field=='hinge':r['hinge_stiffness']*=2
    if field=='force':r['force'][0]=.001
    if field=='boundary':r['constraints']=[[0,[0.,0.,0.,0.]]]
    if field=='offset':r['parameters']['offset']=.0001
    if field=='friction':r['parameters']['mu']=.2
    if field=='strain':r['parameters']['s'][0]=1.1
    assert a['integration_input']['positions']==r['positions']
    assert fresh_digest(a,identity())!=fresh_digest(b,identity())

@pytest.mark.parametrize('fault',['cache','motion','matrix','missing','nonfinite'])
def test_partial_stale_or_invalid_state_never_gets_complete_proof(fault):
    r=snapshot()
    if fault=='cache':r['integration_trace']['process_integrator_calls']=1
    if fault=='motion':r['constraint_motions']=[[0,1,0,0,0,1]]
    if fault=='matrix':r['integration_input']['mass_matrix'][0][2]*=2
    if fault=='missing':r['integration_input'].pop('rest_metric')
    if fault=='nonfinite':r['integration_input']['force'][0]=float('nan')
    with pytest.raises(ValueError):fresh_digest(r,identity())

def test_one_bad_sample_is_not_hidden_by_an_average():
    check=dict(check_id='density',predicate_id='physics.parameter_range',predicate_version='1.0',subjects=['cloth'],
        parameters=dict(parameter='material.density',minimum=99,maximum=101,unit='kg/m3'))
    value=dict(minimum=100,maximum=200,sample_count=100000,complete=True)
    row=dict(kind='effective_parameter',subjects=['c'],time=0,unit='kg/m3',metric='material.density',basis='runtime_effective',value=value)
    assert evaluate_predicate(check,[row],{'cloth':{'object_ids':['c']}},{},dict(start=0,end=0,time_tolerance=0,max_sample_gap=1))[0]=='FAIL'
    row['value']['maximum']=100
    assert evaluate_predicate(check,[row],{'cloth':{'object_ids':['c']}},{},dict(start=0,end=0,time_tolerance=0,max_sample_gap=1))[0]=='PASS'

@pytest.mark.parametrize('value',[dict(minimum=1,maximum=2,sample_count=0,complete=True),
    dict(minimum=2,maximum=1,sample_count=1,complete=True),dict(minimum=1,maximum=1,sample_count=1,complete=False)])
def test_incomplete_extrema_are_not_scalar_evidence(value):
    with pytest.raises(ValueError):scalar_bounds(value)

def binding_fixture():
    raw=input_fixture()
    snap=dict(node_count=3,node_attribute_count=3,nodes=[dict(id=i,position=p,velocity=[0.,0.,0.],mass=raw['nodes'][i][3],
        body_force=raw['force'][i*3:i*3+3]) for i,p in raw['positions']],triangles=[[i]+tri for i,tri in raw['triangles']],
        tetrahedra=[],shell_material=copy.deepcopy(raw['material']),volume_material=[],constraints=[],step=dict(available=False,sequence=0))
    return raw,snap

@pytest.mark.parametrize('field',['position','velocity','mass','force','material','topology','constraint','volume'])
def test_complete_input_cannot_be_detached_from_actual_snapshot(field):
    from clothbenchagent.cipc_state_port import validate_binding
    raw,snap=binding_fixture();validate_binding(raw,snap)
    if field=='position':snap['nodes'][0]['position']=[9.,0.,0.]
    if field=='velocity':snap['nodes'][0]['velocity']=[9.,0.,0.]
    if field=='mass':snap['nodes'][0]['mass']=10.
    if field=='force':snap['nodes'][0]['body_force']=[9.,0.,0.]
    if field=='material':snap['shell_material'][0][2]=123.
    if field=='topology':snap['triangles'][0][1:]=[0,2,1]
    if field=='constraint':snap['constraints']=[[0,0,0.,0.,0.]]
    if field=='volume':snap['tetrahedra']=[[0,0,1,2,3]]
    with pytest.raises(ValueError):validate_binding(raw,snap)

def test_bridge_cli_accepts_explicit_state_port_and_rejects_dispatch_conflict(monkeypatch,tmpdir):
    import sys
    from clothbenchagent import cipc_shell_driver as bridge
    called=[]
    monkeypatch.setattr(bridge,'load',lambda path:{})
    monkeypatch.setattr(bridge,'run',lambda *args,**kw:called.append(kw))
    monkeypatch.setattr(bridge.resource,'setrlimit',lambda *args:None)
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):monkeypatch.setenv(key,'1')
    monkeypatch.setenv('CBA_OUTPUT_DIR',str(tmpdir));monkeypatch.setenv('CBA_STAGE','loaded')
    monkeypatch.delenv('CBA_EFFECTIVE_PORT',raising=False)
    argv=['bridge','--config','unused','--repository','unused','--build-directory','unused','--effective-port','cipc-ie-fresh-shell-state-v1']
    monkeypatch.setattr(sys,'argv',argv);bridge.main()
    assert called[-1]['effective_port']=='cipc-ie-fresh-shell-state-v1'
    monkeypatch.setenv('CBA_EFFECTIVE_PORT','cipc-ie-fresh-shell-state-v1')
    monkeypatch.setattr(sys,'argv',argv[:-2]);bridge.main()
    assert called[-1]['effective_port']=='cipc-ie-fresh-shell-state-v1'
    monkeypatch.setattr(sys,'argv',argv[:-1]+['cipc-ie-gravity-only-v1'])
    with pytest.raises(ValueError):bridge.main()
