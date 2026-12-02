"""Artifact/accounting lineage fixtures, NOT autonomous simulation evidence."""
import json
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_revision import parent
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_preparation import snapshot, publish, restore, retained, inherited_component_receipts
from clothbenchagent.workspace_revision import accounting


def prepared(tmp_path, status='COMPLETE'):
    w=parent(tmp_path)
    (w.work/'mesh.obj').write_text('Synthetic bytes, NOT a simulated mesh.\n')
    (w.work/'notes.md').write_text('Internal preparation note. Not an accepted target.\n')
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    call=dict(component='mesh.primitive',request={'synthetic':True})
    immutable_json(folder/'spec.json',dict(kind='component',component_call=call,seconds=4))
    immutable_json(folder/'job_result.json',dict(status=status,charged_seconds=3))
    if status=='COMPLETE':
        immutable_json(folder/'component_receipt.json',dict(component='mesh.primitive',request=call,
            artifacts={'mesh.obj':dict(sha256=file_digest(w.work/'mesh.obj'))},simulated=False,scene_accepted=False))
    error=w.owner/'tools/failed';error.mkdir()
    immutable_json(error/'request.json',dict(call_id='failed',arguments=dict(op='commit_parameters')))
    immutable_json(error/'result.json',dict(success=False,error='Synthetic input format error, no execution'))
    return w


def child_from_snapshot(tmp_path,w,value,name='child'):
    root=tmp_path/(name+'_preparation');publish(root,value)
    child=create(tmp_path/name,'Same-task synthetic preparation continuation',sources={'preparation':str(root)})
    restore(child,value)
    return child


def test_exact_work_and_original_component_origin_without_new_jobs_or_refund(tmp_path):
    w=prepared(tmp_path);before=accounting(w.root)
    value=snapshot(w,'original-requirements')
    child=child_from_snapshot(tmp_path,w,value)
    assert retained(child)==value and not child.jobs()
    summary=load(child.root/'source/preparation/summary.json')
    assert summary['work_file_count']==2 and summary['component_origin_count']==1
    assert summary['manifest']=='source/preparation/manifest.json'
    assert summary['record_groups']['tools']['count']==2 and not summary['generated_again']
    assert len(summary['record_groups']['tools']['sample_paths'])==2
    assert (child.work/'mesh.obj').read_bytes()==(w.work/'mesh.obj').read_bytes()
    assert (child.work/'notes.md').read_bytes()==(w.work/'notes.md').read_bytes()
    origins=inherited_component_receipts(child)
    assert origins[0][0]==w.owner/'jobs/job_0001'
    assert origins[0][1]==load(w.owner/'jobs/job_0001/component_receipt.json')
    assert accounting(w.root)==before
    assert before['unknown_token_reserve']==680 and before['remaining_job_count']==w.limits['max_jobs']-1
    assert before['remaining_tool_calls']==w.limits['max_tool_calls']-1
    assert not (child.owner/'engineering').exists()
    record=value['records'][str(w.owner/'tools/failed/result.json')]
    assert load(child.root/'source/preparation'/record['public_path'])['success'] is False
    # Editing a child candidate does not rewrite its original component origin.
    (child.work/'mesh.obj').write_text('Agent modification in the child')
    assert retained(child)==value
    assert origins[0][1]['artifacts']['mesh.obj']['sha256']!=file_digest(child.work/'mesh.obj')


def test_repeated_transfer_retains_ancestor_origins_without_duplicate_jobs(tmp_path):
    w=prepared(tmp_path);value=snapshot(w,'original-requirements')
    first=child_from_snapshot(tmp_path,w,value)
    (first.work/'new_notes.md').write_text('Further work, not a new asset')
    next_value=snapshot(first,'original-requirements')
    second=child_from_snapshot(tmp_path,first,next_value,'second')
    assert len(inherited_component_receipts(second))==1
    assert not first.jobs() and not second.jobs()
    assert (second.work/'new_notes.md').read_text()=='Further work, not a new asset'
    with pytest.raises(ValueError,match='different original task'):snapshot(first,'other-task')


@pytest.mark.parametrize('fault',['work','source','receipt','manifest'])
def test_changed_parent_evidence_cannot_be_silently_reused(tmp_path,fault):
    w=prepared(tmp_path);value=snapshot(w,'original-requirements')
    child=child_from_snapshot(tmp_path,w,value)
    target={'work':w.work/'mesh.obj','source':w.root/'source/repository/solver_fixture.py',
        'receipt':w.owner/'jobs/job_0001/component_receipt.json',
        'manifest':child.root/'source/preparation/manifest.json'}[fault]
    target.write_text('{}')
    with pytest.raises(ValueError,match='changed'):retained(child)


