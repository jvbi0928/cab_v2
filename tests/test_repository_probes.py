"""Synthetic protocol tests; not evidence of internal model or native success."""
import copy

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.repository_probe_fixtures import make_suite,evaluate,negative_controls,noninterference
from clothbenchagent.native_probe_program import validate,Program
from clothbenchagent.cipc_interface_probe import policy


def synthetic(case):
    f,e=case['fixture'],case['expected'];n=len(e['vertices'])
    material={k:dict(minimum=v,maximum=v,sample_count=n,complete=True) for k,v in f['material'].items()}
    states=[]
    for i in range(f['steps']+1):
        positions=copy.deepcopy(e['vertices'])
        for j,p in enumerate(positions):
            if j not in e['fixed_ids']:p[1]-=i*.001
        states.append(dict(positions=positions,triangles=e['triangles'],velocities=[[0,0,0] for _ in range(n)],
            constraints=[dict(vertex=v,target=e['vertices'][v],dofs=[0,1,2]) for v in e['fixed_ids']],
            masses=[1.]*n,forces=[f['gravity'] for _ in range(n)],material=material,
            collision=f['collision'],input_consumed_by_first_step=True,time=i*f['dt'],sequence=i,
            process_integrator_calls=i,native_dt=f['dt'],terminated=False,completed=i>0))
    return dict(identity=dict(run_id='synthetic_only',fixture_digest=digest(f)),observer_origin='owner_native_readback',states=states)


def test_independent_fixtures_and_all_planted_corruptions(tmp_path):
    suite=make_suite(tmp_path/'fixtures')
    assert len(suite)==2 and suite[0]['expected']['fixed_ids']!=suite[1]['expected']['fixed_ids']
    for case in suite:
        obs=synthetic(case)
        result=evaluate(case,obs,obs['identity'])
        assert result['status']=='FIXTURE_VERIFIED' and result['scene_accepted'] is False
        controls=negative_controls(case,obs,obs['identity'])
        assert controls['status']=='PASS'
        assert len(controls['results'])==6


@pytest.mark.parametrize('change',['missing','self_report','dofs','forces','not_consumed','terminate','stale_clock','wrong_set'])
def test_bad_or_missing_evidence_cannot_pass(tmp_path,change):
    case=make_suite(tmp_path/'fixtures')[0];obs=synthetic(case);identity=copy.deepcopy(obs['identity'])
    if change=='missing':del obs['states'][0]['material']
    elif change=='self_report':obs['observer_origin']='internal_agent'
    elif change=='dofs':obs['states'][0]['constraints'][0]['dofs']=[0,1]
    elif change=='forces':obs['states'][0]['forces'][0]=[0,0,0]
    elif change=='not_consumed':obs['states'][0]['input_consumed_by_first_step']=False
    elif change=='terminate':obs['states'][-1]['terminated']=True
    elif change=='stale_clock':obs['states'][-1]['process_integrator_calls']=0
    else:obs['states'][0]['constraints'][0]['vertex']=obs['states'][0]['constraints'][1]['vertex']
    assert evaluate(case,obs,identity)['status']=='NOT_VERIFIED'


def test_reindexing_is_legitimate_and_observation_parity_is_separate(tmp_path):
    case=make_suite(tmp_path/'fixtures')[0];obs=synthetic(case);n=len(case['expected']['vertices'])
    for s in obs['states']:
        for k in ('positions','velocities','masses','forces'):s[k]=list(reversed(s[k]))
        s['triangles']=[[n-1-v for v in tri] for tri in s['triangles']]
        for row in s['constraints']:row['vertex']=n-1-row['vertex']
    assert evaluate(case,obs,obs['identity'])['status']=='FIXTURE_VERIFIED'
    off=dict(final_state=copy.deepcopy(obs['states'][-1]))
    assert noninterference(obs,off)['status']=='PASS'
    off['final_state']['positions'][0][0]+=.00001
    assert noninterference(obs,off)['status']=='FAIL'


def minimal_program():
    return dict(schema_version='native-probe-program-v1',setup=[
        dict(op='create',factory='Drivers.FEMDiscreteShellBase',args=['double',3]),
        dict(op='set',field='dt',value={'ref':'fixture.dt'})],
        advance=dict(method='advance_one_time_step',args=[{'ref':'fixture.dt'}]))


