"""Read retained frontend/continuation evidence without rerunning a model or solver."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.intent_compiler_v2 import compilation_gaps
from clothbenchagent.text_owner_review import review_facts


def report(root,output):
    root=Path(root).absolute();output=Path(output).absolute()
    if output.exists():raise ValueError('fresh report destination required')
    plan=load(root/'plan.json');original=load(root/'authoring_summary.json')
    trials=[dict(path=str(root/'authoring_summary.json'),sha256=file_digest(root/'authoring_summary.json'),value=original)]
    for path in sorted((root/'continuations').glob('*/result.json')):
        trials.append(dict(path=str(path),sha256=file_digest(path),value=load(path)))
    usage=[]
    for path in sorted(root.rglob('codex_usage_audit.json')):
        value=load(path)
        usage.append(dict(path=str(path),sha256=file_digest(path),model_started=value.get('model_started',False),
            complete=value['complete'],input_tokens=value['input_tokens'],output_tokens=value['output_tokens'],
            interruption_reason=value.get('interruption_reason'),error=value.get('error')))
    request=load(root/'request.json');intent=load(root/'authoring/canonical_intent.json')
    labels=load(ROOT/plan['review_labels'])
    if file_digest(ROOT/plan['review_labels'])!=plan['source_files'][plan['review_labels']]:
        raise ValueError('prospective review labels changed')
    review=review_facts(request,intent,labels)
    current_gaps=compilation_gaps(intent)
    totals={key:sum(t['value']['execution_budget']['totals'][key] for t in trials)
            for key in original['execution_budget']['totals']}
    if any(totals[k]>v for k,v in plan['campaign']['execution_budget']['limits'].items()):
        raise ValueError('cumulative original trial limits exceeded')
    result=dict(schema_version='text-e2e-retained-report-v1',status='BLOCKED_BEFORE_PRODUCTION',
        original_status=original['status'],trial_records=[{k:v for k,v in t.items() if k!='value'} for t in trials],
        model_usage=usage,model_started_calls=sum(u['model_started'] is True for u in usage),
        owner_proposal_attempts=totals['proposal_calls'],
        observed_token_lower_bound=sum(u['input_tokens']+u['output_tokens'] for u in usage),
        exact_total_tokens=None if any(u['model_started'] and not u['complete'] for u in usage) else
            sum(u['input_tokens']+u['output_tokens'] for u in usage),
        accounted_tokens=totals['tokens'],cumulative_execution_totals=totals,
        prospective_review=review,current_code_readiness_issues=current_gaps,
        code_reaudit_not_original_run_result=True,source_files={str(p):file_digest(p) for p in
            (Path(__file__).resolve(),ROOT/'clothbenchagent/intent_compiler_v2.py',ROOT/'clothbenchagent/text_owner_review.py')},
        generated_assets=0,new_native_simulations=totals['solver_runs'],new_rendered_frames=0,
        full_end_to_end_success=False,layered_trial_started=False,scientific_signoff=False)
    if totals['production_runs'] or totals['solver_runs'] or (root/'downstream').exists():
        raise ValueError('this pre-production report cannot summarize downstream executions')
    immutable_json(output/'summary.json',result)
    print(json.dumps({k:result[k] for k in ('status','model_started_calls','owner_proposal_attempts',
        'observed_token_lower_bound','exact_total_tokens','accounted_tokens','generated_assets','new_native_simulations')},ensure_ascii=False),flush=True)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();report(a.root,a.output)
