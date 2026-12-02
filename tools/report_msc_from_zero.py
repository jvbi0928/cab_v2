"""Read-only provenance audit for a fresh real-model MSC pipeline."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_production import verified_production_binding


def audit(root):
    authority=load(root/'from_zero_authority.json')
    result=load(root/'result.json')
    production=Path(result['production_root'])
    if root not in production.parents:
        raise ValueError('production is not fresh under this task root')
    proposal=load(production/'proposal.json')
    model_recipes=[load(p) for p in root.glob('model_recipe_*.json')]
    raw_recipes=[load(p) for p in root.glob('production_ledger/call_*/output/proposal.json')]
    if any(p not in raw_recipes for p in model_recipes):
        raise ValueError('recipe cache differs from the original model proposal')
    if not any(p.get('recipe')==proposal['recipe'] for p in model_recipes):
        raise ValueError('produced recipe does not match a recorded model response')
    policy=load(production/'owner_policy.json')
    job=load(production/'backend_job.json')
    if policy['allowed_asset_ids'] or load(root/'asset_registry.json') or authority['external_mesh_inputs']:
        raise ValueError('external mesh input appeared in the from-zero pipeline')
    if any(op['parameters'].get('asset_ref') for op in proposal['recipe']):
        raise ValueError('recipe reuses an asset')
    if any('resolved_mesh' in op or 'source_asset' in op for op in job['operations']):
        raise ValueError('backend received an external mesh payload')
    produced=load(production/'production_result.json')
    if produced['status']!='PRODUCED' or len(produced['assets'])!=7 or not (production/'invocation.json').is_file():
        raise ValueError('seven actual fresh exports are not established')
    scene=root/'construction/scene_run'
    card=load(scene/'run_card.json')
    instance=load(scene/'frozen_task_instance.json')
    if instance!=load(root/'frozen_instance.json'):
        raise ValueError('frozen requirements were changed during simulation')
    upstream=verified_production_binding(load(scene/'execution_plan.json')['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    model_calls=[]
    for path in sorted(root.glob('*_ledger/call_*/output/codex_usage_audit.json')):
        receipt=load(path)
        invocation=load(path.parent/'codex_invocation.json')
        if file_digest(path.parent/'codex_events.jsonl')!=receipt['events_sha256']:
            raise ValueError('real model stream changed')
        if (invocation['model']!=authority['model'] or invocation['reasoning_effort']!=authority['reasoning_effort'] or
                invocation['proposal_authorship']!='autonomous_codex_app_server; no retained answer'):
            raise ValueError('model/treatment/authorship changed')
        proposal_path=path.parent/'proposal.json'
        if proposal_path.is_file():
            envelope=load(path.parent/'codex_last_message.json')
            if json.loads(envelope['proposal_json'])!=load(proposal_path):
                raise ValueError('model output was edited after inference')
        owner=load(path.parent.parent/'owner_context.json')
        delivered=load(path.parent.parent/'context.json')
        if delivered.get('model_delivery',{}).get('schema_version')!='compact-model-context-v1':
            raise ValueError('unbounded context was delivered')
        model_calls.append({'stage':path.parts[-4].replace('_ledger',''),
            'audit_path':str(path),'complete':receipt['complete'],
            'tokens':receipt['input_tokens']+receipt['output_tokens'],
            'input_tokens':receipt['input_tokens'],'output_tokens':receipt['output_tokens'],
            'cached_input_tokens':receipt.get('cached_input_tokens',0),
            'reasoning_output_tokens':receipt.get('reasoning_output_tokens'),
            'bootstrap_bytes':invocation.get('bootstrap_bytes'),
            'token_mode':receipt.get('token_mode','enforce'),
            'usage_updates':receipt['usage_updates'],'tool_calls':receipt['tool_calls'],
            'tool_output_bytes':receipt['tool_output_bytes'],
            'owner_context_bytes':(path.parent.parent/'owner_context.json').stat().st_size,
            'delivered_context_bytes':(path.parent.parent/'context.json').stat().st_size,
            'removed_geometry_arrays':len(delivered['model_delivery']['removed_arrays']),
            'interrupted':receipt['interruption_reason']})
    if not model_calls or not any(p['stage']=='production' for p in model_calls) or not any(p['stage']=='construction' for p in model_calls):
        raise ValueError('real initial recipe and construction inference both required')
    expected_assets={a['sha256'] for a in instance['assets']}
    executions=[]
    for path in sorted((scene/'execution_records').glob('*.json')):
        record=load(path)
        output=Path(record['output_dir'])
        actual={p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
        if actual!=set(record['artifacts']):
            raise ValueError('native artifact inventory changed')
        for relative,metadata in record['artifacts'].items():
            artifact=output/relative
            if artifact.is_symlink() or artifact.stat().st_size!=metadata['bytes'] or file_digest(artifact)!=metadata['sha256']:
                raise ValueError('native output bytes changed: '+relative)
        components=load(output/'loaded_components.json')
        if len(components)!=7 or {o['sha256'] for o in components}!=expected_assets:
            raise ValueError('solver did not load all seven newly generated assets')
        clocks=[]
        with (output/'observations/observations.jsonl').open() as stream:
            for line in stream:
                observation=json.loads(line)
                if observation['run_id']!=record['run_id']:
                    raise ValueError('observation transplanted from another run')
                clocks.append(observation['time'])
        shells={int(p.stem[5:]) for p in (output/'native').glob('shell*.obj')}
        volumes={int(p.stem[3:]) for p in (output/'native').glob('vol*.obj')}
        child=load(output/'child_result.json')
        executions.append({'stage':record['stage'],'run_id':record['run_id'],'record_path':str(path),
            'record_sha256':file_digest(path),'returncode':record['returncode'],'timed_out':record['timed_out'],
            'inputs_unchanged':record['inputs_unchanged'],'completed_steps':child['completed_steps'],
            'frames':sorted(shells & volumes),'observation_times':clocks,'wall_seconds':record['wall_seconds']})
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    formal=[e for e in executions if e['stage']=='formal']
    final_reports=[r for r in reports if r['summary']['stage']=='formal']
    completed=bool(formal and formal[-1]['completed_steps']==60 and formal[-1]['frames']==list(range(61)) and
        len(formal[-1]['observation_times'])==61 and abs(formal[-1]['observation_times'][-1]-1.2)<1e-9)
    final=final_reports[-1] if final_reports else None
    success=bool(result['status']==card['status']=='ACCEPTED' and completed and final and
        final['summary']['final_accepted'] and len(executions)==card['solver_executions'])
    construction=load(root/'construction/construction_record.json')
    responses=[load(p) for p in (root/'construction/responses').glob('*.json')]
    raw_responses=[load(p) for p in root.glob('construction_ledger/call_*/output/proposal.json')]
    if any(p not in raw_responses for p in responses):
        raise ValueError('construction response differs from actual model output')
    files=construction['candidate']['input_files']
    unchanged=any(all(Path(files[k]['path']).read_bytes()==v.encode('utf-8') for k,v in p.get('files',{}).items())
                  for p in responses if p.get('type')=='construction' and p.get('files'))
    return {'schema_version':'msc-from-zero-audit-v1','engineering_full_flow_success':success,
        'scope':'fresh seven-asset real-model MSC engineering trial; not independent scientific certification',
        'new_assets':{k:{'path':str(production/v['path']),'sha256':v['sha256'],
            'vertices':v['geometry']['vertex_count'],'tets':v['geometry']['tet_count']} for k,v in produced['assets'].items()},
        'external_mesh_inputs':[],'production_root':str(production),'model_recipe_unchanged':True,
        'current_candidate_matches_model_files':unchanged,'frozen_instance_unchanged':True,
        'model_calls':model_calls,'proposal_budget':result['proposal_budget']['totals'],
        'model_token_accounting':{
            'token_mode':authority.get('token_mode','enforce'),
            'input_tokens':sum(c['input_tokens'] for c in model_calls),
            'output_tokens':sum(c['output_tokens'] for c in model_calls),
            'total_tokens':sum(c['tokens'] for c in model_calls),
            'cached_input_tokens_already_included':sum(c['cached_input_tokens'] for c in model_calls),
            'uncached_input_tokens':sum(c['input_tokens']-c['cached_input_tokens'] for c in model_calls),
            'reasoning_output_tokens_already_included':(
                sum(c['reasoning_output_tokens'] for c in model_calls)
                if all(c['reasoning_output_tokens'] is not None for c in model_calls) else None),
            'all_calls_complete':all(c['complete'] for c in model_calls),
            'framework_accounted_tokens':result['proposal_budget']['totals']['tokens'],
            'scope':'current trial model calls only; cumulative input plus output, no cached/reasoning double count; excludes this outer conversation',
            'source':'Codex app-server reported usage, not independent billing API'},
        'execution_budget':result['execution_budget']['totals'],'prior_failed_work':authority.get('prior_failed_work'),
        'stages':[r['summary'] for r in reports],'executions':executions,'new_formal_completed':completed,
        'upstream_binding':upstream,'typed_record_graph':graph,
        'selected_checks':{c['check_id']:{'status':c['status'],'observed':c['observed']} for c in final['checks']
            if c['check_id'] in ('formal_ball_top_contact','formal_whole_base_stationary',
                'formal_interlayer_observation_complete','formal_position_window_complete')} if final else {},
        'boundaries':['configured solver/runtime code reused; no old mesh/proposal/simulation input',
            'deterministic fresh meshes can equal old hashes; invocation lineage, not hash novelty, proves generation',
            ('token usage observed without cutoff under explicit authorization' if authority.get('token_mode')=='observe_only'
             else 'live stop has in-flight cancellation latency; no exact upstream token hard cap claimed'),
            'source protocol and mathematical oracle predeclared by owner; not independent human physical ground truth']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True)
    args=parser.parse_args()
    root=Path(args.root).resolve()
    report=audit(root)
    immutable_json(root/'from_zero_audit.json',report)
    print(json.dumps({'success':report['engineering_full_flow_success'],'new_assets':len(report['new_assets']),
        'model_calls':len(report['model_calls']),'formal_completed':report['new_formal_completed']},ensure_ascii=False))
    return 0 if report['engineering_full_flow_success'] else 1


if __name__=='__main__':
    sys.exit(main())
