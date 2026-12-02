"""Owner mechanism fixtures, not autonomous successes or physics certification."""
import copy
import os
from types import SimpleNamespace

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_admission import describe, coverage, prepare, inspect_initial, VERSION


@pytest.mark.parametrize('short', [False, True])
def test_requirements_and_actual_selection_share_freeze_policy(short):
    from tests.test_workspace_scene import plan
    from clothbenchagent.workspace_scene import requirements, workspace_policy
    from clothbenchagent.workspace_admission import selection_policy
    p=plan();p['parameter_contract']=dict(user_values={},defaults_allowed=True)
    policy=workspace_policy();policy['short_run_admission']=short
    req=requirements(p,policy)
    assert req['freeze_policy']==selection_policy(short)
    assert req['freeze_policy']['freeze_event']==('short_check_passed' if short else 'first_native_job')
    assert ('first passing short run' if short else 'first native job') in req['parameter_semantics']
    if short:assert 'First native job freezes' not in req['parameter_semantics']
    assert req['input_admission']['origin']=='framework_checker_coverage_not_user_requirement'


def test_representation_declared_once_for_contract_and_oracle():
    from tests.test_workspace_objects import mixed_plan
    from tests.test_workspace_scene import policy
    from clothbenchagent.workspace_scene import requirements
    p=mixed_plan();p['groups'][0].update(shape='cylinder',geometry=dict(radius=.1,length=.5,axis='z',segments=32))
    req=requirements(p,policy())
    obj=next(o for o in req['objects'] if o['shape']=='cylinder')
    declared=next(o for o in req['input_admission']['objects'] if o['shape']=='cylinder')
    assert obj['geometry']['mesh_profile']==declared['mesh_profile']
    assert declared['kind']=='shell'
    assert req['tetrahedron_count']==0


def test_actual_frozen_volume_rejected_by_surface_checker_without_native_launch(tmp_path):
    from tests.test_agent_workspace import bench
    from tests.test_workspace_objects import vtk
    from clothbenchagent.tet_sphere import generate_tet_sphere
    from clothbenchagent.native_workspace import freeze_assets
    w=bench(tmp_path);w.authority['native']=dict(port='cipc-fresh-shell-rpc-v1',limits=dict(max_vertices=1000,max_triangles=1000))
    path='work/object.vtk';(w.work/'object.vtk').write_text(vtk(generate_tet_sphere(.1,2)))
    folder=w.owner/'jobs/job_0001';folder.mkdir();inputs=folder/'inputs';inputs.mkdir()
    spec=dict(native_assets=freeze_assets(w,[path],inputs),objects={'obstacle':path})
    req=describe(dict(schema_version='workspace-object-requirements-v1',objects=[dict(object_id='obstacle',shape='cylinder')]))
    with pytest.raises(ValueError,match='CHECKER_REPRESENTATION_UNSUPPORTED'):prepare(w,folder,spec,req)
    report=load(folder/'input_admission.json')
    assert report['status']=='INPUT_REJECTED' and report['issues'][0]['actual']=='fixed_volume'
    assert spec['input_admission']['requirements_digest']==digest(req)
    assert not (folder/'native').exists() and not report['short_run_passed']


def test_forged_coverage_and_freeze_policy_do_not_authorize_new_representation(tmp_path):
    from tests.test_workspace_short_run import request
    req=describe(request());req['input_admission']['objects'][0]['kind']='fixed_volume'
    req['freeze_policy']['freeze_event']='before_any_check'
    w=SimpleNamespace(root=tmp_path,authority=dict(native=dict(port='cipc-fresh-shell-rpc-v1')))
    spec=dict(native_assets={'work/a.obj':dict(kind='shell',profile='obj-tri-v1')})
    with pytest.raises(ValueError,match='CHECK_COVERAGE_CHANGED'):prepare(w,tmp_path,spec,req)
    issues=load(tmp_path/'input_admission.json')['issues']
    assert {r['code'] for r in issues}=={'CHECK_COVERAGE_CHANGED','FREEZE_POLICY_MISMATCH'}


