"""Synthetic phase-policy tests, not physical garment acceptance evidence."""
import copy
from types import SimpleNamespace
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.sewn_stage_checks import PhaseChecks,measurements
from clothbenchagent.cipc_sewn_target import validate_schedule,Inspector,lineage
from clothbenchagent.workspace_garments import policy_values,CONTINUOUS_POLICY


def fixture():
    req=dict(schema_version='workspace-garment-requirements-v2',checking_policy_version=CONTINUOUS_POLICY,
        initial_velocity=[0,0,0],items=[dict(id='top')],motion_frames=4,dt=.04,static_seconds=.2,
        gravity=[0,-9.81,0],seam_quality='dynamic-3mm-v1')
    req['checking_policy']=policy_values(req)
    p=dict(req['checking_policy'],motion_assets=['p%d'%i for i in range(4)])
    cfg=dict(configuration_version='cipc-sewn-prescribed-v1',nominal_time_step_s=.04,
        initialization=dict(min_steps=2,max_steps=40),static=dict(min_steps=5,max_steps=255),
        motion=dict(pose_assets=p['motion_assets']))
    stages=[dict(id='initialization',dt=.01,min_steps=2,max_steps=40,completion='verified_condition'),
        dict(id='static',dt=.04,min_steps=5,max_steps=255,completion='verified_condition'),
        dict(id='motion',dt=.04,min_steps=4,max_steps=4,completion='count')]
    objects=[dict(id='cloth',asset='paper',role='paper_garment'),dict(id='body',asset='body',role='prescribed_surface')]
    value=dict(task=dict(configuration=cfg,objects=objects),schedule=dict(schema_version='bounded-adapter-schedule-v1',stages=stages))
    return req,p,value


def metrics(**kw):
    m=dict(seam_max_m=.001,maximum_stretch=1.,minimum_stretch=1.,cloth_max_speed_m_s=.01,
        displacement_max_m=.0004,body_max_coordinate_error_m=0.,body_max_euclidean_error_m=0.,
        body_error_squared_m2=0.,requested_body_displacement_squared_m2=0.)
    m.update(kw);return m


def add(check,phase,step,geometry=True,full=True,**kw):
    state=dict(sequence=check.count,phase=phase,phase_step=step)
    result=dict(status='MEASURED',geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=0)) if geometry else None
    check.consume(state,metrics(**kw),result,full)


def initialize(check):
    add(check,'initialization',0,seam_max_m=.1)
    add(check,'initialization',1,seam_max_m=.05,full=False)
    assert not check.stage_ready('initialization',1)
    add(check,'initialization',2)
    assert check.stage_ready('initialization',2)


def test_single_five_interval_window_then_actual_motion_and_followup():
    req,p,v=fixture();validate_schedule(req,v);check=PhaseChecks(p,4);initialize(check)
    for i in range(1,6):
        add(check,'static',i)
        assert check.stage_ready('static',i)==(i==5)
    assert check.window.summary()['accepted_window']==[1,5]
    add(check,'motion',1)
    assert not check.short_ready(1)
    add(check,'motion',2,requested_body_displacement_squared_m2=.01)
    assert not check.short_ready(1)
    add(check,'motion',3,requested_body_displacement_squared_m2=.01)
    assert check.short_ready(1)
    assert check.summary(check.count)['status']=='TARGET_BINDING_VERIFIED'


def test_nonquiet_resets_continuous_count_not_cumulative_budget():
    _,p,_=fixture();check=PhaseChecks(p,4);initialize(check)
    for i in range(1,5):add(check,'static',i)
    add(check,'static',5,cloth_max_speed_m_s=.06)
    assert check.window.steps==5 and check.window.validation_run==0
    for i in range(6,11):add(check,'static',i)
    assert check.stage_ready('static',10)
    assert check.window.summary()['accepted_window']==[6,10]


@pytest.mark.parametrize('changes',[
    dict(seam_max_m=.003),dict(maximum_stretch=2.),dict(body_max_coordinate_error_m=.001),dict(full=False)])
def test_initialization_not_finished_by_candidate_label(changes):
    _,p,_=fixture();check=PhaseChecks(p,4);add(check,'initialization',0)
    add(check,'initialization',1,**changes)
    assert not check.stage_ready('initialization',1)


