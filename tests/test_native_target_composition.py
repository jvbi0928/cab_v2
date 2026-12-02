"""Synthetic negative protocol tests, never real-model/physics success claims."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_repository_probes import synthetic,minimal_program
from clothbenchagent.repository_probe_fixtures import make_suite,_permutation
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.native_target_observation import StateWriter,evaluate,verified_stream,lines
from clothbenchagent.cipc_interface_probe import policy,target_policy,execution_settings
from clothbenchagent.native_probe_program import validate


def stream_fixture(tmp_path,defect=None):
    case=make_suite(tmp_path/'fixtures')[0];f=case['fixture']
    f.update(stationary_tolerance_m=1e-10,native_parameters={})
    obs=synthetic(case);identity=obs['identity'];output=tmp_path/'native';output.mkdir()
    writer=StateWriter(output,identity)
    for i,s in enumerate(obs['states']):
        if i:
            for j in range(len(s['velocities'])):
                if j not in case['expected']['fixed_ids']:s['velocities'][j]=[0.,-.1 if not (defect=='collapse' and i>=2) else -1e-7,0.]
        raw=dict(snapshot=dict(node_count=len(s['positions']),nodes=[dict(id=j,position=p,velocity=v,mass=m,body_force=b)
                for j,(p,v,m,b) in enumerate(zip(s['positions'],s['velocities'],s['masses'],s['forces']))],
            triangles=[[j]+t for j,t in enumerate(s['triangles'])],tetrahedra=[],
            constraints=[[j,c['vertex']]+c['target'] for j,c in enumerate(s['constraints'])],
            # Synthetic metric values, not actual solver measurements.
            step=dict(available=i>0,sequence=i,h=f['dt'],converged=True,iterations=3,residual=1e-5,tolerance=1e-3,stencils=[])),
            input=dict(parameters=dict(collision=False),rest_metric=[],material=[],mass_matrix=[],force=[]),
            trace=dict(process_integrator_calls=i))
        if defect=='pins' and i==2:
            s['constraints'][0]['vertex']=1
            raw['snapshot']['constraints'][0][1]=1
        if defect=='dt' and i==1:s['native_dt']*=2
        if defect=='material' and i==2:s['material']['density']['maximum']*=2
        if defect=='raw' and i==2:s['positions'][0][0]+=.1;raw['snapshot']['nodes'][0]['position']=list(case['expected']['vertices'][0])
        if defect=='drift' and i==2:
            s['positions'][case['expected']['fixed_ids'][0]][0]+=.0001
        if defect=='no_convergence' and i==2:raw['snapshot']['step']['converged']=False
        if defect=='missing' and i==2:continue
        writer.append(s,raw)
    writer.finish(True)
    return case,output,identity


def test_streamed_mapping_checks_are_not_scene_or_physics_acceptance(tmp_path):
    case,root,identity=stream_fixture(tmp_path)
    r=evaluate(case,root,identity,tmp_path/'report')
    assert r['status']=='TARGET_BINDING_VERIFIED'
    assert not r['scene_accepted'] and not r['physics_certified']
    assert r['states']==4 and r['diagnostic_status']=='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS'


@pytest.mark.parametrize('defect',['pins','dt','material','raw','drift','missing'])
def test_late_errors_and_missing_steps_do_not_disappear_in_final_frame(tmp_path,defect):
    case,root,identity=stream_fixture(tmp_path,defect)
    r=evaluate(case,root,identity,tmp_path/'report')
    assert r['status']=='BINDING_REJECTED' and r['issues'] and not r['scene_accepted']


@pytest.mark.parametrize('defect',['collapse','no_convergence'])
def test_motion_warning_blocks_promotion_without_calling_it_proven_physics_failure(tmp_path,defect):
    case,root,identity=stream_fixture(tmp_path,defect)
    r=evaluate(case,root,identity,tmp_path/'report')
    assert r['status']=='TARGET_BINDING_VERIFIED'
    assert r['diagnostic_status']=='REVIEW_REQUIRED' and r['flags'] and not r['scene_accepted']


def test_stream_hash_identity_and_truncation_are_not_accepted(tmp_path):
    case,root,identity=stream_fixture(tmp_path)
    with pytest.raises(ValueError,match='provenance'):list(verified_stream(root,dict(identity,run_id='another')))
    with (root/'states.jsonl').open('a') as out:out.write('{}\n')
    with pytest.raises(ValueError,match='changed'):list(verified_stream(root,identity))
    bad=tmp_path/'truncated';bad.write_text('{"unfinished":1}')
    with pytest.raises(ValueError,match='truncated'):list(lines(bad))


def test_spatial_correspondence_retains_exact_tolerance_and_rejects_ambiguity():
    points=[[i*.01,1.2,j*.01] for j in range(81) for i in range(81)]
    result=_permutation(points,list(reversed(points)))
    assert result[0]==len(points)-1 and result[len(points)-1]==0
    with pytest.raises(ValueError,match='unique'):_permutation([[0.,0.,0.],[0.,0.,0.]],[[0.,0.,0.],[0.,0.,0.]])
    assert _permutation([[1.,0.,0.]],[[1.+1e-8,0.,0.]])=={0:0}


def test_target_policy_adds_bounded_material_operands_not_a_scene_answer():
    assert set(target_policy()['fields'])-set(policy()['fields'])=={'s','kappa_s'}
    p=minimal_program();p['setup'].append(dict(op='set',field='s',value=dict(call='JGSL.Vector2d',args=[1.06,0])))
    validate(p,target_policy())
    with pytest.raises(ValueError):validate(p,policy())
    for key,bad in [('max_steps',401),('max_seconds',0),('max_memory_bytes',64*1024**3),('max_file_bytes',100*1024**3)]:
        grant=dict(mode='target_stream',max_steps=100,max_seconds=60,max_memory_bytes=4*1024**3,max_file_bytes=64*1024**2)
        grant[key]=bad
        with pytest.raises(ValueError):execution_settings(grant)


def test_target_context_has_no_old_scene_adapter_or_onboarding_instruction(tmp_path):
    from tests.test_repository_investigation import fixture
    from clothbenchagent.native_target_composition import context
    _,cat,_,_=fixture(tmp_path/'source')
    c=context(dict(original_text='A synthetic unit fixture, not B01'),cat,{},make_suite(tmp_path/'cases')[0],target_policy())
    assert c['task_type']=='native_target_composition' and c['response_json_schema']['properties']['schema_version']['const']=='native-target-proposal-v1'
    assert 'expected' not in c and 'PlanConstruction' not in json.dumps(c) and 'cipc_shell_driver' not in json.dumps(c)
    assert 'Do not write a full B01 driver' not in json.dumps(c)


def test_real_target_repairs_cannot_reset_by_aliasing_probe_stage(tmp_path,monkeypatch):
    from tests.test_shared_proposal_budget import shared_fixture,synthetic_child
    first,_=shared_fixture(tmp_path,'native_composition');synthetic_child(monkeypatch,first)
    c=dict(owner_task_identity='synthetic-test-task',skill_mode='off',agent_call_timeout_seconds=3)
    first.invoke(dict(c,task_type='native_target_composition'),'initial')
    first.invoke(dict(c,task_type='native_target_composition'),'repair')
    assert first.summary()['totals']['calls']==2
    with pytest.raises(ValueError,match='wrong shared budget stage'):
        first.invoke(dict(c,task_type='repository_interface_probe'),'disguised_onboarding')


def test_unaccepted_playback_notice_does_not_say_checks_passed():
    from tools.deliver_natural_scene import page
    result=page('synthetic',[],.02,'REVIEW_REQUIRED; scene not accepted')
    assert '工程检查通过' not in result and 'REVIEW_REQUIRED' in result


def test_native_vectors_are_read_at_known_indices_not_implicitly_iterated():
    from clothbenchagent.cipc_interface_probe import bounded_components
    class UncheckedNativeVector:
        indices=[]
        def __getitem__(self,i):
            # An unbounded list(value) would keep going and trip this proof.
            assert 0<=i<2
            self.indices.append(i)
            return [1.06,0.][i]
    v=UncheckedNativeVector()
    assert bounded_components(v,UncheckedNativeVector,2)==[1.06,0.]
    assert v.indices==[0,1]
    with pytest.raises(ValueError):bounded_components([1,2],UncheckedNativeVector,2)


def test_native_operation_trace_separates_guard_and_actual_completion():
    from clothbenchagent.native_probe_program import Program
    events=[]
    class Fake:
        def __init__(self,*args):pass
        def advance_one_time_step(self,dt):raise RuntimeError('synthetic native failure')
    p=Program(minimal_program(),policy(),{'Drivers.FEMDiscreteShellBase':Fake},{},{'dt':.02},
        lambda kind,name,args:events.append(('before',kind,name)),lambda kind,name:events.append(('after',kind,name)))
    p.setup()
    with pytest.raises(RuntimeError):p.advance()
    assert events[-1]==('before','advance','advance_one_time_step')
    assert ('after','set','dt') in events and ('after','advance','advance_one_time_step') not in events


def test_diagnostic_tail_is_bounded_and_preserves_partial_utf8(tmp_path):
    from clothbenchagent.process_receipt import bounded_tail
    p=tmp_path/'large.log';p.write_bytes(b'x'*100000+'末尾'.encode())
    assert bounded_tail(p,6)=='末尾'
    assert len(bounded_tail(p,100).encode())<=103
    with pytest.raises(ValueError):bounded_tail(p,1000000)


def test_fatal_native_crash_stops_without_spending_scene_repair_calls(tmp_path,monkeypatch):
    from tests.test_repository_investigation import fixture,read_fixture
    from clothbenchagent import native_target_composition as workflow
    repo,catalogue,reader,investigation=fixture(tmp_path/'source')
    proposal=dict(schema_version='native-target-proposal-v1',program=minimal_program(),rationale='Synthetic protocol test',
        source_refs=investigation['facts'][0]['source_refs'],gaps=[])
    class Synthetic:
        calls=0
        def invoke(self,c,key):self.calls+=1;return proposal
        def summary(self):return dict(calls=self.calls,origin='synthetic_unit_double')
    model=Synthetic()
    monkeypatch.setattr(workflow,'verify_authority',lambda *a:None)
    monkeypatch.setattr(workflow,'retained_call_evidence',lambda *a,**k:(read_fixture(reader),dict(origin='synthetic_unit_double')))
    def crash(*a,**k):raise workflow.FatalNativeCrash('synthetic fatal native signal')
    monkeypatch.setattr(workflow,'execute',crash)
    result=workflow.run(model,dict(original_text='Synthetic'),catalogue,{},make_suite(tmp_path/'cases')[0],target_policy(),
        tmp_path/'workflow',repo,tmp_path,tmp_path,dict(execution=dict(max_seconds=1)),3)
    assert result['status']=='NATIVE_PROCESS_CRASH_REVIEW_REQUIRED' and model.calls==1
    assert result['repair_proposals_used']==0 and not result['scene_accepted']
