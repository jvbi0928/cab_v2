"""Owner-policy fixtures, not autonomous runs or physical validation."""
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_short_run import workspace,request
from clothbenchagent.contracts.scene_package import immutable_json,digest,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workflow_state as flow
from clothbenchagent.workspace_short_run import bind,status
from clothbenchagent.workspace_candidate_revision import permission


def frozen_target(w,key,result_status='PROCESS_FAILED',scope=None):
    short=bind(w,key,'native')
    parent=w.owner/'jobs/job_0001';parent.mkdir()
    immutable_json(parent/'spec.json',dict(kind='native',seconds=1,short_run=short))
    flow.execution_started(w,'job_0001',flow.authorize_execution(w,'native','a'*64))
    immutable_json(parent/'job_result.json',dict(status=result_status,failure_scope=scope))
    gate=parent/'short_gate';gate.mkdir()
    immutable_json(gate/'frozen_candidate.json',dict(fixture='external policy fixture, not native validation'))
    immutable_json(gate/'decision.json',dict(status='SHORT_PASSED_CONTINUE_SAME_STATE',
        freeze_sha256=file_digest(gate/'frozen_candidate.json')))
    flow.execution_settled(w,'job_0001')
    return parent


def test_terminal_execution_failure_allows_new_candidate_without_thaw_or_reset(tmp_path,monkeypatch):
    w,key=workspace(tmp_path,monkeypatch);parent=frozen_target(w,key)
    before={p.name:file_digest(p) for p in (parent/'short_gate').iterdir()}
    assert permission(w)['allowed']
    second=bind(w,key,'native')
    assert second['candidate_number']==2 and second['revision_parent']['previous_job']=='job_0001'
    assert status(w)['remaining_candidate_attempts']==3
    assert before=={p.name:file_digest(p) for p in (parent/'short_gate').iterdir()}
    assert len(w.jobs())==1  # Checking a permission does not launch a replacement.


@pytest.mark.parametrize('kind',['running','infrastructure','no_check','diagnostic_warning','missing_evidence','tamper','legacy'])
def test_no_replacement_for_unsettled_success_uncertainty_or_infrastructure(tmp_path,monkeypatch,kind):
    w,key=workspace(tmp_path,monkeypatch)
    parent=frozen_target(w,key,'PROCESS_FAILED' if kind=='infrastructure' else 'COMPLETE',
        'infrastructure' if kind=='infrastructure' else None)
    if kind=='running':monkeypatch.setattr(w,'running',lambda:['job_0001'])
    if kind=='tamper':(parent/'short_gate/frozen_candidate.json').write_text('{}')
    if kind=='legacy':
        # A legacy authority needs its own plan identity. This is a direct
        # policy fixture, not permission to mutate an accepted workspace.
        w.authority.pop('candidate_revision_policy')
        from clothbenchagent.workspace_short_run import plan
        key=plan(w,'work/short.json')['short_run']
    if kind in ('diagnostic_warning','missing_evidence'):
        p=w.owner/'scene_checks/job_0001';p.mkdir(parents=True)
        immutable_json(p/'scene_check.json',dict(job='job_0001',requirements_digest=digest(request()),
            status='TARGET_BINDING_VERIFIED' if kind=='diagnostic_warning' else 'BINDING_REJECTED',
            diagnostic_status='REVIEW_REQUIRED',failure_scope='evidence',issues=[dict(error='missing data')]))
    assert not permission(w)['allowed']
    with pytest.raises(ValueError,match='frozen'):bind(w,key,'native')


def test_full_check_violation_requires_current_task_and_stream_identity(tmp_path,monkeypatch):
    w,key=workspace(tmp_path,monkeypatch);parent=frozen_target(w,key,'COMPLETE')
    (parent/'native').mkdir();stream=parent/'native/states.jsonl';stream.write_text('synthetic policy fixture only\n')
    p=w.owner/'scene_checks/job_0001';p.mkdir(parents=True)
    immutable_json(p/'scene_check.json',dict(job='job_0001',requirements_digest=digest(request()),
        status='BINDING_REJECTED',failure_scope='candidate',issues=[dict(error='wrong effective constraint')],
        missing_evidence=[],state_stream_sha256=file_digest(stream)))
    grant=permission(w)
    assert grant['allowed'] and grant['check_sha256']==file_digest(p/'scene_check.json')
    stream.write_text('changed')
    with pytest.raises(ValueError,match='state stream'):permission(w)


def test_long_and_short_failures_share_original_four_candidates(tmp_path,monkeypatch):
    w,key=workspace(tmp_path,monkeypatch);frozen_target(w,key)
    for i in range(2,5):
        short=bind(w,key,'native');assert short['candidate_number']==i
        p=w.owner/'jobs'/('job_%04d'%i);p.mkdir()
        immutable_json(p/'spec.json',dict(kind='native',seconds=1,short_run=short))
        immutable_json(p/'job_result.json',dict(status='PROCESS_FAILED'))
        old=flow.state(w)
        flow._append(w,dict(old,selected_target=p.name),'synthetic_candidate_registered',old)
    assert not permission(w)['allowed']
    assert status(w)['remaining_candidate_attempts']==0
    with pytest.raises(ValueError,match='allowance'):bind(w,key,'native')


def test_rejected_replacement_input_does_not_lock_remaining_repairs(tmp_path,monkeypatch):
    w,key=workspace(tmp_path,monkeypatch);frozen_target(w,key)
    short=bind(w,key,'native');p=w.owner/'jobs/job_0002';p.mkdir()
    immutable_json(p/'spec.json',dict(kind='native',seconds=1,short_run=short))
    immutable_json(p/'job_result.json',dict(status='INPUT_REJECTED',failure_scope='candidate',candidate_execution_started=False))
    old=flow.state(w);flow._append(w,dict(old,selected_target=p.name),'synthetic_input_rejected',old)
    assert permission(w)['allowed'] and bind(w,key,'native')['candidate_number']==3
    assert status(w)['remaining_candidate_attempts']==2
