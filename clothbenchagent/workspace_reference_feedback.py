"""Bounded engineering references at decision points, never a repair executor.

Only reads existing tool feedback and the explicitly authorized knowledge
snapshot. No solver calls, trajectory scans, acceptance changes or online
knowledge publication. The primary tool receipt remains authoritative.
"""
import json

from .contracts.scene_package import digest, immutable_json
from .contracts.strict_io import load


DECISIONS = ('workflow_plan', 'workflow_return', 'plan_short_run', 'commit_parameters')
RESULTS = ('await_job', 'checks', 'diagnose', 'poll')
FAILURES = DECISIONS + RESULTS + ('exec', 'native_exec', 'component_exec', 'analysis_exec')
SCALARS = {'status', 'error', 'code', 'message', 'step', 'sequence', 'phase', 'metric',
    'value', 'unit', 'limit', 'expected', 'actual', 'reason', 'kind', 'field',
    'observed_count', 'observed_type', 'minimum', 'maximum', 'next_action',
    'diagnostic_status', 'failure_scope', 'service_state', 'returncode', 'timed_out'}
BRANCHES = {'checks', 'short_run', 'short_admission', 'evidence', 'audit', 'geometry', 'violations',
    'issues', 'issues_examples', 'missing_evidence', 'missing_evidence_examples',
    'flags', 'flags_examples', 'summary', 'result', 'native', 'process', 'help',
    'source_coverage', 'check', 'diagnostics', 'retained_geometry', 'first_bad_query',
    'previous_clean_query', 'last_query', 'position', 'actual', 'expected'}


def bounded_facts(value):
    """Known summary fields only. Never copy stdout, arrays or arbitrary payloads."""
    facts=[];size=[0];visited=[0]
    def walk(row,path='',depth=0):
        if depth>8 or len(facts)>=24 or visited[0]>=160:return
        visited[0]+=1
        if isinstance(row,list):
            for i,item in enumerate(row[:5]):walk(item,path+'[%d]'%i,depth+1)
        elif isinstance(row,dict):
            for key,item in row.items():
                name=path+'.'+key if path else key
                if key in BRANCHES and isinstance(item,(dict,list)):
                    walk(item,name,depth+1)
                elif key in SCALARS or key in BRANCHES or key.endswith(('_count','_intersections')):
                    if isinstance(item,(str,int,float,bool)) or item is None:
                        add(name,item)
        elif isinstance(row,str):add(path,row)
    def add(path,value):
        if isinstance(value,str):value=value.encode()[:480].decode('utf-8','ignore')
        fact=dict(field=path,value=value)
        cost=len(json.dumps(fact,ensure_ascii=False).encode())
        if len(facts)<24 and size[0]+cost<=4096:
            facts.append(fact);size[0]+=cost
    walk(value)
    return facts


def configured(workspace):
    return bool(workspace.authority.get('knowledge_snapshot') or workspace.authority.get('repository_knowledge') or any(
        (workspace.owner/name).is_dir() for name in
        ('knowledge_imports','repository_profiles','repository_notes')))


def previous_job_feedback(workspace,job):
    """Revisit an existing job's observations, not an inferred global blocker."""
    if not job:return None
    for path in sorted((workspace.owner/'reference_feedback').glob('event_*.json'),reverse=True):
        row=load(path,max_bytes=24*1024)
        signal=row['signal']
        if signal.get('job')==job and signal['operation'] in RESULTS and signal.get('tool_success'):
            return dict(job=job,source_event=path.name,facts=signal['facts'],
                scope='Earlier bounded feedback, not a claim that the issue is still present or resolved.')
    return None