@pytest.mark.parametrize('kind',['native','native_exploratory','repository_experiment','adapter_probe','adapter_target'])
def test_native_history_is_not_preparation_or_a_way_to_reset_repairs(tmp_path,kind):
    w=prepared(tmp_path)
    path=w.owner/'jobs/job_0001/spec.json';spec=load(path);spec['kind']=kind
    path.write_text(json.dumps(spec))
    with pytest.raises(ValueError,match='native/target execution'):snapshot(w,'requirements')


def test_failed_preparation_retained_but_not_claimed_as_successful_generation(tmp_path):
    w=prepared(tmp_path,'PROCESS_FAILED');value=snapshot(w,'requirements')
    child=child_from_snapshot(tmp_path,w,value)
    assert value['settled_jobs'][0]['status']=='PROCESS_FAILED'
    assert inherited_component_receipts(child)==[]
    assert (child.work/'mesh.obj').exists()  # Partial artifact, NOT a proven producer.


def test_preparation_does_not_switch_tasks(tmp_path):
    w=prepared(tmp_path);task=w.root/'source/task';task.mkdir()
    immutable_json(task/'requirements.json',{'task':'original'})
    with pytest.raises(ValueError,match='original requirements'):snapshot(w,digest({'task':'other'}))


def test_operational_summary_bounds_listing_and_does_not_inline_asset_data(tmp_path):
    w=prepared(tmp_path)
    for i in range(60):(w.work/('asset_%03d.obj'%i)).write_text('Synthetic data must stay out of the summary')
    value=snapshot(w,'requirements');child=child_from_snapshot(tmp_path,w,value)
    summary=load(child.root/'source/preparation/summary.json')
    assert summary['work_file_count']==62 and len(summary['work_files'])==48
    assert summary['work_listing_truncated']
    assert 'Synthetic data must stay out' not in json.dumps(summary)


def test_symlink_or_replaced_child_work_cannot_overwrite_or_import_other_files(tmp_path):
    w=prepared(tmp_path);value=snapshot(w,'requirements')
    (w.work/'link').symlink_to(w.work/'mesh.obj')
    with pytest.raises(ValueError,match='symlink'):snapshot(w,'requirements')
    # The old snapshot also rejects extra work files rather than dropping them.
    root=tmp_path/'published';publish(root,value)
    child=create(tmp_path/'child','Synthetic',sources={'preparation':str(root)})
    with pytest.raises(ValueError):restore(child,value)
    assert not list(child.work.iterdir())


def test_restored_history_is_not_citable_as_repository_source(tmp_path):
    from clothbenchagent.workspace_decisions import source_reference
    w=prepared(tmp_path);child=child_from_snapshot(tmp_path,w,snapshot(w,'requirements'))
    p=child.root/'source/preparation/manifest.json'
    with pytest.raises(ValueError,match='actual authorized repository text'):
        source_reference(child,dict(path='source/preparation/manifest.json',sha256=file_digest(p),
            start=1,end=1,quote='source'))


def test_existing_parser_settlement_is_verified_not_reparsed_or_released_twice(tmp_path,monkeypatch):
    from clothbenchagent import repository_target_recovery as recovery
    proof=immutable_json(tmp_path/'parser-proof.json',{'synthetic':True})
    value=dict(schema_version='parser-reservation-settlement-v1',charged_tokens=30,
        previous_reservation=100,released_reservation=70,
        report={'token_accounting':dict(complete=True,confirmed_total_tokens=30)},
        bindings={str(proof):file_digest(proof)})
    immutable_json(tmp_path/'parser_settlement.json',value)
    def forbidden(*args):raise AssertionError('parser must not rerun')
    monkeypatch.setattr(recovery,'settle_parser',forbidden)
    assert recovery.retained_parser_settlement(tmp_path)==value
    assert recovery.retained_parser_settlement(tmp_path)==value
    proof.write_text('{}')
    with pytest.raises(ValueError,match='changed'):recovery.retained_parser_settlement(tmp_path)


