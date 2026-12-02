"""Read-only audit of a real production -> construction -> SceneSession run."""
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


def audit(root):
    plan=load(root/'experiment_plan.json')
    production=load(root/'production/production_result.json')
    generation_plan=load(root/'asset_generation_plan.json') if (root/'asset_generation_plan.json').exists() else None
    proposal=load(root/'production/proposal.json')
    job=load(root/'production/backend_job.json')
    all_generated=(all(a['source'].get('kind')=='generated_by_registered_tool' for a in production['assets'].values()) and
        all('asset_ref' not in op['parameters'] and 'resolved_mesh' not in op and 'source_asset' not in op for op in job['operations']) and
        load(root/'production/owner_policy.json')['allowed_asset_ids']==[] and load(root/'asset_registry.json')=={})
    motion_sequences=sorted(p.name for p in (root/'production/artifacts').glob('*.motion.npz'))
    if generation_plan and generation_plan['ball_source']=='generated':
        if not all_generated or motion_sequences or any(op['tool_id']=='create_prescribed_motion' for op in proposal['recipe']):
            raise ValueError('all-generated free-dynamics request has a reused mesh or motion input')
    build=load(root/'construction/build_summary.json')
    scene=root/'construction/scene_run'
    card=load(scene/'run_card.json')
    instance=load(root/'frozen_instance.json')
    execution_plan=load(scene/'execution_plan.json')
    upstream=verified_production_binding(execution_plan['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    source=ROOT/'clothbenchagent/canonical_scenes/packages/multilayer_sphere_compression.draft.json'
    if file_digest(source)!=plan['source_package_sha256']:
        raise ValueError('original scientific draft changed during the development test')
    expected={a['sha256'] for a in instance['assets']}
    executions=[]
    for path in sorted((scene/'execution_records').glob('*.json')):
        record=load(path); output=Path(record['output_dir'])
        inventory={p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
        if inventory!=set(record['artifacts']): raise ValueError('native execution file inventory changed')
        for relative,entry in record['artifacts'].items():
            p=output/relative
            if p.is_symlink() or p.stat().st_size!=entry['bytes'] or file_digest(p)!=entry['sha256']:
                raise ValueError('native execution artifact changed: '+str(p))
        loaded=load(output/'loaded_components.json')
        loaded_match=len(loaded)==7 and {o['sha256'] for o in loaded}==expected
        child=load(output/'child_result.json') if (output/'child_result.json').exists() else None
        frames={int(p.stem[5:]) for p in (output/'native').glob('shell*.obj')}
        volume_frames={int(p.stem[3:]) for p in (output/'native').glob('vol*.obj')}
        executions.append({'stage':record['stage'],'run_id':record['run_id'],'returncode':record['returncode'],
            'timed_out':record['timed_out'],'wall_seconds':record['wall_seconds'],'inputs_unchanged':record['inputs_unchanged'],
            'produced_assets_actually_loaded':loaded_match,'child_result':child,'native_directory':str(output/'native'),
            'paired_geometry_indices':sorted(frames & volume_frames),'execution_record_sha256':file_digest(path)})
    stages=[]; final=None
    for path in sorted((scene/'checks').glob('*/check_results.json')):
        report=load(path)
        stages.append(report['summary'])
        if report['summary']['stage']=='formal': final=report
    full=[e for e in executions if e['stage']=='formal']
    completed=bool(full and full[-1]['child_result'] and full[-1]['child_result']['completed_steps']==60 and
                   full[-1]['paired_geometry_indices']==list(range(61)))
    engineering_success=(build['status']==card['status']=='ACCEPTED' and completed and
        len(executions)==card['solver_executions'] and all(e['returncode']==0 and not e['timed_out'] and
            e['inputs_unchanged'] and e['produced_assets_actually_loaded'] for e in executions))
    selected={c['check_id']:{'status':c['status'],'observed':c['observed']} for c in final['checks']
        if c['check_id'] in ('loaded_complete_reference_geometry','formal_ball_top_contact','formal_whole_base_stationary',
                            'formal_interlayer_observation_complete','formal_interlayer_occurrence_diagnostics')} if final else {}
    return {'scope':'interactive-agent MSC development closed loop; not unattended model evaluation or scientific MSC approval',
        'engineering_closed_loop_success':engineering_success,'formal_msc_accepted':False,'original_msc_draft_unchanged':True,
        'production':{'status':production['status'],'objects':len(production['assets']),'operations':production['tool_calls'],
            'wall_seconds':production['wall_seconds'],'attempt_count':plan['production_attempts'],
            'cloth':'six new parameterized grids, not copied canonical OBJ files',
            'sphere':'new parameterized solid tetrahedral sphere; no mesh inputs' if all_generated else 'approved tetrahedral connectivity reused; newly scaled rest/world VTK exports, not new tetrahedralization',
            'all_meshes_generated_without_asset_inputs':all_generated,
            'sphere_generation_audit':production['assets']['ball'].get('generation_audit'),
            'input_motion_sequences':motion_sequences},
        'upstream_lineage':upstream,'typed_record_graph':graph,'construction_status':build['status'],
        'skill_mode':card['skill_mode'],'skill_context_calls':card['skill_context_calls'],'repair_attempts':card['repair_attempts'],
        'solver_executions':card['solver_executions'],'solver_seconds':card['solver_seconds'],'agent_provider_seconds':card['agent_seconds'],
        'observation_seconds':card['observation_seconds'],'checking_seconds':card['checking_seconds'],
        'scene_elapsed_seconds':card['elapsed_seconds'],'conversation_tokens':None,'additional_model_api_calls':0,
        'provider':'actual current conversational agent via context-bound mailbox; template serialization is not another LLM inference',
        'independent_human_review':False,'held_out_false_positive_rate':None,'stages':stages,'executions':executions,
        'selected_checks':selected,'quality_diagnostics':final['quality_diagnostics'] if final else [],
        'unexercised_paths':['error-triggered repair (normal candidate needed none)','unattended natural-language proposal service',
                             'formal scientific MSC protocol approval']+([] if all_generated else ['new tetrahedral mesh generation'])}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--output',required=True)
    a=p.parse_args(); result=audit(Path(a.root).resolve()); immutable_json(a.output,result)
    print(json.dumps({k:result[k] for k in ('engineering_closed_loop_success','formal_msc_accepted','solver_executions','solver_seconds','repair_attempts')}))
    return 0 if result['engineering_closed_loop_success'] else 2


if __name__=='__main__': sys.exit(main())