def test_preparation_failure_counts_shared_attempt_and_is_recoverable(tmp_path,monkeypatch):
    from tests import test_workspace_short_run as helper
    from tests.test_native_workspace import mesh_text
    from clothbenchagent.workspace_short_run import status
    original=helper.request()
    monkeypatch.setattr(helper,'request',lambda:describe(original,True))
    monkeypatch.setattr('clothbenchagent.native_workspace.registration',lambda _:dict(
        port='cipc-sewn-shell-rpc-v1',limits=dict(max_vertices=1000,max_triangles=1000)))
    w,key=helper.workspace(tmp_path)
    monkeypatch.setattr('clothbenchagent.native_workspace.verify_registration',lambda _:None)
    # A wrong registered port is an input capability conflict, before Popen.
    # Registration fixture pins this deliberate incompatibility in authority.
    (w.work/'mesh.obj').write_text(mesh_text())
    def no_spawn(*args,**kwargs):raise AssertionError('invalid input reached native launch')
    monkeypatch.setattr('clothbenchagent.agent_workspace.subprocess.Popen',no_spawn)
    with pytest.raises(ValueError,match='REGISTERED_PORT_MISMATCH'):
        w.start_job(['python3','driver.py'],10,native_assets=['work/mesh.obj'],short_run=key)
    assert len(w.jobs())==1
    assert load(w.jobs()[0]/'job_result.json')['status']=='INPUT_REJECTED'
    assert status(w)['remaining_candidate_attempts']==3
    # No worker was spawned, but the ordinary terminal-event path must still
    # release the mainline and retain the rejection rather than block repairs.
    from clothbenchagent.workflow_scheduler import consume_terminal
    from clothbenchagent.workflow_state import state,return_to_mainline
    from clothbenchagent.workspace_short_run import bind
    from tests.test_workflow_mainline import intent,propose
    settled=consume_terminal(w,'job_0001')
    assert settled['status']=='PROCESSED'
    assert settled['checks']['status']=='SHORT_RUN_NOT_ADMITTED'
    assert state(w)['stage']=='EVALUATING'
    immutable_json(w.work/'return.json',dict(outcome='Rejected before launch.',
        evidence='evidence/job_0001/input_admission.json',
        next_action='Resolve the registered port conflict before a corrected target.'))
    return_to_mainline(w,'work/return.json')
    propose(w,intent('target','READY'),'retry_intent.json')
    assert bind(w,key,'native')['candidate_number']==2


def test_passing_gate_disallows_replacement_target_even_with_new_plan(tmp_path,monkeypatch):
    from tests.test_workspace_short_run import workspace,short_plan
    from clothbenchagent.workspace_short_run import bind,plan
    w,key=workspace(tmp_path,monkeypatch);binding=bind(w,key,'native')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='native',seconds=1,short_run=binding))
    (folder/'short_gate').mkdir();immutable_json(folder/'short_gate/frozen_candidate.json',{'owner_fixture':True})
    immutable_json(w.work/'second.json',dict(short_plan(),reason='New name must not bypass the admitted candidate.'))
    other=plan(w,'work/second.json')['short_run']
    with pytest.raises(ValueError,match='already passed'):bind(w,other,'native')


