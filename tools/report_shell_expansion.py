"""Read-only evidence audit, including failed attempts and model-authored patches."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_production import verified_production_binding
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.report_msc_reliability import token_usage
from tools.audit_cipc_shell_trial import terminal_proposal
from tools.run_shell_expansion import audit_generated
from tools.archive_shell_expansion_sources import verify_retained_plan


def require(value,message):
    if not value: raise ValueError(message)


def authored_candidate(root,scene,raw_proposals):
    record=load(root/'construction/construction_record.json'); candidate=record['candidate']
    fingerprint=record['candidate_input_fingerprint']
    responses=[load(p) for p in sorted((root/'construction/responses').glob('*.json'))]
    require(all(p in raw_proposals for p in responses),'cached construction response differs from model')
    matching=[p for p in responses if p.get('type')=='construction' and set(p.get('files',{}))=={'config','driver'} and
        p['mapping']==candidate['mapping'] and p['capabilities']==candidate['capabilities'] and
        all(hashlib.sha256(text.encode()).hexdigest()==fingerprint[k]['sha256'] for k,text in p['files'].items())]
    require(bool(matching),'admitted candidate lacks an exact original model response')
    text=dict(matching[-1]['files'])
    events=[load(p) for p in sorted((scene/'events').glob('*.json'))]
    require(all(e['details']['proposal'] in raw_proposals for e in events if e['event']=='repair_attempt_started'),
            'repair response not authored by model')
    applied=0
    for event in events:
        if event['event']!='repair_applied': continue
        patch=load(scene/'repairs'/('attempt_'+str(event['details']['attempt_id'])+'.json'))
        require(patch['proposal_digest'] in {digest(p) for p in raw_proposals},'applied patch lacks original model proposal')
        for change in patch['changes']:
            key=change['file_id']
            require(key in text and change['path']==candidate['input_files'][key]['path'],'patch changed unregistered file')
            require(change['before']==text[key],'broken model patch chain')
            text[key]=change['after']
        applied+=1
    require(all(Path(candidate['input_files'][k]['path']).read_bytes()==value.encode() for k,value in text.items()),
            'candidate changed outside original response and actual applied patches')
    require(load(scene/'mapping_plan.json')==candidate['mapping'] and load(scene/'capabilities.json')==candidate['capabilities'],
            'mode-only repair trial changed mapping/capabilities outside admitted model response')
    return {'verified':True,'applied_model_patches':applied,'generated_files':{
        k:{'path':candidate['input_files'][k]['path'],'sha256':file_digest(candidate['input_files'][k]['path'])} for k in text}}


def audit_case(batch,case):
    root=batch/'runs'/case
    if not root.exists(): return {'case_id':case,'status':'NOT_RUN','success':False,'tokens':None}
    path=root/('result.json' if (root/'result.json').exists() else 'pipeline_error.json')
    if not path.exists(): return {'case_id':case,'status':'RUNNING','success':False,'tokens':token_usage(root)}
    result=load(path); usage=token_usage(root)
    totals=result['proposal_budget']['totals']
    usage['complete']=bool(usage['complete'] and len(usage['calls'])==totals['calls'] and
        usage['total_tokens']==totals['tokens']==result['execution_budget']['totals']['tokens'])
    usage['exact_total_tokens']=usage['total_tokens'] if usage['complete'] else None
    row={'case_id':case,'status':result.get('status','ERROR'),'success':False,'tokens':usage,
        'result_path':str(path),'result_sha256':file_digest(path),'reason':result.get('reason',result.get('error')),
        'execution_totals':result['execution_budget']['totals'],'formal_ready':False,
        'solver_executions':result.get('solver_executions',0)}
    scene=root/'construction/scene_run'
    if not result.get('production_root'): return row
    authority=load(root/'authority.json'); spec=load(root/'specification.json')
    require(authority['batch_plan_sha256']==file_digest(batch/'batch_plan.json'),'case authority changed')
    raw=[]; context_delivery=[]
    for p in sorted(root.glob('*_ledger/call_*/output/proposal.json')):
        proposal,_=terminal_proposal(p.parent); raw.append(proposal)
        delivery=p.parent.parent/'context.json'
        context=load(delivery); profile=context.get('model_delivery',{})
        require(profile.get('schema_version')=='compact-model-context-v1','model received an unbounded owner context')
        context_delivery.append({'call':str(p.parent.parent.relative_to(root)),
            'delivered_bytes':delivery.stat().st_size,'removed_numeric_arrays':len(profile['removed_arrays'])})
    origin=None
    if authority.get('schema_version')=='shell-expansion-continuation-case-v1':
        from tools.continue_shell_expansion import verify_origin,cumulative_usage
        origin=verify_origin(batch,case)
        prior_result=load(origin/'result.json'); prior_audit=audit_case(origin.parents[1],case)
        require(result['production_root']==prior_result['production_root'],'continuation changed original production')
        prior_raw=[terminal_proposal(p.parent)[0] for p in sorted(origin.glob('production_ledger/call_*/output/proposal.json'))]
        row.update(continuation_origin=str(origin),new_assets_generated=0,
            cumulative_usage=cumulative_usage(prior_audit['tokens'],usage,
                prior_result['execution_budget']['totals']['tokens'],result['execution_budget']['totals']['tokens']))
        require(row['cumulative_usage']==result['cumulative_usage'],'cumulative usage changed')
    else:
        prior_raw=[]
    production=Path(result['production_root']); production.relative_to(origin or root)
    produced=load(production/'production_result.json'); proposal=load(production/'proposal.json')
    require(produced['status']=='PRODUCED' and any(p.get('recipe')==proposal['recipe'] for p in raw+prior_raw),'fresh recipe lacks model authorship')
    require(load(production/'owner_policy.json')['allowed_asset_ids']==[] and load(root/'asset_registry.json')=={} and
            authority['no_external_mesh_inputs'] is True,'external asset inputs present')
    require(not any(op['parameters'].get('asset_ref') for op in proposal['recipe']),'imported mesh in recipe')
    require(not any('resolved_mesh' in op or 'source_asset' in op for op in load(production/'backend_job.json')['operations']),
            'producer received retained mesh payload')
    require(audit_generated(spec,production,produced)==load(root/'asset_geometry_audit.json'),'independent asset audit changed')
    row.update(fresh_assets=len(produced['assets']),fresh_geometry_verified=True,context_delivery=context_delivery)
    if not (scene/'run_card.json').exists(): return row
    return audit_scene(batch,root,scene,row,produced,raw,context_delivery)


def audit_scene(batch,root,scene,row,produced,raw,context_delivery,authorship=None):
    """Common native evidence audit, also used by explicit runtime migrations."""
    spec=load(root/'specification.json'); usage=row['tokens']
    instance=load(root/'frozen_instance.json'); card=load(scene/'run_card.json')
    require(instance==load(scene/'frozen_task_instance.json'),'task changed during construction')
    upstream=verified_production_binding(load(scene/'execution_plan.json')['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    authorship=authored_candidate(root,scene,raw) if authorship is None else authorship
    expected_assets={a['sha256'] for a in instance['assets']}; records=[]; formal=None
    for path in sorted((scene/'execution_records').glob('*.json')):
        rec=load(path); output=Path(rec['output_dir']); output.relative_to(scene/'executions')
        require({p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}==set(rec['artifacts']),
                'execution artifact inventory changed')
        for relative,meta in rec['artifacts'].items():
            artifact=confined(output,relative)
            require(not artifact.is_symlink() and artifact.stat().st_size==meta['bytes'] and file_digest(artifact)==meta['sha256'],
                    'execution artifact changed: '+relative)
        require(rec['inputs_unchanged'],'input mutation during execution')
        if load(scene/'execution_plan.json').get('python_runtime'):
            from clothbenchagent.python_runtime import verified_readiness
            launch=load(scene/'execution_launches'/(rec['run_id']+'.json'))
            readiness=verified_readiness(output,load(scene/'execution_plan.json')['python_runtime'],
                launch['python_runtime_identity'])
            require(rec.get('python_readiness')==readiness,'runtime readiness receipt changed')
            if rec['returncode']==0: require(readiness['status']=='READY','successful execution without runtime readiness')
        entry={k:rec[k] for k in ('run_id','stage','returncode','timed_out','candidate_digest','wall_seconds')}
        entry.update(record_path=str(path),record_sha256=file_digest(path))
        if rec['returncode']==0 and not rec['timed_out']:
            loaded=load(output/'loaded_components.json'); child=load(output/'child_result.json')
            require(len(loaded)==len(instance['assets']) and {c['sha256'] for c in loaded}==expected_assets,'native loader used different assets')
            steps=spec['steps'][rec['stage']]
            require(child['completed_steps']==steps and abs(child['actual_time']-steps*spec['dt'])<1e-10,'native horizon differs')
            require(child['binary_sha256']==load(batch/'batch_plan.json')['binary_sha256'],'wrong native binary')
            count=0; previous=None; seq=0; components=None; converged=True
            raw_path=output/'observations/observations.jsonl'
            with raw_path.open() as stream:
                for line in stream:
                    state=json.loads(line)
                    require(state['run_id']==rec['run_id'] and state['coordinate_space']=='world' and state['length_unit']=='m','transplanted or wrong-frame observation')
                    require(abs(state['time']-count*spec['dt'])<1e-10,'native timestamp missing/retimed')
                    if components is None: components=state['components']
                    require(state['components']==components,'runtime component binding changed')
                    seq=validate_snapshot_clock(state['native_snapshot']['step'],state['time'],previous,seq)
                    previous=state['time']
                    if count: converged=converged and state['native_snapshot']['step'].get('converged') is True
                    count+=1
            require(count==steps+1,'incomplete native frame sequence')
            require({int(p.stem[5:]) for p in (output/'native').glob('shell*.obj')}==set(range(steps+1)),'incomplete native geometry exports')
            entry.update(frames=count,completed_steps=steps,actual_time_s=previous,all_sampled_steps_converged=converged,
                raw_path=str(raw_path),raw_sha256=file_digest(raw_path))
            if rec['stage']=='formal' and rec['candidate_digest']==card['candidate_digest']:
                require(formal is None,'ambiguous final native run'); formal=entry
        records.append(entry)
    require(len(records)==card['solver_executions'],'execution count differs from durable session')
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    events=[load(p) for p in sorted((scene/'events').glob('*.json'))]
    checked={e['details']['report_digest'] for e in events if e['event']=='stage_checked'}
    require(all(digest(r) in checked for r in reports),'check report not bound to session event')
    mandatory=sum(c['mandatory'] for c in instance['checks'])
    counts=card['latest_check_summary']['mandatory_status_counts']
    passed=counts.get('PASS')==mandatory and all(v==0 for k,v in counts.items() if k!='PASS')
    success=bool(row['status']==card['status']=='ACCEPTED' and not card['remaining_check_ids'] and passed and formal and
        formal['all_sampled_steps_converged'] and reports[-1]['summary']['final_accepted'] and usage['complete'])
    row.update(success=success,checks=counts,mandatory_checks=mandatory,repair_attempts=card['repair_attempts'],
        fresh_assets=len(produced['assets']),authorship=authorship,context_delivery=context_delivery,executions=records,formal_execution=formal,
        typed_record_graph=graph,upstream_binding=upstream,
        checks_observed=[{k:c[k] for k in ('check_id','status','observed')} for c in reports[-1]['checks']
            if c['check_id'].startswith(('formal_contact','formal_downhill','formal_gravity','loaded_cloth_constraints'))])
    return row


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--root',required=True); args=parser.parse_args()
    root=Path(args.root).absolute(); plan=verify_retained_plan(root)
    continuation=plan['schema_version']=='shell-expansion-continuation-v1'
    if continuation:
        from tools.continue_shell_expansion import verify_batch
        verify_batch(root)
    cases=[audit_case(root,c) for c in plan['cases']]
    complete=all(c['tokens'] and c['tokens']['complete'] and c['status'] not in ('RUNNING','NOT_RUN') for c in cases)
    report={'schema_version':'shell-expansion-audit-v1','batch_plan_sha256':file_digest(root/'batch_plan.json'),
        'cases':cases,'all_cases_successful':all(c['success'] for c in cases),'usage_complete':complete,
        'total_tokens':sum(c['tokens']['total_tokens'] for c in cases if c['tokens']),
        'exact_total_tokens':sum(c['tokens']['total_tokens'] for c in cases) if complete else None,
        'scope':'Owner-frozen exposed development tasks, autonomous recipe/config/driver/mapping; not arbitrary text compilation or physical accuracy certification.'}
    if continuation:
        report['cumulative_usage_complete']=all(c.get('cumulative_usage',{}).get('usage_complete') for c in cases)
        report['cumulative_observed_tokens']=sum(c.get('cumulative_usage',{}).get('observed_total_tokens',0) for c in cases)
        report['cumulative_exact_tokens']=report['cumulative_observed_tokens'] if report['cumulative_usage_complete'] else None
    else:
        report['all_three_successful']=report['all_cases_successful']
    immutable_json(root/'expansion_audit.json',report)
    print(json.dumps({k:report[k] for k in ('all_cases_successful','total_tokens','usage_complete')}))
    return 0 if report['all_cases_successful'] else 1


if __name__=='__main__': sys.exit(main())
