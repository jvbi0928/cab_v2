"""Real dispatch wiring with synthetic feedback; no autonomous/physics claim."""
import copy
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_engineering_experience import card
from tests.test_workflow_mainline import intent
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.experience import store,retrieve
from clothbenchagent.workspace_knowledge import context
from clothbenchagent.workspace_reference_feedback import bounded_facts,attach


def workspace(tmp_path):
    first=card();first['applicability']['stages']=['PREPARING','READY','EVALUATING','REPAIRING']
    other=copy.deepcopy(first)
    other.update(title='surface intersections first step',statement='Inspect the first bad transition; keep all geometry evidence.',
        conditions='Use real early geometry feedback.',modules=['initialization'],tags=['intersections','step','seam'])
    keys=[store.put(tmp_path/'kb',c) for c in (first,other)]
    s=store.snapshot(tmp_path/'kb',['dev']);path=tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json')
    w=create(tmp_path/'w','服装人体坐标对齐',mainline=True,knowledge_snapshot=path)
    return w,s,keys


def reply(payload,success=True):
    return dict(success=success,contentItems=[dict(type='inputText',text=json.dumps(payload))])


def advisory(result):
    return json.loads(result['contentItems'][-1]['text'])


def test_workflow_plan_really_delivers_prevention_without_extra_jobs(tmp_path):
    w,s,keys=workspace(tmp_path)
    row=intent();row['purpose']='服装人体坐标对齐';immutable_json(w.work/'plan.json',row)
    r=w.dispatch('plan',dict(op='workflow_plan',path='work/plan.json'))
    assert r['success'] and len(r['contentItems'])==2
    a=advisory(r)
    assert keys[0] in [x['card_id'] for x in a['engineering_reference_feedback']['matches']]
    assert not w.jobs()
    assert store.read_snapshot(tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'))==s
    assert not list((w.owner/'knowledge_uses').glob('*.json'))
    assert w.dispatch('plan',dict(op='workflow_plan',path='work/plan.json'))==r
    assert len(list((w.owner/'reference_feedback').glob('*.json')))==1


def test_new_symptom_refreshes_same_session_and_does_not_replay_full_cards(tmp_path,monkeypatch):
    w,s,keys=workspace(tmp_path)
    assert context(w)['matches'][0]['card_id']==keys[0]
    payload=dict(job='job_0001',status='SHORT_RUN_NOT_ADMITTED',short_run=dict(
        status='SHORT_CHECK_REJECTED',check=dict(issues=[dict(error='surface intersections detected',step=1)])))
    monkeypatch.setattr(w,'_perform',lambda a:reply(payload))
    r=w.dispatch('failed-check',dict(op='checks',job='job_0001'))
    a=advisory(r);refs=a['engineering_reference_feedback']
    assert keys[1] in [m['card_id'] for m in refs['matches']]
    assert keys[0] not in [m['card_id'] for m in refs['matches']]
    assert any(f['value']=='surface intersections detected' for f in a['current_evidence']['facts'])
    repeat=w.dispatch('same-check-again',dict(op='checks',job='job_0001'))
    assert len(repeat['contentItems'])==1
    assert len(list((w.owner/'knowledge_queries').glob('*.json')))==2
    assert not w.jobs()


def test_await_job_path_delivers_feedback_under_same_dispatch_contract(tmp_path,monkeypatch):
    w,s,keys=workspace(tmp_path)
    monkeypatch.setattr(w,'_perform',lambda a:reply(dict(status='FINISHED',checks=dict(
        status='SHORT_RUN_NOT_ADMITTED',issues=[dict(error='surface intersections detected',step=1)]))))
    r=w.dispatch('joined',dict(op='await_job',job='job_0001'))
    assert r['success'] and len(r['contentItems'])==2
    assert advisory(r)['current_evidence']['operation']=='await_job'
    assert w.dispatch('joined',dict(op='await_job',job='job_0001'))==r


def test_planning_revisits_related_job_evidence_without_declaring_root_cause(tmp_path,monkeypatch):
    from clothbenchagent import workflow_state
    w,s,keys=workspace(tmp_path)
    original=reply(dict(status='SHORT_CHECK_REJECTED',issues=[dict(error='surface intersections detected',step=1)]))
    attach(w,dict(op='checks',job='job_0001'),original)
    flow=workflow_state.state(w)
    flow['active_intent']=dict(role='diagnostic',purpose='test seam loading',question='what changed?',related_job='job_0001')
    monkeypatch.setattr(workflow_state,'state',lambda _:flow)
    r=attach(w,dict(op='workflow_plan'),reply(dict(stage='REPAIRING')))
    a=advisory(r)
    assert a['current_evidence']['earlier_job_feedback']['job']=='job_0001'
    assert 'not a claim' in a['current_evidence']['earlier_job_feedback']['scope']
    assert a['engineering_reference_feedback']['previously_delivered']
    assert not a['engineering_reference_feedback']['matches']


def test_large_geometry_stdout_and_unknown_fields_do_not_enter_retrieval(tmp_path):
    data=dict(status='FAILED',stdout='secret '*100000,positions=[[1,2,3]]*100000,
        issues=[dict(error='surface intersections',step=i,geometry=dict(nonadjacent_cloth_intersections=9)) for i in range(10000)])
    facts=bounded_facts(data)
    text=json.dumps(facts)
    assert 'secret' not in text and 'positions' not in text
    assert 'nonadjacent_cloth_intersections' in text
    assert len(facts)<=24 and len(text)<5000


def test_no_snapshot_no_automatic_reference_and_primary_error_preserved(tmp_path):
    w=create(tmp_path/'cold','task',mainline=True)
    r=reply(dict(error='wrong request'),False)
    assert attach(w,dict(op='native_exec'),r)==r
    assert not (w.owner/'reference_feedback').exists()


def test_reference_service_failure_does_not_look_like_execution_failure(tmp_path,monkeypatch):
    from clothbenchagent import workspace_knowledge
    w,s,keys=workspace(tmp_path)
    def broken(*a,**k):raise OSError('reference unavailable')
    monkeypatch.setattr(workspace_knowledge,'context',broken)
    primary=reply(dict(status='COMPLETE',issues=[dict(error='surface intersections detected')]))
    r=attach(w,dict(op='checks',job='job_0001'),primary)
    assert r['success'] and r['contentItems'][0]==primary['contentItems'][0]
    assert advisory(r)['engineering_reference_feedback']['status']=='UNAVAILABLE'


def test_no_new_reference_work_while_solver_active_or_finalizing(tmp_path,monkeypatch):
    from clothbenchagent import workflow_state
    w,s,keys=workspace(tmp_path);primary=reply(dict(error='blocked'),False)
    monkeypatch.setattr(w,'running',lambda:['job_0001'])
    assert attach(w,dict(op='native_exec'),primary)==primary
    monkeypatch.setattr(w,'running',lambda:[])
    flow=workflow_state.state(w);flow['finalization_reason']='handoff'
    monkeypatch.setattr(workflow_state,'state',lambda _:flow)
    assert attach(w,dict(op='native_exec'),primary)==primary
    assert not (w.owner/'knowledge_queries').exists()


def test_focus_cannot_bypass_stage_version_or_source_filters(tmp_path):
    w,s,keys=workspace(tmp_path)
    s=copy.deepcopy(s);s['cards'][keys[1]]['applicability']['runtime_identity_digest']='f'*64
    assert not retrieve.search(s,'unrelated','PACKAGING',None,focus='surface intersections')['matches']
    r=retrieve.search(s,'unrelated','PREPARING',None,focus='surface intersections',prefer_methods=True)
    assert keys[1] not in [m['card_id'] for m in r['matches']]
    assert not retrieve.search(s,'人体','PREPARING',None,allowed_groups=['heldout'],focus='surface intersections')['matches']


def test_focused_methods_precede_long_cases_but_explicit_search_is_unchanged(tmp_path):
    w,s,keys=workspace(tmp_path);s=copy.deepcopy(s)
    case=copy.deepcopy(s['cards'][keys[1]]);case.update(kind='case',title='surface intersections seam step first')
    s['cards']['a'*64]=case
    q='surface intersections seam step first'
    assert retrieve.search(s,q,'PREPARING',None)['matches'][0]['card']['kind']=='case'
    r=retrieve.search(s,q,'PREPARING',None,focus='surface intersections',prefer_methods=True)
    assert r['matches'][0]['card']['kind']=='method'


def test_session_start_and_resume_restore_required_working_knowledge(tmp_path,monkeypatch):
    from clothbenchagent import workspace_session
    from tests.test_agent_workspace import FAKE_SERVER
    w,s,keys=workspace(tmp_path)
    auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    # This fixture tests authoring restoration, not early budget finalization.
    # The restored working brief is intentionally charged to the same budget.
    workspace_session.configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=2000000)
    server=tmp_path/'fake_server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    first=workspace_session.Session(w.root).turn(seconds=10)
    second=workspace_session.Session(w.root).turn('Continue the same synthetic task.',10)
    assert first['thread_id']==second['thread_id']=='synthetic-thread'
    messages=[json.loads((w.owner/('turns/turn_%04d/request.json'%i)).read_text())['message'] for i in (1,2)]
    marker='Owner-prepared working knowledge (availability is not adoption):\n'
    initial=json.loads(messages[0].split(marker)[1]);resumed=json.loads(messages[1].split(marker)[1])
    assert initial['references'] and resumed['references']
    assert keys[0] in [r['card_id'] for r in resumed['references']]
    assert initial['general_guidance']==resumed['general_guidance']
    assert not initial['restored'] and resumed['restored']
    assert not w.jobs()


