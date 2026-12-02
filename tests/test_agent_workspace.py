"""Programming-tool boundary tests. Synthetic model tests are labelled as such."""
import copy
import json
import os
from pathlib import Path
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.agent_workspace import create,Workspace,relative_path,inventory
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.workspace_session import configure,Session,model_command,SerialToolBudget,UsageEpoch,ObservedSessionBudget
from clothbenchagent.workspace_job import sandbox_command,check_work_limits


def bench(tmp_path,**limits):
    source=tmp_path/'native';source.mkdir();(source/'api.py').write_text('def convert(x):\n    return x * 7\n')
    return create(tmp_path/'trial','Synthetic coding infrastructure test, not a scene.',{'example':str(source)},limits)


def invoke(work,key,**args):
    result=work.dispatch(key,args)
    return result,json.loads(result['contentItems'][0]['text'])


def test_edit_read_and_idempotent_tool_replay_with_source_provenance(tmp_path):
    w=bench(tmp_path)
    args=dict(op='write',path='work/driver.py',content='print(7)\n',expected_sha256=None)
    first=w.dispatch('write',args)
    assert first['success'] and w.dispatch('write',args)==first
    result,row=invoke(w,'read',op='read',path='work/driver.py')
    assert row['text']=='1: print(7)' and row['sha256']==file_digest(w.work/'driver.py')
    bad=dict(args,content='overwrite')
    with pytest.raises(ValueError,match='identity reused'):w.dispatch('write',bad)
    result,row=invoke(w,'stale',**bad)
    assert not result['success'] and 'edit base changed' in row['error']
    result,row=invoke(w,'update',**dict(bad,expected_sha256=file_digest(w.work/'driver.py')))
    assert result['success']
    result,row=invoke(w,'source',op='read',path='source/example/api.py')
    assert row['sha256']==w.authority['source_inventory']['example/api.py']['sha256']
    assert not w.authority['scene_accepted']


@pytest.mark.parametrize('path',['../owner/authority.json','/etc/passwd','work/../owner/a','work//x','work/./x','work\\x'])
def test_traversal_and_noncanonical_paths_rejected(path):
    with pytest.raises(ValueError):relative_path(path)


@pytest.mark.parametrize('path',['owner/authority.json','source/example/api.py'])
def test_candidate_cannot_write_authority_or_source(tmp_path,path):
    w=bench(tmp_path);before=digest(w.authority)
    result,row=invoke(w,'bad',op='write',path=path,content='changed',expected_sha256=None)
    assert not result['success'] and digest(w.authority)==before
    w.verify()


def test_no_overwrite_after_unknown_partial_tool_call(tmp_path):
    w=bench(tmp_path);folder=w.owner/'tools'/digest('inflight');folder.mkdir()
    args=dict(op='write',path='work/file',content='x',expected_sha256=None)
    immutable_json(folder/'request.json',dict(call_id='inflight',arguments=args))
    with pytest.raises(ValueError,match='unsettled'):w.dispatch('inflight',args)
    assert not (w.work/'file').exists()


def test_source_snapshot_does_not_follow_later_external_changes(tmp_path):
    w=bench(tmp_path);(tmp_path/'native/api.py').write_text('changed outside the frozen source snapshot')
    w.verify()
    assert 'return x * 7' in (w.root/'source/example/api.py').read_text()
    (w.root/'source/example/api.py').write_text('altered snapshot')
    with pytest.raises(ValueError,match='snapshot changed'):w.verify()


def test_symlinks_and_special_files_are_never_inspected_or_hashed(tmp_path):
    w=bench(tmp_path);(w.work/'leak').symlink_to(w.owner/'authority.json')
    result,row=invoke(w,'read',op='read',path='work/leak')
    assert not result['success']
    with pytest.raises(ValueError):inventory(w.work,w.limits)
    with pytest.raises(ValueError):check_work_limits(w)


def test_native_source_snapshots_reject_symlinks(tmp_path):
    source=tmp_path/'native';source.mkdir();(source/'escape.py').symlink_to('/etc/passwd')
    with pytest.raises(ValueError,match='redirected'):create(tmp_path/'trial','test',{'native':str(source)})


