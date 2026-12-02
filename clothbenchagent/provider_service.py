"""Owner-verified transient service failures, never generic exception retries.

The Codex adapter is explicit. Other providers need their own evidence adapter;
an error string or a missing usage receipt cannot authorize another model call.
"""
import copy
import json
from pathlib import Path

from .contracts.strict_io import confined,exact_fields,load
from .contracts.scene_package import digest,file_digest


DEFAULT_SERVICE_RETRY = {'schema_version':'provider-service-retry-v1',
    'max_attempts':3,'backoff_seconds':[30,60],'retryable_codes':['serverOverloaded'],
    'unknown_usage':'allow_only_in_observe_only'}


class ProviderServiceError(RuntimeError):
    def __init__(self,diagnostic):
        self.diagnostic=copy.deepcopy(diagnostic)
        super().__init__('provider service unavailable: '+diagnostic['code']+': '+diagnostic['message'])


def validate_service_retry(policy):
    exact_fields(policy,{'schema_version','max_attempts','backoff_seconds','retryable_codes','unknown_usage'})
    if (policy['schema_version']!='provider-service-retry-v1' or
            type(policy['max_attempts']) is not int or not 1<=policy['max_attempts']<=3 or
            policy['retryable_codes']!=['serverOverloaded'] or
            policy['unknown_usage']!='allow_only_in_observe_only' or
            not isinstance(policy['backoff_seconds'],list) or
            len(policy['backoff_seconds'])!=policy['max_attempts']-1 or
            any(type(v) is not int or not 1<=v<=60 for v in policy['backoff_seconds'])):
        raise ValueError('explicit bounded service retry policy required (at most three attempts, 1..60 second waits)')
    return copy.deepcopy(policy)


def retry_scope(context):
    """Only owner-generated attempt destinations/time allowances may differ."""
    value=copy.deepcopy(context)
    for key in ('agent_call_timeout_seconds','agent_token_allowance'):
        value.pop(key,None)
    if value.get('task_type')=='initial_scene_construction':
        value.pop('candidate_directory',None)
        value.pop('candidate_relative',None)
    return digest(value)


def verified_service_error(output,context_digest,returncode,max_bytes):
    """Return a typed error only for a bound failed turn with no final proposal.

    None means the provider did not report the registered service error. A
    malformed purported service error raises, rather than being trusted.
    """
    output=Path(output)
    path=confined(output,'codex_usage_audit.json',must_exist=False)
    if not path.exists(): return None
    audit=load(path,min(max_bytes,1024*1024))
    if not isinstance(audit,dict): raise ValueError('invalid provider usage audit')
    terminal=audit.get('terminal') or {}
    error=terminal.get('error') if isinstance(terminal,dict) else None
    if not isinstance(error,dict) or error.get('codexErrorInfo')!='serverOverloaded': return None
    if (returncode!=1 or audit.get('context_digest')!=context_digest or
            audit.get('model_started') is not True or audit.get('complete') is not False or
            audit.get('error') or audit.get('interruption_reason') or terminal.get('status')!='failed' or
            not isinstance(terminal.get('id'),str) or not terminal['id'] or
            not isinstance(error.get('message'),str) or not error['message']):
        raise ValueError('service failure lacks a clean bound terminal receipt')
    for name in ('proposal.json','proposal_error.json','provider_stop.json','codex_last_message.json','embedded_proposal.json'):
        if confined(output,name,must_exist=False).exists():
            raise ValueError('service failure conflicts with proposal or stop artifacts')
    events=confined(output,'codex_events.jsonl')
    if events.stat().st_size>max_bytes or file_digest(events)!=audit.get('events_sha256'):
        raise ValueError('service failure event stream changed or oversized')
    started=[]; completed=[]; consumed=0
    with events.open('rb') as stream:
        while True:
            line=stream.readline(min(max_bytes,1024*1024)+1)
            if not line: break
            consumed+=len(line)
            if len(line)>min(max_bytes,1024*1024) or consumed>max_bytes:
                raise ValueError('service event stream exceeds read bound')
            row=json.loads(line)
            params=row.get('params',{})
            if row.get('method')=='turn/started': started.append(params)
            if row.get('method')=='turn/completed': completed.append(params)
            item=params.get('item',{})
            if (row.get('method')=='item/completed' and item.get('type')=='agentMessage' and
                    item.get('phase')!='commentary'):
                raise ValueError('service failure already delivered a final model answer')
    if (len(started)!=1 or len(completed)!=1 or completed[0].get('turn')!=terminal or
            started[0].get('turn',{}).get('id')!=terminal['id'] or not completed[0].get('threadId') or
            started[0].get('threadId')!=completed[0]['threadId'] or
            file_digest(events)!=audit['events_sha256']):
        raise ValueError('service terminal does not match original single-turn events')
    return ProviderServiceError({'schema_version':'verified-provider-service-error-v1',
        'adapter':'codex-app-server-v1','context_digest':context_digest,'code':'serverOverloaded',
        'message':error['message'][:512],'turn_id':terminal['id'],'usage_complete':False,
        'artifacts':{'codex_usage_audit.json':file_digest(path),'codex_events.jsonl':audit['events_sha256']}})


def invoke_service_resilient(provider,context,key):
    """Recipe callers have no hidden local call counter; shared/leaf ledgers do.

    Every loop iteration is one durable, independently charged physical call.
    Construction/scene callers instead use the same next_service_retry API in
    their existing per-call loops, so their local counters cannot undercount.
    """
    previous=None
    while True:
        try:
            if previous is None: return provider.invoke(context,key)
            return provider.invoke(context,key,retry_of=previous)
        except ProviderServiceError:
            plan=provider.next_service_retry(key)
            if not plan['allowed']: raise
            previous,key=key,plan['key']
