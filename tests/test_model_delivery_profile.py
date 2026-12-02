import json
from pathlib import Path
import subprocess

import pytest

from clothbenchagent.codex_monitor import dump, initial_briefing
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.model_context import compact_context
from clothbenchagent.proposal_access import materialize_source_view, source_inventory
from tests.test_scene_package_pipeline import tmp_path
from tools.profile_cipc_construction_delivery import OfflineReader
from tools.profile_model_delivery import profile


def retained_call(root):
    repo=root/'repo';repo.mkdir()
    source=repo/'source.py';source.write_text('def native_observation():\n    return 1\n')
    trial=root/'trial';trial.mkdir();(trial/'source_snapshot').mkdir()
    call=trial/'call';call.mkdir();(call/'output').mkdir()
    owner={'task_type':'initial_scene_construction','repository_root':str(repo), 'skill_mode':'off',
        'mapping_contract':{'version':'test'},
        'construction_view':{'checks':[dict(check_id=str(i), mandatory=True, rule='same restriction '*50)
                                       for i in range(10)]},
        'source_inventory':source_inventory({'driver':{'path':str(source),'category':'source'}})}
    policy={'repository_root':str(repo),'file_ids':{'driver':'source'},'max_file_bytes':4096,'max_total_bytes':4096}
    context,manifest=materialize_source_view(call/'inputs',owner,policy)
    immutable_json(call/'owner_context.json',owner)
    immutable_json(call/'context.json',compact_context(context))
    doc=root/'api.md';doc.write_text('public interface\n')
    config=root/'config.json';immutable_json(config,{'documentation_paths':[str(doc)]})
    immutable_json(call/'launch.json',{'argv':['offline',str(config)],
        'read_files':[{'path':str(p),'sha256':file_digest(p)} for p in (config,doc)]})
    reader=OfflineReader(compact_context(context),{'documentation_paths':[str(doc)]},
                         {'/inputs/driver':call/'inputs/driver'})
    bootstrap=initial_briefing(reader)
    immutable_json(call/'output/codex_invocation.json',{'prompt':'synthetic offline fixture\n'+bootstrap,
                                                       'bootstrap_bytes':len(bootstrap.encode())})
    request={'requests':[{'kind':'file','path':'/inputs/driver','count':2}]}
    response=reader.call(request)
    events=[{'method':'item/tool/call','params':{'tool':'read_evidence','callId':'a','arguments':request}},
        {'method':'cba/toolResult','params':{'callId':'a','text':response,'bytes':len(response.encode())}}]
    (call/'output/codex_events.jsonl').write_text('\n'.join(dump(e) for e in events)+'\n')
    immutable_json(call/'output/codex_usage_audit.json',{'complete':False,'unknown_inflight_tail':True})
    return call


def test_generic_profile_is_offline_lossless_and_preserves_history(tmp_path,monkeypatch):
    call=retained_call(tmp_path)
    def forbidden(*args,**kwargs): raise AssertionError('offline profiler started a subprocess')
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    hashes={str(p):file_digest(p) for p in call.rglob('*') if p.is_file()}
    output=tmp_path/'profile';report=profile(call,output)
    assert report['model_calls']==report['solver_calls']==0
    assert report['actual_token_savings'] is None and not report['historical_costs_refunded']
    assert report['check_count']==10 and report['all_checks_exactly_delivered']
    assert report['source_coverage']['all_recorded_source_lines_delivered']
    assert report['access_catalog_unchanged'] and report['owner_context_unchanged']
    assert hashes=={str(p):file_digest(p) for p in call.rglob('*') if p.is_file()}
    with pytest.raises(ValueError,match='new nonredirected'): profile(call,output)


@pytest.mark.parametrize('fault',['owner','source','config','documentation','inside_history'])
def test_profile_rejects_tampering_or_historical_destination(tmp_path,fault):
    call=retained_call(tmp_path);output=tmp_path/'profile'
    if fault=='owner': (call/'owner_context.json').write_text('{}')
    if fault=='source': (call/'inputs/driver').write_text('changed')
    if fault=='config': (tmp_path/'config.json').write_text('{}')
    if fault=='documentation': (tmp_path/'api.md').write_text('changed')
    if fault=='inside_history': output=call.parent/'new_report'
    with pytest.raises(ValueError): profile(call,output)
    assert not output.exists()
