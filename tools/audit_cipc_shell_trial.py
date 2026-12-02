"""Read-only provenance audit of first-pass S01/S02/S03 development runs.

No model or solver is launched. Refuses repairs/multiple candidates rather than
guessing their authorship. This is engineering cross-checking, not formal E00.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import confined,load,loads
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.evaluation.paper_costs import replay_costs
from tools.check_cipc_shell_bridge import measure


def require(condition, message):
    if not condition: raise ValueError(message)


def terminal_proposal(folder):
    """Bind raw completed Agent message, decoded proposal and usage receipt."""
    folder=Path(folder); events=folder/'codex_events.jsonl'
    audit=load(folder/'codex_usage_audit.json')
    require(audit['complete'] is True and audit['model_started'] is True and
        audit['unknown_inflight_tail'] is False and audit['events_sha256']==file_digest(events),
        'complete hash-bound model usage required')
    messages=[]; completed=0
    with events.open() as stream:
        for line in stream:
            row=loads(line)
            if row.get('method')=='item/completed':
                item=row['params']['item']
                if item.get('type')=='agentMessage' and item.get('phase')=='final_answer':
                    messages.append(item['text'])
            if row.get('method')=='turn/completed':
                require(row['params']['turn']['status']=='completed','model turn not complete')
                completed+=1
    require(len(messages)==1 and completed==1,'one unambiguous final proposal required')
    wrapper=loads(messages[0])
    require(wrapper==load(folder/'codex_last_message.json'),'saved final message differs from raw events')
    proposal=loads(wrapper['proposal_json'])
    require(proposal==load(folder/'embedded_proposal.json')==load(folder/'proposal.json'),
        'decoded proposal differs from raw message')
    return proposal,{k:audit[k] for k in ('input_tokens','output_tokens','cached_input_tokens','complete','tool_calls','events_sha256')}


def verify_artifacts(root, artifacts):
    for relative,record in artifacts.items():
        path=confined(root,relative)
        require(file_digest(path)==record['sha256'] and path.stat().st_size==record['bytes'],
            'artifact changed: '+relative)
    return len(artifacts)


def trial_directory(root, path):
    root,path=Path(root).absolute(),Path(path).absolute()
    path.relative_to(root)
    path.resolve().relative_to(root.resolve())
    require('..' not in path.parts and path.is_dir() and not any(p.is_symlink() for p in (path,)+tuple(path.parents)),
        'trial directory missing or redirected')
    return path


def verify_generated(root, candidate, proposal):
    require(set(proposal['files'])=={'config','driver'},'expected two generated files')
    records={}
    for key,text in proposal['files'].items():
        path=Path(candidate['input_files'][key]['path'])
        path=confined(root,path.relative_to(root).as_posix())
        require(path.read_bytes()==text.encode('utf-8'),'executed file differs from Agent content: '+key)
        records[key]={'path':str(path),'sha256':file_digest(path),'bytes':path.stat().st_size}
    require(candidate['mapping']==proposal['mapping'] and candidate['capabilities']==proposal['capabilities'],
        'candidate bindings differ from model')
    return records


def audit_trial(root, lock_path, contract):
    root=Path(root).absolute(); scene=root/'construction/scene_run'
    result=load(root/'result.json'); authority=load(root/'authority.json'); card=load(scene/'run_card.json')
    require(result['status']=='ACCEPTED' and card['status']=='ACCEPTED' and not card['remaining_check_ids'],
        'accepted complete trial required')
    cid=result['candidate_id']
    require(cid in ('S01','S02','S03') and authority['candidate_id']==cid and result['formal_ready'] is False,
        'supported development trial required')
    require(result['repair_attempts']==card['repair_attempts']==0 and result['solver_executions']==3,
        'audit profile supports first-pass three-stage trials only')
    lock=load(lock_path)
    require(all(file_digest(ROOT/p)==sha for p,sha in lock['files'].items()),'launch source changed before audit')
    usage={}; proposals={}
    for stage in ('production','construction'):
        calls=list((root/(stage+'_ledger')).glob('call_*/output/codex_events.jsonl'))
        require(len(calls)==1,'one invocation per stage required')
        proposals[stage],usage[stage]=terminal_proposal(calls[0].parent)
    require(not list((root/'repair_ledger').glob('call_*/output/codex_events.jsonl')),'unexpected repair model call')
    production=trial_directory(root,result['production_root'])
    produced=load(production/'production_result.json'); policy=load(production/'owner_policy.json')
    require(produced['status']=='PRODUCED' and policy['allowed_asset_ids']==[] and authority['no_external_mesh_inputs'] is True,
        'fresh production from empty inputs required')
    require(proposals['production']==load(root/'model_recipe_1.json') and
        proposals['production']['recipe']==load(production/'proposal.json')['recipe'], 'production recipe changed')
    production_count=verify_artifacts(production,produced['artifacts'])
    build=load(root/'construction/construction_record.json'); candidate=build['candidate']
    files=verify_generated(root,candidate,proposals['construction'])
    require(load(scene/'mapping_plan.json')==proposals['construction']['mapping'] and
        load(scene/'capabilities.json')==proposals['construction']['capabilities'], 'executed bindings differ from model')
    counts=card['latest_check_summary']['mandatory_status_counts']
    instance=load(root/'frozen_instance.json')
    require(counts['PASS']==sum(c['mandatory'] for c in instance['checks']) and
        all(v==0 for k,v in counts.items() if k!='PASS'), 'not all mandatory checks passed')
    require(len(instance['assets'])==1,'single fresh cloth required')
    asset=instance['assets'][0]; require(file_digest(production/asset['path'])==asset['sha256'],'asset changed')
    records=[]; metrics=None
    for path in sorted((scene/'execution_records').glob('*.json')):
        record=load(path); stage=record['stage']
        require(stage in ('loaded','probe','formal') and record['returncode']==0 and
            record['inputs_unchanged'] and not record['timed_out'] and
            record['candidate_digest']==card['candidate_digest'],'execution identity/status mismatch')
        output=trial_directory(scene,scene/'executions'/record['run_id'])
        require(str(output)==record['output_dir'],'execution location mismatch')
        count=verify_artifacts(output,record['artifacts'])
        raw=output/'observations/observations.jsonl'
        with raw.open() as stream: frames=sum(1 for line in stream)
        require(frames=={'loaded':1,'probe':6,'formal':31}[stage],'incomplete native frame window')
        if stage=='formal':
            with raw.open() as stream: metrics=measure(stream,instance,record['run_id'],asset['sha256'])
        records.append({k:record[k] for k in ('run_id','stage','candidate_digest','returncode','wall_seconds','output_dir')})
        records[-1].update(execution_record_sha256=file_digest(path),raw_frames=frames,artifacts_verified=count)
    require(len(records)==3 and {r['stage'] for r in records}=={'loaded','probe','formal'} and metrics and metrics['passed'],
        'missing stage or raw-state measurement failure')
    _,_,cost=replay_costs(root,contract,cid.lower()+'_development',root.name)
    tokens=sum(v['input_tokens']+v['output_tokens'] for v in usage.values())
    require(cost['usage_complete'] and cost['coverage_complete'] and cost['model_invocations']==2 and
        tokens==cost['confirmed_total_tokens']==result['proposal_budget']['totals']['tokens']==result['execution_budget']['totals']['tokens'],
        'model usage / shared ledger mismatch')
    history=authority.get('prior_failed_work')
    if history:
        from tools.run_cipc_gallery_pilot import failed_production_history
        retained=failed_production_history(history['root'],authority['token_budget_authorization'],cid)
        require(all(retained[k]==history[k] for k in ('result_sha256','execution_totals','proposal_totals','model_invocations')),
            'prior failed production history changed')
        require(history['proposal_totals']['tokens']==history['execution_totals']['tokens'] and
            history['proposal_totals']['calls']+authority['execution_budget']['limits']['proposal_calls']==4 and
            history['proposal_totals']['tokens']+authority['execution_budget']['limits']['tokens']==authority['token_budget_authorization']['record']['max_tokens'],
            'prior failed work was not retained in the shared ceiling')
    sources=['authority.json','result.json','frozen_instance.json','model_recipe_1.json',
        production.relative_to(root).as_posix()+'/production_result.json','construction/construction_record.json',
        'construction/scene_run/run_card.json','construction/scene_run/mapping_plan.json','construction/scene_run/capabilities.json']
    for stage in ('production','construction'):
        sources.extend(stage+'_ledger/call_1/output/'+f for f in ('codex_events.jsonl','codex_usage_audit.json','proposal.json','embedded_proposal.json','codex_last_message.json'))
    return {'schema_version':'shell-autonomous-development-audit-v2','candidate_id':cid,'trial_root':str(root),
        'status':'ACCEPTED','agent_closed_loop_success':True,'formal_ready':False,'e00_passed':False,
        'fresh_assets':True,'allowed_asset_ids':[],'manual_fallback_executed':False,'repair_attempts':0,'runtime_repair_exercised':False,
        'agent_authored_files_verified':True,'production_recipe_matches_model':True,'mapping_and_capabilities_match_model':True,
        'production_artifacts_verified':production_count,'native_artifacts_verified':sum(r['artifacts_verified'] for r in records),
        'mandatory_checks_passed':counts['PASS'],'generated_files':files,'execution_records':records,'raw_measurement':metrics,
        'usage':usage,'model_invocations':2,'confirmed_total_tokens':tokens,'cached_input_already_included':True,
        'prior_failed_work':history,
        'proposal_attempts_including_preflight':2+(history['proposal_totals']['calls'] if history else 0),
        'model_invocations_including_failed_work':2+(history['model_invocations'] if history else 0),
        'confirmed_total_tokens_including_failed_work':tokens+(history['proposal_totals']['tokens'] if history else 0),
        'source_hashes':{p:file_digest(root/p) for p in sources},'trial_code_lock_digest':lock['digest'],
        'launch_source_lock_unchanged_at_audit':True,'cost_scope':'framework Agent invocations only; not this coding conversation or billing money',
        'audit_source_sha256':file_digest(__file__)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('trial','code-lock','contract','output'): parser.add_argument('--'+key,required=True)
    args=parser.parse_args(); result=audit_trial(args.trial,args.code_lock,args.contract)
    immutable_json(args.output,result)
    print(json.dumps({k:result[k] for k in ('candidate_id','status','mandatory_checks_passed','model_invocations','confirmed_total_tokens')}))


if __name__=='__main__': main()
