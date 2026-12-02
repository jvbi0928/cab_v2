import copy

from clothbenchagent.evaluation.native_coverage import observation_coverage
from tests.test_scene_package_pipeline import tmp_path, session_fixture


def test_real_fixture_process_coverage_not_all_categories(tmp_path):
    owner = session_fixture(tmp_path,skill_mode='off')
    result = owner.run()
    assert result['status']=='ACCEPTED'
    coverage = observation_coverage(owner.instance,owner.reports[-1],owner.executions,owner.candidate_digest)
    assert coverage['families']['objects_and_mesh']['status']=='VERIFIED'
    assert coverage['families']['constraints']['status']=='NOT_REQUESTED'
    assert coverage['families']['effective_parameters']['status']=='NOT_REQUESTED'
    assert coverage['families']['execution_provenance']['backend_proof_status']=='UNAVAILABLE'


def test_failed_measurement_counts_as_observed_not_sensor_gap(tmp_path):
    owner = session_fixture(tmp_path, offset=1,skill_mode='off')
    owner.run()
    coverage = observation_coverage(owner.instance,owner.reports[-1],owner.executions,owner.candidate_digest)
    assert coverage['families']['objects_and_mesh']['status']=='VERIFIED'
    assert any(c['verdict']=='FAIL' for c in coverage['families']['objects_and_mesh']['checks'])
    assert coverage['families']['time_and_motion']['status']=='UNAVAILABLE'


def test_stale_candidate_never_reuses_coverage(tmp_path):
    owner = session_fixture(tmp_path,skill_mode='off')
    owner.run()
    coverage = observation_coverage(owner.instance,owner.reports[-1],owner.executions,'another-candidate')
    assert not coverage['report_identity_valid']
    assert coverage['families']['objects_and_mesh']['status']=='UNAVAILABLE'


def test_raw_hash_tamper_revokes_coverage(tmp_path):
    owner = session_fixture(tmp_path,skill_mode='off')
    owner.run()
    execution = owner.executions[0]
    from pathlib import Path
    (Path(execution['output_dir'])/'raw.json').write_text('{}')
    coverage = observation_coverage(owner.instance,owner.reports[-1],owner.executions,owner.candidate_digest)
    assert coverage['families']['objects_and_mesh']['status']=='UNAVAILABLE'
