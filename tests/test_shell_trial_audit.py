"""Synthetic authorship controls; no actual model/native invocation."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import file_digest
from tools.audit_cipc_shell_trial import terminal_proposal,verify_generated,verify_artifacts,trial_directory


def fixture(tmp_path, fault=None):
    proposal={'type':'construction','files':{'config':'{}\n','driver':'pass\n'},'mapping':{},'capabilities':{}}
    wrapper={'proposal_json':json.dumps(proposal)}
    events=[{'method':'item/completed','params':{'item':{'type':'agentMessage','phase':'final_answer','text':json.dumps(wrapper)}}},
        {'method':'turn/completed','params':{'turn':{'status':'completed'}}}]
    if fault=='multiple': events.insert(0,copy.deepcopy(events[0]))
    if fault=='unfinished': events[-1]['params']['turn']['status']='failed'
    path=tmp_path/'codex_events.jsonl'; path.write_text('\n'.join(json.dumps(r) for r in events)+'\n')
    audit={'complete':True,'model_started':True,'unknown_inflight_tail':False,'events_sha256':file_digest(path),
        'input_tokens':10,'output_tokens':5,'cached_input_tokens':0,'tool_calls':0}
    if fault=='incomplete': audit['complete']=False
    if fault=='unknown_tail': audit['unknown_inflight_tail']=True
    if fault=='hash': audit['events_sha256']='wrong'
    (tmp_path/'codex_usage_audit.json').write_text(json.dumps(audit))
    if fault=='message': wrapper['proposal_json']='{}'
    (tmp_path/'codex_last_message.json').write_text(json.dumps(wrapper))
    for name in ('embedded_proposal.json','proposal.json'):
        value={} if fault==name else proposal
        (tmp_path/name).write_text(json.dumps(value))
    return proposal


def test_raw_agent_message_is_bound_to_received_proposal(tmp_path):
    expected=fixture(tmp_path); proposal,usage=terminal_proposal(tmp_path)
    assert proposal==expected and usage['input_tokens']+usage['output_tokens']==15


@pytest.mark.parametrize('fault',['multiple','unfinished','incomplete','unknown_tail','hash','message','embedded_proposal.json','proposal.json'])
def test_receipt_labels_cannot_replace_original_authorship(tmp_path,fault):
    fixture(tmp_path,fault)
    with pytest.raises(ValueError): terminal_proposal(tmp_path)


def test_generated_bytes_and_binding_must_match_actual_model(tmp_path):
    proposal=fixture(tmp_path); candidate={'input_files':{},'mapping':{},'capabilities':{}}
    for key,text in proposal['files'].items():
        path=tmp_path/(key+'.txt'); path.write_text(text); candidate['input_files'][key]={'path':str(path)}
    records=verify_generated(tmp_path,candidate,proposal)
    assert set(records)=={'config','driver'}
    candidate['mapping']={'changed':True}
    with pytest.raises(ValueError): verify_generated(tmp_path,candidate,proposal)
    candidate['mapping']={}; (tmp_path/'driver.txt').write_text('changed\n')
    with pytest.raises(ValueError): verify_generated(tmp_path,candidate,proposal)


def test_artifacts_and_directories_reject_redirection(tmp_path):
    path=tmp_path/'file'; path.write_text('data')
    records={'file':{'sha256':file_digest(path),'bytes':4}}
    assert verify_artifacts(tmp_path,records)==1
    records['file']['bytes']=0
    with pytest.raises(ValueError): verify_artifacts(tmp_path,records)
    folder=tmp_path/'folder'; folder.mkdir()
    assert trial_directory(tmp_path,folder)==folder
    link=tmp_path/'link'; link.symlink_to(folder)
    with pytest.raises(ValueError): trial_directory(tmp_path,link)
    with pytest.raises(ValueError): trial_directory(folder,tmp_path)
    with pytest.raises(ValueError): trial_directory(folder,folder/'..')
