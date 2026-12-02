"""Audit owner-injected faults and real-model correction without launching work."""
import argparse
import copy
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
from tools.test_msc_real_model_reliability import inventory
from tools.report_msc_reliability import token_usage
from tools.msc_fault_campaign import CASES,code_identity


def audit_native(scene,instance):
    card=load(scene/'run_card.json')
    if load(scene/'frozen_task_instance.json')!=instance:raise ValueError('frozen task changed')
    upstream=verified_production_binding(load(scene/'execution_plan.json')['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    executions=[]
    for path in sorted((scene/'execution_records').glob('*.json')):
        r=load(path); output=Path(r['output_dir'])
        actual={p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
        if actual!=set(r['artifacts']):raise ValueError('raw artifact inventory changed')
        for name,meta in r['artifacts'].items():
            p=output/name
            if p.is_symlink() or p.stat().st_size!=meta['bytes'] or file_digest(p)!=meta['sha256']:
                raise ValueError('raw execution bytes changed')
        if not r['inputs_unchanged']:raise ValueError('native inputs changed during execution')
        row={k:r.get(k) for k in ('stage','run_id','returncode','timed_out','candidate_digest','wall_seconds')}
        if r['returncode']==0:
            components=load(output/'loaded_components.json')
            if len(components)!=7 or {c['sha256'] for c in components}!={a['sha256'] for a in instance['assets']}:
                raise ValueError('new native execution used different assets')
            child=load(output/'child_result.json')
            row['completed_steps']=child['completed_steps']
            clocks=[]
            for line in (output/'observations/observations.jsonl').open():
                observation=json.loads(line)
                if observation['run_id']!=r['run_id']:raise ValueError('transplanted observation')
                clocks.append(observation['time'])
            shells={int(p.stem[5:]) for p in (output/'native').glob('shell*.obj')}
            volumes={int(p.stem[3:]) for p in (output/'native').glob('vol*.obj')}
            row['formal_completed']=bool(r['stage']=='formal' and child['completed_steps']==60 and
                shells & volumes==set(range(61)) and len(clocks)==61 and abs(clocks[-1]-1.2)<1e-9)
        executions.append(row)
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    events=[load(p) for p in sorted((scene/'events').glob('*.json'))]
    checked={e['details']['report_digest'] for e in events if e['event']=='stage_checked'}
    if any(digest(r) not in checked for r in reports):raise ValueError('report not bound to recorded checks')
    success=bool(card['status']=='ACCEPTED' and reports and reports[-1]['summary']['final_accepted'] and
        any(r.get('formal_completed') for r in executions) and len(executions)==card['solver_executions'])
    return dict(success=success,executions=executions,stages=[r['summary'] for r in reports],
        first_report=reports[0] if reports else None,events=events,card=card,
        typed_record_graph=graph,upstream_binding=upstream)


def audit_trial(folder,name,baseline):
    terminal=folder/'result.json'
    if not terminal.exists():terminal=folder/'pipeline_error.json'
    if not terminal.exists():
        usage=token_usage(folder)
        usage.update(complete=False,exact_total_tokens=None,ledger_accounted_tokens=None)
        return {'status':'RUNNING' if usage['calls'] else 'NOT_RUN','finished':False,'success':False,'tokens':usage}
    result=load(terminal); usage=token_usage(folder)
    totals=result['proposal_budget']['totals']
    if len(usage['calls'])!=totals['calls'] or usage['total_tokens']!=totals['tokens']:
        usage['complete']=False
    usage['exact_total_tokens']=usage['total_tokens'] if usage['complete'] else None
    usage['ledger_accounted_tokens']=totals['tokens']
    scene=folder/('construction/scene_run' if name=='construction_admission' else 'session')
    row=dict(status=result.get('status','ERROR'),reason=result.get('reason',result.get('error')),
        finished=True,success=False,tokens=usage,result_sha256=file_digest(terminal),
        solver_executions=result.get('solver_executions'),solver_seconds=result.get('solver_seconds'),
        repair_attempts=result.get('repair_attempts'),execution_totals=result['execution_budget']['totals'])
    revision=load(folder/'revision.json')
    row['checker_digest']=revision['checker_digest']
    amendment=folder/'amendment.json'
    if amendment.exists():
        a=load(amendment)
        if inventory(Path(a['previous_root']))!=a['previous_inventory']:raise ValueError('prior revision changed')
        row['prior_revision_preserved']=True
    if not (scene/'run_card.json').exists():return row
    instance=load(folder/'instance.json')
    if instance!=load(baseline/'frozen_instance.json'):raise ValueError('fault study changed physical task')
    proof=audit_native(scene,instance)
    row.update(native={k:v for k,v in proof.items() if k not in ('events','card','first_report')})
    terminal_accepted=result.get('status')==proof['card']['status']=='ACCEPTED'
    if proof['card']['checker_code_digest']!=revision['checker_digest']:raise ValueError('runtime implementation differs from revision')
    raw=[load(p) for p in folder.glob('*_ledger/call_*/output/proposal.json')]
    # Manifest only contains approved model views, never the owner fault or
    # reference configuration. Full usage/event authentication is in token_usage.
    for path in folder.glob('*_ledger/call_*/inputs/manifest.json'):
        allowed={'config','driver','bridge_cipc_scene_driver.py','bridge_native_cipc.py'}
        if not set(load(path)['files']).issubset(allowed):raise ValueError('owner fault/reference data exposed')
    if name=='construction_admission':
        intervention=load(folder/'admission_intervention.json')
        original=next((r for r in raw if digest(r)==intervention['original_digest']),None)
        if original is None:raise ValueError('injection does not bind a real initial model response')
        injected=copy.deepcopy(original)
        injected['mapping']['roles']['loading_body']['field_path']='objects[].unknown_motion_mode'
        if injected!=load(folder/'injected_proposal.json') or digest(injected)!=intervention['injected_digest']:
            raise ValueError('more than one declared admission field was changed')
        responses=[load(p) for p in (folder/'construction/responses').glob('*.json')]
        if any(r not in raw for r in responses):raise ValueError('construction response replaced outside model')
        admissions=[load(p) for p in sorted((folder/'construction/admissions').glob('*.json'))]
        row['detected']=bool(admissions and admissions[0]['status']=='REJECTED' and 'bindings invalid' in admissions[0]['reason'])
        candidate=load(folder/'construction/construction_record.json')['candidate']
        matched=any(r.get('type')=='construction' and r.get('files') and
            r.get('mapping')==candidate['mapping'] and r.get('capabilities')==candidate['capabilities'] and
            all(Path(candidate['input_files'][k]['path']).read_bytes()==v.encode('utf-8') for k,v in r['files'].items()) for r in raw)
        row['candidate_matches_real_model_response']=bool(matched)
        row['admission_rejections']=sum(a['status']=='REJECTED' for a in admissions)
        row['success']=bool(terminal_accepted and proof['success'] and row['detected'] and matched and len(raw)>=2)
    else:
        initial=load(folder/'initial_config.json'); final=load(folder/'candidate/config.json')
        good=load(load(baseline/'construction/construction_record.json')['candidate']['input_files']['config']['path'])
        manifest=load(folder/'fault_manifest.json')
        delta=['/'+'/'.join(parts) for parts in _changed_json_fields(good,initial)]
        if delta!=[manifest['pointer']] or digest(initial)!=manifest['initial_config_digest']:
            raise ValueError('fault differs from predeclared one-field intervention')
        submitted=[e['details']['proposal'] for e in proof['events'] if e['event']=='repair_attempt_started']
        if any(p not in raw for p in submitted):raise ValueError('repair not authored by actual model')
        reconstructed=initial; after_text=None; applied=0
        for e in proof['events']:
            if e['event']!='repair_applied':continue
            patch=load(scene/'repairs'/('attempt_'+str(e['details']['attempt_id'])+'.json'))
            if patch['proposal_digest'] not in {digest(p) for p in raw}:raise ValueError('patch is not an original model proposal')
            for change in patch['changes']:
                if change['file_id']!='config' or Path(change['path'])!=folder/'candidate/config.json':raise ValueError('unexpected repaired file')
                if json.loads(change['before'])!=reconstructed:raise ValueError('repair chain changed')
                after_text=change['after']; reconstructed=json.loads(after_text)
            applied+=1
        if reconstructed!=final or after_text is not None and (folder/'candidate/config.json').read_text()!=after_text:
            raise ValueError('candidate changed outside recorded model patch chain')
        base_driver=load(baseline/'construction/construction_record.json')['candidate']['input_files']['driver']['path']
        if file_digest(folder/'candidate/driver.py')!=file_digest(base_driver):raise ValueError('driver changed in config-only trial')
        first=proof['first_report']; counts=first['summary']['mandatory_status_counts'] if first else {}
        row['detected']=(bool(first and first.get('execution_error') and counts.get('FAIL')==0 and counts.get('UNAVAILABLE',0)>0)
            if name=='execution_input' else bool(first and any(c['check_id']=='loaded_objects_and_modes' and c['status']=='FAIL' for c in first['checks'])))
        row.update(applied_model_patches=applied,restored_original_config=final==good)
        if row['detected'] and any(e['stage']!='loaded' and e['candidate_digest']==first['candidate_digest']
                                  for e in proof['executions']):
            raise ValueError('known faulty candidate advanced past initial gate')
        row['success']=bool(terminal_accepted and proof['success'] and row['detected'] and final==good and applied and raw)
    return row


def summarize(root):
    root=Path(root).resolve(); plan=load(root/'protocol.json')
    if plan['cases']!=list(CASES) or plan['fixed_denominator']!=3:raise ValueError('original three-domain denominator required')
    baseline=Path(plan['baseline_root'])
    if inventory(baseline)!=plan['baseline_inventory']:raise ValueError('baseline evidence changed')
    cases={}; all_completed=[]; all_observed=[]; cohorts={}
    for name in CASES:
        revisions={}
        for folder in sorted((root/name).glob('v*')):
            if folder.is_dir():revisions[folder.name]=audit_trial(folder,name,baseline)
        completed=[r for r in revisions.values() if r['finished']]
        all_completed.extend(completed)
        all_observed.extend(revisions.values())
        selected=list(revisions)[-1] if revisions else None
        final=revisions[selected] if selected else {}
        if selected:
            identity=digest(load(root/name/selected/'revision.json')['code'])
            cohorts.setdefault(identity,[]).append(name+'/'+selected)
        cases[name]=dict(revisions=revisions,latest_revision=selected,
            initial_success=bool(completed and completed[0]['success']),
            latest_success=bool(final.get('success')),finished=bool(final.get('finished')),
            current_code_matches=bool(selected and load(root/name/selected/'revision.json')['code']==code_identity()))
    finished=all(c['finished'] for c in cases.values())
    complete=finished and all(r['tokens']['complete'] for r in all_completed)
    total=sum(r.get('tokens',{}).get('total_tokens',0) for r in all_observed)
    return dict(schema_version='msc-three-domain-fault-report-v1',protocol_sha256=file_digest(root/'protocol.json'),
        reporter_sha256=file_digest(Path(__file__)),
        cases=cases,fixed_denominator=3,finished=finished,baseline_unchanged=True,
        initial_domain_successes=sum(c['initial_success'] for c in cases.values()),
        latest_domain_successes=sum(c['latest_success'] for c in cases.values()),
        current_revision_code_matches=all(c['current_code_matches'] for c in cases.values()),
        single_implementation_cohort=len(cohorts)==1,implementation_cohorts=cohorts,
        tokens=dict(complete=complete,exact_total_tokens=total if complete else None,reported_lower_bound=total,
            scope='all actual revisions/calls, including failures; baseline and outer coding conversation excluded'),
        boundaries=['Owner-injected faults, not naturally model-authored mistakes or blind benchmark.',
            'Reused assets; no from-zero asset-generation claim.',
            'Explicit post-fix revisions remain separate from initial failed evidence.',
            'First attempts span pre-fix and post-fix code; their aggregate is not a single-version success rate.',
            'Successful older trials are preserved, not rerun to hide implementation changes; inspect cohort identities.',
            'Missing-input process failure is not a numerical solver crash or general crash-recovery test.',
            '1.2-second engineering window, not the new 2.8-second package.'])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--output')
    a=p.parse_args(); report=summarize(Path(a.root))
    if a.output:
        if not report['finished']:raise ValueError('all declared latest revisions must finish before final report')
        immutable_json(Path(a.output),report)
    print(json.dumps({k:v for k,v in report.items() if k!='cases'},ensure_ascii=False))
    # This report audits the recorded revisions; it never relabels old evidence
    # as a current-code, single-cohort benchmark. That distinction is explicit.
    sys.exit(0 if report['finished'] and report['latest_domain_successes']==3 else 1)
