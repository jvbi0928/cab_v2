"""Owner-only bounded startup recovery, never a physical candidate retry.

Only failures before candidate invocation are eligible. Every failed startup is
retained, processes must be settled, and all retries share one job/deadline.
No exception-message matching, driver edits, model call, or state restart.
"""
import errno
from pathlib import Path
import time

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from .local_ipc import InfrastructureUnavailable


POLICY = dict(schema_version='native-startup-recovery-v1', max_retries=2,
              maximum_startup_seconds=120, backoff_seconds=[1, 2],
              retryable_codes=['local_socket_unavailable', 'local_transport_allocation_failed',
                               'native_worker_spawn_failed', 'native_worker_readiness_timeout'],
              transient_errno=[errno.EAGAIN, errno.ENOMEM, errno.EMFILE, errno.ENFILE, errno.ENOBUFS])
ARTIFACTS = ('native', 'native_config.json', 'native_delegate.py',
             'channel_lease.json', 'channel_lease_cleanup.json')


def eligible(exc):
    if not isinstance(exc, InfrastructureUnavailable) or exc.before_execution is not True:
        return False
    if exc.code not in POLICY['retryable_codes']:
        return False
    return exc.code == 'native_worker_readiness_timeout' or exc.os_errno in POLICY['transient_errno']


def unchanged(workspace, folder, spec):
    from .agent_workspace import inventory
    from .native_workspace import verify_registration
    workspace.verify(); verify_registration(workspace.authority['native'])
    if load(folder/'spec.json') != spec or spec['authority_digest'] != digest(workspace.authority):
        raise ValueError('startup recovery specification/authority changed')
    if inventory(workspace.work, workspace.limits) != spec['input_inventory']:
        raise ValueError('startup recovery candidate inputs changed')
    if file_digest(folder/'candidate_sources.zip') != spec['candidate_sources_sha256']:
        raise ValueError('startup recovery candidate archive changed')
    for group in ('native_assets', 'auxiliary_assets'):
        for row in spec.get(group, {}).values():
            p = Path(row['path'])
            if any(q.is_symlink() for q in (p,)+tuple(p.parents)) or file_digest(p) != row['sha256']:
                raise ValueError('startup recovery frozen asset changed')


def settled_before_candidate(folder):
    """Positive process/transport receipts, not merely a missing heartbeat."""
    from .process_receipt import read_process_receipt
    if (folder/'process').exists() or (folder/'cancel_request.json').exists():
        raise ValueError('candidate may have started or cancellation was requested')
    if (folder/'candidate_output').exists() and any((folder/'candidate_output').iterdir()):
        raise ValueError('candidate output exists before claimed startup recovery')
    if (folder/'short_gate').exists() and any((folder/'short_gate').iterdir()):
        raise ValueError('short-run service has already operated')
    native = folder/'native'
    if native.exists():
        # The candidate is the only authorized RPC peer. Even an empty call
        # journal proves a connection, so it cannot be replayed as startup.
        for name in ('native_calls.jsonl', 'native_result.json', 'states.jsonl',
                     'raw_states.jsonl', 'stream_manifest.json', 'progress.json'):
            if (native/name).exists():
                raise ValueError('native execution evidence exists: '+name)
        invocation = load(native/'process_invocation.json')
        result = read_process_receipt(native, invocation['argv'], invocation['cwd'], invocation['environment_digest'])
        if result.get('monitor_error'):
            raise ValueError('owner monitor stop is not a transient startup fault')
    lease = folder/'channel_lease.json'
    if lease.exists():
        row = load(lease); cleanup = load(folder/'channel_lease_cleanup.json')
        path = Path(row['path'])
        if (cleanup != dict(status='REMOVED_OWN_EPHEMERAL_CHANNEL', path=str(path))
                or path.exists() or path.is_symlink()):
            raise ValueError('old private transport not conclusively removed')
    elif native.exists():
        raise ValueError('native launch without retained transport identity')


def archive(folder, index):
    """Retain exact failed startup bytes; never overwrite old attempts."""
    parent = folder/'native_startup_recovery'
    dest = parent/('failed_'+str(index).zfill(4)); dest.mkdir()
    identities = {}
    for name in ARTIFACTS:
        p = folder/name
        if p.is_symlink():raise ValueError('redirected startup artifact')
        if not p.exists():continue
        files = sorted(p.rglob('*')) if p.is_dir() else [p]
        for child in files:
            if child.is_symlink():raise ValueError('redirected startup artifact member')
            if child.is_file():
                identities[child.relative_to(folder).as_posix()] = dict(sha256=file_digest(child), bytes=child.stat().st_size)
        p.rename(dest/name)
    immutable_json(dest/'manifest.json', dict(files=identities, candidate_execution_started=False))
    return dict(path=dest.relative_to(folder).as_posix(), manifest_sha256=file_digest(dest/'manifest.json'))


