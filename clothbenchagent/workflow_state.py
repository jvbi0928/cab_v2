"""Durable main-task constraints, not a judge of arbitrary model reasoning.

Only the owner mutates this journal. A declared purpose is a claim, not proof
of relevance; structural enforcement complements source/result review.
"""
import json
import os
import tempfile

from .contracts.scene_package import digest, file_digest
from .contracts.strict_io import load, exact_fields
from .contracts.tool_feedback import ToolContractError

STAGES = ('PREPARING', 'READY', 'RUNNING', 'EVALUATING', 'REPAIRING', 'PACKAGING', 'PAUSED', 'BLOCKED', 'CLOSED')
ROLES = ('target', 'diagnostic', 'component', 'analysis', 'delivery', 'infrastructure_probe')
PLAN_FIELDS = {'stage', 'role', 'purpose', 'obligation_ids', 'question', 'expected_result',
               'exit_condition', 'return_stage', 'operation_budget', 'related_job', 'repeat_reason'}
RETURN_FIELDS = {'outcome', 'evidence', 'next_action'}


def document_contract(operation,workspace=None):
    if operation=='workflow_return':
        return dict(required=sorted(RETURN_FIELDS),inline_required=['outcome','next_action'],
            inline_defaults='Omitted evidence lists this intent\'s actual retained jobs, or explicitly states no execution evidence.',
            fields={k:'nonempty UTF-8 string <=2000 bytes; evidence is a short text with paths/IDs, not an object' for k in sorted(RETURN_FIELDS)})
    all_known=bool(workspace and (workspace.authority.get('mainline_policy') or {}).get('obligation_selection')=='all-distinct-known-ids-v1')
    return dict(required=sorted(PLAN_FIELDS),fields=dict(
        stage=['PREPARING','READY','EVALUATING','REPAIRING','PACKAGING'],role=list(ROLES),
        purpose='nonempty UTF-8 string <=1000 bytes',question='nonempty UTF-8 string <=1000 bytes',
        expected_result='nonempty UTF-8 string <=1000 bytes',exit_condition='nonempty UTF-8 string <=1000 bytes',
        obligation_ids=('Any nonempty subset of distinct current_mainline.obligation_ids; no invented IDs' if all_known else
                        '1..12 distinct strings from current_mainline.obligation_ids; never invent IDs'),
        return_stage=['PREPARING','READY','EVALUATING','REPAIRING','PACKAGING'],operation_budget='integer 1..8',
        related_job='existing job ID or null',repeat_reason='nonempty UTF-8 string <=1000 bytes or null'),
        inline_required=['role','purpose'],
        inline_defaults='Other fields may be omitted in document. Owner derives bookkeeping from current mainline, defaults to one execution and task:goal, and uses purpose as question. Explicit values are still validated. The full path document remains compatible.',
        rules='Target role requires READY. In newly authorized workspaces an inline next plan can atomically close an executed, settled intent using real receipts. Active or unexecuted intents still require await/explicit return. Defaults do not prove semantic relevance.')


def _text(value, name, limit=1000):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit:
        raise ToolContractError('bounded nonempty '+name+' required; UTF-8 text up to %d bytes'%limit,
            field=name,code='INVALID_TEXT',observed_type=type(value).__name__,
            observed_bytes=len(value.encode()) if isinstance(value,str) else None,maximum=limit,
            next_action='Provide a short text summary and retained evidence paths/IDs, not an object or raw state array.')
    return value


def enabled(workspace):
    return workspace.authority.get('mainline_policy') is not None


def initialize(workspace):
    folder = workspace.owner / 'workflow'
    folder.mkdir(exist_ok=True)
    if list(folder.glob('event_*.json')):
        return state(workspace)
    requirements = workspace.root / 'source/task/requirements.json'
    req = load(requirements) if requirements.exists() else {}
    value = dict(schema_version='workspace-mainline-v1', task_id=digest(workspace.authority['request']),
        request=workspace.authority['request'], requirements_digest=digest(req),
        obligation_ids=['task:goal'] + ['requirement:' + k for k in sorted(req)],
        stage='PREPARING', active_intent=None, selected_target=None, job_roles={},
        closed_intents=[], control_files=[], next_action='Prepare the requested assets and native mapping.',
        finalization_reason=None, finalization_tool_ceiling=None, completion=None,
        goal_change_allowed=False, relevance_certified=False)
    return _append(workspace, value, 'created', None)


