"""Synthetic source inventories; opt-in genuine kernel read-only delivery."""
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from clothbenchagent.proposal_access import source_inventory, materialize_source_view, verify_source_view, validate_source_policy
from clothbenchagent.proposal_provider import IsolatedProposalCommand
from tests.test_scene_package_pipeline import tmp_path
from tests.test_managed_workflows import provider_fixture, context


def fixture(tmp_path):
    repository = tmp_path/'repo'
    repository.mkdir()
    config = repository/'config.json'
    config.write_text('{"offset":1}')
    policy = {'repository_root': str(repository), 'file_ids': {'config': 'config'}, 'max_file_bytes': 1000, 'max_total_bytes': 2000}
    c = dict(context('source_view'), repository_root=str(repository),
             source_inventory=source_inventory({'config': {'path': str(config), 'category': 'config'}}))
    return config, policy, c


def test_snapshot_binds_owner_version_and_does_not_follow_later_edits(tmp_path):
    config, policy, c = fixture(tmp_path)
    delivered, manifest = materialize_source_view(tmp_path/'view', c, policy)
    assert delivered['source_view']['files']['config']['sha256'] == file_digest(config)
    config.write_text('{"offset":0}')
    assert (tmp_path/'view/config').read_text() == '{"offset":1}'
    verify_source_view(tmp_path/'view', manifest)
    with pytest.raises(ValueError, match='changed after'):
        materialize_source_view(tmp_path/'second', c, policy)


@pytest.mark.parametrize('bad', ['outside', 'symlink', 'category', 'size', 'digest', 'root', 'forged_view', 'authority'])
def test_source_delivery_denies_unauthorized_or_stale_input(tmp_path, bad):
    config, policy, c = fixture(tmp_path)
    forbidden = []
    if bad == 'outside':
        path = tmp_path/'private.json'
        path.write_text('{}')
        c['source_inventory'] = source_inventory({'config': {'path': str(path), 'category': 'config'}})
    elif bad == 'symlink':
        path = config.parent/'alias.json'
        path.symlink_to(config)
        c['source_inventory']['config']['path'] = str(path)
    elif bad == 'category': c['source_inventory']['config']['category'] = 'source'
    elif bad == 'size': c['source_inventory']['config']['bytes'] = 1001
    elif bad == 'digest': c['source_inventory']['config']['sha256'] = 'stale'
    elif bad == 'root': c['repository_root'] = str(tmp_path)
    elif bad == 'forged_view': c['source_view'] = {'forged': True}
    elif bad == 'authority': forbidden = [config.parent]
    with pytest.raises(ValueError):
        materialize_source_view(tmp_path/'view', c, policy, forbidden)


def test_source_view_does_not_expose_other_ids_or_binary_dependencies(tmp_path):
    config, policy, c = fixture(tmp_path)
    c['source_inventory']['not_authorized'] = {'path': '/a/private/file', 'category': 'source', 'sha256': 'x', 'bytes': 0}
    delivered, manifest = materialize_source_view(tmp_path/'view', c, policy)
    assert set(manifest['files']) == {'config'}
    assert not (tmp_path/'view/not_authorized').exists()
    assert source_inventory({'executable': {'category': 'executable', 'path': '/not/exposed'}}) == {}
    (tmp_path/'view/config').write_text('tampered')
    with pytest.raises(ValueError, match='snapshot changed'):
        verify_source_view(tmp_path/'view', manifest)


def test_initial_construction_has_owner_bound_source_inventory(tmp_path):
    from tests.test_scene_construction import build_fixture
    owner = build_fixture(tmp_path)
    c = owner.context(owner.namespace/'call_1')
    assert c['source_inventory'] == {}  # Python executable is not source text.


