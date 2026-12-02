"""Synthetic service-outage subprocess; never inference or billed usage."""
import hashlib
import json
import os
from pathlib import Path
import sys

out=Path(os.environ['CBA_PROPOSAL_PATH']).parent
context=json.loads(Path(os.environ['CBA_CONTEXT_PATH']).read_text())
mode=os.environ.get('PROVIDER_FIXTURE_MODE','first_unavailable')
fail=mode in ('always_unavailable','auth','contradictory_usage') or context['agent_call_timeout_seconds']>=4
if fail:
    terminal={'id':'synthetic-turn','status':'failed','error':{
        'codexErrorInfo':'unauthorized' if mode=='auth' else 'serverOverloaded',
        'message':'synthetic service outage; not an upstream model'}}
    events=[{'method':'turn/started','params':{'threadId':'synthetic-thread','turn':{'id':terminal['id']}}},
        {'method':'turn/completed','params':{'threadId':'synthetic-thread','turn':terminal}}]
    raw=''.join(json.dumps(row)+'\n' for row in events).encode()
    (out/'codex_events.jsonl').write_bytes(raw)
    (out/'codex_usage_audit.json').write_text(json.dumps({'complete':False,'model_started':True,
        'context_digest':os.environ['CBA_CONTEXT_DIGEST'],'terminal':terminal,'error':None,'interruption_reason':None,
        'input_tokens':0,'output_tokens':0,'events_sha256':hashlib.sha256(raw).hexdigest(),'fixture_not_model':True}))
    if mode=='contradictory_usage':
        (out/'usage.json').write_text(json.dumps({'context_digest':os.environ['CBA_CONTEXT_DIGEST'],
            'input_tokens':0,'output_tokens':0,'source':'synthetic conflicting zero, not complete use'}))
    sys.exit(1)
usage={'context_digest':os.environ['CBA_CONTEXT_DIGEST'],'input_tokens':11,'output_tokens':7,
    'source':'synthetic isolated adapter; no model or billing'}
(out/'usage.json').write_text(json.dumps(usage))
response=context.get('fixture_response',{'type':'investigation','findings':'synthetic success'})
payload=json.dumps(response).replace('__CANDIDATE__',context.get('candidate_relative','unused'))
(out/'proposal.json').write_text(payload)
