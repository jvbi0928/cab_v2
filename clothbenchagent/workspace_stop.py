"""Explicit owner cancellation, separate from agent concern and model timeout.

The candidate has no writable owner mount or tool for publishing this record.
Supervisors stop their own children and retain receipts; no PID guessing here.
The marker is permanent for this workspace. Resumption requires an explicit
owner revision, never deleting the marker or automatically restarting work.
"""
from datetime import datetime, timezone

from .contracts.strict_io import loads, canonical
from .contracts.scene_package import digest, file_digest

SCHEMA = 'owner-workspace-stop-v1'


class OwnerStop(ValueError):
    pass


def _read(workspace, path):
    if path.is_symlink():
        raise ValueError('redirected owner stop record')
    with path.open('rb') as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:raise ValueError('oversized owner stop record')
    row = loads(raw.decode('utf-8'), format='json')
    if (row.get('schema_version') != SCHEMA or row.get('requested_by') != 'owner' or
            row.get('authority_digest') != digest(workspace.authority) or
            not isinstance(row.get('reason'), str) or not row['reason'].strip()):
        raise ValueError('owner stop identity mismatch')
    return row


def requested(workspace):
    path = workspace.owner / 'user_stop.json'
    if not path.exists() and not path.is_symlink():
        return None
    row = _read(workspace, path)
    return dict(status='USER_STOPPED', failure_scope='explicit_user_stop',
                stop_record_sha256=file_digest(path), reason=row['reason'],
                scene_accepted=False, simulation_failure_established=False)


def request(workspace, reason):
    from .contracts.atomic_publication import write_bytes
    if not isinstance(reason, str) or not reason.strip() or len(reason.encode()) > 2000:
        raise ValueError('bounded explicit owner stop reason required')
    path = workspace.owner / 'user_stop.json'
    # Never acquire the workspace mutex held by an in-flight wait/tool. Atomic
    # publication makes the request visible to independent supervisors.
    row = dict(schema_version=SCHEMA, authority_digest=digest(workspace.authority),
               requested_by='owner', reason=reason, at_utc=datetime.now(timezone.utc).isoformat(),
               scope='Cancel this workspace work; retain jobs, usage, raw states and receipts. No automatic follow-up.')
    write_bytes(path, canonical(row) + b'\n', equivalent=lambda p: bool(_read(workspace, p)))
    return requested(workspace)


def guard(workspace):
    row = requested(workspace)
    if row:
        raise OwnerStop('USER_STOPPED: ' + row['reason'])


def monitor(workspace):
    row = requested(workspace)
    if row:
        from .process_receipt import SupervisedStop
        raise SupervisedStop('USER_STOPPED: ' + row['reason'], 'explicit_user_stop')