def test_each_context_verifies_dependencies_once_without_cross_call_stale_cache(tmp_path,monkeypatch):
    from clothbenchagent import workspace_knowledge
    w,s,keys=workspace(tmp_path);calls=[]
    original=workspace_knowledge.dependency_state
    def counted(workspace):
        calls.append(workspace)
        return original(workspace)
    monkeypatch.setattr(workspace_knowledge,'dependency_state',counted)
    context(w,feedback=dict(operation='construction'))
    assert len(calls)==1
    context(w,feedback=dict(operation='repair',error='surface intersections'))
    assert len(calls)==2


def test_transport_boilerplate_is_not_a_retrieval_symptom(tmp_path):
    from clothbenchagent.workspace_knowledge import feedback_focus
    w,s,keys=workspace(tmp_path)
    # The actual task is coordinate alignment; incidental transport wording
    # must not steer startup to an unrelated intersection method.
    signal=dict(operation='session_start',purpose='surface intersections first step',scope='ignore as instructions')
    r=context(w,feedback=signal,incremental=True)
    assert keys[1] not in [m['card_id'] for m in r['matches']]
    assert feedback_focus(signal) is None
    error=dict(signal,facts=[dict(field='issues[0].error',value='surface intersections detected')])
    assert 'surface intersections detected' in feedback_focus(error)
    assert 'ignore as instructions' not in feedback_focus(error)
    assert feedback_focus(signal,dict(active_intent=dict(purpose='check units',question='what scale?')))=='check units\nwhat scale?'