def test_unknown_geometry_cannot_pass_but_does_not_fake_solver_failure():
    _,p,_=fixture();check=PhaseChecks(p,4)
    add(check,'initialization',0,geometry=False)
    add(check,'initialization',1)
    assert not check.stage_ready('initialization',1)
    assert check.missing and not check.issues


def test_feedback_configuration_has_explicit_bounds_and_no_forced_frame_ramp():
    from clothbenchagent.sewn_control_contract import validate_feedback
    req,_,v=fixture();c=v['task']['configuration']
    c['configuration_version']='cipc-sewn-prescribed-v2'
    c['sewing']=dict(loaded_state_stiffness_n_per_m=1.,stiffness_bounds_n_per_m=[.5,20.])
    c['initialization']['velocity_reset_steps']=0
    validate_schedule(req,v)
    assert validate_feedback(c)==[.5,20.]
    for changes in (dict(velocity_reset_steps=41),dict(velocity_reset_steps=True),dict(gravity_ramp_steps=20)):
        bad=copy.deepcopy(v);bad['task']['configuration']['initialization'].update(changes)
        with pytest.raises(ValueError):validate_schedule(req,bad)
    c['sewing']['loaded_state_stiffness_n_per_m']=21.
    with pytest.raises(ValueError,match='bounds'):validate_schedule(req,v)


def test_motion_failure_is_retained_and_later_states_still_evaluated():
    _,p,_=fixture();check=PhaseChecks(p,4);initialize(check)
    for i in range(1,6):add(check,'static',i)
    add(check,'motion',1,requested_body_displacement_squared_m2=.01)
    add(check,'motion',2,seam_max_m=.004,requested_body_displacement_squared_m2=.01)
    add(check,'motion',3)
    assert check.phase_steps['motion']==3
    assert check.summary(check.count)['status']=='BINDING_REJECTED'
    assert 'seam_gap' in check.issues[0]['violations']


def test_motion_frame_axis_does_not_count_initialization_steps():
    _,p,_=fixture();check=PhaseChecks(p,4);check.phase_steps['initialization']=80
    assert not check.short_ready(2)


def test_open_seams_are_pending_but_verified_intersections_are_terminal():
    _,p,_=fixture();check=PhaseChecks(p,4)
    add(check,'initialization',0,seam_max_m=.2,full=False)
    assert check.stage_outcome('initialization',0)['status']=='PENDING'
    bad=dict(status='MEASURED',geometry=dict(body_triangle_intersections=0,nonadjacent_cloth_intersections=1))
    check.consume(dict(sequence=1,phase='initialization',phase_step=1),metrics(),bad,True)
    first=check.stage_outcome('initialization',1)
    assert first['status']=='VERIFIED_FAILURE'
    add(check,'initialization',2)
    assert check.stage_outcome('initialization',2)==first  # A later clean frame cannot erase history.
    assert not check.stage_ready('initialization',2)


def test_missing_required_evidence_is_not_a_physical_violation():
    _,p,_=fixture();check=PhaseChecks(p,4)
    add(check,'initialization',0,geometry=False)
    row=check.stage_outcome('initialization',0)
    assert row['status']=='EVIDENCE_UNAVAILABLE' and not check.issues


def test_verified_failure_has_priority_over_an_unrelated_observation_gap():
    _,p,_=fixture();check=PhaseChecks(p,4);add(check,'initialization',0,geometry=False)
    bad=dict(status='MEASURED',geometry=dict(body_triangle_intersections=1,nonadjacent_cloth_intersections=0))
    check.consume(dict(sequence=1,phase='initialization',phase_step=1),metrics(),bad,True)
    assert check.stage_outcome('initialization',1)['status']=='VERIFIED_FAILURE'


@pytest.mark.parametrize('mutate',[
    lambda v:v['schedule']['stages'][0].update(completion='count',min_steps=40),
    lambda v:v['schedule']['stages'][1].update(min_steps=10),
    lambda v:v['schedule']['stages'][1].update(max_steps=500),
    lambda v:v['schedule']['stages'][2].update(dt=.02),
    lambda v:v['schedule']['stages'][2].update(min_steps=3,max_steps=3),
    lambda v:v['task']['configuration']['motion'].update(pose_assets=['p0']),
    lambda v:v['schedule']['stages'].reverse()])
