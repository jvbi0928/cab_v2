"""One real C-IPC load, injected parent interruption, no second native launch."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_verifier.session import SceneSession
import clothbenchagent.scene_verifier.session as session_module
from tools.test_msc_native_faults import prepare


class InjectedInterruption(BaseException):
    pass


def run(root, baseline):
    root.mkdir(parents=True, exist_ok=False)
    prepare(root/'preparation_only', baseline)
    template = root/'preparation_only/ball_offset'
    config = immutable_json(root/'candidate/config.json', load(root/'preparation_only/correct_config.reference.json'))
    inputs, plan = load(template/'input_inventory.json'), load(template/'plan.json')
    inputs['config']['path'] = str(config)
    for stage in plan['stages'].values():
        stage['argv'][stage['argv'].index('--config')+1] = str(config)
        stage['cwd'] = str(config.parent)
    plan['execution_budget'] = {'schema_version': 'execution-budget-v1', 'root': str(root/'total_budget'),
        'task_id': 'msc-real-loaded-recovery', 'limits': {'production_runs': 0, 'solver_runs': 1,
            'proposal_calls': 0, 'tool_calls': 0, 'tokens': 0, 'active_seconds': 120}}
    immutable_json(root/'protocol.json', {'scope': 'actual loaded-only parent-crash recovery, not dynamics or model evaluation',
        'baseline': str(baseline), 'expected_native_launches': 1, 'checks_and_thresholds_changed': False,
        'planned_interruption': 'after native process receipt, before total budget and session settlement',
        'extra_model_api_calls': 0})
    owner = SceneSession(root/'session', load(template/'instance.json'), inputs, load(template/'mapping.json'),
                         load(template/'capabilities.json'), plan, ROOT, skill_mode='off')
    original, launches = session_module._run_process, []
    def interrupted(*args):
        result = original(*args)
        launches.append(result)
        raise InjectedInterruption()
    session_module._run_process = interrupted
    try:
        try:
            owner.evaluate_stage('loaded')
        except InjectedInterruption:
            pass
    finally:
        session_module._run_process = original
    if len(launches) != 1 or launches[0]['returncode'] != 0:
        raise ValueError('real native load did not complete before injected interruption')
    pending = ExecutionBudget(plan['execution_budget']).journal.rows()
    if len(pending) != 1 or pending[0]['status'] != 'RESERVED':
        raise ValueError('interrupted total budget did not preserve reservation')
    restored = SceneSession.resume(owner.root, reconcile_executions=True)
    report = restored.evaluate_stage('loaded')  # must use recovered evidence/permit
    if not report['summary']['stage_pass'] or restored.solver_executions != 1:
        raise ValueError('recovery failed or repeated native execution')
    execution = restored.executions[0]
    child = load(Path(execution['output_dir'])/'child_result.json')
    if child['actual_time'] != 0 or child['completed_steps'] != 0:
        raise ValueError('loaded-only scope unexpectedly advanced dynamics')
    restored.finish('UNAVAILABLE', 'loaded recovery only; dynamic stages intentionally not executed', 'loaded')
    total = ExecutionBudget(plan['execution_budget']).summary()
    immutable_json(root/'report.json', {'status': 'PASS', 'scope': 'one real native load and receipt recovery only',
        'native_launches': 1, 'dynamic_steps': 0, 'actual_time': 0, 'extra_model_api_calls': 0,
        'loaded_summary': report['summary'], 'report_digest': digest(report), 'total_budget': total,
        'protocol_sha256': file_digest(root/'protocol.json'), 'execution': execution,
        'local_solver_seconds': restored.solver_seconds, 'total_time_basis': 'unknown parent time retains full reservation'})
    print('PASS: actual native load recovered; native launches=1, dynamic steps=0, model calls=0')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--baseline', required=True)
    args = parser.parse_args()
    run(Path(args.root).absolute(), Path(args.baseline).resolve())
