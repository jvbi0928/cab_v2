"""Read-only evidence audit: report detections, repairs and routing gaps separately."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_verifier.skill_handoff import _changed_json_fields
from clothbenchagent.scene_production import verified_production_binding


def audit_case(folder):
    scene=folder/'session'; card=load(scene/'run_card.json')
    instance=load(folder/'instance.json'); plan=load(scene/'execution_plan.json')
    lineage=verified_production_binding(plan['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    initial=load(folder/'initial_config.json'); current=load(folder/'candidate/config.json')
    delta=['/'+('/'.join(p)) for p in _changed_json_fields(initial,current)]
    allowed=plan['repair_policy']['allowed_json_fields']['config']
    if not set(delta).issubset(allowed): raise ValueError('changed config outside frozen repair boundary')
    if initial['base']!=current['base']: raise ValueError('baseline geometry/physics/modes changed')
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    events=[load(p) for p in sorted((scene/'events').glob('*.json'))]
    recorded_reports={e['details']['report_digest'] for e in events if e['event']=='stage_checked'}
    if any(digest(r) not in recorded_reports for r in reports):
        raise ValueError('check report does not match its retained execution event')
    expected_assets={a['sha256'] for a in instance['assets']}
    executions=[]
    for path in sorted((scene/'execution_records').glob('*.json')):
        e=load(path); output=Path(e['output_dir'])
        if {p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}!=set(e['artifacts']):
            raise ValueError('native output inventory changed')
        for relative,entry in e['artifacts'].items():
            p=output/relative
            if p.is_symlink() or p.stat().st_size!=entry['bytes'] or file_digest(p)!=entry['sha256']:
                raise ValueError('native output identity changed: '+str(p))
        loaded=load(output/'loaded_components.json')
        if len(loaded)!=7 or {v['sha256'] for v in loaded}!=expected_assets:
            raise ValueError('wrong actual asset set')
        child=load(output/'child_result.json')
        executions.append({'stage':e['stage'],'run_id':e['run_id'],'candidate_digest':e['candidate_digest'],
            'returncode':e['returncode'],'timed_out':e['timed_out'],'inputs_unchanged':e['inputs_unchanged'],
            'wall_seconds':e['wall_seconds'],'completed_steps':child['completed_steps'],'actual_time':child['actual_time'],
            'native_directory':str(output/'native')})
    if len(executions)!=card['solver_executions'] or any(e['returncode']!=0 or e['timed_out'] or not e['inputs_unchanged'] for e in executions):
        raise ValueError('native execution accounting/failure mismatch')
    first=reports[0]
    initial_execution=next(e for e in executions if e['candidate_digest']==first['candidate_digest'])
    raw=Path(initial_execution['native_directory']).parent/'observations/observations.jsonl'
    with raw.open() as stream:
        initial_native=json.loads(next(stream))
    native_constraints={o['subjects'][0]:len(o['value']['vertex_ids']) for o in initial_native['observations']
                        if o['kind']=='constraint' and o['value'].get('complete') is True}
    failures=[{'check_id':c['check_id'],'status':c['status'],'observed':c['observed']}
              for c in first['checks'] if c['mandatory'] and c['status']=='FAIL']
    if not failures: raise ValueError('planted test did not detect a real mandatory violation')
    if first['summary']['stage_pass'] or any(e['stage']!='loaded' and e['candidate_digest']==first['candidate_digest'] for e in executions):
        raise ValueError('faulty candidate advanced beyond failed initial admission')
    patches=[]
    for p in sorted((scene/'repairs').glob('attempt_*.json')):
        patch=load(p)
        patches.append({'status':patch['status'],'procedure_id':patch.get('procedure_id'),'changes':len(patch['changes'])})
    result={'status':card['status'],'reason':card['reason'],'detection_succeeded':True,
        'repair_succeeded':card['status']=='ACCEPTED' and card['repair_attempts']>0,
        'repair_attempts':card['repair_attempts'],'agent_calls':card['agent_calls'],'skill_context_calls':card['skill_context_calls'],
        'solver_executions':card['solver_executions'],'solver_seconds':card['solver_seconds'],'changed_config_fields':delta,
        'physics_and_assets_unchanged':True,'initial_failures':failures,'initial_summary':first['summary'],
        'initial_native_fixed_vertex_counts':native_constraints,
        'stages':[r['summary'] for r in reports],'executions':executions,'patches':patches,
        'upstream_lineage':lineage,'typed_record_graph':graph,'quality_diagnostics':reports[-1].get('quality_diagnostics',[])}
    if card['status']=='ACCEPTED':
        formal=[e for e in executions if e['stage']=='formal']
        if not formal or formal[-1]['completed_steps']!=60 or not reports[-1]['summary']['final_accepted']:
            raise ValueError('acceptance lacks actual full-window completion')
        result['restored_to_predeclared_config']=(digest(current)==load(folder.parent/'baseline_reference.json')['correct_config_digest'])
    else:
        result['diagnostic_blocked_check_ids']=[c['check_id'] for c in first['checks'] if c['reason']=='dependency_not_established']
        result['agent_context_created']=(scene/'agent_calls').exists()
    return result


def audit(root):
    reference=load(root/'baseline_reference.json'); baseline=Path(reference['root'])
    if file_digest(baseline/'construction/build_summary.json')!=reference['summary_sha256']:
        raise ValueError('accepted baseline changed')
    cases={name:audit_case(root/name) for name in ('ball_offset','wrong_support')}
    # An additional genuine native run, not reused baseline files. Comparison is
    # performed only after both runs have their own immutable execution records.
    original=load(baseline/'final_report.json')
    baseline_formal=next(e for e in original['executions'] if e['stage']=='formal')
    for name,result in cases.items():
        if result['repair_succeeded']:
            native=Path(next(e for e in result['executions'] if e['stage']=='formal')['native_directory'])
            previous=Path(baseline_formal['native_directory'])
            names=['shell'+str(i)+'.obj' for i in range(61)]+['vol'+str(i)+'.obj' for i in range(61)]+['all_nodes_final.vtk']
            matched=[p for p in names if file_digest(native/p)==file_digest(previous/p)]
            result['independent_rerun_geometry_comparison']={'compared_files':len(names),'identical_files':len(matched),
                'claim':'byte identity for these two stored runs only; not universal determinism or physical truth'}
    return {'scope':'owner-planted, unblinded development fault tests; current interactive agent, not autonomous model benchmark',
        'baseline':reference,'cases':cases,'all_faults_detected':all(c['detection_succeeded'] for c in cases.values()),
        'all_faults_repaired':all(c['repair_succeeded'] for c in cases.values()),
        'additional_model_api_calls':0,'conversation_tokens':None,'formal_scientific_acceptance':False}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--output',required=True)
    a=p.parse_args(); result=audit(Path(a.root).resolve()); immutable_json(a.output,result)
    print(json.dumps({'all_faults_detected':result['all_faults_detected'],'all_faults_repaired':result['all_faults_repaired'],
        'cases':{n:{k:c[k] for k in ('status','repair_attempts','solver_executions')} for n,c in result['cases'].items()}}))


if __name__=='__main__': main()
