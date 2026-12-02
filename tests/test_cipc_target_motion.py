import copy
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.cipc_target_motion import displacement,validate_schedule


def fixture():
    objects=[{'object_id':'cloth','representation':'cloth','mode':'dynamic_constraint','constraint_boxes':[{},{}]}]
    schedule={'schema':'partial-clamp-linear-keyframes-v1','trajectories':[{'object_id':'cloth','region_index':1,
        'steps':[0,10,20,30],'displacements':[[0,0,0],[.1,0,0],[.1,0,0],[0,0,0]]}]}
    return objects,schedule


def test_pull_hold_return_does_not_collapse_equal_endpoints():
    objects,schedule=fixture(); validate_schedule(schedule,objects,30)
    track=schedule['trajectories'][0]
    assert displacement(track,0)==displacement(track,30)==[0,0,0]
    assert displacement(track,5)==[.05,0,0]
    assert displacement(track,15)==[.1,0,0]
    assert displacement(track,25)==[.05,0,0]


@pytest.mark.parametrize('fault',['duplicate','free','rigid','offset','timeline','missing_end','region','nonfinite'])
def test_invalid_motion_fails_before_native(fault):
    objects,schedule=fixture(); track=schedule['trajectories'][0]
    if fault=='duplicate': schedule['trajectories'].append(copy.deepcopy(track))
    if fault=='free': objects[0]['mode']='free_dynamics'
    if fault=='rigid': objects[0]['representation']='rigid_surface'
    if fault=='offset': track['displacements'][0]=[.1,0,0]
    if fault=='timeline': track['steps'][1]=0
    if fault=='missing_end': track['steps'][-1]=29
    if fault=='region': track['region_index']=2
    if fault=='nonfinite': track['displacements'][1][0]=float('nan')
    with pytest.raises(ValueError): validate_schedule(schedule,objects,30)


@pytest.mark.parametrize('fault',[None,'wrong_clamp','wrong_target','stuck_geometry'])
def test_audit_does_not_trust_a_target_file_or_driver_success(fault):
    from tools.gallery_motion_audit import audit_frame
    box={'minimum':[0,0,0],'maximum':[0,1,1],'coordinate_space':'native_normalized_component_bounds'}
    config={'objects':[{'object_id':'cloth','representation':'cloth','mode':'dynamic_constraint','constraint_boxes':[box]}]}
    points=[[0,0,0],[1,0,0],[0,0,1],[1,0,1]]
    rest={'cloth':{'vertices':points}}; components=[{'object_id':'cloth','range':[0,0,4,2]}]
    motion={'trajectories':[{'object_id':'cloth','region_index':0,'steps':[0,10],'displacements':[[0,0,0],[.1,0,0]]}]}
    snapshot={'constraints':[[0,0,.1,0,0],[1,2,.1,0,1]],'nodes':[{'position':list(p)} for p in points]}
    snapshot['nodes'][0]['position'][0]=snapshot['nodes'][2]['position'][0]=.1
    if fault=='wrong_clamp': snapshot['constraints'][1][1]=3
    if fault=='wrong_target': snapshot['constraints'][0][2]=.2
    if fault=='stuck_geometry': snapshot['nodes'][0]['position'][0]=0
    valid,findings=audit_frame(config,{'clamp_motion':motion},rest,snapshot,components,10)
    assert valid==(fault is None)
    assert findings


@pytest.mark.parametrize('fault',[None,'mutate_free_vertex','drop_constraint','wrong_target'])
def test_native_loader_hook_audits_what_the_api_actually_mutated(tmp_path,fault):
    from types import SimpleNamespace
    from clothbenchagent.cipc_target_motion import PartialClampTargets
    # Two components in one global node array; both DBCs must be addressed.
    state={'nodes':[{'position':[float(i),0.,0.]} for i in range(5)],
        'triangles':[[0,0,1,2],[1,2,3,4]],'constraints':[[0,0,0.,0.,0.],[1,4,4.,0.,0.]],
        'constraint_motions':[[0,1,0,0,0,0],[1,2,0,0,0,0]]}
    runner=PartialClampTargets.__new__(PartialClampTargets)
    runner.initial=copy.deepcopy(state); runner.output=tmp_path
    runner.tracks={0:{'steps':[0,2],'displacements':[[0,0,0],[0,.2,0]]}}
    runner.sim=SimpleNamespace(DBC=object()); runner.vec=lambda v:v
    runner.snapshot=lambda:copy.deepcopy(state)
    def load(path,offset,translate,dbc):
        assert offset==0 and translate==[0,0,0] and dbc is runner.sim.DBC
        from pathlib import Path
        points=[[float(x) for x in l.split()[1:]] for l in Path(path).read_text().splitlines() if l.startswith('v ')]
        for row in state['constraints']: row[2:]=points[int(row[1])]
        if fault=='mutate_free_vertex': state['nodes'][2]['position'][1]=.2
        if fault=='drop_constraint': state['constraints'].pop()
        if fault=='wrong_target': state['constraints'][0][2]+=.1
    runner.fem=SimpleNamespace(Load_Dirichlet=load)
    if fault:
        with pytest.raises(ValueError): runner.apply(1)
        assert not (tmp_path/'events.jsonl').exists()
    else:
        runner.apply(1)
        assert state['constraints']==[[0,0,0.,.1,0.],[1,4,4.,0.,0.]]
        assert state['nodes']==runner.initial['nodes']


@pytest.mark.parametrize('residual,expected',[(.00009,True),(.0002,False),(.01,False)])
def test_native_progress_profile_is_bounded_not_an_unconditional_motion_pass(residual,expected):
    from tools.gallery_motion_audit import audit_frame
    box={'minimum':[0,0,0],'maximum':[0,1,1],'coordinate_space':'native_normalized_component_bounds'}
    config={'objects':[{'object_id':'cloth','representation':'cloth','mode':'dynamic_constraint','constraint_boxes':[box]}]}
    points=[[0,0,0],[1,0,0],[0,0,1],[1,0,1]]
    rest={'cloth':{'vertices':points}}; components=[{'object_id':'cloth','range':[0,0,4,2]}]
    spec={'clamp_motion':{'trajectories':[{'object_id':'cloth','region_index':0,'steps':[0,10],
        'displacements':[[0,0,0],[.1,0,0]]}]},'clamp_acceptance':{'profile':'cipc-moving-dbc-l2-v1',
        'relative_position_residual':.01,'target_tolerance_m':1e-6,'absolute_l2_floor_m':1e-6,'absolute_vertex_cap_m':.001}}
    previous={'nodes':[{'position':list(p)} for p in points]}
    current={'constraints':[[0,0,.01,0,0],[1,2,.01,0,1]],'nodes':copy.deepcopy(previous['nodes'])}
    for i in (0,2): current['nodes'][i]['position'][0]=.01-residual
    valid,findings=audit_frame(config,spec,rest,current,components,1,previous_snapshot=previous)
    assert valid==expected
    assert findings[-1]['allowed_position_residual_l2_m']<.00015
    with pytest.raises(ValueError,match='preceding'): audit_frame(config,spec,rest,current,components,1)
