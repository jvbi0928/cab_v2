"""Read-only evidence audit: real asset revision, not a fabricated fresh success."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_revision import check_instance_revision,diagnose,geometry_review,tree_hashes
from clothbenchagent.contracts.scene_package import file_digest,digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_production import verified_production_binding
from clothbenchagent.scene_verifier.versioning import checker_code_digest
from tools.report_msc_reliability import token_usage


def audit(root):
    root=Path(root).absolute(); a=load(root/'authority.json'); result=load(root/'result.json')
    if file_digest(ROOT/'clothbenchagent/asset_revision.py')!=a['implementation_sha256']:
        raise ValueError('revision controller version changed')
    for path,sha in a['predecessor_files'].items():
        if file_digest(path)!=sha: raise ValueError('predecessor evidence changed')
    actual=sorted(dict(tree_hashes(a['production_root']),**tree_hashes(a['scene_root'])))
    if actual!=a['predecessor_tree_paths']: raise ValueError('predecessor inventory changed')
    route=diagnose(a['scene_root'],a['role_assets'],a['component_manifest'])
    if route!=load(root/'diagnosis.json') or not route['eligible']: raise ValueError('asset diagnosis no longer established')
    old_scene=Path(a['scene_root']); predecessor=old_scene.parent.parent
    scene=root/'construction/scene_run'; instance=load(scene/'frozen_task_instance.json'); card=load(scene/'run_card.json')
    check_instance_revision(a['old_instance'],instance,a['new_package_version'],a['remaining_budgets'])
    if instance!=load(root/'frozen_instance.json'): raise ValueError('task mutated after freeze')
    plan=load(scene/'execution_plan.json')
    verified_production_binding(plan['production_binding'],instance)
    if plan['execution_budget']!=a['execution_budget']: raise ValueError('new leaf budget')
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    production=root/'production'; produced=load(production/'production_result.json')
    proposal=load(production/'proposal.json'); response=load(root/'recipe_response.json')
    raw=[load(p) for p in root.glob('production_ledger/call_*/output/proposal.json')]
    if response not in raw or response['recipe']!=proposal['recipe']: raise ValueError('recipe not actual model output')
    if len(produced['assets'])!=7 or produced['status']!='PRODUCED': raise ValueError('missing real seven-asset production')
    if not (production/'invocation.json').is_file() or not (production/'process.json').is_file():
        raise ValueError('producer invocation missing')
    if load(production/'owner_policy.json')['allowed_asset_ids']:
        raise ValueError('reused input assets authorized')
    job=load(production/'backend_job.json')
    if any('resolved_mesh' in op or 'source_asset' in op for op in job['operations']):
        raise ValueError('external mesh supplied')
    if any(op['parameters'].get('asset_ref') for op in proposal['recipe']): raise ValueError('reused asset recipe')
    review=geometry_review(production,instance,a['role_assets'])
    if review!=load(root/'revised_asset_review.json') or any(not x['matches'] for rows in review.values() for x in rows):
        raise ValueError('revised asset mismatches unchanged reference')
    responses=[load(p) for p in (root/'construction/responses').glob('*.json')]
    raw=[load(p) for p in root.glob('construction_ledger/call_*/output/proposal.json')]
    if not responses or any(r not in raw for r in responses): raise ValueError('construction not actual model output')
    candidate=load(root/'construction/construction_record.json')['candidate']
    if not any(r.get('files') and all(Path(candidate['input_files'][k]['path']).read_bytes()==v.encode('utf-8')
           for k,v in r['files'].items()) for r in responses): raise ValueError('candidate differs from model-authored files')
    executions=[]; expected_assets={x['sha256'] for x in instance['assets']}
    for path in sorted((scene/'execution_records').glob('*.json')):
        record=load(path); output=Path(record['output_dir'])
        if set(tree_hashes(output))!={str(output/p) for p in record['artifacts']}: raise ValueError('native artifact set changed')
        for name,meta in record['artifacts'].items():
            p=confined(output,name)
            if file_digest(p)!=meta['sha256'] or p.stat().st_size!=meta['bytes']: raise ValueError('native bytes changed')
        components=load(output/'loaded_components.json')
        if len(components)!=7 or {c['sha256'] for c in components}!=expected_assets: raise ValueError('wrong loaded assets')
        child=load(output/'child_result.json')
        clocks=[]
        with (output/'observations/observations.jsonl').open() as stream:
            for line in stream:
                obs=json.loads(line)
                if obs['run_id']!=record['run_id']: raise ValueError('foreign native observation')
                clocks.append(obs['time'])
        frames=sorted({int(p.stem[5:]) for p in (output/'native').glob('shell*.obj')} &
                      {int(p.stem[3:]) for p in (output/'native').glob('vol*.obj')})
        executions.append({'stage':record['stage'],'steps':child['completed_steps'],'times':clocks,'frames':frames,
            'returncode':record['returncode'],'inputs_unchanged':record['inputs_unchanged'],'candidate_digest':record['candidate_digest']})
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    events=[load(p) for p in (scene/'events').glob('*.json')]
    for report in reports:
        if report['checker_code_digest']!=checker_code_digest() or report['instance_digest']!=instance['instance_digest']:
            raise ValueError('checker/instance changed')
        if not any(e['event']=='stage_checked' and e['details']['report_digest']==digest(report) for e in events):
            raise ValueError('report lacks bound event')
    final=reports[-1]; counts=dict(Counter(c['status'] for c in final['checks'] if c['mandatory']))
    formal=[e for e in executions if e['stage']=='formal']
    completed=bool(len(formal)==1 and formal[0]['steps']==60 and formal[0]['frames']==list(range(61)) and
        len(formal[0]['times'])==61 and abs(formal[0]['times'][-1]-1.2)<1e-9)
    usage={'predecessor':token_usage(predecessor),'revision':token_usage(root)}
    calls=[dict(call,version=version) for version,row in usage.items() for call in row['calls']]
    tokens=sum(row['total_tokens'] for row in usage.values())
    complete=all(row['complete'] for row in usage.values())
    total=result['execution_budget']
    if tokens!=total['totals']['tokens'] or len(calls)!=total['totals']['proposal_calls']:
        raise ValueError('cumulative model accounting disagreement')
    if total['authority']!=a['execution_budget'] or any(w['status']=='RESERVED' for w in total['work']):
        raise ValueError('unknown or reset global work')
    native_success=bool(result['status']==card['status']=='ACCEPTED' and completed and counts=={'PASS':51} and
        final['summary']['final_accepted'] and all(e['returncode']==0 and e['inputs_unchanged'] and
        e['candidate_digest']==card['candidate_digest'] for e in executions))
    # Preserve the original strict full-audit success criterion. Valid physics
    # and incomplete billing are separate statements, never a fabricated total.
    return {'schema_version':'msc-asset-revision-audit-v1','engineering_full_flow_success':native_success and complete,
        'native_full_flow_success':native_success,'model_accounting_complete':complete,
        'scope':'one controlled MSC asset-recovery engineering trial; not a fresh autonomous initial recipe or scientific certification',
        'predecessor_status':load(old_scene/'run_card.json')['status'],'fault_assets':route['fault_asset_ids'],
        'old_package_version':a['old_instance']['package_version'],'new_package_version':instance['package_version'],
        'changed_fields':result['changed_fields'],'unchanged_checks':True,'old_failure_preserved':True,
        'new_assets':len(produced['assets']),'new_formal_completed':completed,'mandatory_status_counts':counts,
        'recipe_and_candidate_match_actual_model':True,'native_executions':executions,'typed_record_graph':graph,
        'actual_model_usage':{'calls':calls,'complete':complete,'total_tokens':tokens,
            'confirmed_total_tokens':tokens if complete else None,'observed_token_lower_bound':tokens,
            'input_tokens':sum(row['input_tokens'] for row in usage.values()),
            'output_tokens':sum(row['output_tokens'] for row in usage.values()),
            'basis':'API-reported input + output; incomplete calls are lower bounds, not exact totals; cached input included; outer conversation excluded'},
        'execution_totals':total['totals'],'initial_scene':str(old_scene),'final_scene':str(scene),
        'owner_approval':a['approval'],'intervention_records':[str(p) for p in root.parent.glob('*reconciliation.json')]
            +[str(p) for p in root.parent.glob('*amendment.json')]}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--root',required=True)
    parser.add_argument('--output',required=True); args=parser.parse_args()
    report=audit(Path(args.root).resolve()); immutable_json(Path(args.output).resolve(),report)
    print(json.dumps({k:report[k] for k in ('engineering_full_flow_success','new_assets','mandatory_status_counts','execution_totals')},ensure_ascii=False))
    sys.exit(0 if report['engineering_full_flow_success'] else 1)
