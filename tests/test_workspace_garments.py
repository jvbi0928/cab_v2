"""External mechanism fixtures. These are NOT autonomous clothing successes."""
import copy
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_workspace import fake_port,vector
from clothbenchagent.cipc_garment_rpc_port import Port
from clothbenchagent.native_workspace import freeze_auxiliary_assets

NATIVE=dict(port='cipc-sewn-shell-rpc-v1',
    repository='/home/gts/benchmark/projects/Codim-IPC-main',
    build='/home/gts/ClothBenchAgent/output/garment_seam_repair_20261108/native_v2/build',
    python='/home/gts/anaconda3/envs/IPC/bin/python',
    seam_reader='/home/gts/ClothBenchAgent/output/garment_fitting_20261108/seam_reader_v1')


def fake():
    p,calls=fake_port();p.__class__=Port
    p.placed=False;p.phase='initialization';p.phase_steps=0;p.events=[];p.pending_pose=False
    p.active_targets=None;p.target_history=[]
    return p,calls


@pytest.mark.parametrize('method,args',[
    ('initialize_OIPC',[.001,0]),('advance_one_time_step',[.01]),
    ('begin_phase',['motion']),('reset_initialization_velocity',[]),
    ('load_body_targets',['body',{'asset':'unfrozen.obj'},vector(0,0,0)]),
    ('add_object_3D',[]),('initialize_added_objects',[])])
def test_missing_or_wrong_native_phase_is_rejected_without_mutation(method,args):
    p,c=fake()
    with pytest.raises(ValueError):p.request(dict(id=2,op='call',handle='sim',name=method,args=args))
    assert not c and p.steps==0 and p.phase_steps==0


@pytest.mark.parametrize('name,value',[('dt',.01),('frame_dt',.01),('k_stitch',100),('gravity',vector(0,-9.81,0))])
def test_post_initialization_controls_cannot_reset_the_physical_experiment(name,value):
    p,c=fake();p.started=p.initialized=True;p.phase='static'
    with pytest.raises(ValueError):p.request(dict(id=2,op='set',handle='sim',name=name,value=value))
    assert not c


def test_phase_labels_never_approve_the_scene_and_cannot_rewind():
    p,c=fake();p.started=True;p.phase_steps=3
    r=p.request(dict(id=2,op='call',handle='sim',name='begin_phase',args=['static']))
    assert r['accepted'] is False and p.phase_steps==0
    with pytest.raises(ValueError):p.request(dict(id=3,op='call',handle='sim',name='begin_phase',args=['initialization']))
    with pytest.raises(ValueError):p.request(dict(id=4,op='close'))


def test_auxiliary_pose_scope_is_not_silently_enabled_for_ordinary_shell_port(tmp_path):
    w=SimpleNamespace(authority=dict(native=dict(port='cipc-fresh-shell-rpc-v1')))
    with pytest.raises(ValueError,match='prescribed-target'):freeze_auxiliary_assets(w,['work/a.obj'],tmp_path)


def test_unified_natural_language_keeps_complete_outfit_without_backend_names():
    from tests.test_garment_public_entry import fixture
    from clothbenchagent.workspace_scene import normalize_reading,requirements,reading_contract,workspace_policy
    request,raw=fixture();original=copy.deepcopy(request)
    policy=workspace_policy();policy['wearable_component_enabled']=True
    contract=reading_contract(request,policy)
    assert 'ordinary' in contract and 'wearable' in contract
    plan,spans=normalize_reading(request,raw,policy);req=requirements(plan,policy)
    assert request==original and len(req['items'])==2
    assert req['schema_version']=='workspace-garment-requirements-v2'
    assert req['motion_frames']==80 and req['static_seconds']==5 and req['dt']==.04
    assert req['steps'] is None and req['duration'] is None
    assert req['parameter_contract']['defaults_allowed'] and not req['parameter_contract']['user_values']
    assert spans['body_profile']['origin']=='framework_default'
    assert 'registered_adapter' not in req and 'registered_parameters' not in req
    policy['wearable_component_enabled']=False
    with pytest.raises(ValueError,match='not registered'):normalize_reading(request,raw,policy)