def attach(workspace,arguments,result):
    """Called under the workspace lock once, before the tool result is persisted.

    Advisory failure never converts a completed operation into an apparent
    failed execution (which could encourage duplicate submission).
    """
    if not isinstance(arguments,dict) or not configured(workspace):return result
    op=arguments.get('op');success=result.get('success') is True
    from .workspace_tool_execution import LAUNCH_OPERATIONS
    # A joined launch returns the same terminal/check evidence as await_job.
    # Preserve prevention/repair guidance without adding a model-side wait.
    if op in LAUNCH_OPERATIONS and arguments.get('wait') is True and success:op='await_job'
    if op not in (DECISIONS+RESULTS if success else FAILURES):return result
    try:
        from .workflow_state import enabled,state
        from .workspace_knowledge import context
        flow=state(workspace) if enabled(workspace) else {}
        if flow.get('finalization_reason') or flow.get('stage') in ('CLOSED','BLOCKED','PAUSED','PACKAGING'):
            return result
        # Do not open an analysis/retrieval branch while native work is running.
        if workspace.running():return result
        items=result.get('contentItems',[])
        if not items or items[0].get('type')!='inputText':return result
        payload=json.loads(items[0]['text'])
        if not success and (payload.get('help') or {}).get('failure_scope')=='interface_input':
            # Shape mistakes already have field-level correction instructions.
            # They are not observations of physical failure or a reason to
            # retrieve unrelated repair cases and open a diagnostic branch.
            return result
        if op=='poll' and success and payload.get('status')!='FINISHED':return result
        facts=bounded_facts(payload)
        intent=flow.get('active_intent') or {}
        job=arguments.get('job') or payload.get('job') or intent.get('related_job') or flow.get('selected_target')
        signal=dict(operation=op,job=job,tool_success=success,facts=facts,
            scope='Tool/owner feedback is evidence to inspect, not an inferred root cause; warnings are not automatic failures.')
        # Role is an actual retained execution plan, not a guessed scene name.
        # Deliver before code construction/execution, even when the question
        # does not yet contain the failure phrase "unconsumed control".
        if op=='workflow_plan' and success and intent.get('role') in ('target','diagnostic'):
            signal['preparation_focus']='driver control lifecycle initialization 调用顺序 积分 生效时点 驱动'
        elif op=='commit_parameters' and success:
            signal['preparation_focus']='material parameters units 参数 单位 覆盖'
        # A successful status alone is not a symptom or a reason to fill the
        # context with loosely related historical cases.
        if op in RESULTS and success and not meaningful_facts(facts):return result
        if op in DECISIONS:
            earlier=previous_job_feedback(workspace,job)
            if earlier:signal['earlier_job_feedback']=earlier
            closed=flow.get('closed_intents') or []
            if closed:
                signal['agent_reported_previous_outcome']={k:str(closed[-1].get(k,''))[:240]
                    for k in ('outcome','next_action')}
                signal['agent_report_scope']='Author interpretation; do not override independent observations.'
        # Keep room for both current symptoms and their provenance.
        if len(json.dumps(signal,ensure_ascii=False).encode())>8192:
            signal.pop('earlier_job_feedback',None)
        guidance=context(workspace,feedback=signal,incremental=True)
        if guidance.get('unchanged'):return result
        folder=workspace.owner/'reference_feedback';folder.mkdir(exist_ok=True)
        paths=list(folder.glob('event_*.json'))
        if len(paths)>=512:raise ValueError('automatic reference feedback allowance exhausted; explicit retrieval remains available')
        immutable_json(folder/('event_%04d.json'%(len(paths)+1)),dict(signal=signal,
            primary_result_sha256=digest(result),context_key=guidance['context_key']))
        advisory=dict(engineering_reference_feedback=guidance,current_evidence=signal,
            decision_guidance=(
                'Use applicable references to prevent construction errors or choose a discriminating repair check. '
                'Before another target, relate changes to relevant earlier negative evidence; if unresolved, '
                'a bounded diagnostic may investigate it. A passing process or later clean frame does not erase '
                'an earlier violation. Do not change the user task/thresholds to pass, treat case values as defaults, '
                'or interrupt an active run for this advice. No extra form or knowledge-use record is required.'),
            scope='Advisory reference delivery only; no job, repair, acceptance or knowledge update performed.')
    except (ValueError,OSError,KeyError,TypeError,UnicodeError) as exc:
        advisory=dict(engineering_reference_feedback=dict(status='UNAVAILABLE',error=str(exc)[:500]),
            scope='Primary tool result unchanged. Do not repeat an execution because reference delivery failed.')
    return dict(result,contentItems=result.get('contentItems',[])+[
        dict(type='inputText',text=json.dumps(advisory,ensure_ascii=False))])


def meaningful_facts(facts):
    benign={'COMPLETE','COMPLETED','FINISHED','MEASURED','PASS','PASSED','VERIFIED','AVAILABLE',
        'TARGET_BINDING_VERIFIED','NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS','SHORT_CHECK_PASSED'}
    result=[]
    for fact in facts:
        name=fact['field'];value=fact['value'];leaf=name.rsplit('.',1)[-1]
        if leaf in ('error','code','message','reason') and isinstance(value,str) and value.strip():result.append(fact)
        elif leaf in ('status','diagnostic_status','failure_scope') and isinstance(value,str) and value not in benign:result.append(fact)
        elif leaf.endswith(('_intersections','issue_count','flag_count','missing_evidence_count')) and type(value) in (int,float) and value>0:result.append(fact)
        elif 'violations[' in name or 'issues[' in name or 'issues_examples[' in name or 'flags[' in name or 'missing_evidence[' in name:result.append(fact)
    return result