def test_failed_owner_admission_has_no_invented_model_cost(tmp_path):
    _,old=provider_fixture(tmp_path)
    config,policy,c=fixture(tmp_path)
    spec=load(old)
    spec.update(schema_version='isolated-proposal-command-v4',candidate_access=policy,ledger_root=str(tmp_path/'v4'),
        memory_profile={'profile':'v8-data-limit-v1','address_space_bytes':2*1024**4},
        model_delivery={'profile':'compact-model-context-v1','max_bytes':128*1024})
    command=immutable_json(tmp_path/'v4.json',spec)
    c['huge_text']='x'*140000
    provider=IsolatedProposalCommand(command,tmp_path/'ignored',tmp_path,30)
    with pytest.raises(ValueError,match='no raw fallback'):
        provider.invoke(c,'too_large')
    assert provider.last_receipt['charged']['tokens']==0
    assert not (provider.root/'call_1/process.json').exists()


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='actual namespace isolation opt-in')
def test_v4_mount_contains_only_projection_not_owner_geometry(tmp_path):
    _,old=provider_fixture(tmp_path)
    config,policy,c=fixture(tmp_path)
    spec=load(old)
    ledger=tmp_path/'v4'
    spec.update(schema_version='isolated-proposal-command-v4', candidate_access=policy,ledger_root=str(ledger),
        memory_profile={'profile':'v8-data-limit-v1','address_space_bytes':2*1024**4},
        model_delivery={'profile':'compact-model-context-v1','max_bytes':128*1024})
    command=immutable_json(tmp_path/'v4.json',spec)
    c.update(fixture_action='compact_view',geometry={'vertices':[[i,0,0] for i in range(1000)]},
        owner_context_path=str(ledger/'call_1/owner_context.json'))
    provider=IsolatedProposalCommand(command,tmp_path/'ignored',tmp_path,30)
    result=provider.invoke(c,'compact')
    assert result['owner_context_visible'] is False
    assert result['vertices']['model_view']=='owner_numeric_array_not_delivered'
    assert result['vertices']['shape']==[1000,3]
    assert len(load(ledger/'call_1/owner_context.json')['geometry']['vertices'])==1000


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='actual interrupted subprocess receipt opt-in')
def test_partial_checkpoint_charges_observed_overrun_without_clipping(tmp_path):
    provider,_=provider_fixture(tmp_path)
    with pytest.raises(ValueError,match='required provider usage missing'):
        provider.invoke(context('partial_overrun'),'partial')
    assert provider.last_receipt['usage'] is None
    assert provider.last_receipt['charged']['tokens']==170
    assert provider.last_receipt['allocation']['tokens']==100
    assert 'lower bound' in provider.last_receipt['usage_basis']


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real namespace test requires opt-in')
def test_actual_isolated_provider_reads_new_versions_only_through_readonly_snapshots(tmp_path):
    _, old = provider_fixture(tmp_path)
    config, policy, c = fixture(tmp_path)
    spec = load(old)
    spec.update(schema_version='isolated-proposal-command-v2', candidate_access=policy, ledger_root=str(tmp_path/'v2'))
    command = tmp_path/'v2.json'
    immutable_json(command, spec)
    provider = IsolatedProposalCommand(command, tmp_path/'ignored', tmp_path, 30)
    first = provider.invoke(c, 'one')
    assert first == {'content': '{"offset":1}', 'write_denied': True, 'host_path_denied': True}
    config.write_text('{"offset":0}')
    c['source_inventory'] = source_inventory({'config': {'path': str(config), 'category': 'config'}})
    second = provider.invoke(c, 'two')
    assert second['content'] == '{"offset":0}' and second['write_denied']
    assert (provider.root/'call_1/inputs/config').read_text() == '{"offset":1}'
    assert provider.journal.totals()['calls'] == 2
    assert provider.journal.totals()['tokens'] == 6
    assert provider.last_receipt['context_digest'] != provider.last_receipt['delivered_context_digest']
    assert 'source_view' not in load(provider.root/'call_2/owner_context.json')


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS') != '1', reason='real namespace test requires opt-in')
@pytest.mark.parametrize('mode', ['on', 'off'])
def test_actual_isolated_build_and_repair_get_current_owner_files(tmp_path, mode):
    from tests.test_scene_construction import build_fixture, construction_proposal
    owner = build_fixture(tmp_path, skill_mode=mode)
    _, old = provider_fixture(tmp_path)
    spec = load(old)
    spec.update(schema_version='isolated-proposal-command-v2', ledger_root=str(tmp_path/'v2'),
                candidate_access={'repository_root': str(owner.repository), 'file_ids': {'config': 'config', 'driver': 'source'},
                                  'max_file_bytes': 20000, 'max_total_bytes': 40000})
    command = tmp_path/'v2.json'
    immutable_json(command, spec)
    provider = IsolatedProposalCommand(command, tmp_path/'ignored', tmp_path, 30)
    def recorded_fixture(c):
        if c['task_type'] == 'initial_scene_construction':
            c['fixture_response'] = construction_proposal(owner, c, offset=1)
        else:
            c['fixture_action'] = 'repair_offset_from_view'
        return provider(c)
    result = owner.run(recorded_fixture, run_after_build=True, repair_provider=recorded_fixture)
    assert result['status'] == 'ACCEPTED', result
    assert result['agent_calls'] == 2 and result['repair_attempts'] == 1 and result['solver_executions'] == 4
    assert provider.journal.totals()['calls'] == 2
    assert load(provider.root/'call_1/context.json')['source_view']['files'] == {}
    view = load(provider.root/'call_2/context.json')['source_view']['files']
    assert set(view) == {'config', 'driver'}
    import json
    assert json.loads((provider.root/'call_2/inputs/config').read_text())['offset'] == 1
    assert (provider.root/'call_2/skill').exists() == (mode == 'on')
