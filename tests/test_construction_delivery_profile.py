import json

import pytest

from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from tools.profile_cipc_construction_delivery import replay_recorded_reads
from tests.test_scene_package_pipeline import tmp_path


def recording(path, rows):
    path.write_text('\n'.join(json.dumps(row) for row in rows)+'\n')


def test_offline_read_replay_counts_bytes_not_model_success(tmp_path):
    source=tmp_path/'api.md'; source.write_text('public API\n')
    config={'documentation_paths':[str(source)]}
    request={'kind':'file','path':str(source),'count':400}
    old=BoundedReader({},config).call({'requests':[request]})
    events=tmp_path/'events.jsonl'
    recording(events,[
        {'method':'item/tool/call','params':{'callId':'a','tool':'read_evidence','arguments':{'requests':[request]}}},
        {'method':'cba/toolResult','params':{'callId':'a','text':old,'bytes':len(old.encode())}},
        {'method':'item/tool/call','params':{'callId':'withheld','tool':'read_evidence','arguments':{'requests':[request]}}}])
    reader=BoundedReader({},config)
    initial_briefing(reader)
    result=replay_recorded_reads(reader,events)
    assert result['replayed_calls']==1 and result['unacknowledged_calls_not_replayed']==1
    assert result['totals']['recorded_source_text_bytes']>0
    assert result['totals']['replayed_source_text_bytes']==0
    assert result['model_calls']==result['solver_calls']==0
    assert result['actual_token_savings'] is None and result['agent_success_not_established']
    assert reader.calls==1
    assert result['calls'][0]['replayed_sources'][0]['already_delivered_ranges']==[[1,1]]
    assert result['source_coverage']['all_recorded_source_lines_delivered']


def test_offline_replay_exposes_lower_bytes_with_missing_evidence(tmp_path):
    first=tmp_path/'first.py'; first.write_text('first '+'a'*600+'\n')
    second=tmp_path/'second.py'; second.write_text('second '+'b'*500+'\n')
    config={'documentation_paths':[str(first),str(second)]}
    requests=[{'kind':'file','path':str(p)} for p in (first,second)]
    old=BoundedReader({},config).call({'requests':requests})
    events=tmp_path/'events.jsonl'
    recording(events,[
        {'method':'item/tool/call','params':{'callId':'a','tool':'read_evidence','arguments':{'requests':requests}}},
        {'method':'cba/toolResult','params':{'callId':'a','text':old,'bytes':len(old.encode())}}])
    reader=BoundedReader({},config,per_call=2500)
    report=replay_recorded_reads(reader,events)
    coverage=report['source_coverage']
    assert not coverage['all_recorded_source_lines_delivered']
    assert coverage['recorded_lines_missing']==2
    assert len(coverage['missing_sources'])==2
    assert report['totals']['replayed_source_text_bytes']<report['totals']['recorded_source_text_bytes']


@pytest.mark.parametrize('fault',['hash','bytes','unmatched','duplicate','forged_text'])
def test_offline_read_replay_rejects_unverifiable_history(tmp_path,fault):
    source=tmp_path/'source.py'; source.write_text('original\n')
    config={'documentation_paths':[str(source)]}
    request={'kind':'file','path':str(source)}
    old=BoundedReader({},config).call({'requests':[request]})
    call={'method':'item/tool/call','params':{'callId':'a','tool':'read_evidence','arguments':{'requests':[request]}}}
    response={'method':'cba/toolResult','params':{'callId':'a','text':old,'bytes':len(old.encode())}}
    rows=[call,response]
    if fault=='hash': source.write_text('modified\n')
    if fault=='bytes': response['params']['bytes']+=1
    if fault=='unmatched': rows=[response]
    if fault=='duplicate': rows=[call,call,response]
    if fault=='forged_text':
        parsed=json.loads(response['params']['text'])
        parsed[0]['text']='1: fabricated with unchanged file hash'
        response['params']['text']=json.dumps(parsed)
        response['params']['bytes']=len(response['params']['text'].encode())
    events=tmp_path/'events.jsonl'; recording(events,rows)
    with pytest.raises(ValueError): replay_recorded_reads(BoundedReader({},config),events)