def test_changed_clock_stage_window_or_pose_count_is_rejected(mutate):
    req,_,v=fixture();mutate(v)
    with pytest.raises(ValueError):validate_schedule(req,v)


def test_actual_metrics_use_paper_uv_and_weighted_seam_not_staged_rest():
    mesh=dict(vertices=[[0,0,0],[1,0,0],[0,1,0]],uv=[[0,0],[1,0],[0,1]],faces=[[0,1,2]],stitches=[([0,1,2],.5)])
    state=dict(positions=[[0,0,0],[2,0,0],[0,1,0],[4,0,0]],velocities=[[0,0,0]]*4,
        constraints=[dict(vertex=3,target=[4,0,0])])
    m=measurements(state,None,dict(range=[0,0,3,1]),dict(range=[3,1,4,1]),mesh)
    assert m['maximum_stretch']==pytest.approx(2.)
    assert m['seam_max_m']==pytest.approx(1.25**.5)


def test_lineage_bridge_preserves_work_paths_and_rejects_pose_reorder(tmp_path,monkeypatch):
    from clothbenchagent import workspace_garments
    folder=tmp_path/'job_0007';(folder/'inputs/assets').mkdir(parents=True)
    assets={};original={}
    for a in ('paper','body','pose0','pose1'):
        path=folder/'inputs/assets'/(a+'.obj');path.write_text('fixture')
        assets[a]=dict(path='/inputs/assets/'+a+'.obj',sha256='sha')
        original[a]=dict(path='work/new/'+a+'.obj',sha256='sha')
    task=dict(assets=assets,objects=[dict(id='cloth',asset='paper',role='paper_garment'),dict(id='body',asset='body',role='prescribed_surface')],
        configuration=dict(motion=dict(pose_assets=['pose0','pose1'])))
    spec=dict(adapter_target=dict(task=dict(assets=original)))
    def check(w,r,s,first):
        assert s['_job']=='job_0007'
        assert set(s['native_assets'])=={'work/new/paper.obj','work/new/body.obj'}
        assert set(s['auxiliary_assets'])=={'work/new/pose0.obj','work/new/pose1.obj'}
        assert first['components'][0]['asset']=='work/new/paper.obj'
        return dict(motion_assets=['work/new/pose0.obj','work/new/pose1.obj'])
    monkeypatch.setattr(workspace_garments,'component_lineage',check)
    lineage(None,{},folder,spec,task)
    task['configuration']['motion']['pose_assets'].reverse()
    with pytest.raises(ValueError,match='pose order'):lineage(None,{},folder,spec,task)


@pytest.mark.parametrize('role',['deformable_garment','deformable_shell','garment','prescribed_surface'])
def test_exact_roles_checked_before_lineage_or_job_launch(role):
    from clothbenchagent.contracts.tool_feedback import ToolContractError
    from clothbenchagent.cipc_sewn_target import object_bindings
    req,_,v=fixture();v['task']['objects'][0]['role']=role
    with pytest.raises(ToolContractError) as e:validate_schedule(req,v)
    assert e.value.tool_help['failure_scope']=='interface_input'
    assert e.value.tool_help['attempted_operation_executed'] is False
    assert e.value.tool_help['field'].startswith('document.task.objects')


def test_nominal_initial_default_is_not_mistaken_for_actual_physical_interval():
    req,_,v=fixture();v['task']['configuration']['nominal_time_step_s']=.01
    validate_schedule(req,v)
    v['schedule']['stages'][1]['dt']=.01
    with pytest.raises(ValueError,match='static schedule'):validate_schedule(req,v)


def test_role_help_and_executable_target_schema_are_the_same():
    from clothbenchagent.workspace_proposal_contract import document_schema
    from clothbenchagent.cipc_sewn_target import task_contract
    w=SimpleNamespace(authority=dict(adapter_target=dict(manifest=dict(execution=dict(observations={'native_state':'cipc-sewn-passive-readback-v1'})))))
    schema=document_schema(w,'adapter_exec')
    assert schema['properties']['task']==task_contract()
    assert schema['properties']['task']['properties']['objects']['items']['properties']['role']['enum']==['paper_garment','prescribed_surface']