def test_tool_call_and_write_inventory_limits_are_cumulative(tmp_path):
    w=bench(tmp_path,max_tool_calls=2,max_work_bytes=4)
    r,_=invoke(w,'large',op='write',path='work/x',content='12345',expected_sha256=None)
    assert not r['success']
    r,_=invoke(w,'small',op='write',path='work/x',content='1234',expected_sha256=None)
    assert r['success']
    with pytest.raises(ValueError,match='tool budget'):invoke(w,'third',op='read',path='work/x')


def test_unknown_job_blocks_duplicate_launch_and_edit(tmp_path):
    w=bench(tmp_path);p=w.owner/'jobs/job_0001';p.mkdir()
    immutable_json(p/'spec.json',dict(seconds=5))
    r,_=invoke(w,'edit',op='write',path='work/x',content='x',expected_sha256=None)
    assert not r['success'] and w.running()==['job_0001']
    with pytest.raises(ValueError,match='unresolved'):w.start_job(['python3','-c','pass'],1)


def test_running_job_does_not_block_readonly_source_investigation(tmp_path):
    w=bench(tmp_path);p=w.owner/'jobs/job_0001';p.mkdir()
    immutable_json(p/'spec.json',dict(seconds=5))
    r,row=invoke(w,'source-active',op='read',path='source/example/api.py')
    assert r['success'] and 'return x * 7' in row['text']
    r,row=invoke(w,'work-active',op='read',path='work/x')
    assert not r['success'] and 'active or unresolved' in row['error']


def test_development_budget_does_not_interrupt_on_prediction_but_keeps_total():
    b=ObservedSessionBudget(100000);b.start(16000);b.released(1000000)
    assert b.forecast()['projected_tokens']>b.allowance
    assert b.reason(before_tool=True) is None
    b.update(dict(total=counter(100000),last=counter(100000)))
    assert b.reason()=='observed_session_token_limit'
    with pytest.raises(ValueError):b.update(dict(total=counter(99999),last=counter(99999)))


def test_candidate_command_mounts_neither_owner_nor_credentials(tmp_path):
    w=bench(tmp_path);c=sandbox_command(w,dict(argv=['/usr/bin/python3','driver.py']))
    assert '--unshare-all' in c
    assert str(w.owner) not in c and '/home/gts/.codex/auth.json' not in c
    assert c[-3:]==['--','/usr/bin/python3','driver.py']
    assert str(w.root/'source') in c and str(w.work) in c


def test_search_is_bounded_and_explicitly_navigation(tmp_path):
    w=bench(tmp_path)
    r,row=invoke(w,'search',op='search',path='source',query='convert')
    assert r['success'] and row['matches'][0]['path']=='source/example/api.py'
    assert 'not complete source proof' in row['scope']


def test_read_paginates_oversized_requests_and_explains_invalid_start(tmp_path):
    w=bench(tmp_path);(w.work/'long.py').write_text('\n'.join('line '+str(i) for i in range(350)))
    r,row=invoke(w,'page',op='read',path='work/long.py',count=400)
    assert r['success'] and row['requested_count']==400 and row['returned_count']==200
    assert row['start']==1 and row['next_line']==201 and row['text'].splitlines()[-1]=='200: line 199'
    r,row=invoke(w,'next',op='read',path='work/long.py',start=201,count=400)
    assert r['success'] and row['returned_count']==150 and row['next_line'] is None
    r,row=invoke(w,'zero',op='read',path='work/long.py',start=0)
    assert not r['success'] and row['help']['field']=='arguments.start'
    assert row['help']['expected']['minimum']==1


def test_exec_argument_byte_bounds_are_explicit(tmp_path):
    w=bench(tmp_path)
    for argv in (['x'*65537],['\u6d4b'*22000],['x'*65536]*3,[12]):
        with pytest.raises(ValueError,match='64 KiB'):w.start_job(argv,1)
    assert not w.jobs()


def test_model_per_turn_allowance_is_explicit_but_session_capped(tmp_path):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    with pytest.raises(ValueError,match='bounded'):configure(w,cli='/usr/bin/python3',auth_file=str(auth),tokens_per_turn=0)
    cfg=configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=600000,tokens_per_turn=750000)
    assert cfg['tokens_per_turn']==cfg['max_tokens']==600000