def state(workspace):
    records = sorted((workspace.owner / 'workflow').glob('event_*.json'))
    if not records:
        raise ValueError('mainline not initialized')
    parent = None
    current = None
    for i, path in enumerate(records, 1):
        row = load(path, max_bytes=256*1024)
        if (path.name != 'event_%06d.json' % i or row['sequence'] != i or
                row['parent'] != parent or row['state']['task_id'] != digest(workspace.authority['request']) or
                row['state']['request'] != workspace.authority['request']):
            raise ValueError('mainline journal identity or sequence changed')
        current = row['state']; parent = file_digest(path)
    return current


def _append(workspace, value, event, previous):
    folder = workspace.owner / 'workflow'
    records = sorted(folder.glob('event_*.json'))
    if len(records) >= 2048:
        raise ValueError('mainline journal grant exhausted')
    if previous is not None and state(workspace) != previous:
        raise ValueError('mainline changed; inspect current state')
    row = dict(sequence=len(records)+1, parent=file_digest(records[-1]) if records else None,
               event=event, state=value)
    # Atomic publication; a dead writer cannot expose a half-written event.
    fd, name = tempfile.mkstemp(prefix='.pending_', dir=str(folder))
    with os.fdopen(fd, 'w') as stream:
        json.dump(row, stream, ensure_ascii=False, allow_nan=False)
        stream.flush(); os.fsync(stream.fileno())
    os.replace(name, str(folder / ('event_%06d.json' % (len(records)+1))))
    return value


def summary(workspace):
    if not enabled(workspace):
        return dict(enabled=False, reason='legacy workspace; no silent policy migration')
    value = state(workspace)
    return {key: value.get(key) for key in ('task_id', 'stage', 'obligation_ids', 'active_intent',
        'selected_target', 'next_action', 'relevance_certified', 'finalization_reason', 'finalization_tool_ceiling', 'completion')}


