"""Prelaunch recovery preserves attempts; it is not a native restart shortcut."""
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.workspace_prelaunch import retained_submission
from clothbenchagent.workspace_preparation import snapshot,publish,restore
from clothbenchagent.workspace_short_run import attempts


def fixture(tmp_path):
    from clothbenchagent.agent_workspace import create
    w=create(tmp_path/'parent','synthetic owner prelaunch failure')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    (folder/'process').mkdir();(folder/'results').mkdir()
    immutable_json(folder/'spec.json',dict(kind='adapter_target',short_run=dict(candidate_number=1)))
    immutable_json(folder/'job_result.json',dict(status='SUPERVISOR_ERROR',error='StopIteration: ',charged_seconds=100))
    return w,folder


def test_unstarted_target_is_carried_without_cost_or_attempt_reset(tmp_path):
    from clothbenchagent.agent_workspace import create
    w,folder=fixture(tmp_path);before=(folder/'job_result.json').read_bytes()
    value=snapshot(w,'synthetic_req');assert len(value['prelaunch_target_attempts'])==1
    source=tmp_path/'preparation';publish(source,value)
    child=create(tmp_path/'child','same task synthetic recovery',sources={'preparation':str(source)})
    restore(child,value);rows=attempts(child)
    assert len(rows)==1 and rows[0]['counts_as_candidate'] and rows[0]['candidate_number']==1
    assert child.jobs()==[] and (folder/'job_result.json').read_bytes()==before
    again=snapshot(child,'synthetic_req')
    assert again['prelaunch_target_attempts']==value['prelaunch_target_attempts']


@pytest.mark.parametrize('name',['process/process_invocation.json','process/stdout.txt','results/state.obj',
    'snapshots/0000.json','transcript/0000_request.json','short_gate/frozen_candidate.json','control_channel.json'])
def test_any_execution_or_freeze_evidence_forbids_preparation_recovery(tmp_path,name):
    w,folder=fixture(tmp_path);p=folder/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('{}')
    with pytest.raises(ValueError,match='execution|launch|freeze'):snapshot(w,'synthetic_req')


def test_later_evidence_or_changed_failure_invalidates_inherited_attempt(tmp_path):
    from clothbenchagent.workspace_preparation import verify_bindings
    w,folder=fixture(tmp_path);value=snapshot(w,'synthetic_req')
    (folder/'process/process_invocation.json').write_text('{}')
    with pytest.raises(ValueError,match='launch'):verify_bindings(value)


def test_explicit_owner_failure_preserves_infrastructure_classification(tmp_path):
    import json
    w,folder=fixture(tmp_path)
    (folder/'job_result.json').write_text(json.dumps(dict(status='OWNER_PRELAUNCH_ERROR',candidate_execution_started=False,failure_scope='infrastructure')))
    row=retained_submission(folder)
    assert not row['counts_as_candidate']


def test_component_revision_changes_only_framework_not_body_or_external_runtime(tmp_path,monkeypatch):
    from clothbenchagent import workspace_components as c
    monkeypatch.setattr(c,'verify',lambda value:None)
    old=dict(schema_version=c.SCHEMA,blender='/installed/blender',garment={'body':'/assets/body.obj'},
        files={str(c.ROOT/'clothbenchagent/example.py'):'old','/assets/body.obj':'body','/installed/blender':'binary'})
    import copy
    new=copy.deepcopy(old);new['files'][str(c.ROOT/'clothbenchagent/example.py')]='new'
    report=c.revision_registration(old,new)
    assert report['external_installation_unchanged'] and not report['old_outputs_regenerated']
    new['files']['/assets/body.obj']='changed'
    with pytest.raises(ValueError,match='external component'):c.revision_registration(old,new)
