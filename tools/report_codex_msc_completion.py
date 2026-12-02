"""Audit native MSC completion and trace its input bytes to a real Codex proposal."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.records import RecordStore
from clothbenchagent.scene_production import verified_production_binding
from tools.continue_codex_msc_proposal import relocate_references


def audit(root):
    result = load(root/'result.json')
    lineage = load(root/'lineage.json')
    previous = Path(lineage['previous_run'])
    if file_digest(previous/'result.json') != lineage['previous_result_sha256']:
        raise ValueError('historical failed result was changed')
    original = load(previous/'construction_ledger/call_1/output/proposal.json')
    if file_digest(previous/'construction_ledger/call_1/output/proposal.json') != lineage['source_proposal_sha256']:
        raise ValueError('original model proposal changed')
    construction = root/'construction'
    record = load(construction/'construction_record.json')
    old_context = load(previous/'construction_ledger/call_1/context.json')
    new_context = load(construction/'contexts/1.json')
    relocated, changes = relocate_references(original, old_context['candidate_relative'],
        new_context['candidate_relative'], new_context['construction_policy']['files'])
    if relocated != load(construction/'responses/1.json') or changes != load(root/'relocation.json')['changes']:
        raise ValueError('candidate differs from original proposal beyond recorded source-reference relocation')
    scene = construction/'scene_run'
    card = load(scene/'run_card.json')
    instance = load(scene/'frozen_task_instance.json')
    if instance != load(previous/'instance.json'):
        raise ValueError('task requirements, assets, or checks were changed')
    plan = load(scene/'execution_plan.json')
    upstream = verified_production_binding(plan['production_binding'], instance)
    graph = RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    expected_assets = {asset['sha256'] for asset in instance['assets']}
    files = record['candidate']['input_files']
    current_bytes_match = {key: Path(files[key]['path']).read_bytes() == content.encode('utf-8')
                           for key, content in original['files'].items()}
    executions = []
    for path in sorted((scene/'execution_records').glob('*.json')):
        execution = load(path)
        output = Path(execution['output_dir'])
        actual_files = {p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file()}
        if actual_files != set(execution['artifacts']):
            raise ValueError('execution artifact inventory changed')
        for relative, metadata in execution['artifacts'].items():
            artifact = output/relative
            if artifact.is_symlink() or file_digest(artifact) != metadata['sha256'] or artifact.stat().st_size != metadata['bytes']:
                raise ValueError('native output artifact changed: '+str(artifact))
        loaded = load(output/'loaded_components.json')
        child = load(output/'child_result.json')
        clocks = []
        with (output/'observations/observations.jsonl').open() as stream:
            for line in stream:
                observation = json.loads(line)
                if observation['run_id'] != execution['run_id']:
                    raise ValueError('observation was transplanted from another run')
                clocks.append(observation['time'])
        shell_frames = {int(p.stem[5:]) for p in (output/'native').glob('shell*.obj')}
        volume_frames = {int(p.stem[3:]) for p in (output/'native').glob('vol*.obj')}
        executions.append({'stage': execution['stage'], 'run_id': execution['run_id'],
            'returncode': execution['returncode'], 'timed_out': execution['timed_out'],
            'inputs_unchanged': execution['inputs_unchanged'], 'wall_seconds': execution['wall_seconds'],
            'all_seven_assets_loaded': len(loaded) == 7 and {o['sha256'] for o in loaded} == expected_assets,
            'child': child, 'geometry_frames': sorted(shell_frames & volume_frames),
            'observation_times': clocks, 'record_sha256': file_digest(path), 'record_path': str(path)})
    reports = [load(p) for p in (scene/'checks').glob('*/check_results.json')]
    finals = [r for r in reports if r['summary']['stage'] == 'formal']
    final = finals[-1] if finals else None
    formal_executions = [e for e in executions if e['stage'] == 'formal']
    completed = bool(formal_executions and formal_executions[-1]['child']['completed_steps'] == 60 and
                     formal_executions[-1]['geometry_frames'] == list(range(61)) and
                     len(formal_executions[-1]['observation_times']) == 61 and
                     abs(formal_executions[-1]['observation_times'][-1] - 1.2) < 1e-9)
    success = bool(result['status'] == card['status'] == 'ACCEPTED' and completed and final and
                   final['summary']['final_accepted'] and len(executions) == card['solver_executions'] and
                   all(e['returncode'] == 0 and not e['timed_out'] and e['inputs_unchanged'] and
                       e['all_seven_assets_loaded'] for e in executions))
    return {'scope': 'known MSC development case; authorized continuation of actual Codex proposal',
        'engineering_full_flow_success': success, 'new_native_formal_completed': completed,
        'status': result['status'], 'checks_and_physical_requirements_unchanged': True,
        'model_generated_file_bytes_unchanged': current_bytes_match,
        'source_reference_relocations': changes, 'new_model_calls': result['proposal_budget']['totals']['calls'],
        'proposal_imports_not_new_model_calls': 1,
        'source_model': 'gpt-5.6-sol', 'source_model_tokens': lineage['source_model_usage']['input_tokens'] + lineage['source_model_usage']['output_tokens'],
        'upstream_generated_asset_binding': upstream, 'typed_record_graph': graph,
        'solver_executions': card['solver_executions'], 'repair_attempts': card['repair_attempts'],
        'solver_seconds': card['solver_seconds'], 'scene_elapsed_seconds': card['elapsed_seconds'],
        'stages': [report['summary'] for report in reports], 'executions': executions,
        'selected_checks': {c['check_id']: {'status': c['status'], 'observed': c['observed']} for c in final['checks']
                            if c['check_id'] in ('formal_ball_top_contact', 'formal_whole_base_stationary',
                                                'formal_interlayer_observation_complete', 'formal_position_window_complete')} if final else {},
        'boundaries': ['seven generated assets and configured solver reused',
                       'authorization and framework bookkeeping fix between generation and execution',
                       'not a fresh uninterrupted autonomous trial', 'no blind fault repair or Skill causal comparison',
                       'development protocol success is not general physical correctness certification'],
        'prior_failure_preserved': True, 'lineage': lineage}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    report = audit(Path(args.root).resolve())
    immutable_json(args.output, report)
    print(json.dumps({key: report[key] for key in ('engineering_full_flow_success', 'status', 'solver_executions', 'repair_attempts')}, ensure_ascii=False))
    sys.exit(0 if report['engineering_full_flow_success'] else 1)
