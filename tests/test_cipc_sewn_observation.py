"""Synthetic array integrity controls, not native dynamics or garment success."""
import copy
import pytest
from clothbenchagent.cipc_sewn_observation import StreamInspector,FORMAT
from tests.test_cipc_mixed_observation import case as mixed_case

INIT=dict(op='initialize',arguments={})


def command(phase,index,dt=.04):
    return dict(op='advance',arguments=dict(stage=phase,stage_step=index,dt=dt))


def fixture():
    _,_,e=mixed_case();r=e['after']
    uv=[[0.,0.],[1.,0.],[0.,1.]]*2
    cloth=[[u,v,0. if i<3 else .2] for i,(u,v) in enumerate(uv)]
    body=[[4.,0.,0.],[5.,0.,0.],[4.,1.,0.]]
    points=cloth+body;reference=[[u,v,0.] for u,v in uv]+body
    faces=[[0,1,2],[3,4,5],[6,7,8]]
    r.update(positions=[[i,p] for i,p in enumerate(points)],nodes=[[i,p,[0.,0.,0.],.1] for i,p in enumerate(reference)],
        triangles=[[i,f] for i,f in enumerate(faces)],constraints=[[i,[float(i+6)]+p] for i,p in enumerate(body)],
        shell_rest=[[i,[1.,0.,0.,1.]] for i in range(3)],shell_material=[[i,.05,0.,60.] for i in range(3)],
        mass_matrix=[[i,i,.1] for i in range(27)],mass_shape=[27,27],body_force=[0.,-1.,0.]*9,
        component_ranges=[6,9],stitches=[[0,3,4]],stitch_ratio=[0.])
    r['driver_fields']['dt']=.04
    e.update(schema_version=FORMAT,components=[dict(object_id='shirt',vertex_range=[0,6],triangle_range=[0,2]),
        dict(object_id='human',vertex_range=[6,9],triangle_range=[2,3])])
    task=dict(assets={'paper':dict(format='cipc-unwelded-paper-obj-v1'),'body':dict(format='obj-tri-v1')},
        objects=[dict(id='shirt',asset='paper',role='paper_garment'),dict(id='human',asset='body',role='prescribed_surface')])
    meshes=dict(shirt=dict(vertices=copy.deepcopy(cloth),uv=uv,faces=faces[:2],stitches=[([0,3,4],0.)]),
        human=dict(vertices=copy.deepcopy(body),faces=[[0,1,2]],uv=[],stitches=[]))
    poses=[copy.deepcopy(meshes['human']) for _ in range(2)]
    for p in poses[1]['vertices']:p[1]+=.001
    material=dict(density=6.,youngs_modulus=120.,poisson_ratio=0.,thickness=.1,bending_multiplier=1.,strain_limit=1.)
    native=dict(mu=0.,offset=0.,dhat2=.0001,kappa_s=[0.,0.])
    return task,meshes,material,native,[0.,-10.,0.],poses,e


def step(previous,cmd,poses):
    out=copy.deepcopy(previous);out['before']=copy.deepcopy(previous['after'])
    args=cmd['arguments'];out['before']['driver_fields']['dt']=args['dt']
    if args['stage']=='motion':
        targets=poses[args['stage_step']-1]['vertices']
        out['before']['constraints']=[[i,[float(i+6)]+p] for i,p in enumerate(targets)]
    out['after']=copy.deepcopy(out['before']);r=out['after'];r['driver_fields']['t']+=args['dt'];r['driver_fields']['PNIterCount']+=2
    out['counter_text']+='2 0\n'
    for i in range(6):r['positions'][i][1][1]-=.001
    if args['stage']=='motion':
        for i,p in enumerate(targets):r['positions'][i+6][1]=list(p)
    for i in range(9):
        r['nodes'][i][2]=[(x-y)/args['dt'] for x,y in zip(r['positions'][i][1],out['before']['positions'][i][1])]
    return out


