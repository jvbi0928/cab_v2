"""New actual C-IPC loaded-state tests; no dynamics, repair or model claim."""
import argparse
import copy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.test_msc_native_faults import prepare
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest, immutable_json, file_digest
from clothbenchagent.scene_verifier.session import SceneSession


def run(root, baseline):
    root.mkdir(parents=True, exist_ok=False)
    prepare(root/'preparation_only', baseline)
    template = root/'preparation_only/ball_offset'
    good = load(root/'preparation_only/correct_config.reference.json')
    instance = load(template/'instance.json')
    definitions = {
        'nominal': {'pass': True, 'fail_check': None},
        'center_within_tolerance': {'pass': True, 'fail_check': None},
        'center_outside_tolerance': {'pass': False, 'fail_check': 'loaded_stack_center_alignment'},
        'wrong_gravity': {'pass': False, 'fail_check': 'loaded_gravity_y_min'},
        'wrong_friction': {'pass': False, 'fail_check': 'loaded_uniform_friction_mu'},
        'extra_fixed_ball': {'pass': False, 'fail_check': 'loaded_objects_and_modes'},
    }
    immutable_json(root/'protocol.json', {'scope': 'unblinded loaded-only MSC engineering test',
        'instance_digest': instance['instance_digest'], 'definitions': definitions,
        'baseline': str(baseline), 'old_checks_or_thresholds_changed': False,
        'real_model_calls': 0, 'dynamic_simulations': 0, 'expected_native_loads': 6})
    cases = {}
    for name, expected in definitions.items():
        folder = root/name
        config = copy.deepcopy(good)
        if name == 'center_within_tolerance': config['translations']['volume:0'][0] = 5e-7
        if name == 'center_outside_tolerance': config['translations']['volume:0'][0] = 2e-6
        if name == 'wrong_gravity': config['base']['gravity'] = [0, 9.81, 0]
        if name == 'wrong_friction': config['base']['mu'] = .2
        if name == 'extra_fixed_ball': config['fixed_object_ids'].append('volume:0')
        immutable_json(folder/'candidate/config.json', config)
        inputs, plan = load(template/'input_inventory.json'), load(template/'plan.json')
        inputs['config']['path'] = str(folder/'candidate/config.json')
        for stage in plan['stages'].values():
            stage['argv'][stage['argv'].index('--config')+1] = inputs['config']['path']
            stage['cwd'] = str(folder/'candidate')
        owner = SceneSession(folder/'session', instance, inputs, load(template/'mapping.json'),
                             load(template/'capabilities.json'), plan, ROOT, skill_mode='off')
        report = owner.evaluate_stage('loaded')
        by_id = {row['check_id']: row for row in report['checks']}
        correct = report['summary']['stage_pass'] == expected['pass']
        if expected['fail_check']:
            correct = correct and by_id[expected['fail_check']]['status'] == 'FAIL'
        execution = owner.executions[0]
        child = load(Path(execution['output_dir'])/'child_result.json')
        correct = correct and execution['returncode'] == 0 and child['completed_steps'] == 0 and child['actual_time'] == 0
        owner.finish('UNAVAILABLE', 'loaded-only experiment; dynamic stages intentionally not executed', 'loaded')
        row = {'expected': expected, 'expectation_met': correct, 'loaded_summary': report['summary'],
               'failed_checks': [v['check_id'] for v in report['checks'] if v['status'] == 'FAIL'],
               'native_loads': owner.solver_executions, 'actual_steps': child['completed_steps'], 'actual_time': child['actual_time'],
               'solver_seconds': owner.solver_seconds, 'model_calls': owner.agent_calls, 'repair_attempts': owner.attempts,
               'instance_digest': instance['instance_digest'], 'report_digest': digest(report),
               'raw_execution_record': str(next((owner.root/'execution_records').glob('*.json')))}
        immutable_json(folder/'result.json', row)
        cases[name] = row
        print(name+': '+('expected outcome observed' if correct else 'UNEXPECTED OUTCOME'), flush=True)
    summary = {'status': 'PASS' if all(v['expectation_met'] for v in cases.values()) else 'FAIL',
               'scope': 'six actual native loads only; no claim of dynamic acceptance or model capability',
               'protocol_sha256': file_digest(root/'protocol.json'), 'cases': cases}
    immutable_json(root/'report.json', summary)
    return 0 if summary['status'] == 'PASS' else 2


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--baseline', required=True)
    args = parser.parse_args()
    sys.exit(run(Path(args.root).absolute(), Path(args.baseline).resolve()))
