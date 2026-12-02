"""Cross-tool coordination; synthetic fixtures, never autonomous physics proof."""
import copy
import sys

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import invoke
from tests.test_parameter_transfer import workspace, selection
from tests.test_workspace_investigation import citation
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import immutable_json, file_digest, digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_tool_contract import help_for
from clothbenchagent.workspace_proposal_contract import document_schema, validate_value, VALIDATOR, short_schema
from clothbenchagent.workspace_progress import request_cancel, check_cancel
from clothbenchagent.workspace_continuity import summary, POLICY


@pytest.mark.parametrize('operation',['commit_parameters','record_decision','plan_short_run','remember_repository'])
def test_public_document_is_the_executed_structure_not_a_second_manual_description(tmp_path,operation):
    w,_=workspace(tmp_path)
    schema=help_for(w,operation)['document']
    assert schema==document_schema(w,operation)
    VALIDATOR.check_schema(schema)
    assert schema['additionalProperties'] is False


def test_both_historical_submission_errors_get_precise_feedback_without_reset(tmp_path):
    w,_=workspace(tmp_path,mainline=True);row=selection(w)
    from clothbenchagent.workflow_state import state
    before=state(w);assets_before=file_digest(w.work/'selection.json')
    first=copy.deepcopy(row)
    first.pop('rationale');first.pop('applicability')
    first.update(reference_conditions='Candidate source comparison',target_differences='Task differences')
    result,error=invoke(w,'bad-outer',op='commit_parameters',document=first)
    assert not result['success']
    assert error['help']['failure_scope']=='interface_input'
    assert error['help']['attempted_operation_executed'] is False
    assert {'rationale','applicability'}<=set(error['help']['errors'][0]['missing'])
    second=copy.deepcopy(row);second['sources']=['source/native/material.py:1-2'];second['applicability']='A paragraph'
    result,error=invoke(w,'bad-nested',op='commit_parameters',document=second)
    assert not result['success']
    assert {e['field'] for e in error['help']['errors']}=={'document.sources','document.applicability'}
    assert state(w)==before and not w.jobs()
    assert not list((w.owner/'engineering').glob('*.json'))
    assert file_digest(w.work/'selection.json')==assets_before
    result,choice=invoke(w,'corrected',op='commit_parameters',document=row)
    assert result['success'] and choice['choice_index']==1
    assert state(w)==before and not w.jobs()
    assert len(list((w.owner/'tools').iterdir()))==3  # No hidden reset/refund.


def test_public_contract_used_for_parameters_mapping_and_knowledge_in_same_workspace(tmp_path):
    w,_=workspace(tmp_path);row=selection(w)
    result,_=invoke(w,'choose',op='commit_parameters',document=row);assert result['success']
    (w.work/'mesh.obj').write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n')
    mapping=dict(question='How is this synthetic mesh loaded?',hypothesis='Identity task coordinates',
        next_action='Use the declared native loader',expected_observation='Matching positions',
        sources=[citation(w)],jobs=[],mapping=dict(assets=[dict(asset='work/mesh.obj',loader='Synthetic loader',
            coordinates='Metres, task frame',constraints='No fixed vertices')],time_and_phases='Task clock unchanged'))
    note=dict(topic='interfaces',claim='Synthetic repository fact',scope='Fixture only',
              limitations='Not a native capability proof',sources=[citation(w)])
    for operation,document in [('record_decision',mapping),('remember_repository',note)]:
        validate_value(document,help_for(w,operation)['document'],operation)
        result,_=invoke(w,operation,op=operation,document=document)
        assert result['success']
    assert len(list((w.owner/'repository_notes').glob('*.json')))==1


def test_structurally_valid_forged_citation_still_fails_domain_validation(tmp_path):
    w,_=workspace(tmp_path);row=selection(w)
    row['sources']['density'][0]['quote']='Invented evidence'
    validate_value(row,help_for(w,'commit_parameters')['document'],'commit_parameters')
    result,error=invoke(w,'forged',op='commit_parameters',document=row)
    assert not result['success'] and 'quotation' in error['error']
    assert not list((w.owner/'engineering').glob('*.json'))


@pytest.mark.parametrize('name,value,accepted',[
    ('density',0,False),('density',0.001,True),('poisson_ratio',-.9,False),
    ('poisson_ratio',.5,False),('poisson_ratio',.499,True),('offset',0,True),
    ('bending_multiplier',0,True),('strain_limit',1,False),('strain_limit',1.001,True),
    ('mu',1001,False),('kappa_s',[1000,0],True),('kappa_s',[1000,True],False)])
def test_public_numeric_boundaries_match_existing_domain_validator(tmp_path,name,value,accepted):
    w,_=workspace(tmp_path);row=selection(w);row['parameters'][name]=value
    schema=help_for(w,'commit_parameters')['document']
    from clothbenchagent.workspace_decisions import validate_values
    if accepted:
        validate_value(row,schema,'commit_parameters');validate_values(row['parameters'])
    else:
        with pytest.raises(ValueError):validate_value(row,schema,'commit_parameters')
        with pytest.raises(ValueError):validate_values(row['parameters'])


