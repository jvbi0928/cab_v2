#!/usr/bin/env python3
"""Audit retained managed-production evidence without invoking a solver/model."""
import argparse
import hashlib
from pathlib import Path
import sys
import tarfile
import xml.etree.ElementTree as ET

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY))
from clothbenchagent.contracts.strict_io import load, confined
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.production_workflow import ProductionWorkflow
from clothbenchagent.proposal_provider import IsolatedProposalCommand


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(root):
    root = Path(root).absolute()
    definition, report = load(root/'test_definition.json'), load(root/'report.json')
    require(file_digest(root/'test_definition.json') == report['test_definition_sha256'], 'test definition changed')
    require(report['real_model_api_calls'] == report['native_solver_executions'] == 0, 'mislabelled test')
    require(report['publication_ready'] is False, 'test cannot self-publish')
    original = Path(definition['baseline'])
    for name, expected in definition['source_sha256'].items():
        require(file_digest(confined(original, name)) == expected, 'original input changed: '+name)
    owner = ProductionWorkflow(root/'production')
    result = owner.run()  # Completed lineage: hash verification only, no execution.
    require(result['status'] == 'PRODUCED', 'no verified completed production')
    rows = owner.journal.rows()
    require([r['status'] for r in rows] == ['INTENT_REJECTED', 'PRODUCED'], 'missing failed/corrected attempts')
    for row in rows:
        owner._receipt(row)
    require(owner.journal.totals()['tool_calls'] == 18, 'wrong operation accounting')
    require(owner.journal.totals()['asset_repairs'] == 1, 'wrong repair accounting')
    require(owner.authority['policy']['allowed_asset_ids'] == [] and owner.authority['asset_registry'] == {}, 'reused assets')
    proposal = load(owner.root/'attempt_2/proposal.json')
    require(digest(proposal) == report['final_proposal_digest'], 'final proposal changed')
    require(all('asset_ref' not in op['parameters'] for op in proposal['recipe']), 'mesh input unexpectedly reused')
    production = load(Path(result['production_root'])/'production_result.json')
    require(len(report['assets']) == len(production['assets']) == 7, 'seven assets required')
    for name, asset in report['assets'].items():
        actual = production['assets'][name]
        require(asset['sha256'] == actual['sha256'] and asset['vertex_count'] == actual['geometry']['vertex_count'], 'asset report mismatch')
    provider = IsolatedProposalCommand(root/'provider.json', root/'provider', REPOSITORY, 30)
    calls = provider.journal.rows()
    require(len(calls) == 1 and calls[0]['status'] == 'COMPLETE', 'wrong isolated adapter count')
    require(digest(load(provider.root/'call_1/context.json')) == calls[0]['receipt']['context_digest'], 'adapter context changed')
    require(digest(load(provider.root/'call_1/response.json')) == calls[0]['receipt']['response_digest'], 'adapter response changed')
    require(calls[0]['receipt']['returncode'] == 0, 'adapter did not exit successfully')
    require(owner.agent_journal.totals()['calls'] == 1, 'wrong production adapter count')
    require(provider.spec['network'] == 'disabled', 'test adapter must remain offline')
    usage = calls[0]['receipt']['usage']
    require(usage['source'] == 'synthetic adapter fixture, not billed tokens', 'synthetic usage label missing')
    xml = ET.parse(str(root/'final_tests.xml')).getroot()
    cases = list(xml.iter('testcase'))
    bad = [case.get('name') for case in cases if any(child.tag in ('error', 'failure', 'skipped') for child in case)]
    require(bool(cases) and not bad, 'full regression missing, failed or skipped: '+str(bad))
    source_archive = root/'implementation_sources.tar.gz'
    source_digests = {}
    with tarfile.open(str(source_archive), 'r:gz') as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            with archive.extractfile(member) as stream:
                actual = hashlib.sha256(stream.read()).hexdigest()
            require(file_digest(confined(REPOSITORY, member.name)) == actual, 'archived source differs: '+member.name)
            source_digests[member.name] = actual
    return {'status': 'PASS', 'meaning': 'evidence and accounting audit; no new model or solver execution',
        'regression': {'passed': len(cases), 'failed': 0, 'skipped': 0, 'junit_sha256': file_digest(root/'final_tests.xml')},
        'production': {'attempts': 2, 'statuses': [r['status'] for r in rows], 'assets': 7,
                       'tool_calls': 18, 'asset_repairs': 1, 'artifact_hashes_rechecked': True},
        'isolated_adapter': {'calls': 1, 'real_model_calls': 0, 'network': 'disabled', 'usage_is_synthetic': True},
        'native_solver_executions': 0, 'original_inputs_unchanged': True,
        'implementation_sources': {'archive_sha256': file_digest(source_archive), 'files': source_digests},
        'formal_scientific_acceptance': False, 'skill_effectiveness_evaluation': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    value = audit(args.root)
    immutable_json(args.output, value)
    print('PASS: {} regression tests; seven actual assets; no model/solver claims. {}'.format(value['regression']['passed'], args.output))