def test_paper_reference_seams_body_motion_and_actual_clock_checked():
    *args,e=fixture();s=StreamInspector(*args);s.consume(e,0,INIT)
    commands=[command('initialization',1),command('static',1),command('motion',1),command('motion',2)]
    for i,cmd in enumerate(commands,1):e=step(e,cmd,args[-1]);state=s.consume(e,i,cmd)
    assert state['time']==pytest.approx(.16) and state['phase']=='motion' and state['phase_step']==2
    assert state['completed_solve_loops']==4 and state['native_iterations']==8
    assert not state['consumed_input_witness'] and state['native_contact_pairs'] is None


@pytest.mark.parametrize('mutate',[
    lambda e:e['after']['stitch_ratio'].__setitem__(0,.5),
    lambda e:e['after']['stitches'][0].__setitem__(2,5),
    lambda e:e['after']['shell_rest'][0][1].__setitem__(0,2.),
    lambda e:e['after']['nodes'][1].__setitem__(3,.2),
    lambda e:e['after']['positions'][0][1].__setitem__(0,.1),
    lambda e:e['after']['constraints'][0][1].__setitem__(0,0.),
    lambda e:e['after']['driver_fields'].update(withCollision=False),
    lambda e:e['after']['driver_fields'].update(zeroVel=True),
    lambda e:e['after']['driver_fields'].update(k_stitch=0),
    lambda e:e['after'].update(component_ranges=[0,6,9]),
    lambda e:e.update(counter_text='2 0\n'),
    lambda e:e['components'][1].update(object_id='shirt')])
def test_invalid_initial_mapping_is_never_accepted(mutate):
    *args,e=fixture();mutate(e)
    with pytest.raises(ValueError):StreamInspector(*args).consume(e,0,INIT)


@pytest.mark.parametrize('mutate',[
    lambda e:e.update(before=None),
    lambda e:e['before']['positions'][0][1].__setitem__(0,1.),
    lambda e:e['after']['nodes'][0][2].__setitem__(1,0.),
    lambda e:e['after']['driver_fields'].update(dt=.01),
    lambda e:e['after']['driver_fields'].update(t=0.),
    lambda e:e['after']['driver_fields'].update(k_stitch=100.),
    lambda e:e.update(counter_text=''),
    lambda e:e['before']['body_force'].__setitem__(1,1.),
    lambda e:e['after']['shell_material'][0].__setitem__(3,120.)])
def test_teleport_reset_force_or_lost_step_cannot_pass(mutate):
    *args,e=fixture();s=StreamInspector(*args);s.consume(e,0,INIT)
    cmd=command('initialization',1);e=step(e,cmd,args[-1]);mutate(e)
    with pytest.raises((ValueError,TypeError)):s.consume(e,1,cmd)


def test_initialization_reset_is_disclosed_but_forbidden_in_static_motion():
    *args,e=fixture();s=StreamInspector(*args);s.consume(e,0,INIT)
    cmd=command('initialization',1);e=step(e,cmd,args[-1]);s.consume(e,1,cmd)
    cmd=command('initialization',2);e=step(e,cmd,args[-1])
    for r in e['before']['nodes']:r[2]=[0.,0.,0.]
    s.consume(e,2,cmd)
    assert s.initialization_controls==[dict(sequence=2,operation='velocity_reset_observed_before_call')]
    cmd=command('static',1);e=step(e,cmd,args[-1])
    for r in e['before']['nodes']:r[2]=[0.,0.,0.]
    with pytest.raises(ValueError,match='continuity'):s.consume(e,3,cmd)


def test_skip_static_or_skip_pose_is_rejected():
    *args,e=fixture();s=StreamInspector(*args);s.consume(e,0,INIT)
    cmd=command('initialization',1);e=step(e,cmd,args[-1]);s.consume(e,1,cmd)
    cmd=command('motion',1)
    with pytest.raises(ValueError,match='skipped'):s.consume(step(e,cmd,args[-1]),2,cmd)
    cmd=command('static',1);e=step(e,cmd,args[-1]);s.consume(e,2,cmd)
    cmd=command('motion',2)
    with pytest.raises(ValueError,match='phase step'):s.consume(step(e,cmd,args[-1]),3,cmd)


