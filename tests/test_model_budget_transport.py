"""Real local stdio transport, synthetic server; no model/physics claims."""
import json
import os
from pathlib import Path
import sys
import pytest
from clothbenchagent import codex_monitor as monitor
from tests.test_scene_package_pipeline import tmp_path


@pytest.mark.parametrize('mode',['allow','stop','partial'])
def test_monitor_wires_pending_reservations_and_partial_answer_stop(tmp_path,monkeypatch,mode):
    fixture=Path(__file__).parent/'fixtures/budget_event_server.py'
    monkeypatch.setattr(monitor,'server_command',lambda config:[sys.executable,str(fixture),mode])
    monkeypatch.setenv('CBA_TOKEN_ALLOWANCE','100000')
    monkeypatch.setenv('CBA_CONTEXT_DIGEST','synthetic-not-an-experiment')
    monkeypatch.setenv('CBA_USAGE_PATH',str(tmp_path/'usage.json'))
    monkeypatch.setenv('CBA_CALL_SECONDS','40')
    config=dict(documentation_paths=[],model='synthetic',reasoning_effort='synthetic',
        cli='unused',cli_sha256='synthetic',cli_version='synthetic')
    context=dict(task_type='synthetic',skill_mode='off',small={'x':1})
    if mode=='allow':monitor.run_monitored(config,context,dict(os.environ),tmp_path,tmp_path,{})
    else:
        with pytest.raises(RuntimeError):monitor.run_monitored(config,context,dict(os.environ),tmp_path,tmp_path,{})
    audit=json.loads((tmp_path/'codex_usage_audit.json').read_text())
    events=[json.loads(s) for s in (tmp_path/'codex_events.jsonl').read_text().splitlines()]
    released=[e for e in events if e.get('method')=='cba/toolResult']
    forecasts=[e['params'] for e in events if e.get('method')=='cba/toolBudget']
    if mode=='allow':
        assert len(released)==2 and audit['complete'] is True
        assert audit['input_tokens']+audit['output_tokens']==4500
        assert audit['reservation_state']['unsettled_requests']==0
        assert all(f['released'] for f in forecasts)
    elif mode=='stop':
        assert len(released)==1 and forecasts[-1]['released'] is False
        assert audit['interruption_reason']=='insufficient_reserve_for_next_model_response'
        assert audit['input_tokens']+audit['output_tokens']==80000 and audit['complete'] is False
    else:
        assert not released and audit['interruption_reason']=='live_token_stop_line'
        assert not (tmp_path/'codex_last_message.json').exists()
