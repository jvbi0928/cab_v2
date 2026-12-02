"""Independent current-reader reaudit and honest study/model accounting.

No solver/model starts, no edited replies, no mutations of historical sessions.
"""
import argparse
from collections import defaultdict
from pathlib import Path
import sys
import json

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.checks import evaluate_checks
from clothbenchagent.scene_verifier.observer_registry import native_mapping_context
from clothbenchagent.capability_graph.native_binding import validate_native_task_binding
from clothbenchagent.scene_verifier.initialization_repair import validate_shape,ProposalShapeError
from clothbenchagent.scene_verifier.versioning import checker_code_digest


def reaudit(session,out,repository):
    instance=load(session/'frozen_task_instance.json');plan=load(session/'frozen_execution_plan.json')
    groups=defaultdict(list); summaries=[]; checked_blobs=set()
    context=native_mapping_context(plan,repository)
    for path in sorted((session/'execution_records').glob('*.json')):
        execution=load(path)
        if execution['returncode']!=0 or execution['timed_out'] or execution['inputs_unchanged'] is not True:
            raise ValueError('study contains an incomplete/changed execution')
        groups[execution['candidate_digest']].append(execution)
    for candidate,records in sorted(groups.items()):
        definition=load(session/'candidates'/(candidate+'.json'));mapping=definition['mapping']
        for entry in definition['inputs'].values():
            if entry['sha256'] not in checked_blobs:
                blob=session/'input_blobs'/entry['sha256']
                if blob.is_symlink() or file_digest(blob)!=entry['sha256']:raise ValueError('historical input snapshot changed')
                checked_blobs.add(entry['sha256'])
        readiness=validate_native_task_binding(instance,mapping,context['profile'],context['observer'],repository)
        if not readiness['ready']:raise ValueError('native semantic binding unavailable on recheck')
        if len(records)!=3 or {r['stage'] for r in records}!={'loaded','probe','formal'}:
            raise ValueError('exact complete three-stage group required for this study audit')
        bundles=[]
        for stage in ('loaded','probe','formal'):
            execution=next(r for r in records if r['stage']==stage)
            bundle=extract_observations(instance,mapping,execution,execution['output_dir'],plan['stages'][stage]['sources'])
            if bundle['errors']:raise ValueError('raw evidence extraction failed during reaudit')
            bundles.append(bundle)
        combined=dict(bundles[-1],observations=[r for b in bundles for r in b['observations']])
        result=evaluate_checks(instance,combined,mapping,'formal',semantic_bindings=readiness['check_semantics'])
        immutable_json(out/(candidate+'.json'),result)
        summaries.append(dict(candidate_digest=candidate,counts=result['summary']['mandatory_status_counts'],
            accepted=result['summary']['final_accepted'],stage_run_ids=[b['run_id'] for b in bundles],
            raw_evidence_rederived=True))
    return summaries


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-root',required=True);parser.add_argument('--output',required=True)
    parser.add_argument('--supplement',help='Optional explicitly authorized schema-contract retest directory')
    args=parser.parse_args();root=Path(args.study_root).resolve();out=Path(args.output).absolute()
    if out.exists() or out!=out.resolve():raise ValueError('fresh audit output required')
    out.mkdir(parents=True)
    repository=root.parent; code=checker_code_digest()
    cases={}; starts=0
    for name in ('material_20261105_r02','rest_20261105_r01','ipc_offset_20261105_r01'):
        folder=root/name; result=load(folder/'result.json'); starts+=result['solver_executions']
        cases[name]=dict(original_result_sha256=file_digest(folder/'result.json'),
            authorship='scripted_mechanism_control',model_starts=0,
            rechecks=reaudit(folder/'session',out/name,repository))
    model=root/'model_combined_20261105_r01'
    history=[]
    for suffix in ('','routing_fix_r02','context_budget_r03'):
        folder=model/suffix;result=load(folder/'result.json');starts+=result['solver_executions']
        history.append(dict(revision=suffix or 'initial',status=result['status'],reason=result['reason'],
            solver_executions=result['solver_executions'],repair_attempts=result['repair_attempts'],
            original_result_sha256=file_digest(folder/'result.json')))
    rechecks=reaudit(model/'context_budget_r03/session',out/'real_model_failed_candidate',repository)
    calls=[]; shapes=[]
    for folder in sorted((model/'repair_ledger').glob('call_*')):
        audit=load(folder/'output/codex_usage_audit.json')
        calls.append(dict(call=folder.name,model_started=audit['model_started'],complete=audit['complete'],
            input_tokens=audit['input_tokens'],output_tokens=audit['output_tokens'],error=audit.get('error'),
            audit_sha256=file_digest(folder/'output/codex_usage_audit.json')))
        if (folder/'output/proposal.json').exists():
            response=load(folder/'output/proposal.json')
            try:
                validate_shape(response); verdict={'valid_shape':True}
            except ProposalShapeError as exc:
                verdict=dict(valid_shape=False,diagnostic=exc.diagnostic)
            shapes.append(dict(call=folder.name,original_reply_sha256=file_digest(folder/'output/proposal.json'),**verdict))
    summary=dict(schema_version='initialization-restoration-study-audit-v1',checker_digest=code,
        controls=cases,model_history=history,model_calls=calls,original_model_reply_reaudit=shapes,
        real_model_final_recheck=rechecks,real_model_closed_loop=False,
        model_starts=sum(c['model_started'] is True for c in calls),
        input_tokens=sum(c['input_tokens'] for c in calls),output_tokens=sum(c['output_tokens'] for c in calls),
        total_tokens=sum(c['input_tokens']+c['output_tokens'] for c in calls),
        study_solver_starts=starts,audit_solver_starts=0,audit_model_starts=0,
        first_result_accounting_correction='provider selected was not model started; actual starts are counted from the immutable child audits',
        limitations=['known reviewed reference visible','targeted 84-check protocol','CIPC fresh fixed/free pure-shell path only',
                     'final explicit response-schema fix not yet tested with a new real model call'])
    if args.supplement:
        from tools.initialization_repair_supplement import verify_history
        supplemental=Path(args.supplement).absolute()
        if supplemental!=model/'schema_contract_r04' or supplemental!=supplemental.resolve():
            raise ValueError('explicit known schema-contract supplement required')
        retained=load(supplemental/'history.json');verify_history(retained)
        result=load(supplemental/'result.json')
        new_rechecks=reaudit(supplemental/'session',out/'real_model_supplement',repository)
        new_calls=[]
        for path in sorted((supplemental/'repair_ledger').glob('call_*/output/codex_usage_audit.json')):
            audit=load(path)
            new_calls.append(dict(call=path.parent.parent.name,model_started=audit['model_started'],complete=audit['complete'],
                input_tokens=audit['input_tokens'],output_tokens=audit['output_tokens'],error=audit.get('error'),audit_sha256=file_digest(path)))
        actual_starts=sum(c['model_started'] is True for c in new_calls)
        accepted=any(r['accepted'] for r in new_rechecks)
        if (result['status']=='ACCEPTED')!=accepted or result['model_calls']!=actual_starts or len(new_calls)>3:
            raise ValueError('supplement result disagrees with native recheck/model evidence')
        summary['supplement']=dict(result_sha256=file_digest(supplemental/'result.json'),status=result['status'],
            model_calls=new_calls,proposal_entries=result['provider_attempts'],repair_attempts=result['repair_attempts'],
            solver_executions=result['solver_executions'],history_unchanged=True,
            original_budget_success=False,scope='explicit additional call allowance; old costs retained')
        summary['original_model_final_recheck']=summary['real_model_final_recheck']
        summary['real_model_final_recheck']=new_rechecks
        summary['real_model_closed_loop']=accepted and actual_starts>0 and result['repair_attempts']>0
        summary['model_starts']+=actual_starts
        for key in ('input_tokens','output_tokens'):
            summary[key]+=sum(c[key] for c in new_calls)
        summary['total_tokens']=summary['input_tokens']+summary['output_tokens']
        summary['study_solver_starts']+=result['solver_executions']
        summary['limitations'][-1]='additional authorized call allowance; not original-budget success or a blind repair'
    if checker_code_digest()!=code:raise ValueError('implementation changed during audit')
    immutable_json(out/'summary.json',summary)
    print(json.dumps({k:summary[k] for k in ('real_model_closed_loop','model_starts','input_tokens','output_tokens','total_tokens','study_solver_starts')},ensure_ascii=False))


if __name__=='__main__':main()