@pytest.mark.parametrize('name',['PNTol','epsv2','fricIterAmt','strain_threshold','strain_limit','k_stitch','dt'])
def test_submitted_native_controls_are_not_only_compared_to_the_first_echo(name):
    *args,e=fixture();d=e['after']['driver_fields']
    args[0]['configuration']=dict(nominal_time_step_s=d['dt'],solver=dict(newton_residual_tolerance=d['PNTol']),
        contact=dict(friction_velocity_epsilon_squared_m2_per_s2=d['epsv2'],friction_iterations=d['fricIterAmt']),
        shell_material=dict(strain_limiting=dict(threshold=copy.deepcopy(d['strain_threshold']),limit=copy.deepcopy(d['strain_limit']))),
        sewing=dict(loaded_state_stiffness_n_per_m=d['k_stitch']))
    if isinstance(d[name],list):d[name][0]+=.1
    else:d[name]+=1
    with pytest.raises(ValueError,match='differs'):StreamInspector(*args).consume(e,0,INIT)


def feedback_fixture():
    *args,e=fixture();d=e['after']['driver_fields'];k=d['k_stitch']
    args[0]['configuration']=dict(configuration_version='cipc-sewn-prescribed-v2',
        nominal_time_step_s=d['dt'],solver=dict(newton_residual_tolerance=d['PNTol']),
        contact=dict(friction_velocity_epsilon_squared_m2_per_s2=d['epsv2'],friction_iterations=d['fricIterAmt']),
        shell_material=dict(strain_limiting=dict(threshold=copy.deepcopy(d['strain_threshold']),limit=copy.deepcopy(d['strain_limit']))),
        sewing=dict(loaded_state_stiffness_n_per_m=k,stiffness_bounds_n_per_m=[k/2,k*4]),
        initialization=dict(min_steps=1,max_steps=20,velocity_reset_steps=0))
    return args,e,k


def test_feedback_bounds_accept_non_linear_controls_without_weakening_continuity():
    args,e,k=feedback_fixture();s=StreamInspector(*args);s.consume(e,0,INIT)
    for i,(stiffness,scale) in enumerate([(k,0.),(k*2,0.),(k*2,.5),(k*2,1.)],1):
        cmd=command('initialization',i);e=step(e,cmd,args[-1])
        for phase in ('before','after'):
            e[phase]['driver_fields']['k_stitch']=stiffness
            e[phase]['body_force']=[0.,-scale,0.]*9
        s.consume(e,i,cmd)
    cmd=command('static',1);e=step(e,cmd,args[-1]);s.consume(e,5,cmd)
    cmd=command('static',2);e=step(e,cmd,args[-1])
    for phase in ('before','after'):e[phase]['driver_fields']['k_stitch']=k*3
    with pytest.raises(ValueError,match='continuity|after initialization'):s.consume(e,6,cmd)


@pytest.mark.parametrize('fault',['bounds','force','reset','teleport'])
def test_feedback_contract_still_rejects_unbound_controls_and_state_edits(fault):
    args,e,k=feedback_fixture();s=StreamInspector(*args);s.consume(e,0,INIT)
    cmd=command('initialization',1);e=step(e,cmd,args[-1]);s.consume(e,1,cmd)
    cmd=command('initialization',2);e=step(e,cmd,args[-1])
    for phase in ('before','after'):
        if fault=='bounds':e[phase]['driver_fields']['k_stitch']=k*5
        if fault=='force':e[phase]['body_force'][0]=1.
    if fault=='reset':
        for r in e['before']['nodes']:r[2]=[0.,0.,0.]
    if fault=='teleport':e['before']['positions'][0][1][0]+=.1
    with pytest.raises(ValueError):s.consume(e,2,cmd)