def counter(total):
    return dict(inputTokens=total-100,outputTokens=100,cachedInputTokens=0,reasoningOutputTokens=0,totalTokens=total)


def test_serial_tool_batches_do_not_invent_a_model_request_for_each_write():
    budget=SerialToolBudget(750000);budget.start(16000)
    previous=0
    # Real v2's observed batch sizes/totals, without code or model output.
    trace=[(2,11362),(1,22843),(2,36042),(4,50081),(1,64424),(1,78865),
        (1,95741),(1,112769),(1,129885),(1,147978),(2,166317),(1,184841)]
    for tools,total in trace:
        for _ in range(tools):
            assert budget.reason(before_tool=True) is None
            budget.released(2000)
        assert len(budget.pending)<=2
        budget.update(dict(total=counter(total),last=counter(total-previous)))
        previous=total
    assert budget.input+budget.output==184841
    assert budget.reason(before_tool=True) is None and budget.forecast()['projected_tokens']<350000


def test_serial_batches_keep_unsettled_bytes_and_duplicate_usage_does_not_refund():
    budget=SerialToolBudget(100000);budget.start(16000)
    budget.released(1000);budget.released(2000)
    assert budget.pending==[0,3000]
    usage=dict(total=counter(20000),last=counter(20000));budget.update(usage)
    assert budget.pending==[3000]
    budget.released(1000);before=budget.forecast()
    budget.update(usage)
    assert budget.forecast()==before
    budget.released(2000)
    assert budget.pending==[3000,6000]
    budget.released(100000)
    assert budget.reason(before_tool=True)=='insufficient_reserve_for_next_model_response'
    with pytest.raises(ValueError):budget.released(-1)


def test_actual_image_tool_payload_is_bound_to_file(tmp_path):
    from PIL import Image
    w=bench(tmp_path);Image.new('RGB',(2,2),'blue').save(str(w.work/'preview.png'))
    result=w.dispatch('image',dict(op='image',path='work/preview.png'))
    assert result['success'] and result['contentItems'][1]['type']=='inputImage'
    assert result['contentItems'][1]['imageUrl'].startswith('data:image/png;base64,')
    assert json.loads(result['contentItems'][0]['text'])['sha256']==file_digest(w.work/'preview.png')


FAKE_SERVER='''import sys,json,pathlib
counter=pathlib.Path(sys.argv[1]); n=int(counter.read_text()) if counter.exists() else 0
def send(x): print(json.dumps(x),flush=True)
for line in sys.stdin:
 r=json.loads(line); m=r.get('method'); i=r.get('id')
 if m=='initialize':send({'id':i,'result':{}})
 elif m in ('thread/start','thread/resume'):send({'id':i,'result':{'thread':{'id':'synthetic-thread'}}})
 elif m=='turn/start':
  n+=1;counter.write_text(str(n));turn='synthetic-turn-'+str(n)
  send({'id':i,'result':{'turn':{'id':turn}}})
  send({'method':'turn/started','params':{'turn':{'id':turn}}})
  total={'inputTokens':100,'outputTokens':10,'cachedInputTokens':0,'reasoningOutputTokens':0,'totalTokens':110}
  last={'inputTokens':100,'outputTokens':10,'cachedInputTokens':0,'reasoningOutputTokens':0,'totalTokens':110}
  send({'method':'thread/tokenUsage/updated','params':{'threadId':'synthetic-thread','turnId':turn,'tokenUsage':{'total':total,'last':last}}})
  send({'method':'item/completed','params':{'item':{'type':'agentMessage','phase':'final_answer','text':'Synthetic protocol fixture only'}}})
  send({'method':'turn/completed','params':{'turn':{'id':turn,'status':'completed'}}})
'''


def test_persistent_session_resume_keeps_identity_and_cumulative_usage(tmp_path,monkeypatch):
    from clothbenchagent import workspace_session
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=100000)
    server=tmp_path/'fake_server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    first=Session(w.root).turn(seconds=10);second=Session(w.root).turn('Continue synthetic protocol test.',10)
    assert first['status']==second['status']=='AGENT_TURN_COMPLETE'
    assert not first['resumed'] and second['resumed']
    assert first['thread_id']==second['thread_id']=='synthetic-thread'
    assert second['usage']['total_tokens']==220 and first['usage']['total_tokens']==110
    assert not first['scene_accepted'] and not second['scene_accepted']


