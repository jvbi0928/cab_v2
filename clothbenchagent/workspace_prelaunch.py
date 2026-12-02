"""Conservative evidence for settled adapter submissions before execution.

The controlled launcher records invocation before creating a child process.
This path never refunds a reservation or erases a candidate attempt. It only
allows same-task working assets to survive a checker/contract revision when
no process, protocol, state, or short-run freeze evidence exists.
"""
from pathlib import Path
from .contracts.strict_io import load
from .contracts.scene_package import file_digest,digest


def retained_submission(folder):
    folder=Path(folder)
    spec=load(folder/'spec.json');result=load(folder/'job_result.json')
    allowed=('SUPERVISOR_ERROR','INPUT_REJECTED','OWNER_PRELAUNCH_ERROR')
    if spec.get('kind')!='adapter_target' or not spec.get('short_run') or result.get('status') not in allowed:
        raise ValueError('preparation transfer cannot replay native/target execution or reset repairs')
    if result.get('candidate_execution_started') not in (None,False):raise ValueError('target execution may have started')
    # Absence is interpreted ONLY under the owner adapter launcher protocol,
    # not arbitrary candidate scripts or candidate self-reported booleans.
    forbidden=('adapter','snapshots','transcript','short_gate','control_channel.json','schedule_receipt.json')
    if any((folder/name).exists() for name in forbidden):raise ValueError('native/target execution or freeze evidence forbids preparation recovery')
    for name in ('process','results'):
        path=folder/name
        if path.is_symlink() or path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise ValueError('native/target launch or output evidence forbids preparation recovery')
    return dict(job=folder.name,source_workspace=str(folder.parent.parent.parent),
        spec_sha256=file_digest(folder/'spec.json'),result_sha256=file_digest(folder/'job_result.json'),
        status=result['status'],short_status='PRELAUNCH_NO_SHORT_STATE',inherited=True,
        counts_as_candidate=result.get('failure_scope')!='infrastructure',
        candidate_number=spec['short_run'].get('candidate_number'),
        scope='No owner-controlled process invocation or native/protocol output; old charges and candidate classification retained without refund.')


def verify_attempt(row):
    folder=Path(row['source_workspace'])/'owner/jobs'/row['job']
    if retained_submission(folder)!=row:raise ValueError('inherited target submission changed')
    return row