def test_wearable_parser_declares_real_downstream_parameter_obligations_without_erasing_unknowns():
    from tests.test_garment_public_entry import fixture
    from clothbenchagent.workspace_scene import reading_contract,normalize_reading,workspace_policy,requirements
    from clothbenchagent.garment_public_entry import contract as legacy
    request,raw=fixture();policy=dict(workspace_policy(),wearable_component_enabled=True)
    context=reading_contract(request,policy)['wearable']
    responsibilities=context['stage_responsibilities']
    assert 'source/examples' in responsibilities['parameter_selection']
    assert 'commits them before execution' in responsibilities['parameter_selection']
    assert 'verbatim' in responsibilities['original_text']
    assert 'static/motion velocity reset' in ' '.join(context['instructions'])
    assert 'Same native state throughout, no reload or velocity reset.' in ' '.join(legacy(request)['instructions'])
    plan,_=normalize_reading(request,raw,policy)
    params=requirements(plan,policy)['parameter_contract']
    assert params['transfer_review_required'] and params['user_values']=={}
    # This is a responsibility declaration, not a filter that deletes a model
    # disagreement or an unsupported physical constraint to force acceptance.
    for issue in ['unsupported prescribed material value','unknown body motion','choose parameters from source']:
        bad=copy.deepcopy(raw);bad['unresolved']=[issue]
        with pytest.raises(ValueError,match='unresolved'):normalize_reading(request,bad,policy)


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='opt-in actual sewn native interface fixture; no model')
@pytest.mark.parametrize('mainline',[False,True])
def test_real_paper_rest_seams_gravity_reset_and_continuous_body_targets(tmp_path,mainline):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.native_workspace import observations
    from clothbenchagent.contracts.strict_io import load
    w=create(tmp_path/'garment','External sewn-shell mechanism fixture, not a formal target.',
        mainline=mainline,native=dict(NATIVE,limits=dict(max_steps=12)),components=dict(blender='/usr/local/bin/blender',
            garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json'))
    if mainline:
        from tests.test_workflow_mainline import intent,propose
        propose(w,intent('diagnostic','EVALUATING'))
    vertices=[[-.2,1,0],[0,1,0],[0,1,.2],[.002,1,0],[.2,1,0],[.002,1,.2]]
    # Paper triangles retain their own metric rather than the 3D stage height.
    lines=['v '+' '.join(map(str,p)) for p in vertices]+['vt %g %g'%(p[0],p[2]) for p in vertices]
    lines+=['f 1/1 2/2 3/3','f 4/4 5/5 6/6','stitch 1 3 5 0','stitch 2 3 5 1']
    (w.work/'paper.obj').write_text('\n'.join(lines)+'\n')
    (w.work/'body.obj').write_text('v 2 0 0\nv 2.2 0 0\nv 2 0 .2\nf 1 2 3\n')
    (w.work/'pose0.obj').write_text((w.work/'body.obj').read_text())
    (w.work/'pose.obj').write_text('v 2 .002 0\nv 2.2 .002 0\nv 2 .002 .2\nf 1 2 3\n')
    driver='''from native_client import Client,NativeCallError
with Client() as c:
    v=lambda *x:c.vector('JGSL.Vector3d',*x)
    s=c.create('Drivers.FEMDiscreteShellBase','double',3)
    s.dt=s.frame_dt=.01;s.gravity=v(0,0,0);s.withCollision=True;s.mu=.1;s.k_stitch=1
    s.add_garment_3D(c.asset('work/paper.obj'),v(0,0,0),v(1,1,1),v(0,0,0),v(1,0,0),0)
    s.add_mannequin(c.asset('work/body.obj'),v(0,0,0),v(1,1,1),v(0,0,0),v(1,0,0),0)
    s.initialize(500,20000,.25,.001,0)
    s.initialize_garment();s.initialize_OIPC(.001,0)
    s.kappa_s=c.vector('JGSL.Vector2d',1000,0);s.s=c.vector('JGSL.Vector2d',1.05,0)
    initial_geometry=c.geometry(seam_tolerance_m=.002,seconds=60)
    assert initial_geometry['status']=='MEASURED' and initial_geometry['coordinates_modified'] is False
    assert initial_geometry['position']['step']==0
    s.advance_one_time_step(.01)
    s.reset_initialization_velocity();s.set_effective_gravity(v(0,-9.81,0))
    s.advance_one_time_step(.01)
    s.begin_phase('static');s.advance_one_time_step(.01);s.advance_one_time_step(.01)
    try:s.reset_initialization_velocity()
    except NativeCallError as e:
        assert e.recoverable
    else:raise AssertionError('illegal physical-phase reset accepted')
    s.begin_phase('motion')
    s.load_body_targets('work/body.obj',c.asset('work/pose0.obj'),v(0,0,0))
    s.advance_one_time_step(.01)
    s.load_body_targets('work/body.obj',c.asset('work/pose.obj'),v(0,0,0))
    s.advance_one_time_step(.01)
    print(c.status())
    final_geometry=c.geometry(seam_tolerance_m=.002,seconds=60)
    assert final_geometry['status']=='MEASURED' and final_geometry['position']['step']==6
'''
    (w.work/'driver.py').write_text(driver)
    job=w.start_job(['/usr/bin/python3','driver.py'],120,native_assets=['work/paper.obj','work/body.obj'],
        auxiliary_assets=['work/pose0.obj','work/pose.obj'])['job']
    deadline=time.monotonic()+140
    while time.monotonic()<deadline:
        row=w.poll(job,0,1)
        if row['status']!='RUNNING':break
    assert row['result']['status']=='COMPLETE',row
    if mainline:
        # No model/tool poll triggers this: the job supervisor itself must
        # consume the terminal event and update the durable mainline.
        receipt=w.owner/'jobs'/job/'terminal_service/receipt.json'
        deadline=time.monotonic()+20
        while not receipt.exists() and time.monotonic()<deadline:time.sleep(.1)
        assert receipt.exists() and load(receipt)['completed']
        assert load(receipt)['service']['status']=='PROCESSED'
        assert load(receipt)['service']['model_calls']==0
        from clothbenchagent.workflow_state import state
        assert state(w)['stage']=='EVALUATING' and state(w)['selected_target'] is None
        assert not list((w.owner/'tools').iterdir())
    rows=list(observations(w,job));assert len(rows)==7
    assert [s['phase'] for s,r in rows]==['initialization','initialization','initialization','static','static','motion','motion']
    assert rows[-1][0]['time']==pytest.approx(.06)
    assert rows[0][1]['initial_binding']['rest_metric_max_error_m2']<1e-10
    assert rows[0][1]['stitches']==[[1,3,5,0.],[2,3,5,1.]]
    assert any(e['operation']=='reset_initialization_velocity' for e in rows[2][1]['control_events'])
    assert rows[2][1]['command']['gravity']==[0.,-9.81,0.]
    assert rows[-1][1]['target_consumption']['asset']=='work/pose.obj'
    assert rows[-1][0]['constraints'][0]['target'][1]==pytest.approx(.002)
    spec=load(w.owner/'jobs'/job/'spec.json')
    assert spec['native_assets']['work/paper.obj']['kind']=='garment'
    assert 'auxiliary_assets_digest' in row['result']['native']['identity']
    from clothbenchagent.workspace_garment_checks import audit
    # This is a tiny interface fixture with deliberately short windows, NOT
    # the physical stability policy used for formal clothing requests.
    policy=dict(dt=.01,static_seconds=.01,qualification_seconds=.01,maximum_settling_seconds=.01,
        gravity=[0.,-9.81,0.],motion_assets=['work/pose0.obj','work/pose.obj'],
        static_seam_max_m=.002,motion_seam_max_m=.003,geometry_seam_tolerance_m=.002,
        body_static_error_m=1e-6,body_motion_error_m=.005,body_relative_l2_error=.01,
        speed_max_m_s=1.,displacement_max_m=.01,stretch_max=2.,motion_spike_m=.03)
    reviewed=audit(iter(rows),spec['native_assets'],spec['auxiliary_assets'],policy)
    assert reviewed['status']=='GARMENT_EVIDENCE_INCOMPLETE',reviewed
    assert not reviewed['issues'] and reviewed['missing_evidence']
    # Inject a geometry evaluator fault into REAL native states. This tests
    # reporting/coverage only; it is not a claim these fixture triangles cross.
    from clothbenchagent.workspace_garment_checks import norm
    emitted=[]
    def injected_geometry(state,raw,binding,p):
        points=state['positions'];gaps=[norm([points[i][j]-(1-t)*points[k][j]-t*points[l][j] for j in range(3)])
            for i,k,l,t in binding['seams']]
        return dict(export_seam_max_m=max(gaps),geometry_seam_tolerance_m=p['geometry_seam_tolerance_m'],
            maximum_stretch=1.,geometry=dict(body_triangle_intersections=0,
                nonadjacent_cloth_intersections=int(state['sequence']==1),examples=[['synthetic_fault',0,1]]))
    rejected=audit(iter(rows),spec['native_assets'],spec['auxiliary_assets'],policy,
        geometry=injected_geometry,emit=emitted.append)
    assert rejected['status']=='GARMENT_CHECK_REJECTED' and rejected['stream_fully_evaluated']
    assert rejected['states']==7 and rejected['phase_steps']['motion']==2 and not rejected['missing_evidence']
    assert len(emitted)==7 and emitted[1]['geometry']['geometry']['nonadjacent_cloth_intersections']==1
    assert rejected['issues'][0]['step']==1 and rejected['issues'][0]['geometry']['examples']
    for fault in ('missing_seam','reset_in_motion','wrong_pose','retimed','paper_metric'):
        broken=copy.deepcopy(rows)
        if fault=='missing_seam':broken[2][1]['stitches']=[]
        elif fault=='reset_in_motion':broken[-1][1]['control_events'].append(dict(operation='reset_initialization_velocity',after_step=5))
        elif fault=='wrong_pose':broken[-1][1]['target_consumption']['asset']='work/pose0.obj'
        elif fault=='retimed':broken[-1][0]['time']+=.1
        else:broken[0][1]['input']['rest_metric'][0][1][0]*=1.2
        rejected=audit(iter(broken),spec['native_assets'],spec['auxiliary_assets'],policy)
        assert rejected['status']=='GARMENT_CHECK_REJECTED',(fault,rejected)
        assert not rejected['stream_fully_evaluated'] and rejected['missing_evidence']
    from clothbenchagent.workspace_diagnostics import diagnose
    diagnostic=diagnose(w,job)
    assert diagnostic['adapter']=='cipc-sewn-shell-diagnostics-v1'
    assert diagnostic['last']['phase']=='motion'
    from clothbenchagent.workspace_garment_audit import run
    checked=run(w,job,policy,w.owner/'geometry_audit',seconds=120)
    assert checked['status']=='GARMENT_DECLARED_CHECKS_VERIFIED',checked
    assert not checked['missing_evidence'] and checked['states']==7
