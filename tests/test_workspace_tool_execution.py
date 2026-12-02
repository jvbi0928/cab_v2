"""Generic broker coordination; synthetic receipts are NOT solver/model evidence."""
import fcntl
import json
import os

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench, invoke
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.contracts.scene_package import digest, immutable_json, file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_proposal_contract import VALIDATOR
from clothbenchagent.workspace_tool_contract import FIELDS, argument_schema, model_tool, validate
from clothbenchagent.workspace_tool_execution import LAUNCH_OPERATIONS, execution_feedback, payload
from clothbenchagent.workspace_tool_handoff import envelope


def arguments(operation):
    value = dict(op=operation, wait=True)
    if operation in ('exec', 'native_exec'):value.update(argv=['python3', 'driver.py'])
    if operation == 'native_exec':value['assets'] = ['work/mesh.obj']
    if operation in ('adapter_exec', 'adapter_probe'):value['document'] = {}
    if operation == 'component_exec':value.update(component='synthetic.generator', request={})
    if operation == 'analysis_exec':
        value.update(job='job_0000', program='pass', purpose='fixture', question='fixture',
                     exit_condition='fixture', obligation_ids=['task:goal'])
    return value


def synthetic_launch(w, monkeypatch, status='COMPLETE'):
    """Replace ONLY launch/admission, exercise actual broker wait/receipts/poll."""
    original = w._perform
    starts = []
    def perform(args):
        if args['op'] not in LAUNCH_OPERATIONS:return original(args)
        validate(args)
        starts.append(args)
        folder = w.owner/'jobs/job_0001'
        folder.mkdir()
        immutable_json(folder/'spec.json', dict(kind='component', seconds=1))
        immutable_json(folder/'job_result.json', dict(status=status, scene_accepted=False))
        return envelope(execution_feedback(args['op'], dict(job=folder.name, status='STARTED')))
    monkeypatch.setattr(w, '_perform', perform)
    return starts


def test_model_visible_outer_schema_matches_every_operation_without_expanding_common_types():
    public = model_tool()['inputSchema']
    VALIDATOR.check_schema(public)
    assert len(public['oneOf']) == len(FIELDS)
    for operation in FIELDS:
        candidates = [dict(op=operation), dict(op=operation, job='job_0001'),
                      dict(op=operation, document={}), dict(op=operation, path='work/a.json'),
                      dict(op=operation, path='work/a.json', count=64),
                      dict(op=operation, job='job_0001', wait=True)]
        if operation in LAUNCH_OPERATIONS:candidates.append(arguments(operation))
        for value in candidates:
            assert VALIDATOR(public).is_valid(value) == VALIDATOR(argument_schema(operation)).is_valid(value)
    assert not VALIDATOR(public).is_valid(dict(op='await_job'))
    assert not VALIDATOR(public).is_valid(dict(op='json_read', path='work/a.json', count=64))
    assert not VALIDATOR(public).is_valid(dict(op='read', path='work/a', job='job_0001'))
    assert VALIDATOR(public).is_valid(dict(op='read', path='work/a', count=200))


@pytest.mark.parametrize('operation', sorted(LAUNCH_OPERATIONS))
def test_joined_launch_is_once_and_joins_exact_retained_id(tmp_path, monkeypatch, operation):
    from clothbenchagent import workflow_scheduler
    w = bench(tmp_path)
    starts = synthetic_launch(w, monkeypatch)
    original = workflow_scheduler.await_job
    waits = []
    def check_unlocked(workspace, job):
        with (w.owner/'workspace.lock').open('a+b') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        waits.append(job)
        return original(workspace, job)
    monkeypatch.setattr(workflow_scheduler, 'await_job', check_unlocked)
    args = arguments(operation)
    result, row = invoke(w, 'join', **args)
    assert result['success'] and row['status'] == 'FINISHED'
    assert row['job'] == row['launch']['job'] == 'job_0001'
    assert row['result']['status'] == 'COMPLETE' and not row['result']['scene_accepted']
    folder = w.owner/'tools'/digest('join')
    assert row['launch']['receipt_sha256'] == file_digest(folder/'launch_result.json')
    assert w.dispatch('join', args) == result
    assert waits == ['job_0001'] and len(starts) == len(w.jobs()) == 1
    assert len(list((w.owner/'tools').iterdir())) == 1