def run(workspace, folder, spec, launch):
    if workspace.authority.get('native_startup_recovery') != POLICY:
        return launch(workspace, folder, spec, spec['seconds'])
    started = time.monotonic(); retries = 0
    journal = folder/'native_startup_recovery'
    # An interrupted controller is unresolved, not a license to replay it.
    if journal.exists():raise InfrastructureUnavailable('startup recovery already exists; reconcile owner outcome','native_startup_recovery_unresolved')
    journal.mkdir()
    immutable_json(journal/'policy.json', dict(policy=POLICY, spec_sha256=file_digest(folder/'spec.json'),
        authority_digest=digest(workspace.authority), original_seconds=spec['seconds']))
    while True:
        try:
            unchanged(workspace, folder, spec)
            remaining = spec['seconds']-(time.monotonic()-started)
            if remaining <= 0:raise InfrastructureUnavailable('original native job budget exhausted','native_startup_budget_exhausted',True)
            startup_deadline=started+min(spec['seconds'],POLICY['maximum_startup_seconds'])
            outcome = launch(workspace, folder, spec, remaining, startup_deadline=startup_deadline)
            summary = dict(status='RECOVERED_BEFORE_CANDIDATE' if retries else 'NO_RETRY_REQUIRED',
                retries=retries, model_calls=0, candidate_repair_refunded=False,
                original_job_seconds=spec['seconds'], total_elapsed_seconds=time.monotonic()-started,
                scope='startup service only; outcome and physics acceptance unchanged')
            immutable_json(journal/'summary.json', summary)
            return dict(outcome, startup_recovery=summary)
        except InfrastructureUnavailable as exc:
            elapsed = time.monotonic()-started
            reason = 'FAULT_NOT_ELIGIBLE'; proof = None
            can_retry = eligible(exc)
            if can_retry:
                try:
                    unchanged(workspace, folder, spec)
                    settled_before_candidate(folder)
                except (OSError, ValueError, KeyError, TypeError) as invalid:
                    can_retry = False; reason = 'RECOVERY_EVIDENCE_UNVERIFIED'
                    proof = type(invalid).__name__+': '+str(invalid)
            if can_retry:
                if retries >= POLICY['max_retries']:
                    can_retry = False; reason = 'STARTUP_RETRY_LIMIT'
                elif elapsed+POLICY['backoff_seconds'][retries]+1 >= min(spec['seconds'], POLICY['maximum_startup_seconds']):
                    can_retry = False; reason = 'ORIGINAL_STARTUP_BUDGET_EXHAUSTED'
                else:reason = 'RETRY_UNCHANGED_BEFORE_CANDIDATE'
            event = dict(attempt=retries+1, infrastructure_code=exc.code, os_errno=exc.os_errno,
                before_execution=exc.before_execution, reason=reason, evidence_error=proof,
                elapsed_seconds=elapsed, retry=can_retry, model_calls=0,
                candidate_repair_refunded=False)
            if can_retry:
                try:event['retained_failure'] = archive(folder, retries+1)
                except (OSError, ValueError) as invalid:
                    # A partially retained startup must not be turned into a
                    # candidate repair or silently replayed from missing files.
                    raise InfrastructureUnavailable('startup archive unresolved: '+str(invalid),
                        'native_startup_archive_unresolved',True)
            immutable_json(journal/('attempt_'+str(retries+1).zfill(4)+'.json'), event)
            if not can_retry:
                immutable_json(journal/'summary.json', dict(status='STOPPED_WITHOUT_REPLAY', retries=retries,
                    reason=reason, infrastructure_code=exc.code, model_calls=0,
                    candidate_execution_started=True if (folder/'process/process_invocation.json').exists()
                    else False if exc.before_execution and proof is None else None))
                raise
            delay = POLICY['backoff_seconds'][retries]; retries += 1
            deadline = time.monotonic()+delay
            while time.monotonic() < deadline:
                from .workspace_progress import check_cancel
                check_cancel(workspace, folder)
                time.sleep(min(.1, max(0, deadline-time.monotonic())))