def test_mapping_review_binds_sources_and_assets_without_promoting_rationale(tmp_path):
    from tests.test_workspace_investigation import parameter_workspace,citation
    from tests.test_native_workspace import mesh_text
    from clothbenchagent.workspace_decisions import record_decision
    from clothbenchagent.workspace_admission import selected_mapping
    from clothbenchagent.contracts.scene_package import file_digest
    w=parameter_workspace(tmp_path);path=w.work/'mesh.obj';path.write_text(mesh_text())
    row=dict(question='Which native mapping applies?',hypothesis='Fixture mapping, not a verified native fact.',
        next_action='Submit existing candidate.',expected_observation='Actual loaders and task checks agree.',
        sources=[citation(w)],jobs=[],mapping=dict(time_and_phases='One continuous task clock, no hidden resets.',
        assets=[dict(asset='work/mesh.obj',loader='add_shell_3D',coordinates='Fixture world metres.',constraints='No pins in this fixture.')]))
    immutable_json(w.work/'decision.json',row)
    record_decision(w,'work/decision.json')
    spec={'work/mesh.obj':dict(sha256=file_digest(path))}
    result=selected_mapping(w,spec)
    assert result['record']['assets'][0]['sha256']==file_digest(path)
    assert 'not semantic proof' in result['scope']
    path.write_text(path.read_text()+'# changed\n')
    with pytest.raises(ValueError,match='identities changed'):
        selected_mapping(w,{'work/mesh.obj':dict(sha256=file_digest(path))})
    row['sources']=[];immutable_json(w.work/'missing_source.json',row)
    with pytest.raises(ValueError,match='actual native source'):record_decision(w,'work/missing_source.json')


def test_actual_loader_mismatch_rejected_before_initial_physics_checks(tmp_path):
    from tests.test_workspace_short_run import request
    req=describe(request(),True,True)
    entry=dict(version=VERSION,requirements=req,requirements_digest=digest(req),mapping_review=dict(record=dict(
        assets=[dict(asset='work/a.obj',loader='add_shell_3D')])))
    state={'sequence':0};raw={'external_fixture':True}
    cfg=dict(output=str(tmp_path),identity={'fixture':True},task_input_check=entry)
    with pytest.raises(ValueError,match='actual native loaders differ'):
        inspect_initial(cfg,state,raw,[dict(asset='work/a.obj',loader='add_shell_with_scale_3D')])
    report=load(tmp_path/'initial_input_check.json')
    assert report['actual_loaders']=={'work/a.obj':'add_shell_with_scale_3D'}
    assert not report['short_run_passed']


