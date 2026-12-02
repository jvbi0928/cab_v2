"""Bounded recovery of a settled model-service failure, never a scene retry.

The installed app-server protocol exposes typed errors. Do not infer a
transient error from prose, a candidate log, or a live error notification.
The old proposal-provider retry policy has a different evidence contract and
is deliberately unchanged.
"""
from .contracts.scene_package import digest, file_digest
from .contracts.strict_io import load, loads


POLICY = dict(schema_version='workspace-service-recovery-v1',
              max_retries_per_session=2, backoff_seconds=[15, 30],
              retryable_strings=['serverOverloaded', 'internalServerError'],
              retryable_variants=['httpConnectionFailed', 'responseStreamConnectionFailed',
                                  'responseStreamDisconnected'],
              retryable_http_status=[None, 408, 500, 502, 503, 504])


def transient_code(info):
    if isinstance(info, str) and info in POLICY['retryable_strings']:
        return dict(code=info, http_status=None)
    if not isinstance(info, dict) or len(info) != 1:
        return None
    code = next(iter(info))
    detail = info[code]
    if code not in POLICY['retryable_variants'] or not isinstance(detail, dict):
        return None
    # Missing/extra fields require a protocol review, not a speculative retry.
    if set(detail) != {'httpStatusCode'}:
        return None
    status = detail['httpStatusCode']
    if status is not None and type(status) is not int:
        return None
    if status not in POLICY['retryable_http_status']:
        return None
    return dict(code=code, http_status=status)


def verified_failure(owner, value, config):
    """Return an owner-bound recovery reason, or None for ineligible outcomes.

    A matching failed terminal, one launch/start/completion, no final answer,
    and a sealed event log are all required. Corrupt evidence raises instead
    of widening the retry policy. The caller retains usage and running jobs.
    """
    if config.get('service_recovery') != POLICY:
        return None  # pre-policy frozen workspaces do not silently opt in
    if (value.get('status') != 'AGENT_TURN_INCOMPLETE' or value.get('error') is not None
            or value.get('interrupted') is not None or value.get('model_started') is not True
            or value.get('final_messages') or not value.get('thread_id') or not value.get('turn_id')):
        return None
    terminal = value.get('terminal') or {}
    if terminal.get('status') != 'failed' or terminal.get('id') != value['turn_id']:
        return None
    error = terminal.get('error') or {}
    reason = transient_code(error.get('codexErrorInfo'))
    if reason is None or not isinstance(error.get('message'), str) or not error['message']:
        return None
    record = value.get('turn_record', '')
    if len(record) != 9 or not record.startswith('turn_') or not record[5:].isdigit():
        raise ValueError('service recovery lacks owner turn identity')
    folder = owner/'turns'/record
    if folder.is_symlink() or load(folder/'result.json') != value:
        raise ValueError('service recovery result identity mismatch')
    request = load(folder/'request.json')
    if request['model_config_digest'] != digest(config):
        raise ValueError('service recovery model configuration mismatch')
    if load(folder/'turn_launch.json')['thread_id'] != value['thread_id']:
        raise ValueError('service recovery launch thread mismatch')
    events = folder/'events.jsonl'
    if events.is_symlink() or events.stat().st_size > 68*1024**2:
        raise ValueError('service recovery event log is redirected or oversized')
    expected = value.get('events_sha256')
    if not expected or file_digest(events) != expected:
        raise ValueError('service recovery event log identity mismatch')
    starts = []; completions = []
    with events.open('rb') as stream:
        while True:
            raw = stream.readline(4*1024**2+1)
            if not raw:
                break
            if len(raw) > 4*1024**2 or not raw.endswith(b'\n'):
                raise ValueError('service recovery truncated or oversized event')
            row = loads(raw.decode('utf-8')); method = row.get('method'); p = row.get('params', {})
            if row.get('event') == 'INTERRUPT_REQUESTED':
                raise ValueError('service recovery conflicts with controller interruption')
            if method in ('turn/started', 'turn/completed'):
                if p.get('threadId') != value['thread_id'] or p.get('turn', {}).get('id') != value['turn_id']:
                    raise ValueError('service recovery foreign turn notification')
                (starts if method == 'turn/started' else completions).append(p['turn'])
                if method == 'turn/started' and completions:
                    raise ValueError('service recovery start after completion')
            if method == 'item/completed':
                item = p.get('item', {})
                if item.get('type') == 'agentMessage' and item.get('phase') in (None, 'final_answer'):
                    raise ValueError('service recovery conflicts with final answer')
    if len(starts) != 1 or completions != [terminal] or file_digest(events) != expected:
        raise ValueError('service recovery requires one intact terminal exchange')
    return dict(reason, thread_id=value['thread_id'], turn_id=value['turn_id'],
                turn_record=record, events_sha256=expected,
                result_sha256=file_digest(folder/'result.json'),
                usage_refunded=False, candidate_edited=False)
