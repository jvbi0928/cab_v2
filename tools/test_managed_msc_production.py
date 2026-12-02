#!/usr/bin/env python3
"""Real seven-asset Blender test; recorded correction, NOT an LLM/solver run."""
import argparse
import copy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.production_workflow import ProductionWorkflow
from clothbenchagent.proposal_provider import IsolatedProposalCommand


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    baseline, root = Path(args.baseline).resolve(), Path(args.output).absolute()
    root.mkdir(parents=True, exist_ok=False)
    names = ['request.json', 'production_proposal.json', 'owner_intent.json', 'production_policy.json']
    inputs = {name: file_digest(baseline/name) for name in names}
    proposal = load(baseline/'production_proposal.json')
    correct = copy.deepcopy(proposal)
    assert proposal['recipe'][0]['operation_id'] == 'make_base'
    assert proposal['recipe'][0]['parameters']['size'] == [1, 1]
    proposal['recipe'][0]['parameters']['size'][0] = 2
    policy = load(baseline/'production_policy.json')
    policy['budgets'].update(max_tool_calls=18, max_wall_seconds=300, max_asset_repairs=1,
                            max_retries=0, max_agent_calls=1, max_agent_tokens=100)
    authority = {'schema_version': 'managed-production-v1', 'request': load(baseline/'request.json'),
        'initial_proposal': proposal, 'intent_audit': load(baseline/'owner_intent.json'),
        'policy': policy, 'asset_registry': {}, 'asset_root': str(baseline),
        'allowed_recipe_fields': ['/recipe/0/parameters/size/0'], 'max_attempt_seconds': 120, 'skill_mode': 'off'}
    immutable_json(root/'test_definition.json', {
        'kind': 'known-fault production plumbing test, not model capability evaluation',
        'baseline': str(baseline), 'source_sha256': inputs, 'fault': 'base width 1 m -> 2 m',
        'correction': 'recorded fixture restores width 1 m', 'native_solver_executions': 0,
        'real_model_api_calls': 0, 'formal_scientific_acceptance': False})
    immutable_json(root/'owner_authority.json', authority)
    fixture = Path(__file__).resolve().parents[1]/'tests/fixtures/proposal_adapter_fixture.py'
    spec = {'schema_version': 'isolated-proposal-command-v1', 'ledger_root': str(root/'provider'),
        'argv': ['/usr/bin/python3', str(fixture)], 'executable_sha256': file_digest('/usr/bin/python3'),
        'runtime_roots': ['/usr', '/bin', '/lib', '/lib64'],
        'read_files': [{'path': str(fixture), 'sha256': file_digest(fixture)}], 'network': 'disabled',
        'environment': {}, 'usage_required': True,
        'limits': {'max_calls': 1, 'max_seconds': 30, 'seconds_per_call': 30, 'max_tokens': 100,
                   'tokens_per_call': 100, 'max_output_bytes': 4*1024**2, 'max_memory_bytes': 1024**3}}
    immutable_json(root/'provider.json', spec)
    provider = IsolatedProposalCommand(root/'provider.json', root/'provider', Path.cwd(), 30)
    owner = ProductionWorkflow(root/'production', authority)
    result = owner.run(provider)
    rows = owner.journal.rows()
    assert [r['status'] for r in rows] == ['INTENT_REJECTED', 'PRODUCED'], rows
    assert load(owner.root/'attempt_2/proposal.json') == correct
    assert ProductionWorkflow(owner.root).run() == result
    assert inputs == {name: file_digest(baseline/name) for name in names}
    production = load(Path(result['production_root'])/'production_result.json')
    assert len(production['assets']) == 7
    report = {'status': result['status'], 'workflow': owner.summary(),
        'test_definition_sha256': file_digest(root/'test_definition.json'),
        'final_proposal_digest': digest(correct), 'unchanged_original_inputs': True,
        'assets': {k: {'path': v['path'], 'sha256': v['sha256'], 'representation': v['representation'],
                       'vertex_count': v['geometry']['vertex_count'], 'tet_count': v['geometry']['tet_count']}
                   for k, v in production['assets'].items()},
        'actual_blender_invocations': sum((owner.root/('attempt_'+str(r['id']))/'production/invocation.json').exists() for r in rows),
        'real_model_api_calls': 0, 'native_solver_executions': 0, 'publication_ready': False,
        'adapter_usage': {'input_tokens': 1, 'output_tokens': 2, 'meaning': 'synthetic fixture values, not model billing'},
        'next_boundary': 'exact package owner registration, frozen task, construction and native simulation remain separate'}
    immutable_json(root/'report.json', report)
    print('PRODUCED: 7 freshly generated assets, 2 actual Blender invocations, 1 isolated recorded correction.')
    print('No model inference and no native solver execution in this test. Report: '+str(root/'report.json'))


if __name__ == '__main__':
    main()