def test_launch_rejection_never_runs_wait_or_creates_a_job(tmp_path, monkeypatch):
    from clothbenchagent import workflow_scheduler
    w = bench(tmp_path)
    monkeypatch.setattr(workflow_scheduler, 'await_job', lambda *a: pytest.fail('must not wait after rejection'))
    result, error = invoke(w, 'invalid', op='exec', argv=['python3'], seconds='10', wait=True)
    assert not result['success'] and error['help']['failure_scope'] == 'interface_input'
    assert not w.jobs() and not (w.owner/'tools'/digest('invalid')/'launch_result.json').exists()
    assert w.dispatch('invalid', dict(op='exec', argv=['python3'], seconds='10', wait=True)) == result


def test_finished_failed_process_is_not_laundered_into_success_or_retried(tmp_path, monkeypatch):
    w = bench(tmp_path)
    starts = synthetic_launch(w, monkeypatch, status='PROCESS_FAILED')
    result, row = invoke(w, 'failed', **arguments('exec'))
    assert result['success']  # Transport completed, NOT simulation acceptance.
    assert row['status'] == 'FINISHED' and row['result']['status'] == 'PROCESS_FAILED'
    assert not row['result']['scene_accepted'] and len(starts) == 1


def test_disconnect_after_launch_recovers_wait_only(tmp_path, monkeypatch):
    from clothbenchagent import workflow_scheduler
    w = bench(tmp_path)
    starts = synthetic_launch(w, monkeypatch)
    original = workflow_scheduler.await_job
    def disconnect(*args):raise KeyboardInterrupt('synthetic client loss')
    monkeypatch.setattr(workflow_scheduler, 'await_job', disconnect)
    with pytest.raises(KeyboardInterrupt):w.dispatch('join', arguments('exec'))
    folder = w.owner/'tools'/digest('join')
    assert (folder/'launch_result.json').exists() and not (folder/'result.json').exists()
    monkeypatch.setattr(workflow_scheduler, 'await_job', original)
    restored = Workspace(w.root)
    assert restored.reconcile_waits() == [dict(call_id='join', success=True)]
    result = restored.dispatch('join', arguments('exec'))
    assert payload(result)['job'] == 'job_0001' and len(starts) == len(w.jobs()) == 1


def test_unknown_partial_launch_is_never_replayed(tmp_path, monkeypatch):
    w = bench(tmp_path)
    folder = w.owner/'tools'/digest('uncertain')
    folder.mkdir()
    immutable_json(folder/'request.json', dict(call_id='uncertain', arguments=arguments('exec')))
    monkeypatch.setattr(w, '_perform', lambda *a: pytest.fail('unknown launch must not execute again'))
    with pytest.raises(ValueError, match='unsettled'):w.dispatch('uncertain', arguments('exec'))
    assert w.reconcile_waits() == [] and not w.jobs()


def test_unresolved_wait_returns_same_job_recovery_not_another_launch(tmp_path, monkeypatch):
    from clothbenchagent import workflow_scheduler
    w = bench(tmp_path)
    starts = synthetic_launch(w, monkeypatch)
    monkeypatch.setattr(workflow_scheduler, 'await_job', lambda workspace, job:
                        dict(job=job, status='WAIT_DEADLINE_UNRESOLVED'))
    result, row = invoke(w, 'join', **arguments('exec'))
    assert result['success'] and row['status'] == 'WAIT_DEADLINE_UNRESOLVED'
    assert row['next_call'] == dict(op='await_job', job='job_0001')
    assert len(starts) == 1


def test_joined_scratch_analysis_preserves_live_target_and_passes_only_domain_arguments(tmp_path, monkeypatch):
    from tests.test_workspace_scratch import running, launch_stub, ARGS
    from clothbenchagent import workflow_scheduler, workflow_state
    w = running(tmp_path)
    launches = launch_stub(monkeypatch)
    before = workflow_state.state(w)
    def settle_analysis(workspace, job):
        assert job == 'job_0002' and workspace.running() == ['job_0001', 'job_0002']
        immutable_json(workspace.owner/'jobs'/job/'job_result.json', dict(status='COMPLETE', charged_seconds=1))
        return dict(job=job, status='FINISHED', result=dict(status='COMPLETE'))
    monkeypatch.setattr(workflow_scheduler, 'await_job', settle_analysis)
    result, row = invoke(w, 'scratch', op='analysis_exec', wait=True, **ARGS)
    assert result['success'] and row['job'] == 'job_0002'
    assert row['launch']['job'] != ARGS['job']  # Join analysis, not its parent target.
    assert len(launches) == 1 and w.running() == ['job_0001']
    after = workflow_state.state(w)
    for key in ('selected_target', 'active_intent', 'stage'):
        assert before[key] == after[key]


