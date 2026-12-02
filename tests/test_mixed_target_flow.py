"""Mechanism tests only; fixtures are never supplied to the internal Agent."""
import copy
import math
import pytest
from tests.test_scene_package_pipeline import tmp_path

from tests.test_workspace_objects import mixed_plan
from tests.test_workspace_scene import policy,faces
from clothbenchagent.workspace_scene import requirements,reference_vertices,checked_faces,expected_supports
from clothbenchagent.workspace_clock import schedule


def mixed_requirements():
    p=mixed_plan();p['groups'][0]['mode']='free_dynamics'
    p.pop('requested_execution',None)
    p['groups'][1]['placement'].update(yaw=37,pitch=21)
    p['parameter_contract']=dict(schema_version='agent-parameter-contract-v1',user_values={},defaults_allowed=True)
    return requirements(p,dict(policy(),mixed_shell_volume=True,agent_clock_selection=True,agent_parameter_selection=True))


def test_requirements_support_dynamic_volume_and_rotated_stress_free_shell_without_scene_id():
    req=mixed_requirements()
    assert req['schema_version']=='workspace-object-requirements-v2'
    assert req['dt'] is None and req['steps'] is None
    assert req['parameter_contract']['volume_required']
    sphere=next(p for p in req['objects'] if p['shape']=='solid_sphere')
    assert sphere['mode']=='free_dynamics'
    assert next(p for p in req['input_admission']['objects'] if p['shape']=='solid_sphere')['kind']=='volume'
    shell=next(p for p in req['objects'] if p['object_id']=='sheet_0')
    vertices=reference_vertices(shell);triangles=faces(*shell['geometry']['segments'])
    assert checked_faces(shell,vertices,triangles)==triangles
    assert len({round(p[1],8) for p in vertices})>1
    shell.update(mode='dynamic_constraint',fixed_regions=[dict(minimum=[0,0],maximum=[0,0])])
    assert expected_supports(shell)==[0]
    changed=copy.deepcopy(shell);changed['geometry']['yaw']+=1
    with pytest.raises(ValueError):checked_faces(changed,vertices,triangles)


def test_clock_preserves_duration_and_rejects_truncated_or_invented_schedule():
    assert schedule(1.2,.02,.02)['steps']==60
    for values in [(1.2,.019,.019),(1.2,.02,.04),(1.2,0,0),(1.2,float('nan'),.02),(1.2,.0001,.0001)]:
        with pytest.raises(ValueError):schedule(*values)


def test_passive_strain_settings_are_explicit_not_silently_disabled():
    from tests.test_cipc_mixed_observation import case
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task,meshes,state=case()
    values=dict(limit=[1.08,0],threshold=[1,1],stiffness=[1000,0])
    task['configuration']['shell_material']['strain_limiting']=values
    with pytest.raises(ValueError,match='strain'):
        StreamInspector(task,meshes,[.01]).consume(state,0)
    state['after']['driver_fields'].update(strain_limit=values['limit'],strain_threshold=values['threshold'],strain_stiffness=values['stiffness'])
    assert StreamInspector(task,meshes,[.01]).consume(state,0)['sequence']==0


@pytest.mark.parametrize('offset,expected',[(0,True),(.0005,True),(.01,False)])
def test_sampled_contact_uses_actual_surface_not_analytic_body(offset,expected):
    from clothbenchagent.sampled_contact import within_distance
    left=[[0,0,0],[1,0,0],[0,0,1]];right=[[0,offset,0],[1,offset,0],[0,offset,1]]
    found=within_distance(left,[[0,1,2]],right,[[0,1,2]],.001)
    assert (found is not None)==expected
    if found:assert abs(found['distance_m']-offset)<1e-12 and found['global_minimum'] is False


def test_crossing_face_contact_not_missed_when_vertices_are_far():
    from clothbenchagent.sampled_contact import within_distance
    found=within_distance([[-1,0,-1],[1,0,-1],[0,0,1]],[[0,1,2]],
        [[0,-1,0],[0,1,0],[0,0,2]],[[0,1,2]],1e-7)
    assert found and found['distance_m']==0


def test_prefix_waits_for_contact_and_an_additional_native_step():
    from clothbenchagent.cipc_mixed_target import Inspector
    i=Inspector.__new__(Inspector);i.contacts=[('a','b')];i.contact_first={}
    assert not i.short_ready(5,5,60)
    i.contact_first[('a','b')]=29
    assert not i.short_ready(29,5,60)
    assert i.short_ready(30,5,60)
    i.contact_first={}
    assert i.short_ready(60,5,60)  # final check must reject, never wait forever


def test_optional_missing_solver_residual_is_not_fake_convergence():
    from clothbenchagent.cipc_mixed_target import Diagnostics
    d=Diagnostics()
    assert d.catalog['residual']['availability']=='unsupported'
    assert d.catalog['convergence']['availability']=='unsupported'
    assert 'native pair' in ' '.join(d.capabilities()['limits']).lower()


def test_contact_gated_freeze_records_actual_prefix_and_keeps_same_session(tmp_path,monkeypatch):
    from tests.test_adapter_target_workflow import gate_fixture,answer,ToyInspector
    from clothbenchagent import adapter_target
    from clothbenchagent.contracts.scene_package import immutable_json
    monkeypatch.setattr(ToyInspector,'short_ready',lambda self,index,minimum,total:index>=3,raising=False)
    w,folder,gate,broker,sock=gate_fixture(tmp_path,monkeypatch)
    try:
        for i in range(3):answer(broker,i)
        assert not (folder/'short_gate/frozen_candidate.json').exists()
        answer(broker,3);answer(broker,4)
        broker._response(dict(seq=5,ok=True,result={}))
        immutable_json(folder/'job_result.json',gate.finish(dict(returncode=0),True,None,{}))
        assert adapter_target.verify_freeze(w,folder.name)['prefix_states']==4
        assert [c['op'] for c in broker.commands].count('initialize')==1
    finally:gate.close();sock.close()


def test_diagnostic_suspicion_does_not_cancel_verified_target(tmp_path,monkeypatch):
    from tests.test_adapter_target_workflow import gate_fixture,answer,ToyInspector
    from clothbenchagent.contracts.strict_io import load
    original=ToyInspector.summary
    monkeypatch.setattr(ToyInspector,'summary',lambda self,n:dict(original(self,n),diagnostic_status='REVIEW_REQUIRED',flags=['synthetic suspicion']))
    w,folder,gate,broker,sock=gate_fixture(tmp_path,monkeypatch)
    try:
        for i in range(3):answer(broker,i)
        assert load(folder/'short_gate/decision.json')['status']=='SHORT_PASSED_CONTINUE_SAME_STATE'
        assert load(folder/'short_gate/report.json')['evidence']['audit']['flags']==['synthetic suspicion']
    finally:gate.close();sock.close()