def test_short_public_contract_preserves_utf8_bytes_and_actual_task_horizon():
    req=dict(steps=80)
    row=dict(axis='integration_steps',count=5,reason='检查初始运动',expected_checks=['约束和接触'])
    from clothbenchagent.workspace_short_run import validate_plan
    assert validate_plan(row,req)==row
    with pytest.raises(ValueError) as error:
        validate_plan(dict(row,reason='中'*667),req)
    assert error.value.tool_help['field']=='document.reason'
    assert short_schema(req)['properties']['count']['maximum']==80
    with pytest.raises(ValueError):validate_plan(dict(row,count=True),req)


def target(w,kind='native',role='target'):
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind=kind,seconds=30,mainline=dict(role=role)))
    return folder


@pytest.mark.parametrize('kind',['native','adapter_target'])
def test_source_citation_does_not_certify_model_stop_and_concern_is_retained(tmp_path,kind):
    w,_=workspace(tmp_path,mainline=True);folder=target(w,kind)
    ref={k:v for k,v in citation(w).items() if k in ('path','sha256')}
    result=request_cancel(w,folder.name,'The motion looks unexpectedly quiet','execution_error',[ref])
    assert result['status']=='CONCERN_RECORDED_CONTINUE_TARGET'
    assert not result['cancelled'] and not result['cancellation_requested']
    assert not (folder/'cancel_request.json').exists()
    check_cancel(w,folder)
    assert request_cancel(w,folder.name,'The motion looks unexpectedly quiet','execution_error',[ref])==result
    retained=summary(w,folder.name)
    assert retained['count']==1 and retained['records'][0]['justification_certified'] is False
    assert load(w.root/result['concern'])['reason']=='The motion looks unexpectedly quiet'
    assert help_for(w,'cancel_job')['execution_continuity_policy']==POLICY


def test_real_process_continues_after_model_concern(tmp_path):
    # Actual OS child, not a solver or a model; it exercises the same monitor
    # cancellation check used by native supervisors, without fabricated PASS.
    w,_=workspace(tmp_path,mainline=True);folder=target(w)
    ref={k:v for k,v in citation(w).items() if k in ('path','sha256')}
    from clothbenchagent.process_receipt import run_process,read_process_receipt
    def monitor():
        request_cancel(w,folder.name,'Unverified trajectory suspicion','input_mismatch',[ref])
        check_cancel(w,folder)
    out=folder/'process';out.mkdir()
    argv=[sys.executable,'-c','import time; time.sleep(0.6); print("finished")']
    env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}
    result=run_process(argv,w.work,env,5,out,monitor=monitor)
    assert result['returncode']==0 and not result['timed_out']
    assert (out/'stdout.txt').read_text().strip()=='finished'
    assert read_process_receipt(out,argv,w.work,digest(env))==result


@pytest.mark.parametrize('stop',['wall_limit','owner_verified_failure'])
def test_protected_target_still_obeys_owner_and_hard_stops(tmp_path,stop):
    from clothbenchagent.process_receipt import run_process,SupervisedStop
    w,_=workspace(tmp_path,mainline=True);folder=target(w)
    def monitor():
        check_cancel(w,folder)
        if stop=='owner_verified_failure':raise SupervisedStop('Synthetic independent rejection','short_check_rejection')
    out=folder/'process';out.mkdir()
    result=run_process([sys.executable,'-c','import time; time.sleep(5)'],w.work,
        {'PATH':'/usr/bin:/bin'},.3,out,monitor=monitor)
    assert result['returncode']!=0
    if stop=='wall_limit':assert result['timed_out']
    else:assert not result['timed_out'] and result['stop_category']=='short_check_rejection'


def test_exploratory_job_still_has_bounded_cancellation(tmp_path):
    w,_=workspace(tmp_path,mainline=True);folder=target(w,role='diagnostic')
    ref={k:v for k,v in citation(w).items() if k in ('path','sha256')}
    result=request_cancel(w,folder.name,'Diagnostic collected sufficient evidence','execution_error',[ref])
    assert result['status']=='CANCELLATION_REQUESTED_NOT_YET_TERMINAL'
    with pytest.raises(RuntimeError,match='AGENT_REQUESTED_CANCEL'):check_cancel(w,folder)


def test_warning_delivery_keeps_flags_and_does_not_claim_acceptance(tmp_path):
    w,_=workspace(tmp_path,mainline=True);folder=target(w)
    ref={k:v for k,v in citation(w).items() if k in ('path','sha256')}
    request_cancel(w,folder.name,'Unverified concern','execution_error',[ref])
    report=w.owner/'scene_checks/job_0001';report.mkdir(parents=True)
    immutable_json(report/'scene_check.json',dict(job='job_0001',status='TARGET_BINDING_VERIFIED',
        diagnostic_status='REVIEW_REQUIRED',flags=[dict(kind='unverified_diagnostic')]))
    from clothbenchagent.workspace_evidence import check_feedback
    result=check_feedback(w,'job_0001')
    assert result['flag_count']==1 and result['diagnostic_status']=='REVIEW_REQUIRED'
    assert result['execution_concerns']['count']==1
    assert 'handoff_next_action' in result
    assert not result['scene_accepted'] and not result['physics_certified']