def test_recovery_prepare_and_session_use_original_assets_and_cost_lineage(tmp_path,monkeypatch):
    """Full preparation transport with a synthetic adapter/server, not physics."""
    from tests.test_repository_adapter_protocol import executable
    from tests.test_agent_workspace import FAKE_SERVER
    from clothbenchagent.repository_adapter_bundle import submit
    from clothbenchagent import adapter_target,adapter_reference_validation,workspace_session,workspace_scene
    from clothbenchagent.repository_target_recovery import reserve_recovery
    from clothbenchagent.repository_target_handoff import prepare
    from clothbenchagent.workspace_revision import verify
    original=tmp_path/'original';original.mkdir();w=prepared(original)
    from clothbenchagent.workspace_knowledge import remember
    cited=w.root/'source/repository/solver_fixture.py'
    remember(w,dict(topic='interfaces',claim='Synthetic source-linked conversion claim.',
        scope='Only the retained fixture source.',limitations='Not physics validation.',
        sources=[dict(path='source/repository/solver_fixture.py',sha256=file_digest(cited),start=1,end=2,quote='def convert(x):')]))
    manifest=executable(w);key=submit(w,manifest)['bundle_digest']
    request='Original synthetic task, preserve its existing preparation.';req={'synthetic':True}
    selection=dict(workspace=str(w.root),job='synthetic_probe')
    authority=dict(selection=selection,manifest=manifest,bundle_digest=key,probe_identity='synthetic',
        environment_identity=manifest['environment_identity'],coverage=dict(capabilities=['toy']),
        requirements_digest=digest(req))
    monkeypatch.setattr(adapter_target,'admission',lambda *args:authority)
    monkeypatch.setattr(adapter_reference_validation,'archived_probe',lambda *args:dict(identity='synthetic',manifest=manifest))
    monkeypatch.setattr(workspace_scene,'requirements',lambda *args:dict(req))
    auth=tmp_path/'auth.json';auth.write_text('{}')
    cfg=load(w.owner/'model_config.json');cfg.update(model='fixture',reasoning_effort='medium',
        max_tokens=1000000,tokens_per_turn=300000,cli='/usr/bin/python3',auth_file=str(auth))
    (w.owner/'model_config.json').write_text(json.dumps(cfg))
    immutable_json(original/'handoff.json',dict(selection=selection,cumulative_token_ceiling=1000000,
        target_token_ceiling=998500,extension=dict(additional_tokens=0,additional_tool_calls=0,reason='Synthetic grant')))
    immutable_json(original/'requirements.json',req)
    immutable_json(original/'request.json',dict(original_text=request))
    for name in ('normalized_plan.json','engineering_policy.json','reading_provenances.json'):
        immutable_json(original/name,{'synthetic':True})
    outcome=immutable_json(w.owner/'scene_result.json',dict(status='TARGET_NOT_VERIFIED'))
    report={'token_accounting':dict(complete=True,confirmed_total_tokens=30)}
    immutable_json(original/'parser_settlement.json',dict(schema_version='parser-reservation-settlement-v1',
        charged_tokens=30,previous_reservation=1500,released_reservation=1470,report=report,
        bindings={str(original/'requirements.json'):file_digest(original/'requirements.json')}))
    immutable_json(original/'result.json',dict(status='TARGET_NOT_VERIFIED',interpretation_budget=report,
        workspace_result_sha256=file_digest(outcome),requirements_digest=digest(req)))
    before=accounting(w.root);destination=tmp_path/'recovery'
    reserve_recovery(original,destination)
    child=prepare(destination,request,req,{'repository':str(w.root/'source/repository')},None,limits=w.limits)
    child.verify()
    from clothbenchagent.workspace_briefing import prepare as briefing
    assert briefing(child)['repository_semantics']['recorded_topics']==['interfaces']
    assert verify(child)==before
    assert child.limits['max_jobs']==before['remaining_job_count'] and not child.jobs()
    assert len(inherited_component_receipts(child))==1
    assert (child.work/'mesh.obj').read_bytes()==(w.work/'mesh.obj').read_bytes()
    assert 'exact previous' in child.authority['request'].lower()
    assert 'generate fresh assets' not in child.authority['request']
    server=tmp_path/'server.py';server.write_text(FAKE_SERVER)
    monkeypatch.setattr(workspace_session,'model_command',lambda *args:['/usr/bin/python3',str(server),str(tmp_path/'counter')])
    client=workspace_session.Session(child.root)
    result=client.run_task(seconds=5)
    assert result['status']=='AGENT_TASK_COMPLETE',result
    assert result['usage']['total_tokens']==430  # Previous 320 + synthetic 110.
    turn=load(child.owner/'turns/turn_0001/request.json')
    assert 'Synthetic source-linked conversion claim.' in turn['message']
    assert turn['prior_unknown_token_reserve']==680
    assert 'Generate fresh task assets' not in turn['message']
    assert 'same-task assets instead of regenerating' in turn['message']
    assert not result['scene_accepted'] and not child.jobs()
    assert accounting(w.root)==before and verify(child)==before
    second=client.run_task('Same-task synthetic followup.',seconds=5)
    assert second['status']=='AGENT_TASK_COMPLETE'
    assert result['session_unknown_token_reserve']==second['session_unknown_token_reserve']==680
    combined=workspace_scene.task_accounting([result,second])
    assert combined['unknown_token_reserve']==680 and not combined['usage_complete']
    assert combined['usage']['total_tokens']==540
