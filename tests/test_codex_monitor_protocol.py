import json
import sys
from pathlib import Path

import pytest

from clothbenchagent import codex_monitor as monitor
from clothbenchagent.codex_proposal import RESPONSE_SCHEMA
from tests.test_scene_package_pipeline import tmp_path


@pytest.mark.parametrize('case',['complete','final_above_stop_line','interrupt','reserve','failed','closed','invalid_read_arguments','symbol_navigation',
    'close_evidence','ignore_close'])
def test_real_process_stream_controller_synthetic_peer(tmp_path,monkeypatch,case):
    fixture=Path(__file__).parent/'fixtures/app_server_budget_fixture.py'
    source=tmp_path/'public_api.py'
    source.write_text("raise RuntimeError('must not import')\ndef public_api(): pass\n")
    monkeypatch.setattr(monitor,'server_command',lambda c:[sys.executable,str(fixture),case,str(source)])
    for key,value in {'CBA_TOKEN_ALLOWANCE':'30000','CBA_CONTEXT_DIGEST':'context',
            'CBA_CALL_SECONDS':'30','CBA_USAGE_PATH':str(tmp_path/'usage.json')}.items():
        monkeypatch.setenv(key,value)
    config={'documentation_paths':[],'model':'synthetic-not-a-model','reasoning_effort':'high',
        'cli_sha256':'synthetic','cli_version':'fixture'}
    if case=='symbol_navigation': config['documentation_paths']=[str(source)]
    context={'skill_mode':'off','task_type':'unit-test','probe':'marker'}
    if case in ('complete','final_above_stop_line','invalid_read_arguments','symbol_navigation','close_evidence'):
        monitor.run_monitored(config,context,{},tmp_path,tmp_path,RESPONSE_SCHEMA)
        expected=26000 if case=='final_above_stop_line' else 18000 if case=='close_evidence' else 8000
        assert json.loads((tmp_path/'usage.json').read_text())['input_tokens']==expected
        assert not (tmp_path/'codex_interrupt.json').exists()
        assert (tmp_path/'codex_last_message.json').exists()
    else:
        with pytest.raises(RuntimeError,match='monitored Codex stopped'):
            monitor.run_monitored(config,context,{},tmp_path,tmp_path,RESPONSE_SCHEMA)
        assert not (tmp_path/'usage.json').exists()
        assert not (tmp_path/'codex_last_message.json').exists()
    if case in ('interrupt','reserve'):
        interruption=json.loads((tmp_path/'codex_interrupt.json').read_text())
        assert interruption['reason'] in ('live_token_stop_line','insufficient_reserve_for_next_model_response')
        assert 'cba/toolResult' not in (tmp_path/'codex_events.jsonl').read_text()
        assert json.loads((tmp_path/'provider_stop.json').read_text())['kind']=='budget'
    if case in ('close_evidence','ignore_close'):
        audit=json.loads((tmp_path/'codex_usage_audit.json').read_text())
        assert audit['evidence_collection_closed']=='token_response_reserve'
        assert not json.loads((tmp_path/'source_reads.json').read_text())['files']
        if case=='ignore_close':
            assert audit['interruption_reason']=='further_read_after_evidence_closure'


def test_tiny_allowance_stops_before_process_creation(tmp_path,monkeypatch):
    monkeypatch.setenv('CBA_TOKEN_ALLOWANCE','100')
    monkeypatch.setenv('CBA_CONTEXT_DIGEST','context')
    monkeypatch.setenv('CBA_USAGE_PATH',str(tmp_path/'usage.json'))
    def forbidden(*args,**kwargs): raise AssertionError('must not start model process')
    monkeypatch.setattr(monitor.subprocess,'Popen',forbidden)
    with pytest.raises(RuntimeError,match='before model invocation'):
        monitor.run_monitored({'documentation_paths':[],'model':'fixture','reasoning_effort':'high',
            'cli_sha256':'fixture','cli_version':'fixture'}, {'skill_mode':'off'}, {},tmp_path,tmp_path,RESPONSE_SCHEMA)
    assert json.loads((tmp_path/'usage.json').read_text())['input_tokens']==0