def test_task_automatically_resumes_same_thread_without_refunding_unknown_tail(tmp_path,monkeypatch):
    from clothbenchagent import workspace_session
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=250000,tokens_per_turn=100000)
    script=FAKE_SERVER.replace("'inputTokens':100", "'inputTokens':90000 if n==1 else 1000")
    script=script.replace("'totalTokens':110", "'totalTokens':(90000 if n==1 else 1000)+10")
    server=tmp_path/'fake_server.py';server.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    result=Session(w.root).run_task(seconds=10)
    assert result['status']=='AGENT_TASK_COMPLETE' and len(result['turns'])==2
    first,last=result['turns']
    assert first['interrupted']=='live_token_stop_line' and last['resumed']
    assert first['thread_id']==last['thread_id']=='synthetic-thread'
    assert result['usage']['total_tokens']==91020 and not result['usage_complete']
    assert result['unknown_token_reserve']==9990
    second=json.loads((w.owner/'turns/turn_0002/request.json').read_text())
    assert second['prior_unknown_token_reserve']==9990 and second['observed_tokens_before']==90010
    assert not (w.work/'driver.py').exists() and not result['scene_accepted']


@pytest.mark.parametrize('policy,continues',[('observed_session',False),('observed_development',True)])
def test_wall_clock_interruption_keeps_unknown_cost_but_development_can_resume(tmp_path,monkeypatch,policy,continues):
    """Synthetic protocol process reproduces the actual long-task deadlock.

    No real model and no simulation: first turn has usage then acknowledges a
    requested interrupt; the next process resumes the SAME thread and finishes.
    """
    from clothbenchagent import workspace_session
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=100000,token_policy=policy)
    script=FAKE_SERVER.replace("  send({'method':'item/completed'", "  if n==1:continue\n  send({'method':'item/completed'")
    script+=" elif m=='turn/interrupt':\n  send({'id':i,'result':{}})\n  send({'method':'turn/completed','params':{'turn':{'id':turn,'status':'interrupted'}}})\n"
    server=tmp_path/'fake_server.py';server.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    result=Session(w.root).run_task(seconds=1)
    assert len(result['turns'])==(2 if continues else 1)
    assert result['status']==('AGENT_TASK_COMPLETE' if continues else 'AGENT_TASK_INCOMPLETE')
    assert result['turns'][0]['terminal']['status']=='interrupted'
    assert result['unknown_token_reserve']==99890 and not result['usage_complete']
    assert result['usage']['total_tokens']==(220 if continues else 110)
    if continues:
        assert result['turns'][1]['resumed'] and result['turns'][1]['thread_id']==result['turns'][0]['thread_id']
        request=json.loads((w.owner/'turns/turn_0002/request.json').read_text())
        assert request['prior_unknown_token_reserve']==99890 and not request['unknown_tail_blocks_budget']
    assert not result['scene_accepted']


def test_usage_epochs_accumulate_process_resets_not_arbitrary_decreases():
    before=dict(input_tokens=20000,output_tokens=300,cached_input_tokens=15000,reasoning_output_tokens=100)
    epoch=UsageEpoch(before)
    local=dict(inputTokens=1000,outputTokens=100,cachedInputTokens=800,reasoningOutputTokens=30,totalTokens=1100)
    normalized=epoch.update(dict(total=local,last=local))
    assert normalized['total']==dict(inputTokens=21000,outputTokens=400,cachedInputTokens=15800,
        reasoningOutputTokens=130,totalTokens=21400)
    assert epoch.update(dict(total=local,last=local))==normalized
    with pytest.raises(ValueError,match='decreased'):epoch.update(dict(total=counter(200),last=counter(200)))
    bad=UsageEpoch(before)
    with pytest.raises(ValueError,match='preloaded'):bad.update(dict(total=counter(3000),last=counter(1100)))


