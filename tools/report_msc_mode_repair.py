"""Audit an independent mode-routing re-test without rewriting prior failure."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load, loads
from tools.report_msc_native_faults import audit_case


def inventory(folder):
    result = {}
    for path in sorted(folder.rglob('*')):
        if path.is_symlink():
            raise ValueError('historical evidence must not contain symlinks')
        if path.is_file():
            result[path.relative_to(folder).as_posix()] = file_digest(path)
    return result


def preserve(root, previous):
    old = audit_case(previous)
    if old['status'] != 'FAIL' or old['repair_attempts'] or old['agent_calls']:
        raise ValueError('expected the retained unrepaired mode-routing failure')
    immutable_json(root/'previous_failure_reference.json', {
        'root': str(previous.resolve()), 'files': inventory(previous),
        'scope': 'historical output preserved; not reclassified under the new checker'})


def audit(root):
    reference = load(root/'previous_failure_reference.json')
    previous = Path(reference['root'])
    if inventory(previous) != reference['files']:
        raise ValueError('historical failure was modified')
    folder = root/'wrong_support'
    old, new = audit_case(previous), audit_case(folder)
    if old['status'] != 'FAIL' or old['repair_attempts'] or old['agent_calls']:
        raise ValueError('historical failure accounting changed')
    if (new['status'] != 'ACCEPTED' or new['repair_attempts'] != 1 or new['solver_executions'] != 4
            or new['agent_calls'] != 1 or not new['restored_to_predeclared_config']
            or new['changed_config_fields'] != ['/fixed_object_ids/0']):
        raise ValueError('mode re-test did not complete the expected single-field repair')
    for name in ('instance.json', 'initial_config.json'):
        if digest(load(previous/name)) != digest(load(folder/name)):
            raise ValueError('task or planted input changed between tests: '+name)
    before = load(previous/'session/checks/000-loaded/check_results.json')
    after = load(folder/'session/checks/000-loaded/check_results.json')
    if before['summary'] != after['summary']:
        raise ValueError('initial failure semantics were weakened')
    if old['initial_native_fixed_vertex_counts'] != new['initial_native_fixed_vertex_counts']:
        raise ValueError('not the same actual native constraint fault')
    old_card = load(previous/'session/run_card.json')
    new_card = load(folder/'session/run_card.json')
    if old_card['scene_mapping_skill'] != new_card['scene_mapping_skill']:
        raise ValueError('Skill changed during the diagnostic-routing comparison')
    if old_card['checker_code_digest'] == new_card['checker_code_digest']:
        raise ValueError('new diagnostic implementation lacks distinct source identity')
    feedback = load(folder/'session/checks/000-loaded/diagnostic_feedback.json')
    issue = next(i for i in feedback['issues'] if i['check_id'] == 'loaded_objects_and_modes')
    if (issue['status'] != 'FAIL' or issue['family'] != 'objects' or issue['root_cause'] != 'not_established'
            or issue.get('diagnostic_scope') != 'runtime_mode_only' or issue.get('investigation_family') != 'motion'):
        raise ValueError('diagnostic route was not explicit or overwrote the original verdict')
    context = load(folder/'session/agent_contexts/call_1.json')
    if context['feedback']['check_report_digest'] != digest(after):
        raise ValueError('Agent was not supplied the actual initial failure')
    selection = next(s for s in context['procedures'] if s['check_id'] == issue['check_id'])
    if selection['selected_skill_ids'] != ['mapping.motion_binding@1.1']:
        raise ValueError('unexpected route or procedure')
    formal = next(e for e in new['executions'] if e['stage'] == 'formal')
    output = Path(formal['native_directory']).parent
    with (output/'observations/observations.jsonl').open() as stream:
        first = loads(next(stream))
    fixed = {o['subjects'][0]: len(o['value']['vertex_ids']) for o in first['observations']
             if o['kind'] == 'constraint' and o['value'].get('complete') is True}
    if set(fixed) != set(new['initial_native_fixed_vertex_counts']) or fixed.get('shell:0') != 441 or any(
            count for oid, count in fixed.items() if oid != 'shell:0'):
        raise ValueError('whole-base-only native constraints were not restored')
    baseline = Path(load(root/'baseline_reference.json')['root'])
    original = next(e for e in load(baseline/'final_report.json')['executions'] if e['stage'] == 'formal')
    names = ['shell'+str(i)+'.obj' for i in range(61)]+['vol'+str(i)+'.obj' for i in range(61)]+['all_nodes_final.vtk']
    matched = sum(file_digest(output/'native'/name) == file_digest(Path(original['native_directory'])/name) for name in names)
    return {'scope': 'interactive unblinded development re-test, not autonomous or cross-repository evaluation',
        'previous_failure': {'root': str(previous), 'status': old['status'], 'repair_attempts': old['repair_attempts'],
                             'agent_calls': old['agent_calls'], 'preserved_files': len(reference['files'])},
        'result': new, 'frozen_task_and_initial_fault_unchanged': True, 'initial_check_summary_unchanged': True,
        'skill_unchanged': True, 'checker_code_changed': True, 'mode_mismatches': issue['mode_mismatches'],
        'selected_skill_ids': selection['selected_skill_ids'], 'final_native_fixed_vertex_counts': fixed,
        'independent_geometry_comparison': {'compared_files': len(names), 'identical_files': matched,
            'claim': 'only compares these two independently executed stored runs'},
        'additional_model_api_calls': 0, 'conversation_tokens': None, 'formal_scientific_acceptance': False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True)
    p.add_argument('--preserve-previous')
    p.add_argument('--output')
    args = p.parse_args()
    root = Path(args.root).resolve()
    if args.preserve_previous:
        preserve(root, Path(args.preserve_previous).resolve())
    else:
        if not args.output:
            p.error('--output required for final audit')
        result = audit(root)
        immutable_json(args.output, result)
        print({k: result['result'][k] for k in ('status', 'repair_attempts', 'solver_executions', 'agent_calls')})


if __name__ == '__main__':
    main()