def plan(workspace, path):
    from .workspace_decisions import proposal
    if not enabled(workspace):
        raise ValueError('mainline policy not registered')
    old = state(workspace);original=old;settled=None
    if old.get('finalization_reason') or old['stage'] in ('CLOSED','BLOCKED','PAUSED'):
        raise ValueError('mainline is in owner-controlled finalization; no new exploration')
    if workspace.running():
        raise ValueError('await the current job before changing the mainline intent')
    if old['active_intent'] is not None:
        active=old['active_intent'];jobs=[]
        if isinstance(path,dict) and workspace.authority['mainline_policy'].get('automatic_settled_return') and active['executions']:
            for folder in workspace.jobs():
                spec=load(folder/'spec.json');receipt=folder/'job_result.json'
                if (spec.get('mainline') or {}).get('intent_id')==active['intent_id']:
                    if not receipt.exists():raise ValueError('settled intent requires retained terminal receipts')
                    jobs.append(dict(job=folder.name,status=load(receipt)['status'],receipt_sha256=file_digest(receipt)))
        if not jobs or len(jobs)!=active['executions']:
            raise ValueError('return from the current subtask before opening another; no nested research')
        settled=dict(intent_id=active['intent_id'],role=active['role'],purpose=active['purpose'],executions=active['executions'],
            outcome='Execution settled; terminal status is not proof of task acceptance.',
            evidence=json.dumps(jobs,separators=(',',':')),next_action=None,automatic=True)
        old=dict(old,active_intent=None,stage=active['return_stage'],closed_intents=old['closed_intents']+[settled])
    row = proposal(workspace, path)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'workflow_plan',row,inline=isinstance(path,dict))
    if isinstance(path,dict):
        exact_fields(row,{'role','purpose'},PLAN_FIELDS-{'role','purpose'})
        role=row['role']
        stage=('READY' if role=='target' else 'PACKAGING' if role=='delivery' else
               'EVALUATING' if role in ('analysis','diagnostic') and old['selected_target'] else
               old['stage'] if old['stage'] in ('PREPARING','EVALUATING','REPAIRING') else 'PREPARING')
        defaults=dict(stage=stage,obligation_ids=['task:goal'],question=row['purpose'],
            expected_result='Relevant measured results or a specific unresolved blocker.',
            exit_condition='Return when the question is answered or the bounded operation is exhausted.',
            return_stage='EVALUATING' if role in ('target','diagnostic','analysis') else stage,
            operation_budget=1,related_job=old['selected_target'] if role in ('analysis','diagnostic') else None,
            repeat_reason=None)
        row=dict(defaults,**row)
    exact_fields(row, PLAN_FIELDS)
    if row['stage'] not in ('PREPARING', 'READY', 'EVALUATING', 'REPAIRING', 'PACKAGING'):
        raise ValueError('agent may plan task work, not self-certify RUNNING/CLOSED')
    if row['return_stage'] not in ('PREPARING', 'READY', 'EVALUATING', 'REPAIRING', 'PACKAGING') or row['role'] not in ROLES:
        raise ValueError('known job role and return stage required')
    for key in ('purpose', 'question', 'expected_result', 'exit_condition'):
        _text(row[key], key)
    ids=row['obligation_ids']
    if not isinstance(ids,list) or not ids or any(not isinstance(v,str) for v in ids):
        raise ToolContractError('obligation_ids must be a nonempty list of known strings',
            code='INVALID_OBLIGATION_LIST',field='obligation_ids',expected=old['obligation_ids'])
    if len(set(ids))!=len(ids):
        raise ToolContractError('obligation_ids contains duplicates',code='DUPLICATE_TASK_OBLIGATION',field='obligation_ids')
    if not set(ids).issubset(old['obligation_ids']):
        raise ToolContractError('operation must bind existing task obligations, not invent new goals',
            code='UNKNOWN_TASK_OBLIGATION',field='obligation_ids',expected=old['obligation_ids'],
            next_action='Select distinct IDs from expected, or omit the inline field to bind task:goal. Do not invent new IDs.')
    if workspace.authority['mainline_policy'].get('obligation_selection')!='all-distinct-known-ids-v1' and len(ids)>12:
        raise ToolContractError('legacy workspace allows at most 12 obligation IDs',
            code='OBLIGATION_COUNT_LIMIT',field='obligation_ids',observed=len(ids),maximum=12)
    if type(row['operation_budget']) is not int or not 1 <= row['operation_budget'] <= 8:
        raise ValueError('subtask allows 1..8 executions, within the unchanged global budget')
    if row['related_job'] is not None:
        from .workspace_progress import job_folder
        job_folder(workspace, row['related_job'])
    if row['repeat_reason'] is not None:
        _text(row['repeat_reason'], 'specific reason for repeating unchanged work')
    if row['role'] == 'target' and row['stage'] != 'READY':
        raise ValueError('target execution must be explicitly prepared as READY')
    if row['stage'] == 'PACKAGING' and row['role'] != 'delivery':
        raise ValueError('packaging cannot open a new simulation or research branch')
    if row['role'] in ('analysis', 'diagnostic') and old['selected_target'] and row['related_job'] is None:
        raise ValueError('post-target diagnosis must identify the job it helps resolve')
    if len(old['closed_intents']) >= 64:
        raise ValueError('bounded task plan revisions exhausted; report the remaining blocker')
    if settled is not None:settled['next_action']=row['purpose']
    intent = dict(row, intent_id='intent_%04d' % (len(old['closed_intents'])+1), executions=0)
    value = dict(old, stage=row['stage'], active_intent=intent, next_action=row['purpose'],
                 control_files=sorted(set(old['control_files']+([path] if isinstance(path,str) else []))))
    _append(workspace, value, 'settled_return_and_intent_opened' if settled else 'intent_opened', original)
    return summary(workspace)


def return_to_mainline(workspace, path):
    from .workspace_decisions import proposal
    old = state(workspace)
    if old['active_intent'] is None or workspace.running():
        raise ValueError('a settled active subtask is required before returning')
    row = proposal(workspace, path)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'workflow_return',row,inline=isinstance(path,dict))
    if isinstance(path,dict):
        exact_fields(row,{'outcome','next_action'},{'evidence'})
        if 'evidence' not in row:
            jobs=[]
            for folder in workspace.jobs():
                spec=load(folder/'spec.json')
                if (spec.get('mainline') or {}).get('intent_id')==old['active_intent']['intent_id']:
                    receipt=folder/'job_result.json'
                    if receipt.exists():
                        jobs.append(folder.name+': '+str(load(receipt).get('status','unknown')))
            row['evidence']='Retained job results: '+', '.join(jobs) if jobs else 'No execution evidence registered for this intent; outcome remains an agent statement.'
    exact_fields(row, RETURN_FIELDS)
    for key in row:
        _text(row[key], key, 2000)
    active = old['active_intent']
    closed = dict(intent_id=active['intent_id'], role=active['role'], purpose=active['purpose'],
                  executions=active['executions'], **row)
    value = dict(old, active_intent=None, stage='PACKAGING' if old.get('finalization_reason') else active['return_stage'],
                 closed_intents=old['closed_intents']+[closed], next_action=row['next_action'],
                 control_files=sorted(set(old['control_files']+([path] if isinstance(path,str) else []))))
    _append(workspace, value, 'returned_to_mainline', old)
    return summary(workspace)