def test_resume_replays_total_only_last_without_double_counting_or_losing_audit(tmp_path,monkeypatch):
    """Synthetic protocol replay of the B02 interruption, not a model trial."""
    from clothbenchagent import workspace_session
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=2000000,token_policy='observed_development')
    extra="""  if n==2:
   total={'inputTokens':195506,'outputTokens':5758,'cachedInputTokens':0,'reasoningOutputTokens':743,'totalTokens':201264}
   last=dict(total)
   send({'method':'thread/tokenUsage/updated','params':{'threadId':'synthetic-thread','turnId':turn,'tokenUsage':{'total':total,'last':last}}})
   last={'inputTokens':0,'outputTokens':0,'cachedInputTokens':0,'reasoningOutputTokens':0,'cacheWriteInputTokens':0,'totalTokens':16172}
   send({'method':'thread/tokenUsage/updated','params':{'threadId':'synthetic-thread','turnId':turn,'tokenUsage':{'total':total,'last':last}}})
"""
    script=FAKE_SERVER.replace("  send({'method':'item/completed'",extra+"  send({'method':'item/completed'")
    server=tmp_path/'fake_server.py';server.write_text(script)
    monkeypatch.setattr(workspace_session,'model_command',lambda *a:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    first=Session(w.root).turn(seconds=10)
    second=Session(w.root).turn('Continue protocol replay.',10)
    third=Session(w.root).turn('Verify retained accounting detail.',10)
    assert first['usage']['total_tokens']==110
    assert second['status']==third['status']=='AGENT_TURN_COMPLETE'
    assert second['resumed'] and first['thread_id']==second['thread_id']==third['thread_id']
    assert second['usage']['total_tokens']==201374 and third['usage']['total_tokens']==201484
    assert second['usage_complete'] and not second['unknown_inflight_tail']
    assert not second['usage_detail_complete'] and not third['usage_detail_complete']
    assert third['usage']['quality']['unchanged_total_partial_last_notifications']==1
    assert second['unknown_token_reserve']==0 and not second['scene_accepted']
    events=(w.owner/'turns/turn_0002/events.jsonl').read_text()
    assert '16172' in events


def test_total_only_last_does_not_settle_serial_batch_or_bypass_stop_line():
    budget=ObservedSessionBudget(201264);budget.start(1000)
    epoch=UsageEpoch(dict(input_tokens=0,output_tokens=0))
    total=dict(inputTokens=195506,outputTokens=5758,cachedInputTokens=0,reasoningOutputTokens=743,totalTokens=201264)
    budget.update(epoch.update(dict(total=total,last=total)));budget.released(1000)
    forecast=budget.forecast();pending=list(budget.pending)
    last=dict(inputTokens=0,outputTokens=0,cachedInputTokens=0,reasoningOutputTokens=0,totalTokens=16172)
    budget.update(epoch.update(dict(total=total,last=last)))
    assert budget.pending==pending and budget.batch_open and budget.forecast()==forecast
    assert budget.reason(before_tool=True)=='observed_session_token_limit'
    assert budget.partial_last_updates==epoch.raw.partial_last_updates==1


def test_task_stops_on_unknown_protocol_failure_instead_of_restarting(tmp_path,monkeypatch):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth))
    calls=[]
    def failed(*args):
        calls.append(1)
        return dict(status='AGENT_TURN_INCOMPLETE',interrupted=None,error='unknown protocol',thread_id='synthetic',usage_complete=False)
    monkeypatch.setattr(Session,'_turn',failed)
    result=Session(w.root).run_task(seconds=1)
    assert result['status']=='AGENT_TASK_INCOMPLETE' and len(calls)==1


def test_known_insufficient_initial_budget_does_not_launch_model(tmp_path,monkeypatch):
    from clothbenchagent import workspace_session
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth),max_tokens=100)
    calls=[]
    monkeypatch.setattr(workspace_session,'model_command',lambda *args:calls.append(1))
    result=Session(w.root).run_task(seconds=1)
    assert result['status']=='AGENT_TASK_INCOMPLETE' and not calls
    stopped=json.loads((w.owner/'turns/turn_0001/result.json').read_text())
    assert not stopped['model_started'] and stopped['charged_seconds']==0


def test_unsettled_model_turn_does_not_start_again(tmp_path):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth))
    (w.owner/'turns/turn_0001').mkdir()
    with pytest.raises(ValueError,match='unsettled'):Session(w.root).turn(seconds=1)


