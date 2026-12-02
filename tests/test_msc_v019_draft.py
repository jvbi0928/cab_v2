import pytest

from clothbenchagent.contracts.scene_package import digest,instantiate_task
from tools.prepare_msc_v019_draft import build_draft, SOURCE
from tests.test_scene_package_pipeline import registered


def test_new_draft_has_real_check_outlets_but_no_invented_approval():
    package,review = build_draft()
    assert package['package_version']=='0.4.0' and package['definition_status']=='draft'
    assert not review['approval_generated'] and not review['definition_validation']['execution_ready']
    assert review['solver_executions']==review['asset_generation_calls']==0
    assert len(review['prior_gaps'])==5
    checks = {c['check_id']:c for c in package['checks']}
    assert len(checks)==52
    for rid in review['prior_gaps']:
        assert any(cid in review['added_check_ids'] for cid in review['requirement_check_coverage'][rid])
    assert checks['formal_integrator_dt']['parameters']['minimum']==.02
    assert checks['formal_integrator_dt']['evidence_requirements']==['effective_parameter']
    assert package['parameters']['formal_end_seconds']['default']==2.8
    assert all(package['parameters'][key]['confirmation_needed'] for key in review['candidate_choices'])
    assert all(i['category'] in ('author_confirmation','predicate_gap','asset_gap')
               for i in review['definition_validation']['issues']), review['definition_validation']


def test_geometry_is_math_not_generated_mesh_or_historical_snapshot():
    package,review = build_draft()
    refs = next(c for c in package['checks'] if c['check_id']=='loaded_complete_reference_geometry')['parameters']['references']
    assert len(refs)==7 and len(refs[-1]['vertices'])==1331 and len(refs[-1]['tets'])==6000
    assert len(refs[0]['vertices'])==441
    assert all(len(r['vertices'])==841 for r in refs[1:6])
    assert max(abs(v[0]) for v in refs[1]['vertices'])>.5  # rotated corners are legitimately outside
    assert abs(min(v[1] for v in refs[-1]['vertices'])-1.6)<1e-12
    assert package['assets']==[] and package['asset_gaps']
    assert review['geometry']['reference_geometry_digest']==digest(refs)


def test_setting_confirmed_alone_cannot_execute_unresolved_new_protocol():
    package,_ = build_draft()
    package['definition_status']='confirmed'
    # Legacy registration permits confirmed definitions with explicit runtime
    # gaps. Registration is not an execution permit: instantiate must reject.
    with pytest.raises(ValueError,match='not executable'):
        instantiate_task(registered(package))


def test_draft_builder_is_deterministic_and_does_not_mutate_prior_version():
    first,review = build_draft(); second,repeated = build_draft()
    assert digest(first)==digest(second) and digest(review)==digest(repeated)
    assert first['sources'][SOURCE]['prior_package_sha256']