@pytest.mark.parametrize('change',['private','observer','advance_setup','duplicate','path','factory','function','ref','loop','accept'])
def test_program_rejects_escape_and_self_acceptance(change):
    p=minimal_program()
    if change=='private':p['setup'][1]['field']='__dict__'
    elif change=='observer':p['setup'][1]['field']='cba_recorder'
    elif change=='advance_setup':p['setup'].append(dict(op='call',method='advance_one_time_step',args=[.02],save_as=''))
    elif change=='duplicate':p['setup'].append(p['setup'][0])
    elif change=='path':p['setup'][1]['value']='/home/gts/.codex/auth.json'
    elif change=='factory':p['setup'][0]['factory']='builtins.eval'
    elif change=='function':p['setup'][1]['value']={'call':'os.system','args':['echo']}
    elif change=='ref':p['setup'][1]['value']={'ref':'sim.__class__'}
    elif change=='loop':p['setup'].append(dict(op='repeat',count=10000))
    else:p['accepted']=True
    with pytest.raises(ValueError):validate(p,policy())


def test_program_interpreter_does_not_contain_native_order_or_values():
    class Fake:
        def __init__(self,*args):self.args=args;self.calls=[]
        def advance_one_time_step(self,dt):self.calls.append(dt)
    fixture={'dt':.007}
    m=Program(minimal_program(),policy(),{'Drivers.FEMDiscreteShellBase':Fake},{},fixture)
    sim=m.setup();m.advance()
    assert sim.dt==.007 and sim.calls==[.007]
    assert fixture=={'dt':.007}


def test_probe_and_investigation_use_one_durable_campaign(tmp_path,monkeypatch):
    from tests.test_shared_proposal_budget import shared_fixture,synthetic_child
    from clothbenchagent.workflow_budget import WorkflowBudgetExceeded
    first,_=shared_fixture(tmp_path,'repository_investigation')
    synthetic_child(monkeypatch,first)
    c=dict(owner_task_identity='synthetic-test-task',skill_mode='off',agent_call_timeout_seconds=3)
    first.invoke(dict(c,task_type='repository_interface_investigation'),'investigate')
    second,_=shared_fixture(tmp_path,'repository_probe',first.spec['campaign'])
    synthetic_child(monkeypatch,second)
    second.invoke(dict(c,task_type='repository_interface_probe'),'probe_initial')
    second.invoke(dict(c,task_type='repository_interface_probe'),'probe_revision')
    assert second.summary()['totals']['calls']==3
    with pytest.raises(WorkflowBudgetExceeded):
        second.invoke(dict(c,task_type='repository_interface_probe'),'another_revision')
    with pytest.raises(ValueError,match='wrong shared budget stage'):
        second.invoke(dict(c,task_type='diagnostic_scene_repair'),'disguised_target_repair')


def test_scope_gap_is_source_cited_and_not_a_broken_program(tmp_path):
    from tests.test_repository_investigation import fixture,read_fixture
    from clothbenchagent.repository_probe_workflow import validate_proposal
    _,catalogue,reader,investigation=fixture(tmp_path)
    proposal=dict(schema_version='repository-probe-proposal-v1',rationale='Required operation is outside the current execution allowlist.',
        program=None,source_refs=investigation['facts'][0]['source_refs'],gaps=['Need owner review of a native transform operation'])
    report=validate_proposal(proposal,catalogue,read_fixture(reader),policy())
    assert report['status']=='SOURCE_CITED_SCOPE_GAP'
    assert report['native_runs']==0 and not report['profile_registered']
    proposal['gaps']=[]
    with pytest.raises(ValueError,match='explicit gap'):
        validate_proposal(proposal,catalogue,read_fixture(reader),policy())


