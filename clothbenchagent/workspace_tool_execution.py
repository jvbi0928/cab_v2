"""Solver-independent tool coordination; never infer physics or retry execution."""
import json

from .contracts.tool_feedback import ToolContractError


LAUNCH_OPERATIONS = frozenset(('exec', 'native_exec', 'component_exec',
                               'adapter_probe', 'adapter_exec', 'analysis_exec'))

GUIDANCE = '''Tool-use discipline (all repositories, not a scene recipe):
Every workspace call uses op to select the action, e.g. {op:"workflow_status"}.
The field operation ONLY selects the help topic, e.g. {op:"tool_help",operation:"exec"}.
Before first use or after a contract change, inspect the relevant tool_help and component/native
contract unless its exact current requirements are already supplied. Reuse current contracts;
do not repeatedly read help or invent fields, enum values, job IDs, paths or hashes.
For ordinary sequential execution prefer wait=true on launch operations. The owner retains the
actual launch receipt and joins THAT job; no second launch or model-written job-ID plumbing.
Use wait=false (the backward-compatible default) when asynchronous inspection is useful, then
follow the returned next_call with its actual job ID. Never parallelize workspace mutations.
A tool response is an envelope: check success and parse the first inputText in contentItems as
JSON; job/status/next_call are in that payload, NOT at the envelope root. Inspect owner controls
in the remaining items too. OWNER_TOOL_PENDING is not a completed result: yield as instructed.
Stop the dependent call chain on a failed or unresolved result; do not continue a loop using
missing fields. Correct the indicated interface input using the same assets/configuration;
an interface-input rejection is not a failed simulation or a reason to consume a physical repair.
Tool success means the call returned, not that its process, checks or scene passed. Inspect the
terminal result and independent checks before proceeding. Unknown execution outcomes must be
reconciled against retained receipts, never retried by launching another job.
'''


def payload(result):
    """Decode the broker's primary receipt, not an arbitrary stdout message."""
    value = json.loads(result['contentItems'][0]['text'])
    if not isinstance(value, dict):raise ValueError('tool receipt must contain an object')
    return value


def launched_job(result):
    value = payload(result)
    if (result.get('success') is not True or value.get('status') != 'STARTED'
            or not isinstance(value.get('job'), str) or not value['job']):
        raise ValueError('no definite launch receipt; reconcile, never replay execution')
    return value['job']


def active_job_error(jobs):
    return ToolContractError(
        'job is active or unresolved; work edits/reads and new executions are blocked, '
        'but input_snapshot and read-only source/evidence remain available',
        code='ACTIVE_JOB_REQUIRES_JOIN', failure_scope='execution_order',
        attempted_operation_executed=False, active_jobs=jobs,
        recovery_calls=[dict(op='await_job', job=job) for job in jobs],
        next_action='Join the listed existing job(s); do not relaunch, cancel or change simulation inputs. '
                    'A missing terminal receipt is unresolved, not a failed simulation.')


def failure(workspace, arguments, exc):
    error = dict(error=type(exc).__name__ + ': ' + str(exc))
    help_fields = getattr(exc, 'tool_help', None)
    if help_fields is not None:
        error['help'] = dict(help_fields)
        # Suggestions only: do not silently choose an ID or execute a recovery.
        if (isinstance(arguments, dict) and arguments.get('op') == 'await_job'
                and 'job' in help_fields.get('missing', [])):
            jobs = workspace.running()
            error['help'].update(active_jobs=jobs,
                recovery_calls=[dict(op='await_job', job=job) for job in jobs])
    return dict(success=False, contentItems=[dict(type='inputText', text=json.dumps(error))])


def execution_feedback(operation, value):
    if operation in LAUNCH_OPERATIONS and value.get('status') == 'STARTED':
        value = dict(value, next_call=dict(op='await_job', job=value['job']),
            execution_complete=False,
            next_action='Follow next_call before dependent work. STARTED is not completion or scene acceptance.')
    return value
