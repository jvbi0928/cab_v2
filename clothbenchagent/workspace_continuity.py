"""Separate an Agent concern from authority to interrupt a target solve.

New workspaces pin this policy. Historical cancellation policies are not
rewritten. Native failures, owner short-run decisions, resource ceilings and
explicit user stops retain their existing independent stopping authority.
"""
from .contracts.strict_io import load
from .contracts.scene_package import digest, file_digest, immutable_json

POLICY=dict(version='target-continuity-v1',
    model_concern='record_and_await_target_not_cancel',
    owner_stops=['short_check_rejection', 'native_failure', 'resource_hard_limit', 'explicit_user_stop'],
    warning='No model belief, source citation or missing optional metric proves that a running target must stop.')

GUIDANCE=('Keep the original task moving toward execution and factual delivery. '
    'A tool input-format error is not a simulation failure: correct the documented field, reuse existing work. '
    'A diagnostic suspicion or unavailable optional metric is not a failed requirement. '
    'For continuity-policy target jobs, cancel_job records a cited concern without stopping the solver; await its result. '
    'Owner short checks, real execution failures, hard resource limits and user stops remain authoritative. '
    'After a passing short run continue the same frozen state. Report warnings and missing evidence honestly; '
    'do not reopen successful stages or start speculative side investigations merely to eliminate every uncertainty. '
    'A complete handoff may include unresolved warnings; it is not a claim of physical correctness.')


def protects(workspace, folder):
    if workspace.authority.get('execution_continuity_policy')!=POLICY:return False
    spec=load(folder/'spec.json')
    return spec.get('kind')=='adapter_target' or (spec.get('mainline') or {}).get('role')=='target'


def retain_concern(workspace, folder, reason, category, references):
    value=dict(schema_version='execution-concern-v1', job=folder.name,
        authority_digest=digest(workspace.authority), spec_sha256=file_digest(folder/'spec.json'),
        reason=reason, category=category, evidence=references,
        justification_certified=False, requested_by='internal_agent',
        disposition='RECORDED_CONTINUE_EXISTING_TARGET', cancellation_requested=False)
    name=digest(value)+'.json'
    for root in (workspace.owner/'execution_concerns', workspace.root/'evidence/execution_concerns'):
        path=root/folder.name/name;path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists():
            if load(path)!=value:raise ValueError('retained execution concern changed')
        else:immutable_json(path,value)
    return dict(job=folder.name,status='CONCERN_RECORDED_CONTINUE_TARGET',cancelled=False,
        cancellation_requested=False,concern='evidence/execution_concerns/'+folder.name+'/'+name,
        justification_certified=False,
        instruction='Concern retained, not judged false and not treated as a verified failure. Await this SAME job; '
                    'do not retry cancellation or launch a replacement. Owner checks and hard stops still apply. '
                    'Include the concern and actual observations in final delivery.')


def summary(workspace, job=None):
    root=workspace.owner/'execution_concerns'
    files=sorted((root/job).glob('*.json')) if job else sorted(root.glob('*/*.json'))
    entries=[]
    for path in files:
        row=load(path)
        spec=workspace.owner/'jobs'/row['job']/'spec.json'
        if row['authority_digest']!=digest(workspace.authority) or row['spec_sha256']!=file_digest(spec):
            raise ValueError('execution concern task/job identity changed')
        entries.append(dict(job=row['job'],category=row['category'],justification_certified=False,
            record='evidence/execution_concerns/'+row['job']+'/'+path.name,sha256=file_digest(path)))
    return dict(count=len(entries),records=entries[:16],truncated=len(entries)>16,
                scope='Retained Agent concerns, not verified physics failures or acceptance.')
