"""Changed-task admission/accounting contracts, not physics evidence."""
import copy
import json
from types import SimpleNamespace

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_revision import parent
from clothbenchagent import repository_task_reuse as reuse
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load


def scoped(tmp_path,monkeypatch):
    from clothbenchagent import repository_target_review,adapter_reference_validation
    from tools import deliver_natural_scene
    parent_dir=tmp_path/'old';parent_dir.mkdir();w=parent(parent_dir)
    base=dict(registry='test registry',profile_id='test',version='1.0.0',roots={},
        activity_id='a'*64,workspace='original integration, not budget parent',job='job_0001')
    manifest=dict(environment_identity='e'*64,files={'adapter.py':'f'*64})
    bundle=digest(manifest)
    probe=dict(manifest=manifest,environment=dict(identity='e'*64))
    profile=dict(adapter_qualification=dict(capability_states={'shell':'TRIAL_ADMITTED'}))
    monkeypatch.setattr(reuse,'_base',lambda value:(reuse.selection(value),profile,probe))
    def archived(root,job):
        assert str(root)==base['workspace'] and job==base['job'], 'Do not read a target job as the integration probe'
        return probe
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',archived)
    w.authority['adapter_target']=dict(selection=base,bundle_digest=bundle,environment_identity='e'*64,
        coverage=dict(capabilities=['shell']),original_request='Prior task')
    (w.owner/'authority.json').write_text(json.dumps(w.authority))
    reviewed=tmp_path/'review';reviewed.mkdir();(reviewed/'delivery').mkdir()
    result=dict(status='RETAINED_TARGET_CHECKED',diagnostic_status='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',
        original_root=str(parent_dir),job='job_0001',bundle_digest=bundle)
    immutable_json(reviewed/'result.json',result)
    immutable_json(reviewed/'delivery/manifest.json',{'synthetic':True})
    monkeypatch.setattr(repository_target_review,'verify',lambda path:load(path/'result.json'))
    monkeypatch.setattr(deliver_natural_scene,'verify_playback',lambda path:dict(source=dict(run_id='job_0001',
        bindings={str(reviewed/'result.json'):file_digest(reviewed/'result.json')})))
    selected=reuse.publish(base,reviewed,'A different public NL task',tmp_path/'scope')
    return w,selected,reviewed


def test_scope_reuses_adapter_but_not_original_integration_budget_parent(tmp_path,monkeypatch):
    w,s,_=scoped(tmp_path,monkeypatch)
    result=reuse.verify(s,'A different public NL task',['shell'])
    assert result['parent_workspace']==str(w.root) and s['workspace']!=str(w.root)
    assert result['scene_accepted'] is False and result['adapter_registered'] is False
    with pytest.raises(ValueError,match='scope differs'):reuse.verify(s,'Unapproved NL',['shell'])
    with pytest.raises(ValueError,match='outside prior checked'):reuse.verify(s,'A different public NL task',['volume'])
    with pytest.raises(ValueError,match='different original'):reuse.publish(reuse.selection(s),tmp_path/'review','Prior task',tmp_path/'same')


def test_explicit_fresh_repetition_is_not_changed_task_evidence_or_cost_reset(tmp_path,monkeypatch):
    from clothbenchagent.repository_target_handoff import reserve
    from tests.test_metered_validation import authorization
    w,s,r=scoped(tmp_path,monkeypatch)
    repeated=reuse.publish(reuse.selection(s),r,'Prior task',tmp_path/'repeat',repeat_validation=True)
    verified=reuse.verify(repeated,'Prior task',['shell'])
    assert verified['validation_kind']=='repeated_task'
    assert verified['parent_workspace']==str(w.root)
    h=reserve(repeated,tmp_path/'repeat_trial',dict(additional_tokens=0,additional_tool_calls=0,
        reason='Explicit owner validation repetition'),budget_parent=w.root,authorization=authorization())
    assert h['changed_task'] is False and h['validation_kind']=='repeated_task'
    assert h['inherited_accounting']['usage']['total_tokens']==320
    with pytest.raises(ValueError,match='same NL'):
        reuse.publish(reuse.selection(s),r,'Different task',tmp_path/'not_same',repeat_validation=True)


@pytest.mark.parametrize('fault',['scope','parent','review','delivery'])
def test_scope_rechecks_retained_dependencies(tmp_path,monkeypatch,fault):
    w,s,r=scoped(tmp_path,monkeypatch)
    path={'scope':tmp_path/'scope/scope.json','parent':w.owner/'authority.json',
        'review':r/'result.json','delivery':r/'delivery/manifest.json'}[fault]
    row=load(path);row['tampered']=True;path.write_text(json.dumps(row))
    with pytest.raises(ValueError):reuse.verify(s,'A different public NL task',['shell'])


def test_changed_task_claim_has_inherited_costs_and_unique_successor(tmp_path,monkeypatch):
    from clothbenchagent.repository_target_handoff import reserve
    from clothbenchagent.workspace_revision import accounting
    from tests.test_metered_validation import authorization
    w,s,_=scoped(tmp_path,monkeypatch);cost=accounting(w.root)
    extension=dict(additional_tokens=0,additional_tool_calls=0,reason='Explicit same accounting lineage')
    a=authorization()
    h=reserve(s,tmp_path/'new',extension,budget_parent=w.root,authorization=a)
    assert h['inherited_accounting']==cost and h['cumulative_token_ceiling'] is None
    assert h['parser_token_mode']=='observe_only' and h['changed_task']
    assert h['adapter_provenance_workspace']==s['workspace']
    assert not (tmp_path/'new/preparation_sources').exists()
    assert load(w.owner/'revision_successor.json')['child']==str(tmp_path/'new/workspace')
    with pytest.raises(ValueError,match='already handed off'):
        reserve(s,tmp_path/'branch',extension,budget_parent=w.root,authorization=a)


def test_settled_parser_metering_can_exceed_nominal_compatibility_limit(tmp_path):
    from clothbenchagent.repository_target_recovery import verify_settlement
    value=dict(schema_version='parser-metered-settlement-v1',charged_tokens=9000000,
        previous_reservation=None,released_reservation=0,bindings={},
        report=dict(campaign={'token_mode':'observe_only'},token_accounting=dict(complete=True,confirmed_total_tokens=9000000)))
    immutable_json(tmp_path/'settled.json',value)
    assert verify_settlement(tmp_path/'settled.json')['charged_tokens']==9000000
    value['released_reservation']=100
    immutable_json(tmp_path/'invalid.json',value)
    with pytest.raises(ValueError,match='invalid parser release'):verify_settlement(tmp_path/'invalid.json')