def test_missing_job_and_active_job_rejections_give_real_recovery_without_guessing(tmp_path):
    w = bench(tmp_path)
    (w.owner/'jobs/job_0001').mkdir()
    (w.owner/'jobs/job_0002').mkdir()  # Deliberate ambiguous/unresolved fixture.
    for key, args in [('missing', dict(op='await_job')),
                      ('active', dict(op='write', path='work/a', content='x', expected_sha256=None))]:
        result, error = invoke(w, key, **args)
        assert not result['success'] and not error['help']['attempted_operation_executed']
        assert error['help']['active_jobs'] == ['job_0001', 'job_0002']
        assert error['help']['recovery_calls'] == [dict(op='await_job', job='job_0001'), dict(op='await_job', job='job_0002')]
    assert not (w.work/'a').exists() and len(w.jobs()) == 2
    result, _ = invoke(w, 'source', op='read', path='source/example/api.py')
    assert result['success']  # Useful source investigation remains available.


def test_async_launch_and_pagination_expose_complete_next_calls(tmp_path, monkeypatch):
    w = bench(tmp_path)
    synthetic_launch(w, monkeypatch)
    result, row = invoke(w, 'async', op='exec', argv=['python3', 'driver.py'])
    assert result['success'] and row['status'] == 'STARTED'
    assert row['next_call'] == dict(op='await_job', job='job_0001')
    assert not (w.owner/'jobs/job_0001/wait_state.json').exists()
    assert invoke(w, 'wait', **row['next_call'])[1]['status'] == 'FINISHED'
    (w.work/'a.json').write_text(json.dumps(list(range(70))))
    args = dict(op='json_read', path='work/a.json', count=32)
    seen = []
    while args:
        result, row = invoke(w, 'page-'+str(len(seen)), **args)
        assert result['success']
        seen.extend(entry['summary']['value'] for entry in row['entries'])
        args = row['next']
        if args:assert VALIDATOR(model_tool()['inputSchema']).is_valid(args)
    assert seen == list(range(70))


def test_plan_help_discloses_actual_availability_without_requiring_a_help_read(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.workspace_tool_contract import help_for
    for selected in (False, True):
        w = create(tmp_path/str(selected), 'Synthetic policy disclosure', mainline=selected)
        for op in ('workflow_plan', 'workflow_return'):
            assert help_for(w, op)['available'] is selected
        # No extra "has read help" gate: an ordinary source/work operation works.
        assert invoke(w, 'list', op='list', path='work')[0]['success']


def test_cli_mainline_policy_is_explicit_fresh_only(tmp_path, monkeypatch):
    import sys
    from tools import run_agent_workspace
    captured = []
    monkeypatch.setattr(run_agent_workspace, 'configure', lambda w, **kw: captured.append(w.authority['mainline_policy']))
    request = tmp_path/'request.txt'
    request.write_text('Synthetic generic work; no model call')
    root = tmp_path/'fresh'
    monkeypatch.setattr(sys, 'argv', ['run_agent_workspace.py', '--output', str(root),
        '--request', str(request), '--mainline', '--prepare-only'])
    assert run_agent_workspace.main() == 0 and captured[0]['version'] == 'mainline-v2'
    monkeypatch.setattr(sys, 'argv', ['run_agent_workspace.py', '--output', str(root),
        '--resume-message', str(request), '--mainline'])
    with pytest.raises(SystemExit):run_agent_workspace.main()
    assert len(captured) == 1


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real isolated process, not model or physics')
def test_real_isolated_launch_wait_replays_receipt_not_process(tmp_path):
    w = bench(tmp_path)
    args = dict(op='exec', argv=['python3', '-c', 'from pathlib import Path; Path("once.txt").write_text("executed")'], seconds=10, wait=True)
    result, row = invoke(w, 'real', **args)
    assert result['success'] and row['status'] == 'FINISHED'
    assert row['result']['status'] == 'COMPLETE'
    assert (w.work/'once.txt').read_text() == 'executed'
    assert w.dispatch('real', args) == result and len(w.jobs()) == 1