@pytest.mark.parametrize('pins', [False,True])
def test_garment_initialization_not_subject_to_final_seam_or_gravity_limits(tmp_path,pins):
    req=describe(dict(schema_version='workspace-garment-requirements-v2',motion_frames=2,
                      material={},native_parameters={}),True)
    state=dict(sequence=0,time=0,phase='initialization',
        components=[dict(kind='garment',range=[0,0,4,2],material={}),dict(kind='body',range=[4,2,7,3],material={})],
        constraints=[dict(vertex=i) for i in range(4,7)],
        garment_metrics=dict(seam_max_m=.25,effective_gravity=[0,0,0]))
    if pins:state['constraints'].append(dict(vertex=0))
    raw=dict(input={'parameters':{}},initial_binding={'owner_native_fixture':True})
    config=dict(output=str(tmp_path),identity={'fixture':True},task_input_check=dict(
        version=VERSION,requirements=req,requirements_digest=digest(req)))
    original=copy.deepcopy((state,raw))
    if pins:
        with pytest.raises(ValueError,match='garment pins'):inspect_initial(config,state,raw)
    else:inspect_initial(config,state,raw)
    result=load(tmp_path/'initial_input_check.json')
    assert result['status']==('INITIAL_STATE_REJECTED' if pins else 'INITIAL_INPUTS_VERIFIED_NOT_SHORT_PASS')
    assert (state,raw)==original and result['short_run_passed'] is False


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real native mechanism fixture, no model')
@pytest.mark.parametrize('fault',['none','gravity','fixed','loader'])
def test_real_task_initial_check_precedes_integration_and_does_not_freeze(tmp_path,fault):
    from tests import test_workspace_short_run as helper
    from tests.test_native_workspace import DRIVER,mesh_text,NATIVE
    from tests.test_workflow_mainline import intent,propose
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.scene_package import file_digest
    from clothbenchagent.workspace_decisions import record_decision
    from clothbenchagent.workflow_scheduler import await_job
    from clothbenchagent.native_workspace import observation_source
    from clothbenchagent.workspace_short_run import verify_freeze,plan
    task=tmp_path/'task';task.mkdir()
    immutable_json(task/'requirements.json',describe(helper.request(),True,True))
    source=NATIVE['repository']+'/Python/Drivers/FEMDiscreteShellBase.py'
    w=create(tmp_path/'w','EXTERNAL source-linked mapping fixture, no model.',
        sources={'task':str(task),'native':[source]},native=NATIVE,
        mainline=True,short_run_admission=True,
        limits=dict(max_job_seconds=120,max_total_job_seconds=600))
    propose(w,intent('target','READY'))
    immutable_json(w.work/'short.json',helper.short_plan())
    key=plan(w,'work/short.json')['short_run']
    program=DRIVER
    if fault=='gravity':program=program.replace('sim.gravity=v(0,-3,0)','sim.gravity=v(0,-4,0)')
    if fault=='fixed':
        program=program.replace('sim.initialize(500,20000,.25,.001,0)',
            'sim.set_DBC(v(0,0,0),v(1,1,1),v(0,0,0),v(0,0,0),v(0,1,0),0)\n    sim.initialize(500,20000,.25,.001,0)')
        # The old positive fixture asserts its own zero pins before stepping.
        # Remove that candidate assertion so the owner, not candidate code,
        # observes and rejects the deliberate wrong fixed set.
        program=program.replace("    assert client.status()['fixed_vertices']==0\n",'')
    (w.work/'mesh.obj').write_text(mesh_text());(w.work/'driver.py').write_text(program)
    source_path='source/native/FEMDiscreteShellBase.py'
    native_source=w.file(source_path)
    lines=native_source.read_text().splitlines()
    line=next(i+1 for i,text in enumerate(lines) if 'def add_shell_3D(' in text)
    immutable_json(w.work/'mapping.json',dict(
        question='Which native loader applies to the fixture mesh?',
        hypothesis='External interface fixture, not autonomous reasoning or physical acceptance.',
        next_action='Submit the fixture and verify the actual native loading before integration.',
        expected_observation='Only the positive fixture may reach and pass the two-step boundary.',
        sources=[dict(path=source_path,sha256=file_digest(native_source),start=line,end=line,
                      quote='def add_shell_3D(')],jobs=[],mapping=dict(
            time_and_phases='Three continuous integration steps at 0.005 seconds each.',
            assets=[dict(asset='work/mesh.obj',
                         loader='add_shell_with_scale_3D' if fault=='loader' else 'add_shell_3D',
                         coordinates='Identity native loader transform of world-metre fixture coordinates.',
                         constraints='The declared fixture has no fixed vertices.')])))
    record_decision(w,'work/mapping.json')
    job=w.start_job(['python3','driver.py'],120,native_assets=['work/mesh.obj'],short_run=key)['job']
    result=await_job(w,job);folder=w.owner/'jobs'/job
    initial=load(folder/'native/initial_input_check.json')
    assert not initial['short_run_passed']
    assert initial['actual_loaders']=={'work/mesh.obj':'add_shell_3D'}
    assert load(folder/'input_admission.json')['mapping_review']['record']['assets'][0]['sha256']==file_digest(w.work/'mesh.obj')
    rows=list(observation_source(w,job,diagnostic_prefix=fault!='none')[0])
    if fault=='none':
        assert initial['status']=='INITIAL_INPUTS_VERIFIED_NOT_SHORT_PASS'
        assert [s['sequence'] for s,r in rows]==[0,1,2,3]
        assert verify_freeze(w,job)['prefix_states']==3
        assert result['checks']['status']=='TARGET_BINDING_VERIFIED'
    else:
        assert initial['status']=='INITIAL_STATE_REJECTED'
        assert [s['sequence'] for s,r in rows]==[0]
        assert not (folder/'short_gate/frozen_candidate.json').exists()
        assert load(folder/'job_result.json')['status']=='PROCESS_FAILED'