def test_dead_client_reconciliation_preserves_unknown_usage_and_does_not_rerun(tmp_path):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth))
    p=w.owner/'turns/turn_0001';p.mkdir()
    immutable_json(p/'request.json',dict(seconds=13,token_grant=12345))
    immutable_json(p/'client_identity.json',dict(pid=999999999,boot_id='synthetic-dead',start_ticks=0))
    immutable_json(p/'model_process_identity.json',dict(exited_before_identity=True))
    immutable_json(p/'turn_launch.json',dict(thread_id='synthetic'))
    result=Session(w.root).reconcile()
    assert result['reconciled']==['turn_0001'] and not w.jobs()
    saved=json.loads((p/'result.json').read_text())
    assert saved['charged_seconds']==13 and saved['unknown_token_reserve']==12345
    assert not saved['usage_complete'] and not saved['scene_accepted']


def test_unknown_model_launch_cannot_be_reconciled_as_stopped(tmp_path):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    configure(w,cli='/usr/bin/python3',auth_file=str(auth))
    p=w.owner/'turns/turn_0001';p.mkdir()
    immutable_json(p/'request.json',dict(seconds=13))
    immutable_json(p/'process_launch_reservation.json',dict(status='ABOUT_TO_LAUNCH'))
    with pytest.raises(ValueError,match='cannot prove'):Session(w.root).reconcile()


def test_model_auth_is_mounted_only_in_private_model_session(tmp_path):
    w=bench(tmp_path);auth=tmp_path/'dummy_auth.json';auth.write_text('{}')
    cfg=configure(w,cli='/usr/bin/python3',auth_file=str(auth))
    command=model_command(cfg,w.owner/'session')
    assert str(auth) in command and str(w.work) not in command
    assert '--unshare-all' not in command  # model service network, unlike candidate jobs
    assert 'features.shell_tool=false' in command
    assert 'features.view_image=false' in command  # images delivered by broker, not host file access


@pytest.mark.skipif(not os.environ.get('CBA_RUN_WORKSPACE_ISOLATION'),reason='actual Linux namespaces opt-in')
def test_real_candidate_can_program_but_cannot_read_owner_or_use_network(tmp_path):
    w=bench(tmp_path);(w.owner/'secret.txt').write_text('DO_NOT_READ')
    code='''import os,socket,json
print(json.dumps({'owner_visible':os.path.exists(%r),'auth_visible':os.path.exists('/home/gts/.codex/auth.json'),'value':sum(range(5))}))
try:
 open('/source/example/api.py','w').write('tampered')
 raise RuntimeError('source writable')
except OSError: pass
s=socket.socket();s.settimeout(.1)
try:
 s.connect(('1.1.1.1',53));raise RuntimeError('unexpected network connection')
except OSError: pass
open('answer.txt','w').write('created by real isolated Python')
'''%str(w.owner/'secret.txt')
    invoke(w,'write',op='write',path='work/driver.py',content=code,expected_sha256=None)
    r,row=invoke(w,'exec',op='exec',argv=['/usr/bin/python3','driver.py'],seconds=10)
    assert r['success'];deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        result=w.poll(row['job'],0)
        if result['status']!='RUNNING':break
        time.sleep(.1)
    assert result['status']=='FINISHED',result
    assert result['result']['status']=='COMPLETE',result
    output=json.loads(result['stdout'].strip())
    assert output==dict(owner_visible=False,auth_visible=False,value=10)
    assert (w.work/'answer.txt').read_text()=='created by real isolated Python'
    assert (w.owner/'secret.txt').read_text()=='DO_NOT_READ'
    w.verify()


@pytest.mark.skipif(not os.environ.get('CBA_RUN_WORKSPACE_ISOLATION'),reason='actual Linux namespaces opt-in')
def test_real_process_timeout_keeps_failure_and_reuses_no_job(tmp_path):
    w=bench(tmp_path)
    _,row=invoke(w,'exec',op='exec',argv=['/usr/bin/python3','-c','import time; time.sleep(30)'],seconds=1)
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        result=w.poll(row['job'],0)
        if result['status']!='RUNNING':break
        time.sleep(.1)
    assert result['status']=='FINISHED' and result['result']['process']['timed_out']
    replay=w.dispatch('exec',dict(op='exec',argv=['/usr/bin/python3','-c','import time; time.sleep(30)'],seconds=1))
    assert replay['success'] and len(w.jobs())==1
