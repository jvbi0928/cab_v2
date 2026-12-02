import copy
import os
from pathlib import Path

import pytest

from clothbenchagent.contracts.repository_profile import register_repository_profile
from clothbenchagent.evaluation.benchmark_catalog import export_benchmark_catalog
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json
from tests.test_repository_profile import _fixture
from tests.test_scene_package_pipeline import tmp_path, package_fixture, session_fixture, registered


def prepare(tmp_path):
    profile, roots, source = _fixture(tmp_path)
    register_repository_profile(profile,tmp_path/'registry',roots)
    reference = {'registry_root':str(tmp_path/'registry'),'profile_id':profile['profile_id'],
                 'profile_version':profile['profile_version'],'roots':roots}
    return package_fixture(),reference,source


def test_complete_declared_matrix_survives_missing_runs(tmp_path):
    package,reference,_ = prepare(tmp_path)
    second = copy.deepcopy(package); second['package_id'] = 'another_scene_family'
    result = export_benchmark_catalog([package,second],[reference])
    assert result['counts']['scene_families'] == 2
    assert result['counts']['declared_combinations'] == 2
    assert result['counts']['reported_runs'] == 0
    for row in result['combinations']:
        assert row['support_status'] == 'TASK_SUPPORT_NOT_ESTABLISHED'
        assert 'position' in row['declared_missing_observation_kinds']
        assert row['runs'] == []


@pytest.mark.parametrize('which',['package','profile'])
def test_duplicates_do_not_inflate_counts(tmp_path,which):
    package,reference,_ = prepare(tmp_path)
    with pytest.raises(ValueError,match='duplicate'):
        export_benchmark_catalog([package]*(2 if which=='package' else 1),
                                 [reference]*(2 if which=='profile' else 1))


def test_changed_source_cannot_export_old_verified_label(tmp_path):
    package,reference,source = prepare(tmp_path)
    source.write_text('def anchor():\n    return 2\n')
    with pytest.raises(ValueError,match='no longer valid'):
        export_benchmark_catalog([package],[reference])


def test_unprofiled_accepted_run_is_retained_but_never_upgrades_support(tmp_path):
    package,reference,_ = prepare(tmp_path)
    (tmp_path/'task').mkdir()
    owner = session_fixture(tmp_path/'task',skill_mode='off')
    owner.run()
    result = export_benchmark_catalog([package],[reference],[owner.root])
    assert result['counts']['reported_runs']==1
    row = result['unmatched_runs'][0]
    assert row['accepted_by_historical_run_card_not_recertified']
    assert row['costs']['agent_tokens'] is None
    assert result['combinations'][0]['support_status']=='TASK_SUPPORT_NOT_ESTABLISHED'
    assert not result['combinations'][0]['runs']


def test_duplicate_actual_run_is_not_an_additional_experiment(tmp_path):
    package,reference,_ = prepare(tmp_path)
    (tmp_path/'task').mkdir()
    owner = session_fixture(tmp_path/'task',skill_mode='off'); owner.run()
    with pytest.raises(ValueError,match='duplicate run'):
        export_benchmark_catalog([package],[reference],[owner.root,owner.root])


def test_registered_package_wrapper_cannot_hide_a_changed_definition(tmp_path):
    package,reference,_ = prepare(tmp_path)
    record = registered(package)
    result = export_benchmark_catalog([record],[reference])
    assert result['packages'][0]['package_digest'] == record['package_digest']
    record['package']['budgets']['max_solver_seconds'] += 1
    with pytest.raises(ValueError,match='package identity'):
        export_benchmark_catalog([record],[reference])


@pytest.mark.skipif(not os.environ.get('CBA_V019_CATALOG_ROOT'),reason='real native-run catalogue export opt-in')
def test_existing_native_run_export_rechecks_current_profile_and_raw_bytes():
    root = Path(os.environ['CBA_V019_CATALOG_ROOT']).resolve()
    task = root/'scene_run'
    plan = load(task/'execution_plan.json')
    profile = {k:v for k,v in plan['repository_profile'].items()
               if k in ('registry_root','profile_id','profile_version','roots')}
    packages = [load(p) for p in (root/'scene_registry').glob('*/*.json')]
    result = export_benchmark_catalog(packages,[profile],[task])
    row = result['combinations'][0]['runs'][0]
    assert row['current_raw_coverage'], row
    assert row['actual_observation_coverage']['families']['execution_provenance']['backend_proof_status']=='VERIFIED'
    assert result['combinations'][0]['support_status']=='TASK_SUPPORT_NOT_ESTABLISHED'
    assert not result['unmatched_runs']
    immutable_json(root/'benchmark_catalog_20261104.json',result)
