"""New candidates after a terminal post-prefix failure; never thaw an old one.

Authority is explicit for new workspaces. Diagnostics, incomplete evidence and
service failures do not authorize replacing a successfully frozen simulation.
"""
from .contracts.strict_io import load
from .contracts.scene_package import digest,file_digest

POLICY=dict(version='terminal-candidate-revision-v1',shared_short_and_long_budget=True,
    user_requirements_mutable=False,check_thresholds_mutable=False,
    scope='Only a new candidate after retained terminal failure; original frozen inputs and results remain unchanged.')


def permission(workspace):
    denied=dict(allowed=False,reason='No explicit post-freeze revision policy; continue/check the existing candidate.')
    if workspace.authority.get('candidate_revision_policy')!=POLICY:return denied
    from .workspace_short_run import attempts,POLICY as short_policy
    from .workflow_state import state
    rows=attempts(workspace)
    frozen=[r for r in rows if (workspace.owner/'jobs'/r['job']/'short_gate/frozen_candidate.json').exists()]
    if not frozen:return dict(allowed=False,reason='No frozen candidate; ordinary pre-pass repair rules apply.')
    if workspace.running():return dict(allowed=False,reason='A job is still active or unresolved; do not replace it.')
    if sum(r['counts_as_candidate'] for r in rows)>=1+short_policy['maximum_repairs']:
        return dict(allowed=False,reason='The original shared candidate/repair allowance is exhausted.')
    latest=rows[-1]
    if state(workspace).get('selected_target')!=latest['job']:
        return dict(allowed=False,reason='Latest short-run candidate is not the selected target.')
    ancestor=workspace.owner/'jobs'/frozen[-1]['job']/'short_gate'
    decision_path=ancestor/'decision.json'
    if not decision_path.exists():return dict(allowed=False,reason='Missing retained short-gate decision.')
    decision=load(decision_path)
    if (decision.get('status')!='SHORT_PASSED_CONTINUE_SAME_STATE' or
            decision.get('freeze_sha256')!=file_digest(ancestor/'frozen_candidate.json')):
        return dict(allowed=False,reason='Frozen candidate identity is not verified.')
    folder=workspace.owner/'jobs'/latest['job']
    result_path=folder/'job_result.json'
    if not result_path.exists():return dict(allowed=False,reason='Missing terminal target receipt.')
    result=load(result_path)
    if result.get('failure_scope')=='infrastructure':
        return dict(allowed=False,reason='Infrastructure failure needs service recovery, not a new physical candidate.')
    evidence=dict(previous_job=latest['job'],previous_result_sha256=file_digest(result_path),
                  frozen_ancestor=frozen[-1]['job'],freeze_sha256=decision['freeze_sha256'])
    if result.get('status')=='PROCESS_FAILED':
        return dict(evidence,allowed=True,reason='Terminal target execution failure; diagnose before modifying the new candidate.')
    if (result.get('status')=='INPUT_REJECTED' and result.get('failure_scope')=='candidate'
            and result.get('candidate_execution_started') is False):
        return dict(evidence,allowed=True,reason='New candidate input validation failed; fix the input within the same shared repair allowance.')
    check=workspace.owner/'scene_checks'/latest['job']/'scene_check.json'
    if not check.exists():return dict(allowed=False,reason='Await the independent full check; no terminal rejection evidence yet.')
    report=load(check,max_bytes=16*1024**2)
    requirements=load(workspace.file('source/task/requirements.json'))
    if report.get('job')!=latest['job'] or report.get('requirements_digest')!=digest(requirements):
        raise ValueError('revision check identity differs from current task/target')
    if (report.get('failure_scope')!='candidate' or report.get('status')!='BINDING_REJECTED'
            or not report.get('issues') or report.get('missing_evidence')):
        return dict(allowed=False,reason='No independently established candidate violation; warnings or missing evidence do not authorize replacement.')
    from .repository_execution import stream_root
    stream=stream_root(workspace,latest['job'])/'states.jsonl'
    if not stream.exists() or report.get('state_stream_sha256')!=file_digest(stream):
        raise ValueError('revision evidence does not bind the retained native state stream')
    return dict(evidence,allowed=True,reason='Independent full check rejected candidate requirements.',
                check_sha256=file_digest(check))