def authorize_execution(workspace, kind, fingerprint, probe=None):
    if not enabled(workspace):
        return None
    value = state(workspace); intent = value['active_intent']
    if value.get('finalization_reason') or value['stage'] in ('CLOSED','PAUSED','BLOCKED'):
        raise ValueError('mainline finalization does not permit another execution')
    if intent is None or intent['executions'] >= intent['operation_budget']:
        raise ValueError('mainline: open a relevant bounded intent, or return from the exhausted subtask')
    allowed = {'native': ('target', 'diagnostic'), 'component': ('component', 'analysis', 'delivery'),
               'exploratory': ('component', 'analysis', 'delivery', 'infrastructure_probe'),
               'native_exploratory': ('diagnostic', 'infrastructure_probe'),
               'repository_experiment': ('diagnostic', 'infrastructure_probe'),
               'adapter_probe': ('diagnostic', 'infrastructure_probe'),
               'adapter_target': ('target',)}
    if intent['role'] not in allowed[kind] or probe is not None and intent['role'] != 'diagnostic':
        roles=('diagnostic',) if probe is not None else allowed[kind]
        raise ToolContractError('mainline role %s does not match operation %s; allowed roles: %s'%
            (intent['role'],kind,', '.join(roles)),field='role',code='ROLE_OPERATION_MISMATCH',
            actual=intent['role'],expected=list(roles),operation_kind=kind,
            next_action='Use the existing read-only evidence tools if sufficient; otherwise return from this subtask and declare the actual operation role. Do not relaunch a completed solver to analyse its results.')
    repeated = []
    for job in workspace.jobs():
        spec = load(job/'spec.json')
        if spec.get('execution_fingerprint') == fingerprint and (job/'job_result.json').exists():
            result = load(job/'job_result.json')
            if result.get('status') != 'COMPLETE':
                repeated.append(job.name)
    if repeated and not intent['repeat_reason']:
        raise ValueError('unchanged failed execution requires new evidence or an explicit retry reason: '+','.join(repeated))
    return dict(task_id=value['task_id'], intent_id=intent['intent_id'], role=intent['role'],
                obligation_ids=intent['obligation_ids'], purpose=intent['purpose'],
                repeated_jobs=repeated, repeat_reason=intent['repeat_reason'], relevance_certified=False)


def execution_started(workspace, job, binding):
    if binding is None:
        return
    old = state(workspace); intent = dict(old['active_intent'])
    if intent['intent_id'] != binding['intent_id']:
        raise ValueError('execution intent changed')
    intent['executions'] += 1
    roles = dict(old['job_roles']); roles[job] = binding['role']
    value = dict(old, active_intent=intent, job_roles=roles,
                 selected_target=job if binding['role']=='target' else old['selected_target'],
                 stage='RUNNING', next_action='Await '+job+'; then inspect its evidence and return to the mainline.')
    _append(workspace, value, 'job_registered', old)


def execution_settled(workspace, job):
    if not enabled(workspace):
        return
    old = state(workspace)
    if job not in old['job_roles'] or old['stage'] != 'RUNNING' or workspace.running():
        return
    _append(workspace, dict(old, stage='EVALUATING',
        next_action='Read the completed job/check report; finish this subtask and return to its mainline stage.'),
        'job_settled', old)


def begin_finalization(workspace, reason):
    """Owner decision: preserve the unfinished intent and target, prohibit new jobs."""
    if not enabled(workspace):return
    old=state(workspace)
    if old.get('finalization_reason') or old['stage']=='CLOSED':return
    _text(reason,'finalization reason')
    used=len(list((workspace.owner/'tools').iterdir()))
    reserve=(workspace.authority['mainline_policy'].get('finalization') or {}).get('reserved_tool_calls',0)
    _append(workspace,dict(old,finalization_reason=reason,
        finalization_tool_ceiling=min(workspace.limits['max_tool_calls'],used+max(1,reserve)),
        stage='RUNNING' if workspace.running() else 'PACKAGING',
        next_action='Await existing jobs, read their evidence, and write work/handoff.md. No new execution.'),
        'finalization_started',old)


def record_completion(workspace, completion, stage):
    """Only owner evidence aggregation calls this; CLOSED does not mean physics pass."""
    if not enabled(workspace):return
    if stage not in ('PACKAGING','PAUSED','BLOCKED','CLOSED'):raise ValueError('invalid completion stage')
    old=state(workspace)
    if old.get('completion')==completion and old['stage']==stage:return
    if stage=='CLOSED' and workspace.running():raise ValueError('unresolved jobs cannot close')
    _append(workspace,dict(old,stage=stage,completion=completion,
        next_action=completion['next_action']), 'completion_recorded',old)
