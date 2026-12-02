"""All predicate outcomes must survive strict report hashing and persistence."""
import pytest

from clothbenchagent.scene_verifier import checks
from clothbenchagent.contracts.scene_package import digest,immutable_json
from tests.test_scene_package_pipeline import instance_fixture,mapping_fixture,observations_fixture,tmp_path


@pytest.mark.parametrize('bad',[[('tuple',1)],{'bad':{1}},[float('nan')]])
def test_malformed_predicate_diagnostics_become_persistable_errors(monkeypatch,tmp_path,bad):
    instance=instance_fixture();mapping=mapping_fixture(instance)
    monkeypatch.setattr(checks,'evaluate_predicate',lambda *a:('FAIL',bad,[]))
    report=checks.evaluate_checks(instance,observations_fixture(instance,mapping),mapping,'loaded')
    row=next(r for r in report['checks'] if r['check_id']=='objects')
    assert row['status']=='ERROR' and row['observed'] is None
    assert report['summary']['stage_pass'] is False
    assert digest(report)
    immutable_json(tmp_path/'error_report.json',report)


def test_retained_wrong_edge_failure_is_a_hashable_complete_report(tmp_path):
    from pathlib import Path
    from clothbenchagent.contracts.strict_io import load
    root=Path(__file__).resolve().parents[1]/'output/natural_pins_study_20261106_v1/runs/wrong_edge/construction/scene_run'
    if not root.exists():pytest.skip('retained real native failure is local development evidence')
    instance=load(root/'frozen_task_instance.json');mapping=load(root/'mapping_plan.json')
    observed=load(root/'checks/000-loaded/observations.json')
    mapping.update(candidate_digest=observed['candidate_digest'],combo_id=observed['combo_id'])
    assert digest(mapping)==observed['mapping_digest']
    old=load(root/'checks/000-loaded/check_results.json')
    bindings={r['check_id']:r['native_semantic_binding'] for r in old['checks'] if 'native_semantic_binding' in r}
    report=checks.evaluate_checks(instance,observed,mapping,'loaded',semantic_bindings=bindings)
    row=next(r for r in report['checks'] if r['predicate_id']=='boundary.rectangular_fixed' and r['stage']=='loaded')
    assert row['status']=='FAIL' and len(row['observed'][0]['missing'])==6 and len(row['observed'][0]['extra'])==6
    assert report['summary']['mandatory_status_counts']['ERROR']==0
    assert report['summary']['blocking_check_ids']==[row['check_id']]
    assert digest(report)
    immutable_json(tmp_path/'rechecked_report.json',report)