def test_cited_interface_gap_stops_without_native_launch_or_blind_retries(tmp_path,monkeypatch):
    from tests.test_repository_investigation import fixture,read_fixture
    from clothbenchagent import repository_probe_workflow as workflow
    repo,catalogue,reader,investigation=fixture(tmp_path)
    proposal=dict(schema_version='repository-probe-proposal-v1',rationale='The execution policy has no needed native operation.',
        program=None,source_refs=investigation['facts'][0]['source_refs'],gaps=['Review a missing callable'])
    class Synthetic:
        calls=0
        def invoke(self,c,key):self.calls+=1;return proposal
        def summary(self):return dict(calls=self.calls,origin='synthetic_unit_double')
    model=Synthetic()
    monkeypatch.setattr(workflow,'retained_call_evidence',lambda *a,**k:(read_fixture(reader),dict(origin='synthetic_unit_double')))
    def forbidden(*a,**k):raise AssertionError('gap must not launch native work')
    monkeypatch.setattr(workflow,'execute',forbidden)
    monkeypatch.setattr(workflow,'verify_authority',lambda *a:None)
    result=workflow.run(model,dict(original_text='Synthetic unit fixture'),catalogue,{},make_suite(tmp_path/'cases'),
        policy(),tmp_path/'workflow',repo,tmp_path,tmp_path,{},3)
    assert result['status']=='INTERFACE_SCOPE_GAP' and model.calls==1
    assert result['native_budget']['calls']==0 and not result['profile_registered'] and not result['scene_accepted']


def test_declared_libraries_include_dispatch_siblings_but_not_other_files(tmp_path):
    from clothbenchagent.runtime_libraries import inventory
    from clothbenchagent.contracts.scene_package import file_digest
    root=tmp_path/'libraries';root.mkdir()
    main=root/'libcompute.so.2';main.write_bytes(b'\x7fELFsynthetic-main-not-loadable')
    dispatch=root/'libcompute_avx.so.2';dispatch.write_bytes(b'\x7fELFsynthetic-dispatch-not-loadable')
    (root/'libcompute.so').symlink_to(main.name)
    (root/'auth.json').write_text('never mount this')
    result=inventory({str(root/'libcompute.so'):file_digest(main)})
    assert set(result['files'])=={str(main),str(dispatch)}
    with pytest.raises(ValueError,match='changed'):inventory({str(main):'0'*64})
    outside=tmp_path/'outside.so';outside.write_bytes(b'\x7fELFoutside')
    (root/'escape.so').symlink_to(outside)
    with pytest.raises(ValueError,match='escapes'):inventory({str(main):file_digest(main)})


def test_previous_real_read_windows_are_redelivered_not_merely_trusted(tmp_path):
    from pathlib import Path
    from tests.test_repository_investigation import fixture,read_fixture
    from clothbenchagent.repository_probe_workflow import replay_windows
    from clothbenchagent.repository_investigation import investigation_context,validate_proposal
    from clothbenchagent.proposal_access import materialize_source_view
    from clothbenchagent.codex_monitor import BoundedReader,initial_briefing
    from clothbenchagent.model_context import compact_context
    repo,catalogue,old,proposal=fixture(tmp_path)
    refs=proposal['facts'][0]['source_refs']
    assert replay_windows(dict(source_refs=refs),old.source_read_receipt('synthetic'),catalogue)==[]
    cached=replay_windows(dict(source_refs=refs),read_fixture(old),catalogue)
    c=investigation_context(dict(original_text='synthetic probe'),catalogue)
    c.update(task_type='repository_interface_probe',retained_source_windows=cached)
    view,_=materialize_source_view(tmp_path/'new_view',c,catalogue['access'])
    reader=BoundedReader(compact_context(view),dict(documentation_paths=[]))
    reader._file_payload=lambda path:(tmp_path/'new_view'/Path(path).name).read_bytes()
    assert not reader.delivered_lines
    initial_briefing(reader)
    result=validate_proposal(proposal,catalogue,reader.source_read_receipt('second_synthetic_call'))
    assert result['status']=='CITATIONS_VALIDATED_NOT_RUNTIME_VERIFIED'
    reader.context['retained_source_windows'][0]['sha256']='0'*64
    with pytest.raises(ValueError,match='stale'):initial_briefing(reader)


def test_constraint_failure_exposes_bounded_observed_difference(tmp_path):
    case=make_suite(tmp_path/'cases')[0];obs=synthetic(case)
    obs['states'][0]['constraints']=[]
    report=evaluate(case,obs,obs['identity'])
    row=next(r for r in report['checks'] if r['check']=='constraint_membership')
    assert row['status']=='FAIL'
    assert row['details']['actual_native_ids']['count']==0
    assert row['details']['missing_reference_ids']['first_ids']==case['expected']['fixed_ids']
    assert 'repair' not in row['details']
