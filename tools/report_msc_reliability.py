"""Read-only aggregate of fresh replications and actual model repair evidence."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_production import verified_production_binding
from clothbenchagent.scene_verifier.skill_handoff import _changed_json_fields
from tools.report_msc_from_zero import audit as audit_fresh
from tools.test_msc_real_model_reliability import inventory


def token_usage(folder):
    calls=[]
    for call in sorted(folder.glob('*_ledger/call_*')):
        out=call/'output'
        audit=out/'codex_usage_audit.json'
        checkpoint=out/'usage_checkpoint.json'
        value=load(audit) if audit.exists() else load(checkpoint) if checkpoint.exists() else {}
        receipt_path=call/'receipt.json'
        if not value and receipt_path.exists():
            receipt=load(receipt_path)
            if (receipt.get('usage_basis')=='owner admission failed before provider process; no model invoked' and
                    receipt.get('returncode') is None and not (call/'process.json').exists() and
                    receipt.get('charged',{}).get('tokens')==0):
                value={'model_started':False,'input_tokens':0,'output_tokens':0,
                    'source':'owner receipt: rejected before subprocess creation'}
        complete=value.get('complete',False)
        if value.get('model_started') is False: complete=True
        if 'events_sha256' in value and file_digest(out/'codex_events.jsonl')!=value['events_sha256']:
            raise ValueError('model event stream changed')
        if (out/'proposal.json').exists():
            if json.loads(load(out/'codex_last_message.json')['proposal_json'])!=load(out/'proposal.json'):
                raise ValueError('proposal differs from model final message')
            invocation=load(out/'codex_invocation.json')
            if (invocation['model']!='gpt-5.6-sol' or invocation['reasoning_effort']!='xhigh' or
                    invocation['proposal_authorship']!='autonomous_codex_app_server; no retained answer'):
                raise ValueError('model/authorship mismatch')
        calls.append({'stage':call.parent.name.replace('_ledger',''),'call':call.name,
            'complete':complete,'input_tokens':value.get('input_tokens',0),'output_tokens':value.get('output_tokens',0),
            'cached_input_tokens_included':value.get('cached_input_tokens',0),
            'interruption_reason':value.get('interruption_reason'),
            'observed_usage_available':bool(value),'model_started':value.get('model_started')})
    return {'calls':calls,'input_tokens':sum(c['input_tokens'] for c in calls),
        'output_tokens':sum(c['output_tokens'] for c in calls),
        'total_tokens':sum(c['input_tokens']+c['output_tokens'] for c in calls),
        'complete':all(c['complete'] for c in calls),
        'basis':'cumulative per-call input + output; incomplete calls are lower bounds, not exact totals'}


def model_invocation_status(usage):
    started=[c.get('model_started') for c in usage['calls']]
    return True if any(v is True for v in started) else None if any(v is not False for v in started) else False


def audit_repair(folder,baseline):
    result=load(folder/'result.json')
    scene=folder/'session'
    card=load(scene/'run_card.json')
    instance=load(scene/'frozen_task_instance.json')
    if instance!=load(baseline/'frozen_instance.json') or instance!=load(folder/'instance.json'):
        raise ValueError('repair test changed frozen task')
    plan=load(scene/'execution_plan.json')
    upstream=verified_production_binding(plan['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    initial=load(folder/'initial_config.json')
    current=load(folder/'candidate/config.json')
    manifest=load(folder/'fault_manifest.json')
    base_candidate=load(baseline/'construction/construction_record.json')['candidate']
    correct=load(base_candidate['input_files']['config']['path'])
    planted=['/'+'/'.join(p) for p in _changed_json_fields(correct,initial)]
    changed=['/'+'/'.join(p) for p in _changed_json_fields(initial,current)]
    if planted!=[manifest['pointer']] or digest(initial)!=manifest['initial_config_digest']:
        raise ValueError('initial condition is not the one frozen planted field')
    if digest(correct)!=manifest['correct_config_digest']:
        raise ValueError('reference config identity changed')
    if not set(changed).issubset(plan['repair_policy']['allowed_json_fields']['config']):
        raise ValueError('repair exceeded frozen write scope')
    if file_digest(folder/'candidate/driver.py')!=file_digest(base_candidate['input_files']['driver']['path']):
        raise ValueError('repair changed baseline driver bytes')
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    events=[load(p) for p in sorted((scene/'events').glob('*.json'))]
    checked={e['details']['report_digest'] for e in events if e['event']=='stage_checked'}
    if any(digest(r) not in checked for r in reports): raise ValueError('check report/event identity mismatch')
    original_proposals=[load(p) for p in folder.glob('repair_ledger/call_*/output/proposal.json')]
    submitted=[e['details']['proposal'] for e in events if e['event']=='repair_attempt_started']
    if any(p not in original_proposals for p in submitted): raise ValueError('repair not authored by recorded real model')
    patches=[load(p) for p in sorted((scene/'repairs').glob('attempt_*.json'))]
    if any(p.get('proposal_digest') not in {digest(v) for v in original_proposals} for p in patches if p.get('changes')):
        raise ValueError('applied patch lacks original model proposal')
    # Reconstruct only actually applied changes, not merely approved proposals.
    # An owner cannot silently fix the final candidate outside this chain.
    reconstructed=initial
    final_text=None
    for event in (e for e in events if e['event']=='repair_applied'):
        patch=load(scene/'repairs'/('attempt_'+str(event['details']['attempt_id'])+'.json'))
        for change in patch['changes']:
            if change['file_id']!='config' or Path(change['path'])!=folder/'candidate/config.json':
                raise ValueError('unexpected applied file in mode-only trial')
            if json.loads(change['before'])!=reconstructed:
                raise ValueError('applied patch chain changed')
            final_text=change['after']
            reconstructed=json.loads(final_text)
    if reconstructed!=current or (final_text is not None and (folder/'candidate/config.json').read_text()!=final_text):
        raise ValueError('candidate changed outside recorded model patch chain')
    # Fault labels, correct config, and study harness are not approved file views.
    approved={'config','driver','bridge_cipc_scene_driver.py','bridge_native_cipc.py'}
    for p in folder.glob('repair_ledger/call_*/inputs/manifest.json'):
        if not set(load(p)['files']).issubset(approved): raise ValueError('owner-only fault data exposed')
    executions=[]
    expected={a['sha256'] for a in instance['assets']}
    for p in sorted((scene/'execution_records').glob('*.json')):
        e=load(p); out=Path(e['output_dir'])
        if {f.relative_to(out).as_posix() for f in out.rglob('*') if f.is_file()}!=set(e['artifacts']):
            raise ValueError('native output inventory changed')
        for name,meta in e['artifacts'].items():
            f=out/name
            if f.is_symlink() or f.stat().st_size!=meta['bytes'] or file_digest(f)!=meta['sha256']:
                raise ValueError('native output bytes changed')
        child=load(out/'child_result.json') if (out/'child_result.json').exists() else {}
        if (out/'loaded_components.json').exists():
            loaded=load(out/'loaded_components.json')
            if len(loaded)!=7 or {a['sha256'] for a in loaded}!=expected: raise ValueError('actual loaded assets differ')
        clocks=[]
        raw=out/'observations/observations.jsonl'
        if raw.exists():
            with raw.open() as stream:
                for line in stream:
                    observation=json.loads(line)
                    if observation['run_id']!=e['run_id']: raise ValueError('transplanted observations')
                    clocks.append(observation['time'])
        frames=sorted({int(f.stem[5:]) for f in (out/'native').glob('shell*.obj')} &
                      {int(f.stem[3:]) for f in (out/'native').glob('vol*.obj')})
        executions.append({'stage':e['stage'],'run_id':e['run_id'],'candidate_digest':e['candidate_digest'],
            'returncode':e['returncode'],'timed_out':e['timed_out'],'inputs_unchanged':e['inputs_unchanged'],
            'completed_steps':child.get('completed_steps'),'frames':frames,'times':clocks,
            'record_path':str(p),'wall_seconds':e['wall_seconds']})
    first=reports[0] if reports else None
    detected=bool(first and any(c['mandatory'] and c['status']=='FAIL' for c in first['checks']))
    if detected and any(e['stage']!='loaded' and e['candidate_digest']==first['candidate_digest'] for e in executions):
        raise ValueError('known faulty candidate advanced past initial gate')
    formal=[e for e in executions if e['stage']=='formal']
    completed=bool(formal and formal[-1]['completed_steps']==60 and formal[-1]['frames']==list(range(61)) and
        len(formal[-1]['times'])==61 and abs(formal[-1]['times'][-1]-1.2)<1e-9)
    usage=token_usage(folder)
    invoked=model_invocation_status(usage)
    if usage['complete'] and usage['total_tokens']!=result['proposal_budget']['totals']['tokens']:
        raise ValueError('model token totals differ from shared ledger')
    success=bool(result['status']==card['status']=='ACCEPTED' and detected and completed and
        original_proposals and submitted and any(p.get('changes') for p in patches) and current==correct and reports[-1]['summary']['final_accepted'] and
        len(executions)==card['solver_executions'] and all(e['returncode']==0 and not e['timed_out'] and e['inputs_unchanged'] for e in executions))
    return {'status':result['status'],'reason':result['reason'],'detection_succeeded':detected,
        'real_model_repair_succeeded':success,'restored_original_config':current==correct,
        'repair_outcome':('SUCCESS' if success else 'BLOCKED_BEFORE_MODEL' if invoked is False
            else 'MODEL_ATTEMPT_FAILED' if invoked is True else 'MODEL_START_UNKNOWN'),
        'model_invoked':invoked,
        'initial_fault':manifest,'changed_fields':changed,'agent_calls':card['agent_calls'],
        'repair_attempts':card['repair_attempts'],'solver_executions':card['solver_executions'],
        'stages':[r['summary'] for r in reports],'executions':executions,'tokens':usage,
        'typed_record_graph':graph,'upstream_binding':upstream,
        'initial_failed_checks':[c['check_id'] for c in first['checks'] if c['mandatory'] and c['status']=='FAIL'] if first else [],
        'scope':'owner-planted config fault with real-model provider configured; model invocation must be read from model_invoked; reused baseline assets; no new initial construction inference'}


def audit(root):
    authority=load(root/'study_plan.json')
    baseline=Path(authority['baseline_root'])
    if inventory(baseline)!=authority['baseline_inventory']: raise ValueError('retained success baseline changed')
    cases={}
    for name in authority['fresh_runs']+authority['repair_runs']:
        folder=root/name
        if not (folder/'result.json').exists() and not (folder/'pipeline_error.json').exists():
            raise ValueError('study is unfinished: '+name)
        terminal=load(folder/'result.json') if (folder/'result.json').exists() else load(folder/'pipeline_error.json')
        if name in authority['fresh_runs']:
            if load(folder/'owner_package.json')!=load(baseline/'owner_package.json'):
                raise ValueError('fresh replication changed owner physical/check protocol')
            proof=audit_fresh(folder) if terminal.get('status')=='ACCEPTED' else None
            cases[name]={'type':'fresh_replication','status':terminal.get('status','ERROR'),
                'reason':terminal.get('reason',terminal.get('error')),
                'full_flow_success':bool(proof and proof['engineering_full_flow_success']),
                'tokens':token_usage(folder),'repair_attempts':terminal.get('repair_attempts'),
                'solver_executions':terminal.get('solver_executions'),'proof':proof}
        elif (folder/'session/run_card.json').exists():
            cases[name]=dict(audit_repair(folder,baseline),type='real_model_fault_repair')
        else:
            cases[name]={'type':'real_model_fault_repair','status':'ERROR','reason':terminal.get('error'),
                'detection_succeeded':False,'real_model_repair_succeeded':False,'tokens':token_usage(folder)}
    usages=[v['tokens'] for v in cases.values()]
    return {'schema_version':'msc-reliability-report-v1','baseline_unchanged':True,
        'scope':'two fresh replications and three separate real-model repair trials; Skill on only; small pilot, no population success-rate or causal Skill claim',
        'fresh_successes':sum(cases[n]['full_flow_success'] for n in authority['fresh_runs']),
        'fresh_trials':len(authority['fresh_runs']),
        'faults_detected':sum(cases[n]['detection_succeeded'] for n in authority['repair_runs']),
        'faults_repaired':sum(cases[n]['real_model_repair_succeeded'] for n in authority['repair_runs']),
        'fault_trials':len(authority['repair_runs']),'cases':cases,
        'token_accounting':{'complete':all(u['complete'] for u in usages),
            'input_tokens':sum(u['input_tokens'] for u in usages),'output_tokens':sum(u['output_tokens'] for u in usages),
            'total_tokens':sum(u['total_tokens'] for u in usages),
            'scope':'this study only; excludes prior baseline, older failures, synthetic tests and outer assistant conversation'}}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True)
    args=p.parse_args(); root=Path(args.root).resolve(); result=audit(root)
    immutable_json(root/'study_report.json',result)
    print(json.dumps({k:result[k] for k in ('fresh_successes','fresh_trials','faults_detected','faults_repaired','fault_trials','token_accounting')}))
